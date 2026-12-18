"""Citation verifier, rule layer (#11). No AI: every check is a lookup.

Finds the statutory and judgment citations in a piece of text and checks each one:

- the section is in our copy of the Act (statute knowledge base, #9);
- it is from the right code for this case: offences under BNS or IPC and procedure under
  BNSS or CrPC, as the law-version resolver decided;
- it was in force on the date of the offence, where the date it came into force is known.

Nothing is ever reported as "does not exist": a section we cannot find is "not found in our
copy of the Act", because the copies have known limits (ADR 0005). The special statutes in
the knowledge base (Dowry Prohibition, NDPS, POCSO, SC/ST, IT, NI) are checked the same way;
sections of any other Act are "not checked". Judgments are always flagged: no list of
checked judgments exists yet (#15).
"""
from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel

from nyaya.kb import store

Status = Literal["ok", "not_found", "wrong_code", "not_in_force", "not_checked", "unclear",
                 "judgment"]
SUBSTANTIVE = {"BNS", "IPC"}
PROCEDURAL = {"BNSS", "CrPC"}
# The other code in each pair, for the wrong-code message.
COUNTERPART = {"BNS": "IPC", "IPC": "BNS", "BNSS": "CrPC", "CrPC": "BNSS"}
CODE_START = {"BNS": "2024-07-01", "BNSS": "2024-07-01"}

# ---------------------------------------------------------------- finding citations

_OTHER_ACT = r"(?-i:(?:[A-Z(][\w./&()-]*\s+){1,7}A(?:ct|CT)(?:,?\s*\d{4})?)"
_CODES = r"(?:BNSS|BNS|IPC|Cr\.?P\.?C\.?)"
_ACT = (
    r"(?:the\s+)?(?:"
    r"B\.?\s?N\.?\s?S\.?\s?S\.?|B\.?\s?N\.?\s?S\.?(?![A-Za-z])|I\.?\s?P\.?\s?C\.?|Cr\.?\s?P\.?\s?C\.?"
    r"|Bharatiya\s+Nagarik\s+Suraksha\s+Sanhita(?:,?\s*2023)?"
    r"|Bharatiya\s+Nyaya\s+Sanhita(?:,?\s*2023)?"
    r"|Indian\s+Penal\s+Code(?:,?\s*1860)?"
    r"|Code\s+of\s+Criminal\s+Procedure(?:,?\s*1973)?"
    # Any other Act by name: "NDPS Act", "Dowry Prohibition Act, 1961", "SC/ST (PoA) Act".
    # Case-sensitive, so ordinary words ("under the said act") are not read as an Act.
    r"|" + _OTHER_ACT +
    r")"
)
_NUM = r"\d{1,3}(?:-?[A-Z]{1,3}\b)?(?:\s?\([0-9A-Za-z]{1,5}\))*"
# Separators may stack: "318(4), 316(2), r/w 3(5) BNS".
_NUMS = rf"{_NUM}(?:(?:\s*(?:,|and|&|/|r/w|read\s+with))+\s*{_NUM})*"
_LEAD = r"(?:sections?|secs?\.?|ss\.|s\.|u/s\.?|under\s+section)"

# "Section 318(4) of the BNS", "u/s 420 r/w 34 IPC", "Sections 316(2), 318(4) BNS"
_LEAD_FORM = re.compile(rf"\b{_LEAD}\s*(?P<nums>{_NUMS})(?:\s*,?\s*(?:of\s+)?(?P<act>{_ACT}))?",
                        re.IGNORECASE)
# "BNS 318(4)", "IPC 420"
_ACT_FIRST = re.compile(
    r"\b(?P<act>BNSS|BNS|IPC|Cr\.?P\.?C\.?)\s+(?:s(?:ection|ec)?\.?\s*)?(?P<nums>" + _NUMS + r")",
    re.IGNORECASE)
# "420 IPC", "318(4) BNS", "3, 4 Dowry Prohibition Act, 1961"
_NUM_FIRST = re.compile(
    rf"(?<![\w(/.-])(?P<nums>{_NUMS})\s+(?:of\s+(?:the\s+)?)?(?P<act>{_CODES}\b|{_OTHER_ACT})",
    re.IGNORECASE)
_JUDGMENT = re.compile(
    r"(?:[A-Z][\w.&']*(?:\s+[A-Z][\w.&']*){0,6})\s+(?:v\.|vs\.?|versus)\s+"
    r"(?:[A-Z][\w.&']*(?:\s+(?:of\s+)?[A-Z][\w.&']*){0,6})"
    r"|\bAIR\s+\d{4}\s+[A-Z][A-Za-z]*\s+\d+"
    r"|\(\d{4}\)\s*\d+\s+SCC\s+\d+|\b\d{4}\s+SCC\s+OnLine\s+\w+\s+\d+|\b\d{4}\s+Cri\s*LJ\s+\d+")


class Citation(BaseModel):
    raw: str  # the words as they appear, e.g. "u/s 420 r/w 34 IPC"
    start: int
    end: int
    act: str  # "BNS", "IPC", ... for the four codes; the Act's name as written otherwise; "" if none
    section: str  # "318(4)", "498A"; "" for a judgment
    judgment: bool = False


