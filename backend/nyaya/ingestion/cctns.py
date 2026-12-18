"""Rule-based reader for the standard police FIR form (CCTNS, as generated in Telangana).

The form has fixed numbered items (1. District ... 15. Date and time of dispatch to the
court) and fixed labels inside each item. We split the text into those items and read the
value after each label, up to the next label. No AI: same input, same output. Every value
keeps the page and the line it came from, so the lawyer can check it against the FIR.

Labels are matched in form order (each search starts after the previous label), which
keeps a word like "Name" from matching the wrong field. A label that is missing is skipped.
Values that are blank on the form come back as None, never as a guess.
"""
from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date

from pydantic import BaseModel

from nyaya.ingestion.pdf import RawDocument


class Field(BaseModel):
    value: str
    page: int
    quote: str  # the FIR line the value starts on


class Person(BaseModel):
    serial: int | None = None
    name: Field | None = None
    relative_name: Field | None = None
    age: Field | None = None
    gender: Field | None = None
    caste: Field | None = None
    occupation: Field | None = None
    nationality: Field | None = None
    address: Field | None = None


class SectionRef(BaseModel):
    act: str  # "" when the FIR does not say which act
    section: str


def field_date(f: Field | None) -> date | None:
    """The first dd-mm-yyyy (or dd/mm/yyyy, dd.mm.yyyy) date in a field; None if there is
    none or it is not a real date."""
    if f is None:
        return None
    m = re.search(r"(\d{1,2})[-./](\d{1,2})[-./](\d{4})", f.value)
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


class CctnsFir(BaseModel):
    fir_number: Field | None = None
    fir_date: Field | None = None
    year: Field | None = None
    district: Field | None = None
    police_station: Field | None = None
    acts_sections: Field | None = None  # exactly as written
    sections: list[SectionRef] = []
    occurrence_day: Field | None = None
    occurrence_from: Field | None = None
    occurrence_to: Field | None = None
    information_received: Field | None = None
    gd_entry: Field | None = None
    information_type: Field | None = None
    place_distance: Field | None = None
    place_address: Field | None = None
    complainant: Person | None = None
    accused: list[Person] = []
    delay_reason: Field | None = None
    properties: Field | None = None
    property_value: Field | None = None
    complaint: Field | None = None
    officer_name: Field | None = None
    officer_rank: Field | None = None
    dispatched_to_court: Field | None = None
    missing: list[str] = []  # important fields not found, in plain words


# ---------------------------------------------------------------- text plumbing

@dataclass
class _Line:
    text: str
    page: int


@dataclass
class _Flat:
    """An item's lines joined with spaces, remembering where each line starts."""

    text: str = ""
    starts: list[int] = field(default_factory=list)
    lines: list[_Line] = field(default_factory=list)

    def at(self, offset: int, value: str) -> Field:
        i = max(bisect_right(self.starts, offset) - 1, 0)
        ln = self.lines[i]
        return Field(value=value, page=ln.page, quote=ln.text)


_WS = re.compile(r"\s+")
_HEAD = re.compile(r"^(\d{1,2})\s*\.\s*(?=[A-Za-z])")
_MARK = re.compile(r"(?<![\w(])[a-z]\)\s*")  # sub-item markers like "d)" between labels


def _lines(doc: RawDocument) -> list[_Line]:
    out = []
    for p in doc.pages:
        for raw in p.text.split("\n"):
            t = _WS.sub(" ", raw).strip()
            if t:
                out.append(_Line(t, p.number))
    return out


def _items(lines: list[_Line]) -> dict[int, list[_Line]]:
    """Split into the form's numbered items. Numbers must rise (skipping at most two),
    so a narrative line that happens to start with "2." is not taken as a heading."""
    items: dict[int, list[_Line]] = {0: []}
    cur = 0
    for ln in lines:
        m = _HEAD.match(ln.text)
        if m and cur < int(m.group(1)) <= min(cur + 3, 15):
            cur = int(m.group(1))
            items[cur] = [_Line(ln.text[m.end():].strip(), ln.page)]
        else:
            items.setdefault(cur, []).append(ln)
    return items


def _flatten(lines: list[_Line]) -> _Flat:
    flat = _Flat()
    parts = []
    pos = 0
    for ln in lines:
        if not ln.text:
            continue
        flat.starts.append(pos)
        flat.lines.append(ln)
        parts.append(ln.text)
        pos += len(ln.text) + 1
    flat.text = " ".join(parts)
    return flat


