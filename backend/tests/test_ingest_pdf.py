import io

import pytest
from pypdf import PdfReader, PdfWriter

from nyaya.devtools.simple_pdf import make_pdf
from nyaya.ingestion.pdf import (
    CorruptPdfError,
    EmptyPdfError,
    EncryptedPdfError,
    IngestLimits,
    NotPdfError,
    RegionalLanguageError,
    ScannedPdfError,
    TooLargeError,
    indic_share,
    ingest,
)

P1 = (
    "FIRST INFORMATION REPORT\nFIR No. 123/2024, PS Synthetic Nagar, dated 01.08.2024.\n"
    "Sections: BNS 318(4), BNS 3(5). Date of occurrence: 15.06.2024."
)
P2 = "The complainant states that the accused persons (A1 and A2) took Rs. 2,00,000."
TELUGU = "ఫిర్యాదుదారుడు తన దుకాణంలో డబ్బు చెల్లించాడు"  # synthetic sentence


def test_reads_text_with_page_numbers_and_hash():
    doc = ingest(make_pdf([P1, P2]), "fir.pdf")
    assert [p.number for p in doc.pages] == [1, 2] and doc.page_count == 2
    assert "123/2024" in doc.pages[0].text
    assert "(A1 and A2)" in doc.pages[1].text
    assert doc.warnings == []
    assert len(doc.text_hash) == 64
    assert doc.text_hash == ingest(make_pdf([P1, P2]), "again.pdf").text_hash


def test_reads_from_path(tmp_path):
    f = tmp_path / "fir.pdf"
    f.write_bytes(make_pdf([P1]))
    doc = ingest(f)
    assert doc.name == "fir.pdf" and doc.page_count == 1


def test_path_over_size_limit(tmp_path):
    f = tmp_path / "big.pdf"
    f.write_bytes(make_pdf([P1]))
    with pytest.raises(TooLargeError):
        ingest(f, limits=IngestLimits(max_bytes=10))


def test_blank_pdf_rejected_as_scanned():
    with pytest.raises(ScannedPdfError) as e:
        ingest(make_pdf(["", ""]))
    assert e.value.code == "scanned"


def test_one_blank_page_is_a_warning_not_a_rejection():
    doc = ingest(make_pdf([P1, "", P2]))
    assert doc.warnings == ["Page 2 has no readable text and was skipped."]


def test_not_a_pdf():
    with pytest.raises(NotPdfError):
        ingest(b"hello")


def test_damaged_pdf():
    with pytest.raises(CorruptPdfError):
        ingest(b"%PDF-1.4\ngarbage")


def test_empty_pdf():
    with pytest.raises(EmptyPdfError):
        ingest(make_pdf([]))


def test_encrypted_pdf():
    w = PdfWriter(clone_from=PdfReader(io.BytesIO(make_pdf([P1]))))
    w.encrypt(user_password="secret", algorithm="RC4-128")
    buf = io.BytesIO()
    w.write(buf)
    with pytest.raises(EncryptedPdfError):
        ingest(buf.getvalue())


def test_size_and_page_limits_are_configurable():
    with pytest.raises(TooLargeError):
        ingest(make_pdf([P1]), limits=IngestLimits(max_bytes=100))
    with pytest.raises(TooLargeError):
        ingest(make_pdf([P1, P2]), limits=IngestLimits(max_pages=1))


def test_indic_share():
    assert indic_share("") == 0.0
    assert indic_share("FIR No. 12") == 0.0
    assert indic_share(TELUGU) == 1.0
    assert 0.3 < indic_share("Section 318 " + "ఫిర్యాదు") < 0.7


def test_regional_language_page_flagged(monkeypatch):
    # Helvetica cannot render Telugu, so feed extracted text directly.
    texts = iter([P1 + "\n" + P2, TELUGU + " " + TELUGU + " FIR 12/2024 page two"])
    monkeypatch.setattr("pypdf.PageObject.extract_text", lambda self, *a, **k: next(texts))
    doc = ingest(make_pdf(["x", "y"]))
    assert len(doc.warnings) == 1
    assert doc.warnings[0].startswith("Page 2 contains regional-language text")


def test_mostly_regional_language_rejected(monkeypatch):
    monkeypatch.setattr(
        "pypdf.PageObject.extract_text", lambda self, *a, **k: (TELUGU + " ") * 5
    )
    with pytest.raises(RegionalLanguageError):
        ingest(make_pdf(["x"]))
