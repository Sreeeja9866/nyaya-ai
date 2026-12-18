"""The lawyer's own draft, earlier bail orders, High Court petitions and multiple uploads (#36)."""
import io

import pytest
from docx import Document
from fastapi.testclient import TestClient

from nyaya.analysis.case import analyse_case
from nyaya.analysis.order import OrderReading, OrderReason, read_order
from nyaya.api.app import app, get_llm
from nyaya.devtools.sample_analysis import CANNED, CANNED_BODY
from nyaya.devtools.sample_documents import SAMPLE_DRAFT, sample_draft_docx, sample_order_pdf
from nyaya.devtools.sample_fir import sample_fir_pdf
from nyaya.devtools.simple_pdf import make_pdf
from nyaya.drafting.imported import (
    DraftReview,
    ParagraphCheck,
    check_draft,
    paragraphs_from_blocks,
    paragraphs_from_pdf,
    paragraphs_from_typed,
    review_draft,
)
from nyaya.drafting.petition import Choices, Para, build_prompt, draft_petition, rule_parts
from nyaya.drafting.revise import Change, RevisionPlan, revise_draft
from nyaya.ingestion.cctns import parse_cctns
from nyaya.ingestion.documents import NotSupportedError, classify, docx_blocks
from nyaya.ingestion.pdf import IngestError, ingest
from nyaya.llm.fake import FakeLLM

DOC = ingest(sample_fir_pdf())
FIR = parse_cctns(DOC)
ORDER_DOC = ingest(sample_order_pdf(), "order.pdf", "order")
READING = OrderReading(
    court="Principal District and Sessions Judge, Sample District",
    case_number="Crl.M.P. No. 456 of 2024", order_date="20.08.2024", result="rejected",
    petition_type="regular",
    reasons=[OrderReason(reason="Investigation at a crucial stage.",
                         quote="the investigation is at a crucial stage and the cheated amount "
                               "is yet to be recovered"),
             OrderReason(reason="May influence witnesses.",
                         quote="the petitioner may influence the witnesses"),
             OrderReason(reason="Invented.", quote="the petitioner absconded for a year")])
ORDER = read_order(ORDER_DOC, FakeLLM(READING))
DRAFT_PARAS = paragraphs_from_blocks(docx_blocks(sample_draft_docx()))
client = TestClient(app)


def upload(data: bytes, name: str, kind: str = "auto"):
    return client.post("/api/ingest", files={"file": (name, data, "application/octet-stream")},
                       data={"kind": kind})


# ---------------------------------------------------------------- reading drafts

def test_word_draft_keeps_alignment_and_bold():
    # A long left-aligned paragraph is body text; short left lines ("Between:") stay left.
    want = [("body" if s == "left" and len(t) >= 90 else s, t) for s, t in SAMPLE_DRAFT]
    assert [(p.style, p.text) for p in DRAFT_PARAS] == want


def test_word_automatic_numbering_is_written_out():
    d = Document()
    for t in ("First ground.", "Second ground.", "2. Already numbered."):
        d.add_paragraph(t, style="List Number")
    buf = io.BytesIO()
    d.save(buf)
    texts = [t for _, t in docx_blocks(buf.getvalue())]
    assert texts == ["1. First ground.", "2. Second ground.", "2. Already numbered."]


def test_word_tables_are_read_row_by_row():
    d = Document()
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "A. Testperson", "... Petitioner"
    buf = io.BytesIO()
    d.save(buf)
    assert docx_blocks(buf.getvalue()) == [("left", "A. Testperson    ... Petitioner")]


def test_bad_word_files_are_refused():
    with pytest.raises(IngestError):
        docx_blocks(b"PK\x03\x04 not really a zip")
    with pytest.raises(NotSupportedError):
        docx_blocks(b"\xd0\xcf\x11\xe0 old word", "draft.doc")


def test_typed_draft_paragraphs():
    paras = paragraphs_from_typed("IN THE COURT OF THE SESSIONS JUDGE\n\n1. It is alleged\nthat "
                                  "he took money.\n\nAnd\n\n... Respondent")
    assert [(p.style, p.text) for p in paras] == [
        ("center_bold", "IN THE COURT OF THE SESSIONS JUDGE"),
        ("body", "1. It is alleged that he took money."), ("center", "And"),
        ("right", "... Respondent")]
    assert [p.text for p in paragraphs_from_typed("one\ntwo")] == ["one", "two"]


