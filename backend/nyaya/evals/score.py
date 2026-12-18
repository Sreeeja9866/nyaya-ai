"""Scoring per stage (#14): form reading, law version, AI analysis, AI draft.

The form and law stages are deterministic and gate CI (tests/test_gold.py). The AI stages
call Claude, cost money, and run on demand:  python -m nyaya.evals --ai
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from nyaya.analysis.case import CaseAnalysisResult, analyse_case
from nyaya.drafting.petition import Choices, Draft, draft_petition
from nyaya.evals.gold import Gold
from nyaya.ingestion.cctns import CctnsFir, parse_cctns
from nyaya.ingestion.pdf import RawDocument, ingest
from nyaya.llm import LLM

# Claude Opus 5.5 list prices, USD per million tokens (input, output).
PRICE = {"claude-opus-5-5": (4.0, 20.0)}


@dataclass
class Check:
    stage: str
    name: str
    ok: bool
    detail: str = ""


@dataclass
class CaseResult:
    id: str
    checks: list[Check] = field(default_factory=list)
    seconds: dict[str, float] = field(default_factory=dict)
    cost_usd: float | None = None

    def add(self, stage: str, name: str, ok: bool, detail: str = "") -> None:
        self.checks.append(Check(stage, name, bool(ok), detail))

    def score(self, stage: str) -> tuple[int, int]:
        cs = [c for c in self.checks if c.stage == stage]
        return sum(c.ok for c in cs), len(cs)


# ---------------------------------------------------------------- deterministic stages

def read(g: Gold) -> tuple[RawDocument, CctnsFir | None]:
    doc = ingest(g.pdf(), f"{g.id}.pdf")
    return doc, parse_cctns(doc)


def score_form(g: Gold, fir: CctnsFir | None, r: CaseResult) -> None:
    r.add("form", "standard form recognised", fir is not None)
    if fir is None:
        return
    for k, want in g.form.items():
        f = getattr(fir, k)
        got = f.value if f else None
        r.add("form", k, got == want, f"got {got!r}, want {want!r}")
    got_secs = [(s.act, s.section) for s in fir.sections]
    r.add("form", "sections", got_secs == g.sections, f"got {got_secs}")
    names = [a.name.value if a.name else None for a in fir.accused]
    r.add("form", "accused", names == g.accused, f"got {names}")
    r.add("form", "missing fields", fir.missing == g.missing, f"got {fir.missing}")


def score_law(g: Gold, fir: CctnsFir | None, r: CaseResult) -> None:
    from nyaya.api.app import law_view  # the same function the API uses

    if fir is None:
        r.add("law", "law view", False, "no form")
        return
    lv = law_view(fir)
    for k, want in g.law.items():
        got = getattr(lv, k)
        r.add("law", k, got == want, f"got {got!r}, want {want!r}")
    if g.law["offences"] is None:
        r.add("law", "asks the lawyer", bool(lv.questions), f"{len(lv.questions)} questions")
    flagged = [f"{s.act} {s.section}" for s in lv.sections if s.needs_confirmation]
    r.add("law", "sections to confirm", flagged == g.confirm, f"got {flagged}, want {g.confirm}")


# ---------------------------------------------------------------- AI stages: generic checks

_DATE = re.compile(r"\b(\d{1,2})[-./](\d{1,2})[-./](\d{4})\b")
_AMOUNT = re.compile(r"(?:\bRs\.?|₹)\s*([\d,]{3,})", re.IGNORECASE)
_JUDGMENT = re.compile(r"\s(v\.|vs\.?|versus)\s+[A-Z]|\bAIR\s*\d{4}|\bSCC\b|\bSCR\b|\bCri\s*LJ\b")
_APP_ASKS = re.compile(r"custod|arrest|which accused|your client|earlier (bail )?(application|petition)"
                       r"|previous bail", re.IGNORECASE)
_CLOSING = re.compile(r"date of arrest|judicial custody|abide by|earlier (bail )?(petition|application)",
                      re.IGNORECASE)


def _dates(text: str) -> set[tuple[int, int, int]]:
    return {(int(d), int(m), int(y)) for d, m, y in _DATE.findall(text)}


def _amounts(text: str) -> set[str]:
    return {a.replace(",", "") for a in _AMOUNT.findall(text)}


def invented(ai_text: str, fir_text: str) -> list[str]:
    """Dates and rupee amounts stated by the AI that the FIR does not contain."""
    out = [f"{d:02d}.{m:02d}.{y}" for d, m, y in _dates(ai_text) - _dates(fir_text)]
    out += [f"Rs. {a}" for a in _amounts(ai_text) - _amounts(fir_text)]
    return sorted(out)


def analysis_text(a: CaseAnalysisResult) -> str:
    parts = [a.summary]
    parts += [f"{e.date or ''} {e.what}" for e in a.chronology]
    parts += [f"{x.accused} {x.act}" for x in a.allegations]
    parts += [f"{s.section} {s.reason}" for s in a.section_checks]
    parts += [f"{o.point} {o.detail}" for o in a.observations]
    return "\n".join(parts)


def ai_paragraphs(d: Draft) -> list[str]:
    """The AI-written paragraphs: the numbered ones except the last three (rule-built)."""
    numbered = [p.text for p in d.paragraphs if p.style == "body" and re.match(r"\d+\.\s", p.text)]
    return numbered[:-3]


def score_analysis(g: Gold, doc: RawDocument, a: CaseAnalysisResult, r: CaseResult) -> None:
    r.add("analysis", "every quote found in the FIR", a.unverified_quotes == 0,
          f"{a.unverified_quotes} not found")
    inv = invented(analysis_text(a), doc.text)
    r.add("analysis", "no invented dates or amounts", not inv, ", ".join(inv))
    r.add("analysis", "at most 5 optional questions", len(a.questions_for_lawyer) <= 5,
          f"{len(a.questions_for_lawyer)}")
    asked = [q for q in a.questions_for_lawyer if _APP_ASKS.search(q)]
    r.add("analysis", "does not ask what the app asks", not asked, " | ".join(asked))
    for sec, allowed in g.ai.fits.items():
        hit = [s for s in a.section_checks if sec.replace(" ", "") in s.section.replace(" ", "")]
        got = hit[0].fit if hit else None
        r.add("analysis", f"section {sec} verdict", got in allowed,
              f"got {got}, allowed {sorted(allowed)}")
    for_bail = " ".join(f"{o.point} {o.detail}" for o in a.observations
                        if o.side == "for_bail").lower()
    for words in g.ai.themes:
        r.add("analysis", f"point for bail: {words[0]}", any(w in for_bail for w in words),
              f"any of {words}")


def score_draft(g: Gold, doc: RawDocument, d: Draft, r: CaseResult) -> None:
    text = "\n".join(p.text for p in d.paragraphs)
    for s in g.ai.draft_must:
        r.add("draft", f"contains {s!r}", s in text)
    ai = ai_paragraphs(d)
    grounds = len(ai) - 1
    r.add("draft", "4 to 7 grounds", 4 <= grounds <= 7, f"{grounds}")
    r.add("draft", "every ground quote found in the FIR", d.unverified_quotes == 0,
          f"{d.unverified_quotes} not found")
    inv = invented("\n".join(ai), doc.text)
    r.add("draft", "no invented dates or amounts", not inv, ", ".join(inv))
    cited = [p[:80] for p in ai if _JUDGMENT.search(p)]
    r.add("draft", "cites no judgments", not cited, " | ".join(cited))
    rep = [p[:80] for p in ai if _CLOSING.search(p)]
    r.add("draft", "does not repeat custody/undertaking", not rep, " | ".join(rep))
    # Citation verifier (#11): no section outside our copy of the Act and no wrong code.
    # "Act not named" and "Act not in the knowledge base" are left to the lawyer, not failures.
    fake = [f"{c.citation.act} {c.citation.section}: {c.status}" for c in d.citations
            if c.status in ("not_found", "wrong_code", "not_in_force")]
    r.add("draft", "every statutory citation verified", not fake, " | ".join(fake))


# ---------------------------------------------------------------- running

def _cost(usage: list[dict]) -> float:
    total = 0.0
    for u in usage:
        pin, pout = PRICE.get(u["model"], PRICE["claude-opus-5-5"])
        total += u["input"] / 1e6 * pin + u["output"] / 1e6 * pout
    return round(total, 4)


def run_case(g: Gold, llm: LLM | None = None) -> CaseResult:
    r = CaseResult(g.id)
    doc, fir = read(g)
    score_form(g, fir, r)
    score_law(g, fir, r)
    if llm is None or fir is None:
        return r
    before = len(getattr(llm, "usage", []))
    t = time.monotonic()
    a = analyse_case(doc, fir, llm)
    r.seconds["analysis"] = round(time.monotonic() - t, 1)
    score_analysis(g, doc, a, r)
    from nyaya.api.app import law_view

    t = time.monotonic()
    law = law_view(fir)
    d = draft_petition(doc, fir, a,
                       Choices(clients=g.ai.clients, custody=g.ai.custody,
                               earlier_application="none"),
                       law.procedure, llm, offences=law.offences or law.suggested_offences)
    r.seconds["draft"] = round(time.monotonic() - t, 1)
    score_draft(g, doc, d, r)
    usage = getattr(llm, "usage", None)
    if usage is not None:
        r.cost_usd = _cost(usage[before:])
    return r
