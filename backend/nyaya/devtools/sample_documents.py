"""Made-up documents that go with the synthetic FIR: a lawyer's own draft (Word) with planted
mistakes, and a Sessions Court order rejecting bail. For tests and the "try it" links only.
Every name, number and court in them is invented."""
from __future__ import annotations

import io

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH

from nyaya.devtools.simple_pdf import make_pdf

SAMPLE_DRAFT = [
    ("center_bold", "IN THE COURT OF THE PRINCIPAL DISTRICT AND SESSIONS JUDGE AT SAMPLE DISTRICT"),
    ("center", "Crl.M.P. No. ______ of 2026"),
    ("left", "Between:"),
    ("left", ("A. Testperson, S/o C. Testperson, aged 34 years, R/o Placeholder Street, Sample "
             "District.")),
    ("right", "... Petitioner/Accused No. 1"),
    ("center", "And"),
    ("left", ("The State of Telangana, through the Station House Officer, Synthetic Nagar "
             "Police Station.")),
    ("right", "... Respondent"),
    ("center_bold", ("PETITION UNDER SECTION 483 OF THE BHARATIYA NAGARIK SURAKSHA SANHITA, "
                    "2023 SEEKING REGULAR BAIL")),
    # planted: an amount the FIR does not contain (it says Rs. 2,00,000)
    ("body", ("1. It is alleged that on 15.06.2024 the petitioner took an advance of "
             "Rs. 3,00,000/- from the de facto complainant for goods and did not supply them.")),
    ("body", ("2. The dispute is purely civil and commercial in nature, arising out of a "
             "business transaction.")),
    # planted: a section that does not exist, and an old-code section in a new-code case
    ("body", ("3. The offence under Section 999 of the BNS is not made out, and Section 420 IPC "
             "has no application.")),
    ("body", ("4. The petitioner is in judicial custody since [date of arrest] and the "
             "investigation is complete.")),
    ("body", ("It is therefore prayed that this Hon'ble Court may be pleased to enlarge the "
             "petitioner on bail.")),
    ("right", "Counsel for the Petitioner"),
]

ALIGN = {"center_bold": WD_ALIGN_PARAGRAPH.CENTER, "center": WD_ALIGN_PARAGRAPH.CENTER,
         "right": WD_ALIGN_PARAGRAPH.RIGHT, "left": WD_ALIGN_PARAGRAPH.LEFT,
         "body": WD_ALIGN_PARAGRAPH.JUSTIFY}


def sample_draft_docx() -> bytes:
    doc = Document()
    for style, text in SAMPLE_DRAFT:
        p = doc.add_paragraph()
        p.alignment = ALIGN[style]
        p.add_run(text).bold = style == "center_bold"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


SAMPLE_ORDER = """IN THE COURT OF THE PRINCIPAL DISTRICT AND SESSIONS JUDGE, SAMPLE DISTRICT
SYNTHETIC TEST DOCUMENT - NOT A REAL ORDER
Present: Sri X. Placeholder, Principal District and Sessions Judge
Crl.M.P. No. 456 of 2024 in Crime No. 0123/2024 of Synthetic Nagar Police Station
Between: A. Testperson ... Petitioner/Accused No. 1
And: The State of Telangana ... Respondent
This petition coming on for hearing on 20.08.2024, the Court made the following:
ORDER
This is a petition filed under Section 483 of the Bharatiya Nagarik Suraksha Sanhita by the
petitioner/Accused No. 1 seeking regular bail.
Heard the learned counsel for the petitioner and the learned Public Prosecutor.
The learned Public Prosecutor submitted that the investigation is at a crucial stage and the
amount of Rs. 2,00,000 is yet to be recovered from the accused.
Having regard to the material on record, the investigation is at a crucial stage and the
cheated amount is yet to be recovered. There is a likelihood that the petitioner may influence
the witnesses, who are known to him, if released at this stage.
In the result, the petition is dismissed.
Dictated and pronounced in open court on this the 20th day of August, 2024."""


def sample_order_pdf() -> bytes:
    return make_pdf([SAMPLE_ORDER])
