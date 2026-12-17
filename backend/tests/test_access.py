import json
from datetime import date

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from nyaya.api.access import Access, get_access
from nyaya.api.app import app, get_llm
from nyaya.devtools.sample_analysis import CANNED
from nyaya.llm.fake import FakeLLM

client = TestClient(app)


@pytest.fixture
def pilot():
    """Two invite codes, two AI calls a day."""
    acc = Access(codes={"code-one": "adv1", "code-two": "adv2"}, daily_limit=2)
    app.dependency_overrides[get_access] = lambda: acc
    app.dependency_overrides[get_llm] = lambda: FakeLLM(CANNED)
    yield acc
    app.dependency_overrides.clear()


def ingest(code=None):
    pdf = client.get("/sample-fir.pdf").content
    headers = {"X-Nyaya-Code": code} if code else {}
    return client.post("/api/ingest", files={"file": ("f.pdf", pdf, "application/pdf")},
                       headers=headers)


def test_codes_from_env(monkeypatch):
    monkeypatch.setenv("NYAYA_INVITE_CODES", " adv1:abc , xyz ,")
    monkeypatch.setenv("NYAYA_DAILY_AI_LIMIT", "5")
    a = Access.from_env()
    assert a.codes == {"abc": "adv1", "xyz": "tester2"}
    assert a.daily_limit == 5 and not a.open


def test_open_without_codes(monkeypatch):
    monkeypatch.delenv("NYAYA_INVITE_CODES", raising=False)
    a = Access.from_env()
    assert a.open and a.who(None) == "local"


def test_wrong_code_refused():
    a = Access(codes={"abc": "adv1"}, daily_limit=1)
    assert a.who("abc") == "adv1"
    for bad in (None, "", "abd", "abc "):
        with pytest.raises(HTTPException) as e:
            a.who(bad)
        assert e.value.status_code == 401


def test_daily_limit_per_tester_and_day():
    a = Access(codes={"abc": "adv1", "def": "adv2"}, daily_limit=2)
    d = date(2026, 12, 18)
    assert a.spend("adv1", d) == 1
    assert a.spend("adv1", d) == 0
    with pytest.raises(HTTPException) as e:
        a.spend("adv1", d)
    assert e.value.status_code == 429
    assert a.spend("adv2", d) == 1  # other tester unaffected
    assert a.spend("adv1", date(2026, 12, 19)) == 1  # resets the next day


def test_api_needs_code(pilot):
    assert ingest().status_code == 401
    assert ingest("nope").status_code == 401
    assert ingest("code-one").status_code == 200
    assert client.get("/api/access").json() == {"required": True, "ok": False, "daily_limit": 2}
    assert client.get("/api/access", headers={"X-Nyaya-Code": "code-two"}).json()["ok"] is True
    # Public pages stay public.
    for path in ("/", "/privacy", "/healthz", "/sample-fir.pdf", "/api/ai-status"):
        assert client.get(path).status_code == 200


def test_ai_calls_limited(pilot):
    body = ingest("code-one").json()
    req = {"document": body["document"], "fir": body["fir"]}
    h = {"X-Nyaya-Code": "code-one"}
    assert client.post("/api/analyse", json=req, headers=h).status_code == 200
    assert client.post("/api/analyse", json=req, headers=h).status_code == 200
    r = client.post("/api/analyse", json=req, headers=h)
    assert r.status_code == 429 and r.json()["detail"]["code"] == "daily_limit"
    assert client.post("/api/analyse", json=req,
                       headers={"X-Nyaya-Code": "code-two"}).status_code == 200


def test_feedback_and_events_hold_no_case_content(pilot, tmp_path, monkeypatch):
    log = tmp_path / "events.jsonl"
    monkeypatch.setenv("NYAYA_FEEDBACK_FILE", str(log))
    h = {"X-Nyaya-Code": "code-two"}
    body = ingest("code-two").json()
    client.post("/api/analyse", json={"document": body["document"], "fir": body["fir"]}, headers=h)
    r = client.post("/api/feedback", headers=h, json={
        "useful": "partly", "minutes_saved": 40, "changed": "Grounds 3 and 4 were too long.",
        "petition_type": "regular", "grounds": 6, "unverified": 0, "blanks_left": 2,
        "paragraphs_changed": 3})
    assert r.status_code == 200
    lines = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
    assert [x["event"] for x in lines] == ["ingest", "analysis", "feedback"]
    assert all(x["tester"] == "adv2" for x in lines)
    assert lines[2]["useful"] == "partly" and lines[2]["minutes_saved"] == 40
    text = log.read_text(encoding="utf-8")
    for case_word in ("Testperson", "Synthetic Nagar", "0123/2024", "2,00,000", "code-two"):
        assert case_word not in text


def test_feedback_needs_code_and_valid_rating(pilot):
    assert client.post("/api/feedback", json={"useful": "yes"}).status_code == 401
    r = client.post("/api/feedback", json={"useful": "great"},
                    headers={"X-Nyaya-Code": "code-one"})
    assert r.status_code == 422


def test_security_headers_and_privacy_page():
    r = client.get("/privacy")
    assert "POCSO" in r.text and "not saved on our server" in r.text
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert client.get("/docs").status_code == 404  # API docs off in the pilot
