"""The lawyer's own draft (#36): uploaded (Word or PDF) or typed, then checked and improved.

1. Read: Word paragraphs keep their alignment and numbering; PDF and typed text are split
   into paragraphs by rules.
2. Check, with no AI: every section cited (in our copy of the Act; with the FIR, also the code
   the case is under and in force on the offence date), whether the provision matches the
   kind of bail asked for, and, with the FIR, figures the FIR does not contain.
3. Review, with the AI and only with the FIR: for each paragraph, the FIR words it rests on
   (checked against the FIR by the code) or a concern, and up to five suggestions. The AI's
   concerns are shown as its opinion, for the lawyer to judge.

The lawyer then improves it in chat (revise.py), as with a draft Nyaya wrote.
"""
from __future__ import annotations

import re
from datetime import date

from pydantic import BaseModel, Field

from nyaya.analysis.case import QuoteFinder, statute_context
from nyaya.analysis.order import OrderSummary
from nyaya.ingestion.cctns import CctnsFir, field_date
from nyaya.ingestion.pdf import RawDocument
from nyaya.llm.provider import LLM
from nyaya.verification.citations import CaseLaw, extract
from nyaya.verification.figures import FigureIndex

from .petition import CHECKLIST, Draft, DraftNote, GroundSource, Para, check_citations
from .revise import follow_ups

MAX_PARAGRAPHS = 400
_NUMBERED = re.compile(r"^\s*(\d+)[.)]\s+")
_SHORT_CAPS = re.compile(r"^[^a-z]{3,}$")


# ---------------------------------------------------------------- 1. read

def _style_for_line(line: str) -> str:
    s = line.strip()
    if s.startswith(("...", "…")):
        return "right"
    if s.lower() in ("and", "versus", "vs", "vs.", "v/s"):
        return "center"
    if s.lower().startswith(("between", "place:", "date:")):
        return "left"
    if _SHORT_CAPS.match(s) and len(s) < 300:
        return "center_bold"
    return "body"


def paragraphs_from_typed(text: str) -> list[Para]:
    """Typed or pasted text: blank lines separate paragraphs; without any, each line is one."""
    text = text.replace("\r\n", "\n").strip()
    blocks = re.split(r"\n\s*\n", text) if re.search(r"\n\s*\n", text) else text.split("\n")
    out = []
    for b in blocks:
        joined = re.sub(r"\s*\n\s*", " ", b).strip()
        if joined:
            out.append(Para(style=_style_for_line(joined), text=joined))
    return out[:MAX_PARAGRAPHS]


def paragraphs_from_pdf(doc: RawDocument) -> list[Para]:
    """PDF text comes as lines. A new paragraph starts at a numbered line, a heading in
    capitals, a party marker, or after a line that ends a sentence well short of the margin."""
    out: list[Para] = []
    cur: list[str] = []

    def flush():
        if cur:
            t = re.sub(r"(\w)- (\w)", r"\1\2", " ".join(cur)).strip()
            out.append(Para(style=_style_for_line(t), text=t))
            cur.clear()

    for page in doc.pages:
        lines = [ln.strip() for ln in page.text.split("\n")]
        width = max((len(ln) for ln in lines), default=80)
        prev = ""
        for ln in lines:
            if not ln:
                flush()
                prev = ""
                continue
            if re.fullmatch(r"(?:page\s*)?\d{1,3}(?:\s*of\s*\d+)?", ln, re.IGNORECASE):
                continue  # page numbers
            starts = (_NUMBERED.match(ln) or _SHORT_CAPS.match(ln) or _style_for_line(ln) != "body"
                      or (prev and prev[-1:] in ".:;" and len(prev) < 0.75 * width))
            if starts or _style_for_line(prev or "x") != "body":
                flush()
            cur.append(ln)
            prev = ln
        flush()
    return out[:MAX_PARAGRAPHS]


def paragraphs_from_blocks(blocks: list[tuple[str, str]]) -> list[Para]:
    return [Para(style=s, text=t) for s, t in blocks][:MAX_PARAGRAPHS]


# ---------------------------------------------------------------- 2. check (no AI)

_PROVISION = re.compile(
    r"(?:section|sec\.?|u/s\.?)\s*(\d{3})\s*(?:of\s+(?:the\s+)?)?"
    r"(BNSS|Bharatiya\s+Nagarik\s+Suraksha\s+Sanhita|Cr\.?\s?P\.?\s?C\.?|Code\s+of\s+Criminal\s+Procedure)",
    re.IGNORECASE)
REGULAR = {"BNSS": {"480", "483"}, "CrPC": {"437", "439"}}
ANTICIPATORY = {"BNSS": {"482"}, "CrPC": {"438"}}


def _provision(paras: list[Para]) -> tuple[str, str, int | None]:
    """(kind, "Section 483 BNSS", paragraph) from the first bail provision the draft cites."""
    text = " ".join(p.text for p in paras).lower()
    kind = "anticipatory" if "anticipatory" in text else "regular"
    for i, p in enumerate(paras):
        for m in _PROVISION.finditer(p.text):
            code = "BNSS" if m.group(2).lower().startswith(("bnss", "bharatiya")) else "CrPC"
            if m.group(1) in REGULAR[code] | ANTICIPATORY[code]:
                return kind, f"Section {m.group(1)} {code}", i
    return kind, "", None


def _without_citations(text: str) -> str:
    for c in sorted(extract(text), key=lambda c: -c.start):
        text = text[:c.start] + " " + text[c.end:]
    return _NUMBERED.sub("", text, count=1)


