"""Follow-up edits in chat (#20): revise a draft at the advocate's request, then verify it again.

The AI proposes changes paragraph by paragraph; rules decide what is applied:
- Only the petition's own paragraphs (facts, grounds, closing paragraphs, prayer) can change.
  The court heading, parties, title, crime line and signature lines are built by rules and stay.
- A change that would add a section not in our copy of the Act, from the wrong code or not yet
  in force on the offence date, or any judgment, is not applied, and the advocate is told why.
- A figure (date, amount, age, number) in new text that is in neither the FIR, the advocate's
  message nor the earlier draft is marked for the advocate to check.
- If the request needs a fact that the FIR and the message do not give, the AI asks for it
  instead, and nothing changes.
- Every new version has all of its citations checked again before it is returned.

The server keeps nothing: the page sends the current draft and keeps the versions (ADR 0004).
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from nyaya.analysis.case import Evidence, QuoteFinder, statute_context
from nyaya.analysis.order import OrderSummary
from nyaya.ingestion.cctns import CctnsFir, field_date
from nyaya.ingestion.pdf import RawDocument
from nyaya.llm.provider import LLM
from nyaya.verification.citations import CaseLaw, verify
from nyaya.verification.figures import FigureIndex

from .petition import Draft, DraftNote, GroundSource, Para, check_citations
from .templates import is_template_text, only_fills_blanks

# The suggestion chips under a draft. A fixed list, so a chip can never carry a prompt the
# advocate did not see. The family-circumstances chip needs facts, so the AI will ask for them.
FOLLOW_UPS = (
    "Make the facts paragraph shorter",
    "Put the strongest ground first",
    "Add a ground on the client's family circumstances",
    "Add a ground on parity with the co-accused",
    "Make the language simpler",
    "Make the grounds more concise",
)


def follow_ups(fir: CctnsFir | None) -> list[str]:
    """The chips that make sense for this FIR, at most four."""
    alone = fir is None or len(fir.accused) < 2
    return [f for f in FOLLOW_UPS if not (alone and "co-accused" in f)][:4]


class Change(BaseModel):
    action: Literal["replace", "insert_after", "delete"]
    paragraph: int = Field(description="The P number of the paragraph to replace or delete, "
                                       "or to insert the new paragraph after.")
    text: str = Field(default="", description="The new paragraph, without its number. "
                                              "Empty for delete.")
    quote: str = Field(default="", description="For a ground: exact contiguous FIR words that "
                                               "support it (at most 30 words, no ellipsis), or "
                                               "empty when it rests on the advocate's words or "
                                               "on principle.")


class RevisionPlan(BaseModel):
    """What the AI proposes."""

    question: str = Field(default="", description=(
        "Only if the request needs a fact that is in neither the FIR, the draft nor the "
        "advocate's message: one short question asking for it. Then make no changes."))
    changes: list[Change] = Field(default_factory=list)
    reply: str = Field(description="One or two plain sentences to the advocate saying what you "
                                   "changed, naming paragraphs by their printed number.")


class Revision(BaseModel):
    """What the page gets back."""

    reply: str
    asked: bool = False  # the reply is a question for the advocate; nothing changed
    draft: Draft | None = None  # the new version; None when nothing changed
    refused: list[str] = []  # proposed changes the checks did not allow, and why
    follow_ups: list[str] = []


SYSTEM = """You revise a bail petition draft for a criminal defence advocate in Telangana, \
India, at their request. The draft is shown paragraph by paragraph as [P<n>]. Paragraphs \
marked (fixed) are built by rules: the court heading, parties, title, crime line and \
signature lines. Never change them; if the request is about them, make no change and say in \
the reply that the advocate can edit those lines directly in the draft. Paragraphs marked \
(standard) are the court's standard template text (custody, undertaking, earlier \
applications, prayer): you may only fill their [square-bracket blanks] with a fact the \
advocate gives, keeping every other word; never delete them, and add new grounds before them.