def _clean_value(s: str) -> str:
    s = _MARK.sub(" ", s)
    return _WS.sub(" ", s).strip(" :;,")


def _title(v: str) -> str:
    """KUMURAM BHEEM ASIFABAD -> Kumuram Bheem Asifabad. Leaves mixed case alone."""
    return v.title() if v.isupper() and len(v) > 3 else v


def _labels(
    flat: _Flat, labels: list[tuple[str, str]], start: int = 0, end: int | None = None
) -> dict[str, Field]:
    """Find labels in order; each value runs to the next label found."""
    end = len(flat.text) if end is None else end
    hits: list[tuple[str, int, int]] = []
    cur = start
    for key, pattern in labels:
        m = re.compile(pattern, re.IGNORECASE).search(flat.text, cur, end)
        if m:
            hits.append((key, m.start(), m.end()))
            cur = m.end()
    out: dict[str, Field] = {}
    for i, (key, _s, e) in enumerate(hits):
        if key.startswith("_"):
            continue
        nxt = hits[i + 1][1] if i + 1 < len(hits) else end
        raw = flat.text[e:nxt]
        value = _clean_value(raw)
        if value:
            lead = len(raw) - len(raw.lstrip(" :;,"))
            out[key] = flat.at(e + lead, value)
    return out


# ---------------------------------------------------------------- addresses

_ADDR = [
    ("place", r"Place\s+At"),
    ("house", r"House\s*No\.?"),
    ("area", r"Area\s*/\s*Mandal"),
    ("street", r"Street\s*/\s*Village"),
    ("city", r"City\s*/\s*District"),
    ("state", r"State"),
    ("pin", r"PIN\b"),
]


def format_address(s: str) -> str:
    """'House No Area/Mandal Wankdi Street/Village X City/District Y State Z PIN 1'
    -> 'X, Wankdi Mandal, Y, Z 1'. Order on the form varies, so labels are found
    anywhere and read in position order."""
    hits = []
    for key, pattern in _ADDR:
        m = re.search(pattern, s, re.IGNORECASE)
        if m:
            hits.append((m.start(), m.end(), key))
    if not hits:
        return _title(s)
    hits.sort()
    parts: dict[str, str] = {}
    lead = _clean_value(s[: hits[0][0]])
    for i, (_st, en, key) in enumerate(hits):
        nxt = hits[i + 1][0] if i + 1 < len(hits) else len(s)
        v = _clean_value(s[en:nxt])
        if v:
            parts[key] = _title(v)
    area = parts.get("area")
    if area and not area.lower().endswith("mandal"):
        area += " Mandal"
    state_pin = " ".join(x for x in (parts.get("state"), parts.get("pin")) if x)
    ordered = [lead, parts.get("place"), parts.get("house"), parts.get("street"), area,
               parts.get("city"), state_pin]
    return ", ".join(x for x in ordered if x)


def _with_address(f: Field | None) -> Field | None:
    if f is None:
        return None
    v = format_address(f.value)
    return f.model_copy(update={"value": v}) if v else None


# ---------------------------------------------------------------- sections

_ACT_ALIASES = [
    (r"SC\s*/\s*ST", "SC/ST Act"),
    (r"NDPS", "NDPS Act"),
    (r"POCSO", "POCSO Act"),
    (r"Negotiable|N\.\s*I\.?\s*Act", "NI Act"),
    (r"Information\s+Technology|\bI\.?\s*T\.?\s*Act", "IT Act"),
    (r"Cr\.?\s*P\.?\s*C", "CrPC"),
]
_SECTION_TOKENS = re.compile(
    r"(?P<act>\bBNSS\b|\bBNS\b|\bBSA\b|\bIPC\b|\bCr\.?\s?P\.?\s?C\b\.?|\bIEA\b"
    r"|[A-Z][A-Za-z/()&.]*(?:\s+[A-Z][A-Za-z/()&.]*)*\s+Act(?:,?\s*\d{4})?)"
    r"|(?P<sec>\d+[A-Z]{0,2}(?:\(\s*[0-9a-zA-Z]+\s*\))*)"
)


