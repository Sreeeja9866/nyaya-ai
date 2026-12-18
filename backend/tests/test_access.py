import json
from datetime import date

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from google.api_core.exceptions import NotFound, PreconditionFailed

from nyaya.api.access import Access, GcsCounter, MemoryCounter, get_access, today_ist
from nyaya.api.app import app, get_llm
from nyaya.devtools.sample_analysis import CANNED
from nyaya.llm import LLMError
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


# ---------------------------------------------------------------- durable counter, refunds



class _Blob:
    def __init__(self, store, name):
        self.store, self.name, self.generation = store, name, None

    def reload(self):
        if self.name not in self.store.objects:
            raise NotFound(self.name)
        self.generation = self.store.objects[self.name][1]

    def download_as_bytes(self, if_generation_match=None):
        data, gen = self.store.objects[self.name]
        if if_generation_match is not None and gen != if_generation_match:
            raise PreconditionFailed(self.name)
        return data

    def upload_from_string(self, text, content_type=None, if_generation_match=None):
        self.store.before_write(self.name)
        current = self.store.objects.get(self.name, (None, 0))[1]
        if if_generation_match is not None and current != if_generation_match:
            raise PreconditionFailed(self.name)
        self.store.objects[self.name] = (text.encode(), current + 1)


class FakeBucket:
    """Enough of a GCS bucket for the counter: objects with generations and preconditions."""

    def __init__(self):
        self.objects: dict[str, tuple[bytes, int]] = {}
        self.interleave = []  # writes another instance makes just before ours

    def blob(self, name):
        return _Blob(self, name)

    def before_write(self, name):
        while self.interleave:
            self.interleave.pop()()


def test_gcs_counter_counts_limits_and_gives_back():
    c, d = GcsCounter(FakeBucket()), date(2026, 12, 18)
    assert [c.take("adv1", d, 2), c.take("adv1", d, 2), c.take("adv1", d, 2)] == [1, 2, None]
    c.give_back("adv1", d)
    assert c.take("adv1", d, 2) == 2
    assert c.take("adv2", d, 2) == 1  # per tester
    assert c.bucket.objects["usage/2026-12-18/adv1"][0] == b"2"


def test_gcs_counter_never_loses_a_count_when_two_instances_write_at_once():
    bucket, d = FakeBucket(), date(2026, 12, 18)
    mine, other = GcsCounter(bucket), GcsCounter(bucket)
    mine.take("adv1", d, 10)
    bucket.interleave.append(lambda: other.take("adv1", d, 10))  # lands between read and write
    assert mine.take("adv1", d, 10) == 3  # retried after the conflict, not 2
    assert bucket.objects["usage/2026-12-18/adv1"][0] == b"3"


def test_give_back_never_goes_below_zero():
    for c in (MemoryCounter(), GcsCounter(FakeBucket())):
        d = date(2026, 12, 18)
        c.give_back("adv1", d)
        assert c.take("adv1", d, 1) == 1


def test_storage_failure_allows_the_call_and_logs(tmp_path, monkeypatch):
    log = tmp_path / "events.jsonl"
    monkeypatch.setenv("NYAYA_FEEDBACK_FILE", str(log))

    class Broken:
        def take(self, *a):
            raise OSError("bucket unreachable")

        def give_back(self, *a):
            raise OSError("bucket unreachable")

    a = Access(codes={"abc": "adv1"}, daily_limit=2, counter=Broken())
    assert a.spend("adv1") == 2
    a.refund("adv1")
    events = [json.loads(x)["event"] for x in log.read_text().splitlines()]
    assert events == ["usage_counter_error", "usage_counter_error"]


def test_failed_ai_call_is_given_back(pilot):
    class Failing:
        name, usage = "fake", []

        def structured(self, **_):
            raise LLMError("The AI service is busy. Please try again in a minute.")

    app.dependency_overrides[get_llm] = lambda: Failing()
    body = ingest("code-one").json()
    req, h = {"document": body["document"], "fir": body["fir"]}, {"X-Nyaya-Code": "code-one"}
    for _ in range(3):  # more failures than the limit of 2: none of them is charged
        assert client.post("/api/analyse", json=req, headers=h).status_code == 502
    app.dependency_overrides[get_llm] = lambda: FakeLLM(CANNED)
    assert client.post("/api/analyse", json=req, headers=h).status_code == 200
    assert client.post("/api/analyse", json=req, headers=h).status_code == 200
    assert client.post("/api/analyse", json=req, headers=h).status_code == 429


def test_day_is_the_indian_day():
    from datetime import datetime, timedelta, timezone

    ist = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    assert today_ist() == ist


def test_every_record_of_a_request_carries_its_id(pilot, tmp_path, monkeypatch):
    log = tmp_path / "events.jsonl"
    monkeypatch.setenv("NYAYA_FEEDBACK_FILE", str(log))
    pdf = client.get("/sample-fir.pdf").content
    r = client.post("/api/ingest", files={"file": ("f.pdf", pdf, "application/pdf")},
                    headers={"X-Nyaya-Code": "code-one", "X-Request-ID": "page-1234abcd"})
    assert r.headers["x-request-id"] == "page-1234abcd"
    auto = client.get("/privacy").headers["x-request-id"]
    assert len(auto) == 16 and auto != "page-1234abcd"
    bad = client.get("/privacy", headers={"X-Request-ID": "x\"; drop"}).headers["x-request-id"]
    assert bad != "x\"; drop"
    rec = json.loads(log.read_text().splitlines()[0])
    assert rec["event"] == "ingest" and rec["request_id"] == "page-1234abcd"
