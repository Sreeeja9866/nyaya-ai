"""Bail petition draft (#21, #22): rules for the parts that must be exact, AI for the prose.

Rules (deterministic, never the AI):
- Regular or anticipatory bail, from the lawyer's custody answer.
- The provision: BNSS 483 / 482, or CrPC 439 / 438 for an old FIR (law-version resolver).
- Court heading, parties, crime number, sections as written in the FIR.
- Custody, undertaking and earlier-applications paragraphs, and the prayer.

AI (Claude, structured output): the facts paragraph and the grounds, written in the
advocate's style (one crisp facts paragraph, then reasons, human tone, no judgments).
Every ground carries a quote from the FIR, checked by the same QuoteFinder as the analysis.

Anything not known is left as a [bracketed blank] for the lawyer, never guessed. The draft
is produced from three answers only: who the client is, custody, earlier applications.

Every section and judgment cited anywhere in the finished draft is checked by the citation
verifier (#11): it must be in our copy of the Act, from the code this case is under, and in
force on the offence date. Anything else is listed for the lawyer and its paragraph marked.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from nyaya.analysis.case import CaseAnalysisResult, Evidence, QuoteFinder, statute_context
from nyaya.analysis.order import OrderSummary
from nyaya.ingestion.cctns import CctnsFir, Person, field_date
from nyaya.ingestion.pdf import RawDocument
from nyaya.llm.provider import LLM
from nyaya.verification.citations import CaseLaw, CitationCheck, verify

from .templates import Rendered, Template, render
from .templates import current as current_template

# ---------------------------------------------------------------- inputs and outputs


class Choices(BaseModel):
    """The only three things the lawyer must answer before a draft."""

    clients: list[int] = Field(min_length=1)  # accused serial numbers, e.g. [1] or [1, 2]
    custody: Literal["in_custody", "not_arrested"]
    earlier_application: Literal["none", "yes"]
    earlier_details: str = ""
    court: Literal["sessions", "high_court"] = "sessions"


class Ground(BaseModel):
    text: str = Field(description="One paragraph, two to four sentences, plain and specific.")
    quote: str = Field(description="Exact FIR words supporting this ground (contiguous, at most "
                                   "30 words, no ellipsis), or empty for a ground of principle.")


class PetitionBody(BaseModel):
    """What the AI writes."""

    facts: str = Field(description="One paragraph, 100 to 180 words, the facts as alleged.")
    grounds: list[Ground] = Field(description="Four to seven grounds, strongest first.")


class Para(BaseModel):
    style: Literal["center_bold", "center", "body", "right", "left"]
    text: str


class GroundSource(BaseModel):
    number: int  # paragraph number in the petition
    evidence: Evidence


class DraftCitation(CitationCheck):
    paragraph: int  # index into Draft.paragraphs


class DraftNote(BaseModel):
    """Something in one paragraph the lawyer should check, e.g. a figure from nowhere."""

    paragraph: int  # index into Draft.paragraphs
    message: str


class Draft(BaseModel):
    petition_type: Literal["regular", "anticipatory"]
    provision: str
    paragraphs: list[Para]
    ground_sources: list[GroundSource]
    unverified_quotes: int
    checklist: list[str]
    optional_details: list[str]
    model: str
    citations: list[DraftCitation] = []  # every citation in the draft, checked
    citation_problems: int = 0  # citations the lawyer must look at
    notes: list[DraftNote] = []  # other things to check, paragraph by paragraph
    follow_ups: list[str] = []  # suggestion chips, from revise.FOLLOW_UPS only
    template: str | None = None  # the standard template it was built on, e.g. "high-court@1"
    template_title: str | None = None  # None for a draft the lawyer brought


CHECKLIST = [
    "Affidavit of the petitioner (or pairvi person) in support of the petition",
    "Declaration about earlier bail applications in this crime",
    "Annexures: copy of the FIR, and the remand report if there is one",
    "Court fee",
]


def checklist(choices: Choices, order: OrderSummary | None = None) -> list[str]:
    items = list(CHECKLIST)
    if order is not None or choices.earlier_application == "yes":
        items.append("Certified copy of the earlier bail order")
    if choices.court == "high_court":
        items.append("Check the cause title and numbering against the High Court's current "
                     "format")
    return items

# ---------------------------------------------------------------- the rule-built parts

PROVISIONS = {
    ("BNSS", "regular"): ("483", "the Bharatiya Nagarik Suraksha Sanhita, 2023"),
    ("BNSS", "anticipatory"): ("482", "the Bharatiya Nagarik Suraksha Sanhita, 2023"),
    ("CrPC", "regular"): ("439", "the Code of Criminal Procedure, 1973"),
    ("CrPC", "anticipatory"): ("438", "the Code of Criminal Procedure, 1973"),
}


def _v(f, blank: str) -> str:
    return f.value if f else blank


def _upper(s: str) -> str:
    return s.upper() if s and not s.startswith("[") else s


def _relation(p: Person) -> str:
    gender = (p.gender.value.lower() if p.gender else "")
    return "S/o" if gender == "male" else "[S/o / D/o / W/o]"


def _party(p: Person) -> str:
    bits = [_v(p.name, "[Name]")]
    rel = _v(p.relative_name, "")
    bits.append(f"{_relation(p)} {rel}" if rel else "[S/o / D/o / W/o Name]")
    bits.append(f"aged {_v(p.age, '[ ]').replace(' Years', '').replace(' years', '')} years")
    if p.occupation:
        bits.append(f"Occ: {p.occupation.value}")
    bits.append(f"R/o {_v(p.address, '[address]')}")
    return ", ".join(bits)


def _nums(serials: list[int]) -> str:
    s = [str(n) for n in serials]
    return s[0] if len(s) == 1 else ", ".join(s[:-1]) + " and " + s[-1]


RESULT_WORDS = {"rejected": "dismissed", "granted": "allowed", "partly_granted": "partly allowed",
                "other": "disposed of"}


@dataclass
class Frame:
    """Everything the standard template needs for this case, besides the AI's text."""

    template: Template
    kind: str  # "regular" / "anticipatory"
    provision: str  # e.g. "Section 483 BNSS"
    who: str  # "petitioner" / "petitioners"
    many: bool
    fields: dict[str, str]
    case: dict[str, str]  # the template's conditions: kind, earlier
    petitioners: list[Para]

    def render(self, facts: list[str], grounds: list[str]) -> list[Rendered]:
        return render(self.template, self.fields, self.case, self.many, {
            "PETITIONERS": [(p.style, p.text) for p in self.petitioners],
            "FACTS": [("body", t) for t in facts],
            "GROUNDS": [("body", t) for t in grounds]})


