"""A synthetic FIR for trying the upload page. Every name, place and number is made up."""
from __future__ import annotations

from nyaya.devtools.simple_pdf import make_pdf

PAGES = [
    """FIRST INFORMATION REPORT (Under Section 173 BNSS)
SYNTHETIC TEST DOCUMENT - NOT A REAL FIR

District: Sample District          Police Station: Synthetic Nagar PS
FIR No.: 0123/2024                 Date and time of FIR: 01.08.2024, 14:30 hrs

Acts and Sections: BNS 318(4), BNS 316(2), BNS 3(5)

Occurrence of offence: Date from 15.06.2024 to 15.06.2024, Time 11:00 hrs
Place of occurrence: Shop No. 4, Sample Market, Synthetic Nagar

Complainant: Mr. K. Example, S/o Mr. R. Example, aged 52, trader, resident of Sample Colony.

Details of accused: (1) Mr. A. Testperson, aged 34; (2) Mr. B. Testperson, aged 31,
both residents of Placeholder Street, Synthetic Nagar.""",
    """Contents of the complaint:
The complainant states that on 15.06.2024 at about 11:00 hrs, the accused persons visited
his shop and offered to supply goods at a discounted rate. Believing their representation,
the complainant paid Rs. 2,00,000 (Rupees two lakh only) in cash as advance. The accused
issued a handwritten receipt and promised delivery within one week.

No goods were delivered. When the complainant contacted the accused on 25.06.2024 and
again on 10.07.2024, they avoided him and later switched off their phones. The complainant
believes the accused acted together with the intention to cheat him from the beginning.

Action taken: Case registered and investigation taken up. Accused not yet arrested.

Signature of Officer in charge: (Synthetic) Sub-Inspector of Police, Synthetic Nagar PS""",
]


def sample_fir_pdf() -> bytes:
    return make_pdf(PAGES)