How to revise:
- Make the smallest set of changes that does what the advocate asked. Leave every other \
paragraph alone.
- Give paragraph text without its number; numbering is redone afterwards.
- Keep the advocate's style: crisp, human tone, "the de facto complainant", "it is alleged \
that", and never concede the allegations.
- Use only facts in the FIR, in the papers the advocate added (if any), in the draft, or \
stated by the advocate in their request. If the advocate states a fact ("add that he is the \
only earning member of his family"), use it. Never invent names, dates, amounts, ages, \
occupations, family details or events.
- If the advocate asks you to use an added paper (for example a note of grounds), take its \
points into the draft as grounds in the petition's own words, one paragraph each, and skip \
any that repeat a ground already in the draft.
- If the request needs a fact that none of those gives (for example "add his age" when the \
FIR does not state it), ask for it in `question` in one sentence and make no changes.
- Anything still unknown may stay as a [square-bracket blank].
- Do not cite judgments. Cite only sections already in the draft, named in the FIR, or given \
in the official text below.
- A new or rewritten ground carries a quote: exact contiguous words from the FIR or from an \
added paper that support it, or an empty quote when it rests on the advocate's words or on \
principle."""

MAX_PAPER_CHARS = 20_000

BAD = {"not_found", "wrong_code", "not_in_force"}
_NUMBERED = re.compile(r"^\s*(\d+)\.\s+")


def _editable(paras: list[Para]) -> set[int]:
    """The petition's own paragraphs: from the first numbered one on, body style only. A
    draft the lawyer brought may have no numbered paragraphs: then every body paragraph."""
    first = next((i for i, p in enumerate(paras) if _NUMBERED.match(p.text)), None)
    if first is None:
        return {i for i, p in enumerate(paras) if p.style == "body"}
    return {i for i, p in enumerate(paras) if i >= first and p.style == "body"}


def _paper_text(doc: RawDocument) -> str:
    text = "\n\n".join(f"--- Page {p.number} ---\n{p.text}" for p in doc.pages if p.has_text)
    return text[:MAX_PAPER_CHARS] + (" [cut short]" if len(text) > MAX_PAPER_CHARS else "")


def build_prompt(doc: RawDocument | None, fir: CctnsFir | None, draft: Draft,
                 request: str, papers: Sequence[RawDocument] = (),
                 order: OrderSummary | None = None) -> str:
    editable = _editable(draft.paragraphs)
    lines = [f"The advocate asks: {request.strip()}", "",
             f"Petition: {draft.petition_type} bail under {draft.provision}.", "",
             "The current draft:"]
    for i, p in enumerate(draft.paragraphs):
        mark = (" (fixed)" if i not in editable else
                " (standard)" if is_template_text(draft.template, p.text) else "")
        lines.append(f"[P{i}]{mark} {p.text}")
    law = statute_context(fir)
    if law:
        lines += ["", law]
    if order is not None:
        found = [r for r in order.reasons if r.evidence.found]
        lines += ["", (f"The earlier bail order ({order.case_number or 'number not stated'}, "
                       f"{order.court or 'court not stated'}) was {order.result}.")]
        if found:
            lines += ["Its reasons:"] + [f"- {r.reason}" for r in found]
    for d in papers:
        lines += ["", f"=== Paper the advocate added: {d.name} ===", _paper_text(d)]
    if doc is None:
        return "\n".join(lines) + ("\n\nNo FIR was given. Use only facts in the draft, the "
                                   "papers above and the advocate's message.")
    pages = "\n\n".join(f"=== Page {p.number} ===\n{p.text}" for p in doc.pages if p.has_text)
    return "\n".join(lines) + f"\n\nFull FIR text:\n\n{pages}"