def frame(fir: CctnsFir, procedure: str | None, choices: Choices,
          order: OrderSummary | None = None) -> Frame:
    """The template for the chosen court, and what fills it. procedure is "BNSS", "CrPC" or
    None (then BNSS)."""
    kind = "regular" if choices.custody == "in_custody" else "anticipatory"
    code = procedure or "BNSS"
    sec, act = PROVISIONS[(code, kind)]
    clients = [a for a in fir.accused if a.serial in choices.clients] or [
        Person(serial=n) for n in choices.clients]
    many = len(clients) > 1
    acc = f"Accused No{'s' if many else ''}. {_nums([c.serial or 0 for c in clients])}"
    district = _v(fir.district, "[District]")
    fields = {
        "DISTRICT": district,
        "DISTRICT_UPPER": _upper(district),
        "DISTRICT_NAME": district if district.lower().endswith("district") else f"{district} District",
        "PS": _v(fir.police_station, "[Police Station]"),
        "CRIME": _v(fir.fir_number, "[Crime No.]"),
        "SECTIONS": re.sub(r"\s*,\s*", ", ", _v(fir.acts_sections, "[sections]")),
        "YEAR": str(date.today().year),
        "SECTION": sec,
        "ACT_UPPER": act.upper(),
        "ACCUSED": acc,
        "ACCUSED_UPPER": acc.upper(),
        "RELIEF_UPPER": "REGULAR BAIL" if kind == "regular" else "ANTICIPATORY BAIL",
        "EARLIER_DETAILS": (choices.earlier_details.strip()
                            or "[court, petition number, date and result]"),
        "ORDER_CASE": (order.case_number if order else "") or "[petition number]",
        "ORDER_COURT": (order.court if order else "") or "[court]",
        "ORDER_RESULT": RESULT_WORDS[order.result] if order else "[result]",
        "ORDER_DATE": (order.order_date if order else "") or "[date]",
    }
    earlier = ("order" if order is not None else
               "none" if choices.earlier_application == "none" else "details")
    return Frame(template=current_template(choices.court), kind=kind,
                 provision=f"Section {sec} {code}", who="petitioners" if many else "petitioner",
                 many=many, fields=fields, case={"kind": kind, "earlier": earlier},
                 petitioners=[Para(style="left", text=f"{_party(c)}.") for c in clients])


