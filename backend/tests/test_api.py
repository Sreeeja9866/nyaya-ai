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


def test_remand_report_is_not_parsed_as_fir():
    body = post(sample(), kind="remand_report").json()
    assert body["document"]["kind"] == "remand_report" and body["fir"] is None