class _Finder:
    """Finds a ground's quote in the FIR first, then in the papers the advocate added."""

    def __init__(self, doc: RawDocument | None, papers: Sequence[RawDocument]):
        self._all = [(None, QuoteFinder(doc))] if doc else []
        self._all += [(p.name, QuoteFinder(p)) for p in papers]

    def find(self, quote: str) -> Evidence | None:
        if not quote.strip() or not self._all:
            return None
        for name, f in self._all:
            ev = f.find(quote)
            if ev.found:
                return ev.model_copy(update={"source": name})
        return Evidence(quote=quote, found=False)


@dataclass
class _Item:
    style: str
    body: str  # without its number
    numbered: bool
    evidence: Evidence | None = None
    notes: list[str] = field(default_factory=list)


def _cite_keys(paras: list[Para], law: CaseLaw) -> set[tuple[str, str]]:
    keys = set()
    for p in paras:
        for c in verify(p.text, law):
            keys.add(("judgment", c.citation.raw) if c.citation.judgment
                     else (c.citation.act, c.citation.section))
    return keys


def _citation_problem(text: str, law: CaseLaw, before: set[tuple[str, str]]) -> str | None:
    """Why new text may not go in: a citation it adds that cannot be relied on."""
    for c in verify(text, law):
        if c.citation.judgment:
            if ("judgment", c.citation.raw) not in before:
                return (f"it cited a judgment ({c.citation.raw}), and I do not add judgments "
                        f"because they cannot be checked yet")
        elif c.status in BAD and (c.citation.act, c.citation.section) not in before:
            return (c.message[0].lower() + c.message[1:]).rstrip(".")
    return None


def _label(item: _Item, number: int | None) -> str:
    if item.numbered and number:
        return f"paragraph {number}"
    if item.body.startswith("It is therefore prayed"):
        return "the prayer"
    return "that paragraph"