def test_pdf_draft_paragraphs_split_at_numbers_and_headings():
    pdf = make_pdf(["\n".join(t for _, t in SAMPLE_DRAFT)])
    paras = paragraphs_from_pdf(ingest(pdf, "d.pdf", "draft"))
    texts = [p.text for p in paras]
    assert any(t.startswith("1. It is alleged") and t.endswith("did not supply them.")
               for t in texts)
    assert any(t.startswith("3. The offence under Section 999") for t in texts)
    assert texts[-1] == "... Respondent" or "Counsel for the Petitioner" in texts[-1]


# ---------------------------------------------------------------- what kind of document

def test_classify_documents():
    assert classify(ORDER_DOC) == "order"
    assert classify(ingest(make_pdf(["\n".join(t for _, t in SAMPLE_DRAFT)]))) == "draft"
    remand = "REMAND REPORT\nThe accused was arrested and is produced with a request for remand " \
             "to judicial custody for 14 days. " * 2
    assert classify(ingest(make_pdf([remand]))) == "remand_report"
    assert classify(ingest(make_pdf(["An ordinary letter about a meeting. " * 6]))) == "other"


def test_ingest_auto_detects_each_kind():
    fir = upload(sample_fir_pdf(), "fir.pdf").json()
    assert fir["document"]["kind"] == "fir" and fir["fir"] is not None
    order = upload(sample_order_pdf(), "order.pdf").json()
    assert order["document"]["kind"] == "order" and order["fir"] is None
    draft = upload(sample_draft_docx(), "mine.docx").json()
    assert draft["document"]["kind"] == "draft" and len(draft["paragraphs"]) == len(SAMPLE_DRAFT)
    assert upload(sample_fir_pdf(), "f.pdf", "fir").json()["fir"] is not None  # old behaviour


def test_sample_documents_are_served():
    assert client.get("/sample-draft.docx").content[:2] == b"PK"
    assert client.get("/sample-order.pdf").content[:4] == b"%PDF"


# ---------------------------------------------------------------- checking a draft (no AI)

def test_check_with_fir_finds_the_planted_mistakes():
    d = check_draft(DRAFT_PARAS, DOC, FIR, offences="BNS", procedure="BNSS")
    assert (d.petition_type, d.provision) == ("regular", "Section 483 BNSS")
    status = {(c.citation.act, c.citation.section): c.status for c in d.citations}
    assert status[("BNS", "999")] == "not_found" and status[("IPC", "420")] == "wrong_code"
    assert status[("BNSS", "483")] == "ok"
    notes = [(d.paragraphs[n.paragraph].text[:2], n.message) for n in d.notes]
    assert ("1.", "Check 3,00,000: not found in the FIR.") in notes
    # Section numbers, the paragraph numbers and this year are not figures to check.
    assert not any("999" in m or "483" in m or "2026" in m for _, m in notes)
    assert d.model == "your draft" and d.follow_ups


def test_check_without_fir_checks_sections_only():
    d = check_draft(DRAFT_PARAS, None, None)
    status = {(c.citation.act, c.citation.section): c.status for c in d.citations}
    assert status[("BNS", "999")] == "not_found" and status[("IPC", "420")] == "ok"
    assert d.notes == []


def test_provision_that_does_not_match_the_bail_asked_for():
    paras = [Para(style="body", text="Anticipatory bail is sought under Section 483 BNSS.")]
    d = check_draft(paras, None, None)
    assert d.notes[0].message.startswith("The draft asks for anticipatory bail but cites "
                                         "Section 483 BNSS")
    missing = check_draft([Para(style="body", text="Bail is sought.")], None, None)
    assert "could not find the bail provision" in missing.notes[0].message


def test_check_draft_api_takes_typed_text():
    r = client.post("/api/check-draft", json={"text": "Regular bail under Section 483 BNSS.\n\n"
                                                      "1. Section 999 BNS does not apply."})
    assert r.status_code == 200 and r.json()["citation_problems"] == 1
    assert client.post("/api/check-draft", json={"text": "   "}).status_code == 422


# ---------------------------------------------------------------- AI review of a draft

def test_review_checks_quotes_and_records_concerns():
    d = check_draft(DRAFT_PARAS, DOC, FIR, offences="BNS", procedure="BNSS")
    i1 = next(i for i, p in enumerate(d.paragraphs) if p.text.startswith("1."))
    i2 = next(i for i, p in enumerate(d.paragraphs) if p.text.startswith("2."))
    review = DraftReview(checks=[
        ParagraphCheck(paragraph=i1, quote="paid Rs. 2,00,000/- in cash as advance",
                       concern="The FIR says Rs. 2,00,000, not Rs. 3,00,000."),
        ParagraphCheck(paragraph=i2, quote="the accused confessed"),
        ParagraphCheck(paragraph=99, quote="x"),
    ], suggestions=["Add a ground on the six-week delay.", *[f"S{n}" for n in range(6)]])
    r = review_draft(d, DOC, FIR, FakeLLM(review))
    assert {s.number: s.evidence.found for s in r.draft.ground_sources} == {1: True, 2: False}
    assert r.draft.unverified_quotes == 1
    assert "AI review: The FIR says Rs. 2,00,000, not Rs. 3,00,000." in [
        n.message for n in r.draft.notes]
    assert len(r.suggestions) == 5 and r.suggestions[0] == "Add a ground on the six-week delay."


