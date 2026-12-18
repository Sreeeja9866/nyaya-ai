"""Case analysis (step 3): the AI reads the FIR the way a defence lawyer would.

What the AI returns (CaseAnalysis): a short summary, the sequence of events, what each
accused allegedly did, whether each section fits the allegations, points for and against
bail, and questions only the lawyer can answer.

What we do not trust the AI with:
- Facts must be quoted. Every item carries an exact quote from the FIR; we search for it in
  the FIR ourselves and work out the page. A quote we cannot find is marked, not hidden.
- Structured fields (FIR number, dates, sections) come from the rule-based reader and are
  given to the AI as context; the AI does not re-read them.
- Law: the official text of each section in the FIR is given to the AI from the statute
  knowledge base (#9), and each section the AI names is looked up there (#11): the page shows
  the official heading and text beside the AI's reading. Sections of Acts not yet in the
  knowledge base (#29) are marked "not checked". No judgments are cited at this step.
"""
from __future__ import annotations

import re
from bisect import bisect_right
from typing import Literal

from pydantic import BaseModel, Field

from nyaya.ingestion.cctns import CctnsFir
from nyaya.ingestion.pdf import RawDocument
from nyaya.kb import store
from nyaya.llm.provider import LLM
from nyaya.verification.citations import Citation, CitationCheck, check, extract

# ---------------------------------------------------------------- what the AI returns

QUOTE_HELP = "Exact words copied from the FIR (contiguous, at most 30 words, no ellipsis)."


class Event(BaseModel):
    date: str = Field(description="Date as written in the FIR, or empty if not stated.")
    what: str = Field(description="What happened, in one plain sentence.")
    quote: str = Field(description=QUOTE_HELP)


class Allegation(BaseModel):
    accused: str = Field(description='"A-1", "A-2", ... or "all accused".')
    act: str = Field(description="What this accused allegedly did, in plain words.")
    specific: bool = Field(description="True if the FIR gives this accused a specific role; "
                                        "false if the allegation is general or omnibus.")
    quote: str = Field(description=QUOTE_HELP)


class SectionCheck(BaseModel):
    section: str = Field(description='As cited, e.g. "BNS 329(3)".')
    covers: str = Field(description="What offence the section defines, in a few words.")
    fit: Literal["fits", "partly", "does_not_fit", "unclear"]
    reason: str = Field(description="Why, with reference to the allegations. One or two sentences.")
    quote: str = Field(description=QUOTE_HELP + " Empty if nothing in the FIR is relevant.")


class Observation(BaseModel):
    point: str = Field(description="Short headline, e.g. 'Nine-day delay in reporting'.")
    side: Literal["for_bail", "against_bail"]
    detail: str = Field(description="One or two sentences a lawyer could build on.")
    quote: str = Field(description=QUOTE_HELP)


class CaseAnalysis(BaseModel):
    summary: str = Field(description="Three or four sentences: who, what, when, where, loss.")
    chronology: list[Event]
    allegations: list[Allegation]
    section_checks: list[SectionCheck]
    observations: list[Observation]
    questions_for_lawyer: list[str] = Field(
        description="At most five optional details that would strengthen the petition, most "
                    "useful first. Never custody, which accused is the client, or earlier "
                    "bail applications: the app asks those itself.")


# ---------------------------------------------------------------- what we return

class Evidence(BaseModel):
    quote: str
    found: bool  # the quote really appears in the FIR
    page: int | None = None  # worked out by us, not by the AI
    source: str | None = None  # the paper the quote is in, when it is not the FIR


class CheckedEvent(Event):
    evidence: Evidence


class CheckedAllegation(Allegation):
    evidence: Evidence


class CheckedSection(SectionCheck):
    evidence: Evidence
    official: CitationCheck | None = None  # the section looked up in the knowledge base


class CheckedObservation(Observation):
    evidence: Evidence


class CaseAnalysisResult(BaseModel):
    summary: str
    chronology: list[CheckedEvent]
    allegations: list[CheckedAllegation]
    section_checks: list[CheckedSection]
    observations: list[CheckedObservation]
    questions_for_lawyer: list[str]
    unverified_quotes: int  # how many quotes could not be found in the FIR
    model: str


