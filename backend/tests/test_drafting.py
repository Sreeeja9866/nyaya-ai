import io

import pytest
from docx import Document
from pydantic import ValidationError

from nyaya.analysis.case import analyse_case
from nyaya.devtools.sample_analysis import CANNED, CANNED_BODY
from nyaya.devtools.sample_fir import sample_fir_pdf
from nyaya.drafting.docx_export import to_docx
from nyaya.drafting.petition import (
    SYSTEM,
    Choices,
    Para,
    PetitionBody,
    build_prompt,
    draft_petition,
    rule_parts,
)
from nyaya.ingestion.cctns import parse_cctns
from nyaya.ingestion.pdf import ingest
from nyaya.llm.fake import FakeLLM

DOC = ingest(sample_fir_pdf())
FIR = parse_cctns(DOC)
ANALYSIS = analyse_case(DOC, FIR, FakeLLM(CANNED))
ONE_IN_CUSTODY = Choices(clients=[1], custody="in_custody", earlier_application="none")


def texts(parts) -> str:
    return "\n".join(p.text for p in parts["head"]) + "\n" + "\n".join(parts["closing"]) + \
        "\n" + parts["prayer"]


def test_regular_bail_under_bnss_483():
    p = rule_parts(FIR, "BNSS", ONE_IN_CUSTODY)
    t = texts(p)
    assert p["kind"] == "regular" and p["provision"] == "Section 483 BNSS"
    assert "PETITION FILED UNDER SECTION 483 OF THE BHARATIYA NAGARIK SURAKSHA SANHITA" in t
    assert "SESSIONS JUDGE AT SAMPLE DISTRICT" in t
    assert "A. Testperson, S/o C. Testperson, aged 34 years" in t
    assert "Accused No. 1" in t and "Petitioner/Accused No. 1" in t
    assert "Crime No. 0123/2024 of Synthetic Nagar Police Station" in t
    assert "318(4), 316(2), r/w 3(5) BNS" in t
    assert "Synthetic Nagar Police Station, Sample District, through" in t
    assert "[date of arrest]" in t
    assert "has not filed any other bail petition" in t
    assert "enlarge the petitioner on bail" in p["prayer"]


def test_anticipatory_both_accused_under_old_code():
    c = Choices(clients=[1, 2], custody="not_arrested", earlier_application="yes")
    p = rule_parts(FIR, "CrPC", c)
    t = texts(p)
    assert p["kind"] == "anticipatory" and p["provision"] == "Section 438 CrPC"
    assert "SECTION 438 OF THE CODE OF CRIMINAL PROCEDURE, 1973" in t
    assert "Petitioners/Accused Nos. 1 and 2" in t
    assert "apprehend arrest" in t
    assert "[court, petition number, date and result]" in t
    assert "release the petitioners on bail in the event of arrest" in p["prayer"]


def test_earlier_application_details_used():
    c = Choices(clients=[1], custody="in_custody", earlier_application="yes",
                earlier_details="Crl.M.P. 12/2024 before the JFCM, dismissed on 05.08.2024")
    assert "Crl.M.P. 12/2024 before the JFCM" in "\n".join(rule_parts(FIR, "BNSS", c)["closing"])


def test_unknown_procedure_defaults_to_bnss():
    assert rule_parts(FIR, None, ONE_IN_CUSTODY)["provision"] == "Section 483 BNSS"


def test_choices_need_a_client():
    with pytest.raises(ValidationError):
        Choices(clients=[], custody="in_custody", earlier_application="none")


