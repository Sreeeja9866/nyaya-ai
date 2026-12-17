"""A synthetic FIR in the standard police form layout (CCTNS), for trying the upload page
and for tests. Every name, place and number is made up.

The dates are chosen to show an advocate rule: offence before 1 July 2024, FIR after it,
sections cited under BNS, so BNS is pre-selected and the lawyer is asked to confirm.
"""
from __future__ import annotations

from nyaya.devtools.simple_pdf import make_pdf

PAGES = [
    """FIRST    INFORMATION    REPORT
(Under   section 173   BNSS)
SYNTHETIC TEST DOCUMENT - NOT A REAL FIR
1. District Sample District P.S. Synthetic Nagar Year 2024 FIR No. 0123/2024 Date 01-08-2024
2. Acts &     Section(s): 318(4),316(2),r/w   3(5)   BNS
3.a) Occurrence of Offence: Day Saturday Date & Time From 15-06-2024 11:00:00
Date & Time To 15-06-2024 11:30:00 Prior To Time Period 1
b) Information Received at P.S.: Date & Time 01-08-2024 14:30:00
General Diary Reference: Entry No 12 Date & Time 01-08-2024 14:30:00
4. Type of Information: Written
5.Place of Occurrence:
a) Distance and Direction From P.S.: 2KMS, North Beat No.
b) Address Place At Shop No. 4, Sample Market Area/Mandal Sample
Street/Village Synthetic Nagar City/District SAMPLE DISTRICT State Telangana PIN
c) In case, outside the limit of this Police Station, then
Name of P.S. District
6.Complainant / Informant:
a) Name K. EXAMPLE
b)Father's /Husband's Name R. EXAMPLE
c) Date/Year of Birth Age 52 Years
d) Nationality India e) Caste
f)Passport No Date of Issue Place of Issue
g) Occupation Trader Mobile No.
h)Address House No 1-2-3 Area/Mandal Sample Street/Village Sample Colony
City/District SAMPLE DISTRICT State TELANGANA PIN 500000
7.Details of known/suspected/unknown accused with full particulars:
Serial No : 1
a) Name A. TESTPERSON
b)Father's /Husband's Name C. TESTPERSON""",
    """c)Occupation d) Caste e) Gender Male
f) Age 34 Nationality India
g) Address
House No Street/Village Placeholder Street Area/Mandal Sample
City/District SAMPLE DISTRICT State TELANGANA PIN 500000
h)Phone(Off) Phone(Resi) Cell No
i) Email
Serial No : 2
a) Name B. TESTPERSON
b)Father's /Husband's Name C. TESTPERSON
c)Occupation Driver d) Caste e) Gender Male
f) Age 31 Nationality India
g) Address
House No Street/Village Placeholder Street Area/Mandal Sample
City/District SAMPLE DISTRICT State TELANGANA PIN 500000
h)Phone(Off) Phone(Resi) Cell No
i) Email
Physical features, deformities and other details of the Suspect:
S. No. Sex Date/Year of Birth Build Height (cms) Complexion Identification Marks(s)""",
    """8.Reasons for delay in reporting by the complainant / informant:
The complainant waited for the accused to deliver the goods as they had promised.
9.Particulars of properties stolen/involved (Attach separate sheet, if necessary):
Cash Rs. 2,00,000/-
10.Total value of property stolen: Rs. 2,00,000/-
11.Inquest Report/ U.D. Case
12.Contents of the complaint / statement of the complainant or informant:
The complainant states that on 15.06.2024 at about 11:00 hours, the accused persons
A-1 and A-2 visited his shop and offered to supply goods at a discounted rate.
Believing them, the complainant paid Rs. 2,00,000/- in cash as advance. No goods
were delivered. When he contacted them on 25.06.2024 and 10.07.2024, they avoided
him and later switched off their phones.
13.Action taken:
Since The above information reveals commission of offence(s) U/s as mentioned at item No:
1) Registered the case and took up the investigation or Name T. OFFICER
2) Directed to take up the Investigation or Rank: SI No. 0000""",
    """14. Signature / Thumb impression of the complainant / informant.
Signature of Officer in charge, Police Station
Name T. OFFICER
Rank SI No 0000
15.Date and time of dispatch to the court: 01-08-2024 16:00:00""",
]


def sample_fir_pdf() -> bytes:
    return make_pdf(PAGES)
