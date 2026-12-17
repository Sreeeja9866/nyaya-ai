from fastapi.testclient import TestClient

from nyaya.api.app import app
from nyaya.devtools.simple_pdf import make_pdf

client = TestClient(app)


def post(pdf: bytes, **data):
    return client.post("/api/ingest", files={"file": ("f.pdf", pdf, "application/pdf")},
                       data=data)


def sample() -> bytes:
    return client.get("/sample-fir.pdf").content


def test_index_page():
    r = client.get("/")
    assert r.status_code == 200 and "Nyaya AI" in r.text


def test_sample_fir_round_trip_with_summary_and_law():
    r = post(sample())
    assert r.status_code == 200
    body = r.json()
    assert body["document"]["page_count"] == 4
    assert body["fir"]["fir_number"]["value"] == "0123/2024"
    law = body["law"]
    # Offence June 2024, FIR August 2024, FIR cites BNS: pre-select BNS, lawyer confirms.
    assert law["offences"] is None and law["suggested_offences"] == "BNS"
    assert law["procedure"] == "BNSS"
    assert law["regular_bail"] == "BNSS 480 / 483"
    assert len(law["questions"]) == 1


def test_plain_document_has_no_summary():
    body = post(make_pdf(["An ordinary typed letter with enough words to read. " * 4])).json()
    assert body["fir"] is None and body["law"] is None


def test_scanned_rejected_with_code():
    r = post(make_pdf([""]))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "scanned"


def test_layout_mode_reads_the_same_content():
    r = post(sample(), layout="true")
    assert r.status_code == 200
    assert "0123/2024" in r.json()["document"]["pages"][0]["text"]


def test_analyse_with_fake_llm():
    from nyaya.api.app import get_llm
    from nyaya.devtools.sample_analysis import CANNED
    from nyaya.llm.fake import FakeLLM

    body = post(sample()).json()
    app.dependency_overrides[get_llm] = lambda: FakeLLM(CANNED)
    try:
        r = client.post("/api/analyse", json={"document": body["document"], "fir": body["fir"]})
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 200
    out = r.json()
    assert out["unverified_quotes"] == 1
    assert out["observations"][0]["evidence"]["page"] == 3


def test_analyse_not_configured_returns_setup_help():
    from nyaya.api.app import get_llm
    from nyaya.llm import LLMNotConfigured
    from nyaya.llm.fake import FakeLLM

    body = post(sample()).json()
    app.dependency_overrides[get_llm] = lambda: FakeLLM(LLMNotConfigured("set it up"))
    try:
        r = client.post("/api/analyse", json={"document": body["document"], "fir": body["fir"]})
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 503 and r.json()["detail"]["code"] == "not_configured"


def test_draft_and_export():
    from nyaya.api.app import get_llm
    from nyaya.devtools.sample_analysis import CANNED_BODY
    from nyaya.llm.fake import FakeLLM

    body = post(sample()).json()
    app.dependency_overrides[get_llm] = lambda: FakeLLM(CANNED_BODY)
    try:
        r = client.post("/api/draft", json={
            "document": body["document"], "fir": body["fir"], "procedure": "BNSS",
            "choices": {"clients": [2], "custody": "not_arrested", "earlier_application": "none"},
        })
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 200
    d = r.json()
    assert d["petition_type"] == "anticipatory" and d["provision"] == "Section 482 BNSS"
    x = client.post("/api/export-docx", json={"paragraphs": d["paragraphs"],
                                              "filename": "FIR 0123/2024 draft"})
    assert x.status_code == 200
    assert x.headers["content-disposition"] == 'attachment; filename="FIR-0123-2024-draft.docx"'
    assert x.content[:2] == b"PK"  # a .docx is a zip


def test_draft_needs_standard_form():
    body = post(make_pdf(["An ordinary typed letter with enough words to read. " * 4])).json()
    r = client.post("/api/draft", json={
        "document": body["document"],
        "choices": {"clients": [1], "custody": "in_custody", "earlier_application": "none"}})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "no_form"


def test_ai_status():
    r = client.get("/api/ai-status").json()
    assert r["model"] == "claude-opus-5-5" and isinstance(r["configured"], bool)


def test_remand_report_is_not_parsed_as_fir():
    body = post(sample(), kind="remand_report").json()
    assert body["document"]["kind"] == "remand_report" and body["fir"] is None
