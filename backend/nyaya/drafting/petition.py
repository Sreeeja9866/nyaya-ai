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
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from nyaya.analysis.case import CaseAnalysisResult, Evidence, QuoteFinder, statute_context
from nyaya.analysis.order import OrderSummary
from nyaya.ingestion.cctns import CctnsFir, Person, field_date
from nyaya.ingestion.pdf import RawDocument
from nyaya.llm.provider import LLM
from nyaya.verification.citations import CaseLaw, CitationCheck, verify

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


HIGH_COURT = "THE HIGH COURT FOR THE STATE OF TELANGANA AT HYDERABAD"
RESULT_WORDS = {"rejected": "dismissed", "granted": "allowed", "partly_granted": "partly allowed",
                "other": "disposed of"}


def earlier_paragraph(who: str, many: bool, choices: Choices,
                      order: OrderSummary | None) -> str:
    if choices.earlier_application == "none" and order is None:
        return (f"The {who} {'have' if many else 'has'} not filed any other bail petition "
                f"in respect of this crime before this Hon'ble Court or any other court.")
    if order is not None:
        case = order.case_number or "[petition number]"
        court = order.court or "[court]"
        date_ = order.order_date or "[date]"
        return (f"The {who} had earlier filed {case} before the {court}, which was "
                f"{RESULT_WORDS[order.result]} by order dated {date_}. A copy of that order is "
                f"filed with this petition. No other bail petition is pending in respect of "
                f"this crime.")
    detail = choices.earlier_details.strip() or "[court, petition number, date and result]"
    return f"The {who} had earlier filed a bail petition in this crime: {detail}."


def rule_parts(fir: CctnsFir, procedure: str | None, choices: Choices,
               order: OrderSummary | None = None) -> dict:
    """Everything except the facts and grounds. procedure is "BNSS", "CrPC" or None."""
    kind = "regular" if choices.custody == "in_custody" else "anticipatory"
    code = procedure or "BNSS"
    sec, act = PROVISIONS[(code, kind)]
    clients = [a for a in fir.accused if a.serial in choices.clients] or [
        Person(serial=n) for n in choices.clients]
    many = len(clients) > 1
    who = "petitioners" if many else "petitioner"
    who_cap = who.capitalize()
    acc = f"Accused No{'s' if many else ''}. {_nums([c.serial or 0 for c in clients])}"
    district = _v(fir.district, "[District]")
    ps = _v(fir.police_station, "[Police Station]")
    crime = _v(fir.fir_number, "[Crime No.]")
    sections = re.sub(r"\s*,\s*", ", ", _v(fir.acts_sections, "[sections]"))
    if not district.lower().endswith("district"):
        district_name = f"{district} District"
    else:
        district_name = district

    high = choices.court == "high_court"
    head = [
        Para(style="center_bold",
             text=f"IN {HIGH_COURT}" if high else
             f"IN THE COURT OF THE HON'BLE PRINCIPAL DISTRICT AND SESSIONS JUDGE AT "
             f"{_upper(district)}"),
        Para(style="center", text=f"{'CRIMINAL PETITION' if high else 'Crl.M.P.'} No. [      ] "
                                  f"of {date.today().year}"),
        Para(style="left", text="Between:"),
    ]
    for c in clients:
        head.append(Para(style="left", text=f"{_party(c)}."))
    respondent = (
        f"The State of Telangana, represented by its Public Prosecutor, High Court for the "
        f"State of Telangana at Hyderabad, through the Station House Officer, {ps} Police "
        f"Station, {district_name}." if high else
        f"The State of Telangana, represented by the Station House Officer, {ps} Police "
        f"Station, {district_name}, through the Public Prosecutor.")
    head += [
        Para(style="right", text=f"... {who_cap}/{acc}"),
        Para(style="center", text="And"),
        Para(style="left", text=respondent),
        Para(style="right", text="... Respondent/Complainant"),
        Para(style="center_bold",
             text=f"{'CRIMINAL ' if high else ''}PETITION FILED UNDER SECTION {sec} OF "
                  f"{act.upper()} ON BEHALF OF THE {who.upper()}/{acc.upper()} SEEKING "
                  f"{'REGULAR BAIL' if kind == 'regular' else 'ANTICIPATORY BAIL'}"),
        Para(style="body", text=f"In Crime No. {crime} of {ps} Police Station, registered for "
                                f"the offences punishable under Sections {sections}."),
        Para(style="body", text=f"The {who} above named respectfully submit"
                                f"{'' if many else 's'} as follows:"),
    ]

    if kind == "regular":
        custody = (f"The {who} {'were' if many else 'was'} arrested in this crime on "
                   f"[date of arrest] and {'are' if many else 'is'} in judicial custody "
                   f"since then.")
    else:
        custody = (f"The {who} apprehend{'' if many else 's'} arrest in this crime at the "
                   f"hands of the respondent police.")
    undertaking = (f"The {who} {'are' if many else 'is'} ready to abide by any conditions "
                   f"this Hon'ble Court may impose, and undertake{'' if many else 's'} to "
                   f"cooperate with the investigation and not to tamper with evidence or "
                   f"influence witnesses.")
    earlier = earlier_paragraph(who, many, choices, order)

    if kind == "regular":
        relief = f"enlarge the {who} on bail"
    else:
        relief = (f"direct the Station House Officer, {ps} Police Station, to release the "
                  f"{who} on bail in the event of arrest")
    prayer = (f"It is therefore prayed that this Hon'ble Court may be pleased to {relief} in "
              f"Crime No. {crime} of {ps} Police Station, on such terms and conditions as this "
              f"Hon'ble Court may deem fit and proper, and pass such other order or orders as "
              f"this Hon'ble Court deems fit in the circumstances of the case, in the interest "
              f"of justice.")
    tail = [
        Para(style="left", text=f"Place: {'Hyderabad' if high else district}"),
        Para(style="left", text="Date: [      ]"),
        Para(style="right", text=f"Counsel for the {who_cap}"),
    ]
    return {"kind": kind, "provision": f"Section {sec} {code}", "head": head,
            "closing": [custody, undertaking, earlier], "prayer": prayer, "tail": tail,
            "who": who}