def check_draft(paras: list[Para], doc: RawDocument | None, fir: CctnsFir | None,
                offences: str | None = None, procedure: str | None = None,
                name: str = "") -> Draft:
    paras = [Para(style=p.style, text=p.text.strip()) for p in paras if p.text.strip()]
    paras = paras[:MAX_PARAGRAPHS]
    law = CaseLaw(offences=offences, procedure=procedure,
                  offence_date=field_date(fir.occurrence_from) if fir else None)
    cites = check_citations(paras, law)
    kind, provision, at = _provision(paras)
    notes: list[DraftNote] = []
    if at is not None:
        sec, code = provision.split()[1], provision.split()[2]
        wanted = ANTICIPATORY if kind == "anticipatory" else REGULAR
        if sec not in wanted[code]:
            notes.append(DraftNote(paragraph=at, message=(
                f"The draft asks for {kind} bail but cites {provision}, which is for "
                f"{'regular' if kind == 'anticipatory' else 'anticipatory'} bail. Check which "
                f"is meant.")))
    else:
        notes.append(DraftNote(paragraph=0, message=(
            "I could not find the bail provision (for example Section 483 BNSS) in the draft.")))
    if doc is not None:
        figures = FigureIndex(*(p.text for p in doc.pages))
        skip = {str(date.today().year)}
        for i, p in enumerate(paras):
            new = figures.unknown(_without_citations(p.text), min_digits=2, ignore=skip)
            if new:
                notes.append(DraftNote(paragraph=i, message=(
                    f"Check {', '.join(new)}: not found in the FIR.")))
    return Draft(
        petition_type=kind, provision=provision or "provision not found", paragraphs=paras,
        ground_sources=[], unverified_quotes=0, checklist=list(CHECKLIST), optional_details=[],
        model="your draft", citations=cites,
        citation_problems=sum(1 for c in cites if c.status != "ok"), notes=notes,
        follow_ups=follow_ups(fir))


# ---------------------------------------------------------------- 3. review (AI, with the FIR)

class ParagraphCheck(BaseModel):
    paragraph: int = Field(description="The P number.")
    quote: str = Field(default="", description="Exact contiguous FIR words (at most 30, no "
                                               "ellipsis) that support the facts this paragraph "
                                               "states; empty if it states no fact from the FIR.")
    concern: str = Field(default="", description="Empty if the paragraph is fine. Otherwise one "
                                                 "plain sentence: a fact the FIR does not "
                                                 "support or contradicts, or a wrong name, date, "
                                                 "number or section.")


class DraftReview(BaseModel):
    checks: list[ParagraphCheck] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list, description=(
        "Up to five specific improvements, strongest first, each one sentence phrased as an "
        "instruction the advocate could give, e.g. 'Add a ground that the FIR was lodged six "
        "weeks late'. Only points the FIR or the given documents support."))


class ReviewResult(BaseModel):
    draft: Draft
    suggestions: list[str]


REVIEW_SYSTEM = """You review a bail petition drafted by a criminal defence advocate in \
India, against the FIR. Paragraphs are shown as [P<n>]. For each paragraph that states facts \
of the case, give the exact FIR words it rests on, or a concern if the FIR does not support \
it or contradicts it (a wrong name, date, amount, place or section). Skip formal paragraphs \
(court heading, parties, prayer, signature). Do not rewrite the draft and do not comment on \
style. Then suggest up to five improvements: grounds the FIR supports that the draft misses, \
reasons in an earlier order (if given) that the draft does not answer, and statements that \
could hurt the client. Never invent facts. Do not suggest citing judgments."""


def build_review_prompt(draft: Draft, doc: RawDocument, fir: CctnsFir | None,
                        order: OrderSummary | None) -> str:
    lines = ["The advocate's draft:"]
    lines += [f"[P{i}] {p.text}" for i, p in enumerate(draft.paragraphs)]
    if order is not None:
        lines.append(f"\nThe earlier bail order ({order.case_number or 'number not stated'}, "
                     f"{order.court or 'court not stated'}) was {order.result}. Its reasons:")
        lines += [f"- {r.reason}" for r in order.reasons if r.evidence.found]
    law = statute_context(fir)
    if law:
        lines.append("\n" + law)
    pages = "\n\n".join(f"=== Page {p.number} ===\n{p.text}" for p in doc.pages if p.has_text)
    return "\n".join(lines) + f"\n\nFull FIR text:\n\n{pages}"


def review_draft(draft: Draft, doc: RawDocument, fir: CctnsFir | None, llm: LLM,
                 order: OrderSummary | None = None) -> ReviewResult:
    raw = llm.structured(system=REVIEW_SYSTEM, user=build_review_prompt(draft, doc, fir, order),
                         output=DraftReview)
    finder = QuoteFinder(doc)
    notes = list(draft.notes)
    sources: list[GroundSource] = []
    seen: set[int] = set()
    for c in raw.checks:
        i = c.paragraph
        if not 0 <= i < len(draft.paragraphs) or i in seen:
            continue
        seen.add(i)
        m = _NUMBERED.match(draft.paragraphs[i].text)
        if c.quote.strip():
            ev = finder.find(c.quote)
            if m:
                sources.append(GroundSource(number=int(m.group(1)), evidence=ev))
            elif not ev.found:
                notes.append(DraftNote(paragraph=i, message=(
                    f"The FIR words this paragraph was said to rest on are not in the FIR: "
                    f"“{c.quote.strip()}”.")))
        if c.concern.strip():
            notes.append(DraftNote(paragraph=i, message="AI review: " + c.concern.strip()))
    reviewed = draft.model_copy(update={
        "ground_sources": sources, "notes": notes,
        "unverified_quotes": sum(1 for s in sources if not s.evidence.found),
        "model": llm.name})
    suggestions = [s.strip() for s in raw.suggestions if s.strip()][:5]
    return ReviewResult(draft=reviewed, suggestions=suggestions)
