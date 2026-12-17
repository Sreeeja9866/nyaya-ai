from nyaya.analysis.case import SYSTEM, CaseAnalysis, QuoteFinder, analyse_case, build_prompt
from nyaya.devtools.sample_analysis import CANNED
from nyaya.devtools.sample_fir import sample_fir_pdf
from nyaya.ingestion.cctns import parse_cctns
from nyaya.ingestion.pdf import ingest
from nyaya.llm.fake import FakeLLM

DOC = ingest(sample_fir_pdf())
FIR = parse_cctns(DOC)

def test_quote_finder_ignores_case_spacing_and_wrapping():
    f = QuoteFinder(DOC)
    e = f.find("BELIEVING THEM,   the complainant paid")
    assert e.found and e.page == 3


def test_quote_finder_across_page_break_reports_start_page():
    e = QuoteFinder(DOC).find("Rank: SI No. 0000 14. Signature")
    assert e.found and e.page == 3


def test_quote_finder_ellipsis_pieces_must_all_exist():
    f = QuoteFinder(DOC)
    assert f.find("No goods were delivered ... switched off their phones").found
    assert not f.find("No goods were delivered ... the accused confessed").found


def test_quote_finder_empty_quote():
    assert not QuoteFinder(DOC).find("  ").found


def test_analysis_is_grounded_and_invented_quotes_are_counted():
    llm = FakeLLM(CANNED)
    r = analyse_case(DOC, FIR, llm)
    assert r.chronology[0].evidence.found and r.chronology[0].evidence.page == 3
    assert r.allegations[0].evidence.found
    assert r.section_checks[0].evidence.found
    assert not r.section_checks[1].evidence.found  # empty quote: no evidence, not counted
    assert r.observations[0].evidence.found
    assert not r.observations[1].evidence.found  # invented: flagged
    assert r.unverified_quotes == 1
    assert r.model == "fake"


def test_prompt_has_rule_fields_and_paged_text():
    p = build_prompt(DOC, FIR)
    assert "FIR 0123/2024 dated 01-08-2024" in p
    assert "Sections as written: 318(4),316(2),r/w 3(5) BNS" in p
    assert "A-1: A. Testperson, age 34" in p
    assert "=== Page 3 ===" in p and "Contents of the complaint" in p


def test_prompt_without_standard_form():
    assert "not the standard police FIR form" in build_prompt(DOC, None)


def test_system_prompt_keeps_the_key_rules():
    for rule in ("Use only what the FIR says", "exact words copied", "Do not cite judgments",
                 "questions_for_lawyer"):
        assert rule in SYSTEM


def test_llm_receives_system_and_schema():
    llm = FakeLLM(CANNED)
    analyse_case(DOC, FIR, llm)
    assert llm.calls[0]["system"] == SYSTEM and llm.calls[0]["output"] is CaseAnalysis