# ---------------------------------------------------------------- the AI-written parts

SYSTEM = """You draft bail petitions for a criminal defence advocate in Telangana, India, \
filing before a Sessions Court. You write two parts only: the facts paragraph and the \
grounds. The court heading, parties, custody, undertaking, earlier applications and prayer \
are added separately as their own paragraphs, so never mention the arrest date, custody \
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
    parts = rule_parts(fir, procedure, choices, order)
    body = llm.structured(
        system=SYSTEM,
        user=build_prompt(doc, fir, analysis, choices, parts["kind"], parts["who"], notes,
                          order, own_draft, extra),
        output=PetitionBody,
    )
    finder = QuoteFinder(doc)
    paras = list(parts["head"])
    n = 1
    paras.append(Para(style="body", text=f"{n}. {body.facts.strip()}"))
    sources: list[GroundSource] = []
    for g in body.grounds:
        n += 1
        paras.append(Para(style="body", text=f"{n}. {g.text.strip()}"))
        if g.quote.strip():
            sources.append(GroundSource(number=n, evidence=finder.find(g.quote)))
    for text in parts["closing"]:
        n += 1
        paras.append(Para(style="body", text=f"{n}. {text}"))
    paras.append(Para(style="body", text=parts["prayer"]))
    paras += parts["tail"]
    cites = check_citations(paras, CaseLaw(offences=offences, procedure=procedure,
                                           offence_date=field_date(fir.occurrence_from)))
    return Draft(
        citations=cites,
        citation_problems=sum(1 for c in cites if c.status != "ok"),
        petition_type=parts["kind"],
        provision=parts["provision"],
        paragraphs=paras,
        ground_sources=sources,
        unverified_quotes=sum(1 for s in sources if not s.evidence.found),
        checklist=checklist(choices, order),
        optional_details=analysis.questions_for_lawyer if analysis else [],
        model=llm.name,
    )