def rule_parts(fir: CctnsFir, procedure: str | None, choices: Choices,
               order: OrderSummary | None = None) -> dict:
    """The template's own text for this case, without the facts and grounds, split into the
    heading block, the numbered closing paragraphs, the prayer and the signature lines."""
    fr = frame(fir, procedure, choices, order)
    out = fr.render([], [])
    first = next(i for i, r in enumerate(out) if r.number)
    last = max(i for i, r in enumerate(out) if r.number)
    return {"kind": fr.kind, "provision": fr.provision, "who": fr.who,
            "template": fr.template.key,
            "head": [Para(style=r.style, text=r.text) for r in out[:first]],
            "closing": [re.sub(r"^\d+\. ", "", r.text) for r in out[first:last + 1]],
            "prayer": out[last + 1].text,
            "tail": [Para(style=r.style, text=r.text) for r in out[last + 2:]]}


# ---------------------------------------------------------------- the AI-written parts

SYSTEM = """You draft bail petitions for a criminal defence advocate in Telangana, India, \
filing before a Sessions Court or the High Court. You write two parts only: the facts \
paragraph and the grounds. The court heading, parties, custody, undertaking, earlier \
applications and prayer come from the court's standard template, so never mention the arrest date, custody \
status, willingness to abide by conditions or earlier bail applications in the facts or the \
grounds: that would repeat them.

The advocate's style, which you must follow:
- Facts: one paragraph, crisp, flowing like a story: who, when, where, what is alleged, \
when it was reported. Neutral, from the FIR only. Call the complainant "the de facto \
complainant". Write "it is alleged that"; never concede the allegations.
- Grounds: four to seven, strongest first, one short paragraph each. Specific to this FIR, \
never generic filler. The core principles (bail is the rule and jail the exception; \
presumption of innocence) appear once, briefly, in one ground.
- Human tone. No template phrases piled up, no unnecessary explanation, no repetition.
- Do not cite judgments. Do not state punishments.
- When a ground turns on what a section requires, rely on its official text, given below \
the case details, and cite only sections given there or named in the FIR.

Rules:
- Use only facts in the FIR, or in what the advocate gives: their notes, their own draft, \
an earlier court order, a remand report (if any are given). Never invent names, dates, \
amounts or events. Never contradict the FIR.
- If an earlier bail order is given, answer each reason it gave, specifically, and show \
what has changed since, using only facts given; if nothing new is given, include the blank \
[what has changed since the earlier order].
- Anything the petition needs that the FIR does not give goes in [square brackets] as a \
blank, e.g. [date of arrest].
- Each ground carries a quote: exact contiguous FIR words (at most 30 words, no ellipsis) \
that support it, or an empty quote for a ground of principle.
- Do not number paragraphs; numbering is added later."""