def revise_draft(doc: RawDocument | None, fir: CctnsFir | None, draft: Draft, request: str,
                 llm: LLM, offences: str | None = None,
                 procedure: str | None = None, papers: Sequence[RawDocument] = (),
                 order: OrderSummary | None = None) -> Revision:
    chips = follow_ups(fir)
    plan = llm.structured(system=SYSTEM,
                          user=build_prompt(doc, fir, draft, request, papers, order),
                          output=RevisionPlan)
    if plan.question.strip():
        return Revision(reply=plan.question.strip(), asked=True, follow_ups=chips)

    law = CaseLaw(offences=offences, procedure=procedure,
                  offence_date=field_date(fir.occurrence_from) if fir else None)
    old = draft.paragraphs
    before = _cite_keys(old, law)
    figures = FigureIndex(request, statute_context(fir),
                          *(p.text for p in (doc.pages if doc else [])),
                          *(p.text for d in papers for p in d.pages),
                          *(r.quote for r in (order.reasons if order else [])),
                          *(p.text for p in old))
    finder = _Finder(doc, papers)
    evidence = {s.number: s.evidence for s in draft.ground_sources}
    old_notes: dict[int, list[str]] = {}
    for n in draft.notes:
        old_notes.setdefault(n.paragraph, []).append(n.message)

    items: list[_Item | None] = []
    numbers: list[int | None] = []
    for i, p in enumerate(old):
        m = _NUMBERED.match(p.text)
        num = int(m.group(1)) if m else None
        numbers.append(num)
        items.append(_Item(style=p.style, body=p.text[m.end():] if m else p.text,
                           numbered=bool(m), evidence=evidence.get(num) if num else None,
                           notes=list(old_notes.get(i, []))))

    editable = _editable(old)
    # The court template's own paragraphs (custody, undertaking, earlier applications, prayer):
    # the AI may only fill their [blanks]. Text the lawyer rewrote is no longer template text.
    standard = {i for i in editable if is_template_text(draft.template, old[i].text)}
    kept_standard = ("it is standard text from the court's template, and I can only fill its "
                     "blanks; you can edit it directly in the draft")
    inserts: dict[int, list[_Item]] = {}
    touched: set[int] = set()
    refused: list[str] = []

    def make(ch: Change, numbered: bool, style: str = "body") -> _Item | str:
        text = re.sub(r"^\s*(?:\[P\d+\]\s*)?(?:\(fixed\)\s*)?(?:\d+\.\s+)?", "", ch.text).strip()
        if not text:
            return "the new text was empty"
        problem = _citation_problem(text, law, before)
        if problem:
            return problem
        item = _Item(style=style, body=text, numbered=numbered, evidence=finder.find(ch.quote))
        new = figures.unknown(text)
        if new:
            where = "the FIR, your papers," if papers else "the FIR,"
            item.notes.append(f"Check {', '.join(new)}: not in {where} your message or "
                              f"the earlier draft.")
        return item

    applied = False
    for ch in plan.changes:
        i = ch.paragraph
        if i not in editable:
            if 0 <= i < len(old):
                refused.append("I can't change the court heading, parties, title or signature "
                               "lines; edit them directly in the draft.")
            continue
        if ch.action == "insert_after" and i in standard and numbers[i]:
            # new grounds go with the other grounds, never inside the template's closing part
            i = max((j for j in range(i) if numbers[j] and j not in standard), default=-1)
            if i < 0:
                refused.append("New paragraphs go among the grounds, before the standard "
                               "closing paragraphs.")
                continue
        if ch.action == "insert_after":
            if not numbers[i]:
                refused.append("New paragraphs go among the numbered paragraphs, before the "
                               "prayer.")
                continue
            new = make(ch, numbered=True)
            if isinstance(new, str):
                refused.append(f"I did not add the new paragraph: {new}.")
            else:
                inserts.setdefault(i, []).append(new)
                applied = True
            continue
        if i in touched:  # one change per paragraph; later ones are ignored
            continue
        touched.add(i)
        current = items[i]
        if i in standard and ch.action == "delete":
            refused.append(f"I left {_label(current, numbers[i])} as it was: {kept_standard}.")
            continue
        if ch.action == "delete":
            items[i] = None
            applied = True
            continue
        new = make(ch, numbered=current.numbered, style=current.style)
        if i in standard and not isinstance(new, str) and not only_fills_blanks(current.body,
                                                                                new.body):
            new = kept_standard
        if isinstance(new, str):
            refused.append(f"I left {_label(current, numbers[i])} as it was: {new}.")
        else:
            items[i] = new
            applied = True

    refused = list(dict.fromkeys(refused))
    if not applied:
        return Revision(reply="I did not change the draft." if refused or plan.changes
                        else plan.reply.strip() or "I did not change the draft.",
                        refused=refused, follow_ups=chips)

    paras: list[Para] = []
    sources: list[GroundSource] = []
    notes: list[DraftNote] = []
    n = 0

    def emit(item: _Item) -> None:
        nonlocal n
        if item.numbered:
            n += 1
        paras.append(Para(style=item.style, text=f"{n}. {item.body}" if item.numbered
                          else item.body))
        if item.numbered and item.evidence and item.evidence.quote:
            sources.append(GroundSource(number=n, evidence=item.evidence))
        notes.extend(DraftNote(paragraph=len(paras) - 1, message=m) for m in item.notes)

    for i, item in enumerate(items):
        if item is not None:
            emit(item)
        for new in inserts.get(i, []):
            emit(new)

    cites = check_citations(paras, law)  # every version is verified before it is shown
    new_draft = draft.model_copy(update={
        "paragraphs": paras,
        "ground_sources": sources,
        "unverified_quotes": sum(1 for s in sources if not s.evidence.found),
        "citations": cites,
        "citation_problems": sum(1 for c in cites if c.status != "ok"),
        "notes": notes,
        "model": llm.name,
    })
    return Revision(reply=plan.reply.strip() or "Done.", draft=new_draft, refused=refused,
                    follow_ups=chips)
