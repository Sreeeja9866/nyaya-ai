from fastapi.testclient import TestClient

from nyaya.api.app import app
from nyaya.devtools.simple_pdf import make_pdf

client = TestClient(app)


def test_index_page():
    r = client.get("/")
    assert r.status_code == 200 and "Nyaya AI" in r.text


def test_sample_fir_round_trip():
    pdf = client.get("/sample-fir.pdf").content
    r = client.post("/api/ingest", files={"file": ("fir.pdf", pdf, "application/pdf")})
    assert r.status_code == 200
    body = r.json()
    assert len(body["pages"]) == 2
    assert "0123/2024" in body["pages"][0]["text"]


def test_scanned_rejected_with_code():
    r = client.post(
        "/api/ingest", files={"file": ("s.pdf", make_pdf([""]), "application/pdf")}
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "scanned"


def test_layout_mode_reads_the_same_content():
    pdf = client.get("/sample-fir.pdf").content
    r = client.post(
        "/api/ingest",
        files={"file": ("fir.pdf", pdf, "application/pdf")},
        data={"layout": "true"},
    )
    assert r.status_code == 200
    assert "0123/2024" in r.json()["pages"][0]["text"]


def test_kind_is_passed_through():
    pdf = client.get("/sample-fir.pdf").content
    r = client.post(
        "/api/ingest",
        files={"file": ("r.pdf", pdf, "application/pdf")},
        data={"kind": "remand_report"},
    )
    assert r.json()["kind"] == "remand_report"