# ---------------------------------------------------------------- earlier orders

def test_order_reasons_are_checked_against_the_order():
    assert [r.evidence.found for r in ORDER.reasons] == [True, True, False]
    assert ORDER.unverified_quotes == 1 and ORDER.result == "rejected"


def test_high_court_petition_after_rejection():
    choices = Choices(clients=[1], custody="in_custody", earlier_application="yes",
                      court="high_court")
    parts = rule_parts(FIR, "BNSS", choices, ORDER)
    head = "\n".join(p.text for p in parts["head"])
    assert head.startswith("IN THE HIGH COURT FOR THE STATE OF TELANGANA AT HYDERABAD")
    assert "CRIMINAL PETITION No. [      ] of" in head
    assert "represented by its Public Prosecutor, High Court" in head
    assert "CRIMINAL PETITION FILED UNDER SECTION 483 OF THE BHARATIYA NAGARIK" in head
    assert parts["closing"][2] == (
        "The petitioner had earlier filed Crl.M.P. No. 456 of 2024 before the Principal "
        "District and Sessions Judge, Sample District, which was dismissed by order dated "
        "20.08.2024. A copy of that order is filed with this petition. No other bail petition "
        "is pending in respect of this crime.")
    assert parts["tail"][0].text == "Place: Hyderabad"


def test_sessions_court_stays_the_default():
    parts = rule_parts(FIR, "BNSS", Choices(clients=[1], custody="in_custody",
                                            earlier_application="none"))
    assert parts["head"][0].text.startswith("IN THE COURT OF THE HON'BLE PRINCIPAL DISTRICT")


def test_prompt_carries_order_reasons_own_draft_and_other_papers():
    choices = Choices(clients=[1], custody="in_custody", earlier_application="yes",
                      court="high_court")
    remand = ingest(make_pdf(["REMAND REPORT. The accused was arrested on 02.08.2024. " * 3]),
                    "remand.pdf", "remand_report")
    p = build_prompt(DOC, FIR, None, choices, "regular", "petitioner", "", ORDER, DRAFT_PARAS,
                     [remand])
    assert "before the High Court" in p
    assert "- Investigation at a crucial stage." in p and "Invented." not in p
    assert "The advocate's own draft, to restructure" in p and "Section 999 of the BNS" in p
    assert "Remand report added by the advocate (remand.pdf)" in p


def test_draft_with_order_adds_the_certified_copy_to_the_checklist():
    choices = Choices(clients=[1], custody="in_custody", earlier_application="yes",
                      court="high_court")
    analysis = analyse_case(DOC, FIR, FakeLLM(CANNED))
    d = draft_petition(DOC, FIR, analysis, choices, "BNSS", FakeLLM(CANNED_BODY),
                       offences="BNS", order=ORDER)
    assert "Certified copy of the earlier bail order" in d.checklist
    assert any("High Court" in c for c in d.checklist)


def test_read_order_api():
    body = upload(sample_order_pdf(), "order.pdf").json()
    app.dependency_overrides[get_llm] = lambda: FakeLLM(READING)
    try:
        r = client.post("/api/read-order", json={"document": body["document"]})
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 200 and r.json()["case_number"] == "Crl.M.P. No. 456 of 2024"


# ---------------------------------------------------------------- chat edits without an FIR

def test_revise_a_draft_brought_without_an_fir():
    d = check_draft(DRAFT_PARAS, None, None)
    i = next(i for i, p in enumerate(d.paragraphs) if p.text.startswith("2."))
    plan = RevisionPlan(reply="Done.", changes=[Change(action="replace", paragraph=i,
                                                       text="The dispute is civil.")])
    r = revise_draft(None, None, d, "shorten ground 2", FakeLLM(plan))
    assert r.draft.paragraphs[i].text == "2. The dispute is civil."
    r2 = client.post("/api/revise", json={"draft": d.model_dump(), "request": "x"})
    assert r2.status_code in (200, 502, 503)  # reaches the AI step; no FIR needed