def _clean_num(n: str) -> str:
    """'498-A' -> '498A'; '318 (4)' -> '318(4)'; clause letters stay lower case: '64(2)(a)'."""
    n = re.sub(r"\s+", "", n).replace("-", "")
    head, _, rest = n.partition("(")
    return head.upper() + ("(" + rest.lower() if rest else "")


def _split_nums(nums: str) -> list[str]:
    return [_clean_num(n) for n in re.findall(_NUM, nums)]


def _act(written: str | None) -> str:
    if not written:
        return ""
    w = re.sub(r"^the\s+", "", written.strip(), flags=re.IGNORECASE)
    squashed = re.sub(r"[\s.]", "", w).upper()
    for name in ("BNSS", "BNS", "IPC", "CRPC"):
        if squashed == name:
            return "CrPC" if name == "CRPC" else name
    return store.act_name(w) or w


def extract(text: str) -> list[Citation]:
    """Every citation in the text, in order. Overlapping matches keep the longest."""
    found: list[Citation] = []
    for pattern in (_LEAD_FORM, _ACT_FIRST, _NUM_FIRST):
        for m in pattern.finditer(text):
            act = _act(m.group("act"))
            for n in _split_nums(m.group("nums")):
                found.append(Citation(raw=m.group(0).strip(), start=m.start(), end=m.end(),
                                      act=act, section=n))
    for m in _JUDGMENT.finditer(text):
        found.append(Citation(raw=m.group(0).strip(), start=m.start(), end=m.end(), act="",
                              section="", judgment=True))
    # Keep the longest match where matches overlap; several sections of one match all stay.
    found.sort(key=lambda c: (c.start, -(c.end - c.start)))
    out: list[Citation] = []
    for c in found:
        if out and c.start < out[-1].end and (c.start, c.end) != (out[-1].start, out[-1].end):
            continue
        if any((o.start, o.end, o.section, o.act) == (c.start, c.end, c.section, c.act) for o in out):
            continue
        out.append(c)
    return out


# ---------------------------------------------------------------- checking them

class CitationCheck(BaseModel):
    citation: Citation
    status: Status
    message: str  # plain words for the lawyer
    heading: str = ""  # official heading when the section was found
    text: str = ""  # official text of the section or sub-section cited
    note: str = ""  # a later amendment our copy does not show


class CaseLaw(BaseModel):
    """What the resolver decided for this case. None = not decided yet: no code check."""

    offences: str | None = None  # "BNS" / "IPC"
    procedure: str | None = None  # "BNSS" / "CrPC"
    offence_date: date | None = None


def check(c: Citation, law: CaseLaw | None = None) -> CitationCheck:
    law = law or CaseLaw()
    if c.judgment:
        return CitationCheck(citation=c, status="judgment", message=(
            "Judgment citations are not checked yet. Verify the citation and what it held "
            "before filing."))
    if not c.act:
        return CitationCheck(citation=c, status="unclear", message=(
            f"Section {c.section}: the Act is not named. Check which Act is meant."))
    if c.act not in store.ACTS:
        return CitationCheck(citation=c, status="not_checked", message=(
            f"Section {c.section} of the {c.act}: this Act is not in our knowledge base yet, "
            f"so the section was not checked."))
    p = store.section(c.act, c.section)
    if p is None:
        return CitationCheck(citation=c, status="not_found", message=(
            f"Section {c.section} was not found in our copy of the {c.act}. Check the number."))
    found = {"heading": p.heading, "text": p.text[:3000], "note": p.note}
    expected = law.offences if c.act in SUBSTANTIVE else law.procedure
    if expected and c.act != expected and COUNTERPART.get(c.act) == expected:
        return CitationCheck(citation=c, status="wrong_code", **found, message=(
            f"Section {c.section} {c.act}: this case is under the {expected}, not the {c.act}. "
            f"Use the {expected} section, or say why the {c.act} applies."))
    # Whether a whole code applies (offence before 1 July 2024, FIR after) is the resolver's
    # question, confirmed by the lawyer; here only sections added to an Act later are checked.
    later = p.in_force_from and p.in_force_from != CODE_START.get(c.act)
    if law.offence_date and later and law.offence_date < date.fromisoformat(
            p.in_force_from) and c.act in SUBSTANTIVE:
        return CitationCheck(citation=c, status="not_in_force", **found, message=(
            f"Section {c.section} {c.act} came into force on "
            f"{date.fromisoformat(p.in_force_from):%d-%m-%Y}, after the date of the offence."))
    return CitationCheck(citation=c, status="ok", **found,
                         message=f"Section {c.section} {c.act}: {p.heading}.")


def verify(text: str, law: CaseLaw | None = None) -> list[CitationCheck]:
    return [check(c, law) for c in extract(text)]


def problems(checks: list[CitationCheck]) -> list[CitationCheck]:
    """The checks a lawyer must look at (everything except a clean match)."""
    return [c for c in checks if c.status != "ok"]