def build_prompt(doc: RawDocument, fir: CctnsFir, analysis: CaseAnalysisResult | None,
                 choices: Choices, kind: str, who: str, notes: str = "",
                 order: OrderSummary | None = None, own_draft: list[Para] | None = None,
                 extra: list[RawDocument] | None = None) -> str:
    clients = ", ".join(
        f"A-{a.serial} ({_v(a.name, 'name not stated')})"
        for a in fir.accused if a.serial in choices.clients
    ) or ", ".join(f"A-{n}" for n in choices.clients)
    court = "the High Court" if choices.court == "high_court" else "the Sessions Court"
    lines = [
        f"Petition: {'regular' if kind == 'regular' else 'anticipatory'} bail, before {court}.",
        f"The client ({who}): {clients}. Refer to them as 'the {who}'.",
        f"Other accused: {', '.join(f'A-{a.serial}' for a in fir.accused if a.serial not in choices.clients) or 'none'}.",
        f"Sections as written in the FIR: {_v(fir.acts_sections, 'not stated')}.",
    ]
    if analysis:
        good = [o for o in analysis.observations if o.side == "for_bail" and o.evidence.found]
        bad = [o for o in analysis.observations if o.side == "against_bail"]
        secs = [s for s in analysis.section_checks if s.fit in ("does_not_fit", "partly")]
        lines.append("\nPoints for bail found in the FIR (use the strong ones as grounds):")
        lines += [f"- {o.point}: {o.detail}" for o in good] or ["- none found"]
        lines.append("\nSections that may not fit the allegations:")
        lines += [f"- {s.section} ({s.fit}): {s.reason}" for s in secs] or ["- none"]
        lines.append("\nPoints the prosecution may raise (answer them where the FIR allows, "
                     "without repeating them):")
        lines += [f"- {o.point}" for o in bad] or ["- none"]
    if notes.strip():
        lines.append("\nThe advocate's notes (facts they give that are not in the FIR; ground "
                     "these with an empty quote):\n" + notes.strip())
    if order is not None:
        word = RESULT_WORDS[order.result]
        lines.append(f"\nThe earlier bail petition ({order.case_number or 'number not stated'}) "
                     f"was {word} by the {order.court or 'court'} on "
                     f"{order.order_date or 'a date not stated'}. The reasons it gave (answer "
                     f"each one in the grounds; do not quote the order as FIR words):")
        lines += [f"- {r.reason}" for r in order.reasons if r.evidence.found] or [
            "- none could be confirmed from the order"]
    if own_draft:
        lines.append("\nThe advocate's own draft, to restructure into this petition. Keep "
                     "every point it makes unless the FIR contradicts it, improve the order and "
                     "the language, and leave out its heading, parties, custody, earlier "
                     "applications and prayer, which are added separately:")
        lines.append("\n".join(p.text for p in own_draft)[:30000])
    for d in extra or []:
        label = {"remand_report": "Remand report", "order": "Court order"}.get(d.kind, "Document")
        text = "\n".join(p.text for p in d.pages if p.has_text)[:20000]
        lines.append(f"\n{label} added by the advocate ({d.name}); use its facts, but quotes "
                     f"must still come from the FIR:\n{text}")
    law = statute_context(fir)
    if law:
        lines.append("\n" + law)
    pages = "\n\n".join(f"=== Page {p.number} ===\n{p.text}" for p in doc.pages if p.has_text)
    return "\n".join(lines) + f"\n\nFull FIR text:\n\n{pages}"


def check_citations(paras: list[Para], law: CaseLaw | None) -> list[DraftCitation]:
    return [DraftCitation(**c.model_dump(), paragraph=i)
            for i, p in enumerate(paras) for c in verify(p.text, law)]


def draft_petition(doc: RawDocument, fir: CctnsFir, analysis: CaseAnalysisResult | None,
                   choices: Choices, procedure: str | None, llm: LLM,
                   offences: str | None = None, notes: str = "",
                   order: OrderSummary | None = None, own_draft: list[Para] | None = None,
                   extra: list[RawDocument] | None = None) -> Draft:
    """procedure and offences are the codes the law-version resolver chose ("BNSS"/"CrPC",
    "BNS"/"IPC"), or None while the lawyer has not decided. notes are the lawyer's own
    words given at upload ("anything else I should know?"). order is an earlier bail order,
    own_draft the lawyer's draft to restructure, extra any other documents (remand report)."""
    fr = frame(fir, procedure, choices, order)
    body = llm.structured(
        system=SYSTEM,
        user=build_prompt(doc, fir, analysis, choices, fr.kind, fr.who, notes,
                          order, own_draft, extra),
        output=PetitionBody,
    )
    finder = QuoteFinder(doc)
    # The standard template for the court, with the AI's facts and grounds in its slots.
    out = fr.render([body.facts.strip()], [g.text.strip() for g in body.grounds])
    paras = [Para(style=r.style, text=r.text) for r in out]
    sources: list[GroundSource] = []
    for r in out:
        if r.slot == "GROUNDS" and body.grounds[r.index].quote.strip():
            sources.append(GroundSource(number=r.number,
                                        evidence=finder.find(body.grounds[r.index].quote)))
    cites = check_citations(paras, CaseLaw(offences=offences, procedure=procedure,
                                           offence_date=field_date(fir.occurrence_from)))
    return Draft(
        template=fr.template.key,
        template_title=fr.template.label,
        citations=cites,
        citation_problems=sum(1 for c in cites if c.status != "ok"),
        petition_type=fr.kind,
        provision=fr.provision,
        paragraphs=paras,
        ground_sources=sources,
        unverified_quotes=sum(1 for s in sources if not s.evidence.found),
        checklist=checklist(choices, order),
        optional_details=analysis.questions_for_lawyer if analysis else [],
        model=llm.name,
    )