def canonical_act(act: str) -> str:
    for pattern, name in _ACT_ALIASES:
        if re.search(pattern, act, re.IGNORECASE):
            return name
    return _WS.sub(" ", act).strip()


def parse_sections(raw: str) -> list[SectionRef]:
    """'329(3),324(5),r/w 3(5) BNS' -> BNS 329(3), BNS 324(5), BNS 3(5).
    CCTNS writes the act after its sections, so pending sections take the next act.
    Sections with no act after them keep act "" and are flagged downstream."""
    out: list[SectionRef] = []
    pending: list[str] = []
    for m in _SECTION_TOKENS.finditer(raw):
        if m.group("act"):
            act = canonical_act(m.group("act"))
            out += [SectionRef(act=act, section=s) for s in pending]
            pending = []
        else:
            pending.append(_WS.sub("", m.group("sec")))
    out += [SectionRef(act="", section=s) for s in pending]
    return out


# ---------------------------------------------------------------- the form

_PERSON_ACCUSED = [
    ("name", r"\bName\b"),
    ("relative_name", r"Father.?s\s*/\s*Husband.?s\s*Name"),
    ("occupation", r"Occupation"),
    ("caste", r"Caste"),
    ("gender", r"Gender"),
    ("age", r"\bAge\b"),
    ("nationality", r"Nationality"),
    ("address", r"\bAddress\b"),
    ("_phone", r"Phone\s*\(\s*Off\s*\)"),
    ("_resi", r"Phone\s*\(\s*Resi\s*\)"),
    ("_cell", r"Cell\s*No"),
    ("_email", r"E-?mail"),
]
_PERSON_COMPLAINANT = [
    ("name", r"\bName\b"),
    ("relative_name", r"Father.?s\s*/\s*Husband.?s\s*Name"),
    ("_dob", r"Date\s*/\s*Year\s+of\s+Birth"),
    ("age", r"\bAge\b"),
    ("nationality", r"Nationality"),
    ("caste", r"Caste"),
    ("_passport", r"Passport\s*No"),
    ("_doi", r"Date\s+of\s+Issue"),
    ("_poi", r"Place\s+of\s+Issue"),
    ("occupation", r"Occupation"),
    ("_mobile", r"Mobile\s*No\.?"),
    ("address", r"\bAddress\b"),
]


def _person(flat: _Flat, labels: list[tuple[str, str]], start: int, end: int,
            serial: int | None = None) -> Person:
    f = _labels(flat, labels, start, end)
    for k in ("name", "relative_name"):
        if k in f:
            f[k] = f[k].model_copy(update={"value": _title(f[k].value)})
    return Person(
        serial=serial,
        name=f.get("name"),
        relative_name=f.get("relative_name"),
        age=f.get("age"),
        gender=f.get("gender"),
        caste=f.get("caste"),
        occupation=f.get("occupation"),
        nationality=f.get("nationality"),
        address=_with_address(f.get("address")),
    )


def _after(flat: _Flat, header: str) -> Field | None:
    """Narrative item: everything after its header (or the whole item if no header)."""
    m = re.search(header, flat.text, re.IGNORECASE)
    start = m.end() if m else 0
    raw = flat.text[start:]
    value = _clean_value(raw)
    if not value:
        return None
    return flat.at(start + len(raw) - len(raw.lstrip(" :;,")), value)


def is_cctns(doc: RawDocument) -> bool:
    if "FIRST INFORMATION REPORT" not in _WS.sub(" ", doc.text).upper():
        return False
    return len([k for k in _items(_lines(doc)) if k]) >= 6