def test_draft_numbers_paragraphs_and_checks_ground_quotes():
    d = draft_petition(DOC, FIR, ANALYSIS, ONE_IN_CUSTODY, "BNSS", FakeLLM(CANNED_BODY))
    body = [p.text for p in d.paragraphs if p.style == "body"]
    assert body[2].startswith("1. It is alleged that on 15.06.2024")
    assert body[3].startswith("2. The dispute is commercial")
    numbered = [b for b in body if b[:2].rstrip(".").isdigit() or b[:3].rstrip(".").isdigit()]
    assert len(numbered) == 1 + 3 + 3  # facts + grounds + custody/undertaking/earlier
    assert body[-1].startswith("It is therefore prayed")
    assert [(s.number, s.evidence.found) for s in d.ground_sources] == [(2, True), (4, False)]
    assert d.unverified_quotes == 1
    assert d.petition_type == "regular" and len(d.checklist) == 4
    assert d.optional_details == ANALYSIS.questions_for_lawyer


def test_prompt_carries_client_analysis_and_fir():
    p = build_prompt(DOC, FIR, ANALYSIS, ONE_IN_CUSTODY, "regular", "petitioner")
    assert "The client (petitioner): A-1 (A. Testperson)" in p
    assert "Other accused: A-2." in p
    assert "Delay in reporting" in p  # verified point for bail
    assert "Threats" in p  # prosecution point (listed so the draft can answer it)
    assert "BNS 316(2) (unclear)" not in p  # only does_not_fit / partly are listed
    assert "=== Page 3 ===" in p


def test_system_prompt_keeps_the_advocates_style():
    for rule in ("one paragraph", "de facto complainant", "Human tone", "Do not cite judgments",
                 "[square brackets]", "never mention the arrest date"):
        assert rule in SYSTEM


def test_llm_asked_for_petition_body():
    llm = FakeLLM(CANNED_BODY)
    draft_petition(DOC, FIR, None, ONE_IN_CUSTODY, "BNSS", llm)
    assert llm.calls[0]["output"] is PetitionBody


def test_draft_citations_checked():
    d = draft_petition(DOC, FIR, ANALYSIS, ONE_IN_CUSTODY, "BNSS", FakeLLM(CANNED_BODY),
                       offences="BNS")
    cited = {(c.citation.act, c.citation.section): c.status for c in d.citations}
    assert cited[("BNSS", "483")] == "ok"  # the title
    assert cited[("BNS", "318(4)")] == "ok" and cited[("BNS", "3(5)")] == "ok"  # FIR sections
    assert d.citation_problems == 0
    title = next(c for c in d.citations if c.citation.section == "483")
    assert d.paragraphs[title.paragraph].text.startswith("PETITION FILED UNDER SECTION 483")


def test_fabricated_citation_in_a_ground_is_flagged():
    body = CANNED_BODY.model_copy(deep=True)
    body.grounds[0].text += " Section 999 of the BNS also has no application."
    d = draft_petition(DOC, FIR, ANALYSIS, ONE_IN_CUSTODY, "BNSS", FakeLLM(body), offences="BNS")
    bad = [c for c in d.citations if c.status != "ok"]
    assert [(c.citation.section, c.status) for c in bad] == [("999", "not_found")]
    assert d.citation_problems == 1
    assert d.paragraphs[bad[0].paragraph].text.startswith("2. ")


def test_old_code_citation_in_a_new_case_is_flagged():
    d = draft_petition(DOC, FIR, ANALYSIS, ONE_IN_CUSTODY, "CrPC", FakeLLM(CANNED_BODY),
                       offences="BNS")
    assert {(c.citation.act, c.status) for c in d.citations if c.citation.section == "439"} == {
        ("CrPC", "ok")}  # procedure follows the given code


def test_prompt_carries_official_section_text():
    p = build_prompt(DOC, FIR, ANALYSIS, ONE_IN_CUSTODY, "regular", "petitioner")
    assert "Official text of the sections cited in the FIR" in p
    assert "Section 318(4) BNS (Cheating): (4) Whoever cheats" in p


def test_docx_export_round_trip():
    data = to_docx([Para(style="center_bold", text="HEADING"), Para(style="body", text="1. Text"),
                    Para(style="body", text="   ")])
    d = Document(io.BytesIO(data))
    assert [p.text for p in d.paragraphs] == ["HEADING", "1. Text"]
    assert d.paragraphs[0].runs[0].bold
