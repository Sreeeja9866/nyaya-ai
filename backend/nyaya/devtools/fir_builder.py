"""Build synthetic FIRs in the standard police form layout (CCTNS) from a short spec.

Used for the gold set (#5). Every name, place and number is made up. Blank strings leave a
field empty on the form, the way real FIRs do, so "ask, don't guess" can be tested.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from nyaya.devtools.simple_pdf import make_pdf


@dataclass
class P:
    """A person on the form."""

    name: str
    relative: str = ""
    age: str = ""
    occupation: str = ""
    gender: str = "Male"
    street: str = "Placeholder Street"
    area: str = "Sample"
    city: str = "SAMPLE DISTRICT"


@dataclass
class FirSpec:
    district: str
    ps: str
    year: str
    fir_no: str
    fir_date: str  # dd-mm-yyyy, or "" for a blank field
    acts: str  # as the police wrote it, e.g. "379, 411 IPC"
    day: str
    occ_from: str
    occ_to: str
    received: str
    complainant: P
    accused: list[P]
    complaint: str
    delay_reason: str = ""
    properties: str = ""
    property_value: str = ""
    info_type: str = "Written"
    distance: str = "1KM, East"
    place: str = "Near Bus Stand"
    officer: str = "T. OFFICER"
    rank: str = "SI No 0000"
    dispatched: str = ""
    extra_pages: list[str] = field(default_factory=list)


def _accused(i: int, a: P) -> str:
    return f"""Serial No : {i}
a) Name {a.name}
b)Father's /Husband's Name {a.relative}
c)Occupation {a.occupation} d) Caste e) Gender {a.gender}
f) Age {a.age} Nationality India
g) Address
House No Street/Village {a.street} Area/Mandal {a.area}
City/District {a.city} State TELANGANA PIN 500000
h)Phone(Off) Phone(Resi) Cell No
i) Email"""


def pages(s: FirSpec) -> list[str]:
    c = s.complainant
    p1 = f"""FIRST    INFORMATION    REPORT
(Under   section 173   BNSS)
SYNTHETIC TEST DOCUMENT - NOT A REAL FIR
1. District {s.district} P.S. {s.ps} Year {s.year} FIR No. {s.fir_no} Date {s.fir_date}
2. Acts &     Section(s): {s.acts}
3.a) Occurrence of Offence: Day {s.day} Date & Time From {s.occ_from}
Date & Time To {s.occ_to} Prior To Time Period 1
b) Information Received at P.S.: Date & Time {s.received}
General Diary Reference: Entry No 7 Date & Time {s.received}
4. Type of Information: {s.info_type}
5.Place of Occurrence:
a) Distance and Direction From P.S.: {s.distance} Beat No.
b) Address Place {s.place} Area/Mandal Sample
Street/Village {s.ps} City/District {s.district.upper()} State Telangana PIN
c) In case, outside the limit of this Police Station, then
Name of P.S. District
6.Complainant / Informant:
a) Name {c.name}
b)Father's /Husband's Name {c.relative}
c) Date/Year of Birth Age {c.age} Years
d) Nationality India e) Caste
f)Passport No Date of Issue Place of Issue
g) Occupation {c.occupation} Mobile No.
h)Address House No 1-2-3 Area/Mandal {c.area} Street/Village {c.street}
City/District {c.city} State TELANGANA PIN 500000"""
    p2 = ("7.Details of known/suspected/unknown accused with full particulars:\n"
          + "\n".join(_accused(i, a) for i, a in enumerate(s.accused, 1))
          + "\nPhysical features, deformities and other details of the Suspect:\n"
            "S. No. Sex Date/Year of Birth Build Height (cms) Complexion Identification Marks(s)")
    p3 = f"""8.Reasons for delay in reporting by the complainant / informant:
{s.delay_reason}
9.Particulars of properties stolen/involved (Attach separate sheet, if necessary):
{s.properties}
10.Total value of property stolen: {s.property_value}
11.Inquest Report/ U.D. Case
12.Contents of the complaint / statement of the complainant or informant:
{s.complaint}
13.Action taken:
Since The above information reveals commission of offence(s) U/s as mentioned at item No:
1) Registered the case and took up the investigation or Name {s.officer}
2) Directed to take up the Investigation or Rank: {s.rank}"""
    p4 = f"""14. Signature / Thumb impression of the complainant / informant.
Signature of Officer in charge, Police Station
Name {s.officer}
Rank {s.rank}
15.Date and time of dispatch to the court: {s.dispatched}"""
    return [p1, p2, p3, p4, *s.extra_pages]


def build_pdf(s: FirSpec) -> bytes:
    return make_pdf(pages(s))
