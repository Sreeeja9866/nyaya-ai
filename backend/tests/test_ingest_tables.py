from nyaya.devtools.simple_pdf import make_pdf, make_table_pdf
from nyaya.ingestion.pdf import ingest

INTRO = (
    "FIRST INFORMATION REPORT. SYNTHETIC TEST DOCUMENT. FIR No. 0123/2024, "
    "PS Synthetic Nagar. Acts and sections are listed in the table below."
)
ROWS = [
    ["S.No.", "Acts", "Sections"],
    ["1", "BNS", "318(4)"],
    ["2", "BNS", "3(5)"],
]


def test_ruled_table_keeps_headers_with_values():
    doc = ingest(make_table_pdf(INTRO, ROWS), tables=True)
    assert doc.pages[0].tables == [ROWS]


def test_tables_off_by_default():
    assert ingest(make_table_pdf(INTRO, ROWS)).pages[0].tables == []


def test_plain_text_page_has_no_tables():
    doc = ingest(make_pdf([INTRO * 2]), tables=True)
    assert doc.pages[0].tables == [] and doc.warnings == []


def test_table_failure_is_a_warning(monkeypatch):
    def boom(_):
        raise RuntimeError("x")

    monkeypatch.setattr("nyaya.ingestion.pdf.extract_tables", boom)
    doc = ingest(make_table_pdf(INTRO, ROWS), tables=True)
    assert doc.warnings == ["Tables could not be detected. The plain text is still complete."]