# ---------------------------------------------------------------- the prompt

SYSTEM = """You assist a criminal defence advocate in Telangana, India, who is preparing a \
bail petition (regular or anticipatory) before a Sessions Court. You are given one FIR.

Read it the way an experienced defence lawyer would, and report what matters for bail.

Rules:
- Use only what the FIR says. Never add facts, names, dates or events that are not in it.
- Every chronology item, allegation, section check and observation must carry a quote: \
exact words copied from the FIR text, contiguous, at most 30 words, no ellipsis, no changes. \
The quote is how the lawyer checks you, so choose the words that prove the point.
- If the FIR does not state something useful for the petition, do not guess: you may add \
it to questions_for_lawyer instead.
- Write plainly and briefly. No legal boilerplate, no explanations the lawyer does not need.
- Do not cite judgments. Do not state punishments as fact.

What to look for:
- Points for bail, for example: delay in reporting and whether it is explained; vague or \
omnibus allegations, especially against some accused; no specific role; the dispute looks \
civil, over land, money or family; no injury or medical evidence mentioned; no recovery; no \
independent witness; the complainant's account rests on enquiries or suspicion rather than \
what they saw; sections that do not match the allegations.
- Points against bail, stated honestly: seriousness of the allegations, a specific and \
active role, weapons, threats to the complainant or witnesses, injuries, large loss.
- Section checks: for each section cited in the FIR, say briefly what offence it defines \
and whether the allegations, as written, make out its ingredients. The official text of \
each section is given after the FIR details: judge the fit against those words, not from \
memory. Where no official text is given, use "unclear" if you are not sure what the \
section covers.
- Questions for the lawyer: optional, at most five, only what would genuinely strengthen \
the petition and the FIR does not answer (for example criminal antecedents, the accused's \
side of the story, local roots, documents in the accused's favour). The app already asks \
which accused is the client, custody status and earlier bail applications: never ask those. \
The petition is drafted without waiting for these answers, so ask nothing that is merely \
nice to know."""


def _fir_context(fir: CctnsFir | None) -> str:
    if fir is None:
        return "Fields read by rules: none (not the standard police FIR form)."

    def v(f) -> str:
        return f.value if f else "not stated"

    accused = "; ".join(
        f"A-{a.serial}: {v(a.name)}" + (f", age {a.age.value}" if a.age else "")
        for a in fir.accused
    ) or "not stated"
    return "\n".join([
        "Fields already read from the standard FIR form by rules (trust these):",
        (f"- FIR {v(fir.fir_number)} dated {v(fir.fir_date)}, PS {v(fir.police_station)}, "
         f"district {v(fir.district)}"),
        f"- Sections as written: {v(fir.acts_sections)}",
        f"- Offence from {v(fir.occurrence_from)} to {v(fir.occurrence_to)}",
        f"- Information received at PS: {v(fir.information_received)}",
        f"- Complainant: {v(fir.complainant.name) if fir.complainant else 'not stated'}",
        f"- Accused: {accused}",
    ])


EXCERPT = 1500  # characters of official text per section in a prompt


def statute_context(fir: CctnsFir | None) -> str:
    """Official text of the sections the FIR cites, for the AI to read. Each excerpt is
    the sub-section when one is cited, else the section, cut at EXCERPT characters."""
    if fir is None or not fir.sections:
        return ""
    lines = ["Official text of the sections cited in the FIR (from the Act):"]
    for s in fir.sections:
        label = f"{s.section} {s.act}".strip()
        if not s.act:
            lines.append(f"- Section {s.section}: the FIR does not say which Act; no text given.")
            continue
        p = store.section(s.act, s.section)
        if p is None:
            why = ("not found in our copy of the Act" if store.act_name(s.act)
                   else "this Act is not in our knowledge base yet")
            lines.append(f"- Section {label}: {why}; no text given.")
            continue
        text = p.text if len(p.text) <= EXCERPT else p.text[:EXCERPT] + " […]"
        lines.append(f"- Section {label} ({p.heading}): {text}")
        if p.note:
            lines.append(f"  Note: {p.note}")
    return "\n".join(lines)