def parse_cctns(doc: RawDocument) -> CctnsFir | None:
    """Read the standard FIR form. Returns None if the document is not in that format."""
    if not is_cctns(doc):
        return None
    items = {k: _flatten(v) for k, v in _items(_lines(doc)).items()}
    empty = _Flat()
    item = items.get
    fir = CctnsFir()

    f1 = _labels(item(1, empty), [
        ("district", r"District"), ("police_station", r"P\.\s*S\."), ("year", r"Year"),
        ("fir_number", r"FIR\s*No\.?"), ("fir_date", r"\bDate\b"),
    ])
    for k in ("district", "police_station"):
        if k in f1:
            f1[k] = f1[k].model_copy(update={"value": _title(f1[k].value)})
    fir = fir.model_copy(update=f1)

    f2 = _labels(item(2, empty), [("acts_sections", r"Acts?\s*&\s*Sections?\s*\(?s?\)?\s*:?")])
    if "acts_sections" in f2:
        fir.acts_sections = f2["acts_sections"]
        fir.sections = parse_sections(f2["acts_sections"].value)

    f3 = _labels(item(3, empty), [
        ("_occ", r"Occurrence\s+of\s+Offence\s*:?"), ("occurrence_day", r"\bDay\b"),
        ("_dt1", r"Date\s*&\s*Time"), ("occurrence_from", r"\bFrom\b"),
        ("_dt2", r"Date\s*&\s*Time"), ("occurrence_to", r"\bTo\b"),
        ("_prior", r"Prior\s+To\s+Time\s+Period"),
        ("information_received", r"Information\s+Received\s+at\s+P\.\s*S\.\s*:?\s*Date\s*&\s*Time"),
        ("gd_entry", r"General\s+Diary\s+Reference\s*:?\s*Entry\s*No\.?"),
        ("_gd_dt", r"Date\s*&\s*Time"),
    ])
    fir = fir.model_copy(update=f3)

    f4 = _labels(item(4, empty), [("information_type", r"Type\s+of\s+Information\s*:?")])
    fir = fir.model_copy(update=f4)

    f5 = _labels(item(5, empty), [
        ("_h", r"Place\s+of\s+Occurrence\s*:?"),
        ("place_distance", r"Distance\s+and\s+Direction\s+From\s+P\.\s*S\.\s*:?"),
        ("_beat", r"Beat\s*No\.?"), ("place_address", r"\bAddress\b"),
        ("_outside", r"In\s+case,?\s+outside"),
    ])
    fir.place_distance = f5.get("place_distance")
    fir.place_address = _with_address(f5.get("place_address"))

    if 6 in items:
        fir.complainant = _person(items[6], _PERSON_COMPLAINANT, 0, len(items[6].text))

    if 7 in items:
        flat = items[7]
        stop = re.search(r"Physical\s+features", flat.text, re.IGNORECASE)
        end = stop.start() if stop else len(flat.text)
        serials = list(re.finditer(r"Serial\s*No\.?\s*:?\s*(\d+)", flat.text[:end], re.IGNORECASE))
        for i, m in enumerate(serials):
            nxt = serials[i + 1].start() if i + 1 < len(serials) else end
            fir.accused.append(_person(flat, _PERSON_ACCUSED, m.end(), nxt, int(m.group(1))))

    fir.delay_reason = _after(item(8, empty), r"Reasons\s+for\s+delay.*?informant\s*:")
    fir.properties = _after(item(9, empty), r"Particulars\s+of\s+properties.*?necessary\)\s*:?")
    fir.property_value = _after(item(10, empty), r"Total\s+value\s+of\s+property\s+stolen\s*:?")
    fir.complaint = _after(
        item(12, empty), r"Contents\s+of\s+the\s+complaint.*?(?:complainant\s+or\s+)?informant\s*:"
    )

    f14 = _labels(item(14, empty), [
        ("_sig", r"Signature\s+of\s+Officer\s+in\s+charge"), ("officer_name", r"\bName\b"),
        ("officer_rank", r"\bRank\b"),
    ])
    if "officer_name" in f14:
        f14["officer_name"] = f14["officer_name"].model_copy(
            update={"value": _title(f14["officer_name"].value)})
    fir = fir.model_copy(update=f14)

    f15 = _labels(item(15, empty), [
        ("dispatched_to_court", r"dispatch\s+to\s+the\s+court\s*:?"),
    ])
    fir = fir.model_copy(update=f15)

    fir.missing = _missing(fir)
    return fir


def _missing(fir: CctnsFir) -> list[str]:
    checks = [
        ("FIR number", fir.fir_number), ("FIR date", fir.fir_date),
        ("Police station", fir.police_station), ("Acts and sections", fir.acts_sections),
        ("Date of offence", fir.occurrence_from), ("Contents of the complaint", fir.complaint),
        ("Complainant's name", fir.complainant.name if fir.complainant else None),
    ]
    out = [label for label, v in checks if v is None]
    if not fir.accused:
        out.append("Accused details")
    if any(not s.act for s in fir.sections):
        out.append("Act for some sections")
    return out
