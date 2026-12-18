"""My cases (ADR 0008): encrypted, per lawyer, kept for 30 days, off unless configured."""
import base64
import secrets
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from nyaya.api.access import Access, get_access
from nyaya.api.app import app, get_cases
from nyaya.storage.cases import CasesError, CaseStore, DirBlobs

STATE = {"versions": [{"paragraphs": [{"style": "body", "text": "1. Rs. 2,00,000 was paid."}]}],
         "facts": {"court": "sessions"}}
NOW = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)


@pytest.fixture
def store(tmp_path):
    return CaseStore(DirBlobs(tmp_path), secrets.token_bytes(32))


def test_save_list_open_delete(store):
    store.save("adv1", "case-0001", "FIR 0123/2024, Synthetic Nagar PS", STATE,
               petition_type="regular", court="sessions", versions=1, now=NOW)
    [meta] = store.list("adv1", NOW)
    assert meta.title == "FIR 0123/2024, Synthetic Nagar PS" and meta.versions == 1
    assert meta.expires == NOW + timedelta(days=30)
    assert store.load("adv1", "case-0001", NOW)[1] == STATE
    store.delete("adv1", "case-0001")
    assert store.list("adv1", NOW) == [] and store.load("adv1", "case-0001", NOW) is None


def test_nothing_readable_is_stored(store, tmp_path):
    store.save("adv1", "case-0001", "FIR 0123/2024, Synthetic Nagar PS", STATE, now=NOW)
    files = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert len(files) == 2
    for p in files:
        raw = p.read_bytes()
        assert b"2,00,000" not in raw and b"Synthetic" not in raw and b"adv1" not in raw
        assert "adv1" not in str(p) and "Synthetic" not in str(p)


def test_one_lawyer_cannot_see_anothers_cases(store, tmp_path):
    store.save("adv1", "case-0001", "Mine", STATE, now=NOW)
    assert store.list("adv2", NOW) == [] and store.load("adv2", "case-0001", NOW) is None
    # even a file moved into another lawyer's folder does not open
    src = next(tmp_path.rglob("case-0001.case"))
    store.save("adv2", "case-0002", "Theirs", {"x": 1}, now=NOW)
    dst = next(tmp_path.rglob("case-0002.case"))
    dst.write_bytes(src.read_bytes())
    with pytest.raises(CasesError, match="cannot be read"):
        store.load("adv2", "case-0002", NOW)


def test_tampered_case_is_refused(store, tmp_path):
    store.save("adv1", "case-0001", "Mine", STATE, now=NOW)
    p = next(tmp_path.rglob("case-0001.case"))
    data = bytearray(p.read_bytes())
    data[-1] ^= 1
    p.write_bytes(bytes(data))
    with pytest.raises(CasesError):
        store.load("adv1", "case-0001", NOW)


def test_cases_expire_after_30_days_and_are_deleted(store, tmp_path):
    store.save("adv1", "case-0001", "Old", STATE, now=NOW)
    later = NOW + timedelta(days=30, minutes=1)
    assert store.list("adv1", later) == []
    assert not list(tmp_path.rglob("case-0001.*"))


def test_saving_again_extends_the_case(store):
    store.save("adv1", "case-0001", "Mine", STATE, now=NOW)
    store.save("adv1", "case-0001", "Mine", STATE, now=NOW + timedelta(days=20))
    assert store.list("adv1", NOW + timedelta(days=40))[0].title == "Mine"


def test_limits(store, monkeypatch):
    with pytest.raises(CasesError, match="Not a case id"):
        store.save("adv1", "../../etc", "x", {}, now=NOW)
    monkeypatch.setattr("nyaya.storage.cases.MAX_CASES", 2)
    store.save("adv1", "case-0001", "a", {}, now=NOW)
    store.save("adv1", "case-0002", "b", {}, now=NOW)
    store.save("adv1", "case-0002", "b again", {}, now=NOW)  # updating is fine
    with pytest.raises(CasesError, match="Delete some"):
        store.save("adv1", "case-0003", "c", {}, now=NOW)
    monkeypatch.setattr("nyaya.storage.cases.MAX_STATE_BYTES", 10)
    with pytest.raises(CasesError, match="too large"):
        store.save("adv1", "case-0001", "a", {"big": "x" * 20}, now=NOW)


def test_configured_only_with_a_key_and_a_place(monkeypatch, tmp_path):
    for k in ("NYAYA_CASES_KEY", "NYAYA_CASES_BUCKET", "NYAYA_CASES_DIR"):
        monkeypatch.delenv(k, raising=False)
    assert CaseStore.from_env() is None
    monkeypatch.setenv("NYAYA_CASES_DIR", str(tmp_path))
    assert CaseStore.from_env() is None  # no key
    monkeypatch.setenv("NYAYA_CASES_KEY", base64.b64encode(b"short").decode())
    with pytest.raises(ValueError):
        CaseStore.from_env()
    monkeypatch.setenv("NYAYA_CASES_KEY", base64.b64encode(secrets.token_bytes(32)).decode())
    monkeypatch.setenv("NYAYA_CASES_DAYS", "14")
    s = CaseStore.from_env()
    assert isinstance(s.blobs, DirBlobs) and s.days == 14


# ---------------------------------------------------------------- the API

@pytest.fixture
def client(store):
    app.dependency_overrides[get_cases] = lambda: store
    app.dependency_overrides[get_access] = lambda: Access(codes={"c1": "adv1", "c2": "adv2"},
                                                          daily_limit=5)
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_api_round_trip_per_lawyer(client):
    h1, h2 = {"X-Nyaya-Code": "c1"}, {"X-Nyaya-Code": "c2"}
    assert client.get("/api/cases/config").json() == {"enabled": True, "days": 30}
    body = {"title": "FIR 0123/2024", "petition_type": "regular", "court": "sessions",
            "versions": 2, "state": STATE}
    r = client.put("/api/cases/case-0001", json=body, headers=h1)
    assert r.status_code == 200 and r.json()["versions"] == 2
    assert [c["id"] for c in client.get("/api/cases", headers=h1).json()] == ["case-0001"]
    assert client.get("/api/cases", headers=h2).json() == []
    assert client.get("/api/cases/case-0001", headers=h2).status_code == 404
    assert client.get("/api/cases/case-0001", headers=h1).json()["state"] == STATE
    assert client.get("/api/cases", headers={}).status_code == 401
    assert client.put("/api/cases/BAD!", json=body, headers=h1).status_code == 400
    assert client.delete("/api/cases/case-0001", headers=h1).json() == {"ok": True}
    assert client.get("/api/cases", headers=h1).json() == []


def test_api_when_cases_are_off():
    app.dependency_overrides[get_cases] = lambda: None
    try:
        c = TestClient(app)
        assert c.get("/api/cases/config").json() == {"enabled": False, "days": None}
        r = c.get("/api/cases")
        assert r.status_code == 404 and r.json()["detail"]["code"] == "cases_off"
    finally:
        app.dependency_overrides.clear()