def build_prompt(doc: RawDocument, fir: CctnsFir | None) -> str:
    pages = "\n\n".join(f"=== Page {p.number} ===\n{p.text}" for p in doc.pages if p.has_text)
    law = statute_context(fir)
    return f"{_fir_context(fir)}\n\n{law + chr(10) * 2 if law else ''}Full FIR text:\n\n{pages}"


def official(section: str, fir: CctnsFir | None) -> CitationCheck | None:
    """Look up a section the AI names ("BNS 318(4)", "Section 420 IPC", or a bare "420").
    A bare number takes its Act from the FIR when the FIR cites it under exactly one Act."""
    cites = [c for c in extract(section) if not c.judgment]
    if not cites:
        m = re.fullmatch(r"\s*(?:s(?:ection|ec)?\.?\s*)?(\d{1,3}[A-Za-z]{0,3}(?:\(\w+\))*)\s*",
                         section, re.IGNORECASE)
        if not m:
            return None
        cites = [Citation(raw=section, start=0, end=len(section), act="", section=m.group(1).upper())]
    c = cites[0]
    if not c.act and fir is not None:
        acts = {s.act for s in fir.sections if store.split_section(s.section)[0] ==
                store.split_section(c.section)[0] and s.act}
        if len(acts) == 1:
            c = c.model_copy(update={"act": store.act_name(acts.pop()) or c.act})
    return check(c)


# ---------------------------------------------------------------- grounding

_NORM_TABLE = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                             "–": "-", "—": "-"})


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.translate(_NORM_TABLE)).strip().lower()


class QuoteFinder:
    """Finds a quote in the FIR, ignoring case, spacing and curly quotes. Quotes may run
    across a page break; the page reported is where the quote starts."""

    def __init__(self, doc: RawDocument):
        parts, self._starts, self._pages = [], [], []
        pos = 0
        for p in doc.pages:
            t = _norm(p.text)
            self._starts.append(pos)
            self._pages.append(p.number)
            parts.append(t)
            pos += len(t) + 1
        self._text = " ".join(parts)

    def find(self, quote: str) -> Evidence:
        fragments = [_norm(f) for f in re.split(r"\.\.\.|…", quote)]
        fragments = [f for f in fragments if f]
        if not fragments:
            return Evidence(quote=quote, found=False)
        cursor, first = 0, None
        for frag in fragments:  # if the AI used an ellipsis anyway, every piece must be there
            i = self._text.find(frag, cursor)
            if i < 0:
                return Evidence(quote=quote, found=False)
            first = i if first is None else first
            cursor = i + len(frag)
        page = self._pages[max(bisect_right(self._starts, first) - 1, 0)]
        return Evidence(quote=quote, found=True, page=page)


def analyse_case(doc: RawDocument, fir: CctnsFir | None, llm: LLM) -> CaseAnalysisResult:
    raw = llm.structured(system=SYSTEM, user=build_prompt(doc, fir), output=CaseAnalysis)
    raw.questions_for_lawyer = raw.questions_for_lawyer[:5]
    finder = QuoteFinder(doc)

    def check(item, cls):
        return cls(**item.model_dump(), evidence=finder.find(item.quote))

    result = CaseAnalysisResult(
        summary=raw.summary,
        chronology=[check(e, CheckedEvent) for e in raw.chronology],
        allegations=[check(a, CheckedAllegation) for a in raw.allegations],
        section_checks=[check(s, CheckedSection) for s in raw.section_checks],
        observations=[check(o, CheckedObservation) for o in raw.observations],
        questions_for_lawyer=raw.questions_for_lawyer,
        unverified_quotes=0,
        model=llm.name,
    )
    for s in result.section_checks:
        s.official = official(s.section, fir)
    items = [*result.chronology, *result.allegations, *result.section_checks, *result.observations]
    # An empty quote on a section check means "nothing relevant", not a failed quote.
    result.unverified_quotes = sum(1 for i in items if i.quote.strip() and not i.evidence.found)
    return result
