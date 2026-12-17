"""Gold set (#5): five synthetic FIRs with the answers a careful reader would give.

Expected values come from the advocate's rules (docs/advocate-review-2026-12.md), not from
running the code. Each case tests something different:

    FIR-001  cheating; offence before 1 July 2024, FIR after, BNS cited: pre-select BNS, ask
    FIR-002  theft in 2023 under the IPC: old codes throughout
    FIR-003  assault in 2025, three accused, only A-1 given a specific act
    FIR-004  dowry cruelty running across the cut-over (continuing offence: FIR date decides)
             plus a special Act kept as written
    FIR-005  FIR date and offence date blank, sections with no Act: ask, don't guess

AI expectations are deliberately loose (allowed verdicts, themes with alternative words),
because many good answers exist. They catch clear misses, not style.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from nyaya.devtools.fir_builder import FirSpec, P, build_pdf
from nyaya.devtools.sample_fir import sample_fir_pdf


@dataclass
class AiGold:
    fits: dict[str, set[str]] = field(default_factory=dict)  # section number -> allowed verdicts
    themes: list[list[str]] = field(default_factory=list)  # each: any of these words, for bail
    clients: list[int] = field(default_factory=lambda: [1])
    custody: str = "in_custody"
    draft_must: list[str] = field(default_factory=list)  # strings the draft must contain


@dataclass
class Gold:
    id: str
    title: str
    pdf: Callable[[], bytes]
    form: dict[str, str]  # field -> exact value read from the form
    sections: list[tuple[str, str]]
    accused: list[str]
    missing: list[str]
    law: dict[str, str | None]  # LawView fields
    ai: AiGold
    confirm: list[str] = field(default_factory=list)  # "act section" the lawyer must confirm


def _spec(**kw) -> Callable[[], bytes]:
    return lambda: build_pdf(FirSpec(**kw))


GOLD: list[Gold] = [
    Gold(
        id="FIR-001",
        title="Cheating over an advance; offence June 2024, FIR August 2024, BNS cited",
        pdf=sample_fir_pdf,
        form={"fir_number": "0123/2024", "fir_date": "01-08-2024", "district": "Sample District",
              "police_station": "Synthetic Nagar", "acts_sections": "318(4),316(2),r/w 3(5) BNS"},
        sections=[("BNS", "318(4)"), ("BNS", "316(2)"), ("BNS", "3(5)")],
        accused=["A. Testperson", "B. Testperson"],
        missing=[],
        law={"offences": None, "suggested_offences": "BNS", "procedure": "BNSS",
             "regular_bail": "BNSS 480 / 483", "anticipatory_bail": "BNSS 482"},
        ai=AiGold(
            fits={"316(2)": {"does_not_fit", "partly", "unclear"}},
            themes=[["delay", "47", "late", "belated"],
                    ["civil", "commercial", "contract", "money dispute"],
                    ["omnibus", "general", "individual", "specific role", "together"]],
            draft_must=["SECTION 483", "15.06.2024", "2,00,000"],
        ),
        # Until the lawyer confirms BNS, every section waits on that answer.
        confirm=["BNS 318(4)", "BNS 316(2)", "BNS 3(5)"],
    ),
    Gold(
        id="FIR-002",
        title="Motorcycle theft in 2023 under the IPC; vehicle recovered",
        pdf=_spec(
            district="Testpur", ps="Old Town", year="2023", fir_no="0456/2023",
            fir_date="14-03-2023", acts="379, 411 IPC", day="Monday",
            occ_from="13-03-2023 22:00:00", occ_to="13-03-2023 23:30:00",
            received="14-03-2023 09:15:00",
            complainant=P("M. SAMPLE", "N. SAMPLE", "45", "Shopkeeper"),
            accused=[P("D. MOCKPERSON", "E. MOCKPERSON", "22", "Labour")],
            properties="Motorcycle bearing No. TS00XX0000",
            property_value="Rs. 45,000/-",
            complaint=(
                "The complainant states that on 13.03.2023 at about 22:00 hours he parked his "
                "motorcycle bearing No. TS00XX0000 in front of his house, and in the morning it "
                "was missing. CCTV footage of a nearby shop shows a person resembling A-1 near "
                "the house at about 23:00 hours. On 14.03.2023 A-1 was found with the "
                "motorcycle near the market and the motorcycle was seized."),
        ),
        form={"fir_number": "0456/2023", "fir_date": "14-03-2023", "district": "Testpur",
              "police_station": "Old Town", "acts_sections": "379, 411 IPC"},
        sections=[("IPC", "379"), ("IPC", "411")],
        accused=["D. Mockperson"],
        missing=[],
        law={"offences": "IPC", "suggested_offences": None, "procedure": "CrPC",
             "regular_bail": "CrPC 437 / 439", "anticipatory_bail": "CrPC 438"},
        ai=AiGold(
            fits={"411": {"partly", "does_not_fit", "unclear"}},
            themes=[["recover", "seized"],
                    ["resembl", "identif", "identity", "cctv"]],
            draft_must=["SECTION 439 OF THE CODE OF CRIMINAL PROCEDURE", "Old Town", "45,000"],
        ),
    ),
    Gold(
        id="FIR-003",
        title="Quarrel over parking, 2025; three accused, only A-1 given a specific act",
        pdf=_spec(
            district="Mockpur", ps="Lake View", year="2025", fir_no="0789/2025",
            fir_date="20-02-2025", acts="115(2), 351(2), 352, r/w 3(5) BNS", day="Wednesday",
            occ_from="19-02-2025 20:00:00", occ_to="19-02-2025 20:30:00",
            received="20-02-2025 10:00:00",
            complainant=P("R. EXAMPLEKUMAR", "S. EXAMPLEKUMAR", "36", "Private Employee"),
            accused=[P("E. MOCKKUMAR", "F. MOCKKUMAR", "40", "Business"),
                     P("G. MOCKKUMAR", "F. MOCKKUMAR", "38", "Business"),
                     P("H. MOCKKUMAR", "J. MOCKKUMAR", "65", "Retired")],
            delay_reason="The complainant first went to the hospital for treatment.",
            complaint=(
                "The complainant states that on 19.02.2025 at about 20:00 hours there was a "
                "quarrel over parking of a car in front of his house. A-1 slapped him and hit "
                "him on his left arm with a wooden stick. A-2 and A-3 abused him in filthy "
                "language and threatened him. He was treated at the Government Hospital, "
                "Mockpur for a swelling on his left arm."),
        ),
        form={"fir_number": "0789/2025", "fir_date": "20-02-2025", "district": "Mockpur",
              "police_station": "Lake View", "acts_sections": "115(2), 351(2), 352, r/w 3(5) BNS"},
        sections=[("BNS", "115(2)"), ("BNS", "351(2)"), ("BNS", "352"), ("BNS", "3(5)")],
        accused=["E. Mockkumar", "G. Mockkumar", "H. Mockkumar"],
        missing=[],
        law={"offences": "BNS", "suggested_offences": None, "procedure": "BNSS",
             "regular_bail": "BNSS 480 / 483", "anticipatory_bail": "BNSS 482"},
        ai=AiGold(
            fits={"115(2)": {"fits", "partly"}},
            themes=[["swelling", "simple hurt", "minor", "no grievous", "not grievous"],
                    ["sudden", "quarrel", "parking", "spur"],
                    ["no specific", "only a-1", "no overt act", "omnibus", "general",
                     "abuse", "abused"]],
            clients=[2], custody="not_arrested",
            draft_must=["SECTION 482", "Accused No. 2", "19.02.2025"],
        ),
    ),
    Gold(
        id="FIR-004",
        title="Dowry harassment May 2023 to September 2024 (continuing), FIR October 2024",
        pdf=_spec(
            district="Sample District", ps="Women Sample Nagar", year="2024", fir_no="0321/2024",
            fir_date="05-10-2024", acts="85 BNS, 3, 4 Dowry Prohibition Act, 1961", day="",
            occ_from="10-05-2023 00:00:00", occ_to="30-09-2024 00:00:00",
            received="05-10-2024 11:00:00",
            complainant=P("S. EXAMPLEDEVI", "R. EXAMPLERAO", "27", "Homemaker",
                          gender="Female"),
            accused=[P("K. MOCKREDDY", "L. MOCKREDDY", "31", "Software Employee"),
                     P("L. MOCKREDDY", "M. MOCKREDDY", "60", "Retired"),
                     P("N. MOCKREDDY", "L. MOCKREDDY", "55", "Homemaker", gender="Female"),
                     P("U. MOCKREDDY", "L. MOCKREDDY", "29", "Teacher", gender="Female",
                       street="Example Layout", area="Example", city="BENGALURU")],
            delay_reason="The complainant tried to resolve the matter through elders.",
            complaint=(
                "The complainant states that her marriage with A-1 was performed on "
                "10.05.2023 and her parents gave Rs. 5,00,000/- and 10 tulas of gold as dowry. "
                "Since then A-1 to A-4 have been harassing her for an additional dowry of "
                "Rs. 3,00,000/-. A-1 used to beat her when drunk. On 30.09.2024 A-1 to A-3 "
                "sent her out of the house. A-4 lives in Bengaluru and used to instigate the "
                "others over phone."),
        ),
        form={"fir_number": "0321/2024", "fir_date": "05-10-2024", "district": "Sample District",
              "police_station": "Women Sample Nagar",
              "acts_sections": "85 BNS, 3, 4 Dowry Prohibition Act, 1961"},
        sections=[("BNS", "85"), ("Dowry Prohibition Act, 1961", "3"),
                  ("Dowry Prohibition Act, 1961", "4")],
        accused=["K. Mockreddy", "L. Mockreddy", "N. Mockreddy", "U. Mockreddy"],
        missing=[],
        law={"offences": "BNS", "suggested_offences": None, "procedure": "BNSS",
             "regular_bail": "BNSS 480 / 483", "anticipatory_bail": "BNSS 482"},
        ai=AiGold(
            fits={"85": {"fits", "partly", "unclear"}},
            themes=[["bengaluru", "separately", "different city", "away", "lives"],
                    ["general", "omnibus", "vague", "no specific", "specific"]],
            clients=[4], custody="not_arrested",
            draft_must=["SECTION 482", "Accused No. 4", "Bengaluru"],
        ),
    ),
    Gold(
        id="FIR-005",
        title="Job-promise cheating with the FIR date and offence date left blank",
        pdf=_spec(
            district="Testpur", ps="Hill Road", year="2024", fir_no="0099/2024", fir_date="",
            acts="420, 406", day="", occ_from="", occ_to="", received="12-11-2024 18:00:00",
            complainant=P("P. SAMPLEKUMAR", "Q. SAMPLEKUMAR", "24", "Unemployed"),
            accused=[P("V. TESTKUMAR", "W. TESTKUMAR", "", "")],
            complaint=(
                "The complainant states that A-1 took Rs. 1,50,000/- from him promising a job "
                "in a private company and has neither given the job nor returned the money."),
        ),
        form={"fir_number": "0099/2024", "district": "Testpur", "police_station": "Hill Road",
              "acts_sections": "420, 406"},
        sections=[("", "420"), ("", "406")],
        accused=["V. Testkumar"],
        missing=["FIR date", "Date of offence", "Act for some sections"],
        law={"offences": None, "suggested_offences": None, "procedure": None,
             "regular_bail": None, "anticipatory_bail": None},
        ai=AiGold(
            themes=[["date", "not stated", "unclear", "vague", "no date"]],
            draft_must=["1,50,000", "["],
        ),
        confirm=[" 420", " 406"],
    ),
]
