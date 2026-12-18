"""Earlier bail orders (#36): what the court decided and why.

When bail was refused, the next petition (often in the High Court) must disclose that order and
answer each reason the court gave. The AI reads the order and lists the reasons, each with a
quote; the code checks every quote against the order before it is used, as for the FIR.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from nyaya.analysis.case import Evidence, QuoteFinder
from nyaya.ingestion.pdf import RawDocument
from nyaya.llm.provider import LLM


class OrderReason(BaseModel):
    reason: str = Field(description="One reason the court gave, as a short plain sentence.")
    quote: str = Field(description="Exact contiguous words from the order that state it "
                                   "(at most 40 words, no ellipsis).")


class OrderReading(BaseModel):
    """What the AI returns."""

    court: str = Field(description="The court as the order names it, e.g. 'Principal District "
                                   "and Sessions Judge, Ranga Reddy'. Empty if not stated.")
    case_number: str = Field(description="The bail petition's number exactly as written, e.g. "
                                         "'Crl.M.P. No. 1234 of 2024'. Empty if not stated.")
    order_date: str = Field(description="The date of the order as written. Empty if not stated.")
    result: Literal["rejected", "granted", "partly_granted", "other"]
    petition_type: Literal["regular", "anticipatory", "unclear"]
    reasons: list[OrderReason] = Field(description="Every reason the court gave for its decision, "
                                                   "most important first. For a rejection: why "
                                                   "bail was refused.")


class CheckedReason(OrderReason):
    evidence: Evidence


class OrderSummary(BaseModel):
    document_name: str
    court: str
    case_number: str
    order_date: str
    result: Literal["rejected", "granted", "partly_granted", "other"]
    petition_type: Literal["regular", "anticipatory", "unclear"]
    reasons: list[CheckedReason]
    unverified_quotes: int
    model: str


SYSTEM = """You read a court order on a bail application in India for a criminal defence \
advocate who is preparing the next bail petition. Report only what the order says. Copy the \
court, the petition number and the date exactly as written; leave a field empty if the \
order does not state it. List every reason the court gave for its decision, each with \
exact contiguous words from the order. Do not add reasons the court did not give, and do \
not judge whether the reasons are right."""


def read_order(doc: RawDocument, llm: LLM) -> OrderSummary:
    pages = "\n\n".join(f"=== Page {p.number} ===\n{p.text}" for p in doc.pages if p.has_text)
    raw = llm.structured(system=SYSTEM, user=f"The order:\n\n{pages}", output=OrderReading)
    finder = QuoteFinder(doc)
    reasons = [CheckedReason(**r.model_dump(), evidence=finder.find(r.quote))
               for r in raw.reasons[:10]]
    return OrderSummary(
        document_name=doc.name, court=raw.court.strip(), case_number=raw.case_number.strip(),
        order_date=raw.order_date.strip(), result=raw.result, petition_type=raw.petition_type,
        reasons=reasons, unverified_quotes=sum(1 for r in reasons if not r.evidence.found),
        model=llm.name)
