"""My cases (ADR 0008): each lawyer's saved cases, encrypted, kept for 30 days.

A lawyer who turns on "My cases" can reopen a case later, on any device, with their invite
code. Off by default for each lawyer, and off for the whole service unless configured:

    NYAYA_CASES_KEY     32 random bytes, base64 (from a secret store, never the repo).
    NYAYA_CASES_BUCKET  Google Cloud Storage bucket, e.g. "nyaya-pilot-cases" (production), or
    NYAYA_CASES_DIR     a local folder (development).
    NYAYA_CASES_DAYS    days a case is kept after it was last saved (default 30).

Every case is encrypted here with AES-256-GCM before it is stored, with the owner and case id
bound in as associated data, so one lawyer's file cannot be read as another's even if moved.
Object names carry a keyed hash of the owner, never the label or anything from the case.
A case not saved for NYAYA_CASES_DAYS is not returned and is deleted when next seen; the
bucket's lifecycle rule deletes it in any case (docs/deploy.md).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import BaseModel, Field

CASE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{7,39}$")
MAX_STATE_BYTES = 8 * 1024 * 1024
MAX_CASES = 60


class CasesError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


class CaseMeta(BaseModel):
    id: str
    title: str = Field(max_length=200)
    petition_type: str | None = None
    court: str | None = None
    versions: int = 0
    saved: datetime  # set by the server
    expires: datetime


# ---------------------------------------------------------------- where the bytes go

class Blobs(Protocol):
    def put(self, name: str, data: bytes) -> None: ...
    def get(self, name: str) -> bytes | None: ...
    def names(self, prefix: str) -> list[str]: ...
    def delete(self, name: str) -> None: ...


class DirBlobs:
    """A local folder, for development and tests."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def _path(self, name: str) -> Path:
        return self.root / name

    def put(self, name: str, data: bytes) -> None:
        p = self._path(name)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(p)

    def get(self, name: str) -> bytes | None:
        p = self._path(name)
        return p.read_bytes() if p.exists() else None

    def names(self, prefix: str) -> list[str]:
        folder = self._path(prefix)
        return sorted(f"{prefix}{p.name}" for p in folder.glob("*")) if folder.is_dir() else []

    def delete(self, name: str) -> None:
        self._path(name).unlink(missing_ok=True)


class GcsBlobs:
    """A Google Cloud Storage bucket. Credentials come from the Cloud Run service account."""

    def __init__(self, bucket: str):
        from google.cloud import storage  # only needed in production

        self.bucket = storage.Client().bucket(bucket)

    def put(self, name: str, data: bytes) -> None:
        self.bucket.blob(name).upload_from_string(data, content_type="application/octet-stream")

    def get(self, name: str) -> bytes | None:
        from google.api_core.exceptions import NotFound

        try:
            return self.bucket.blob(name).download_as_bytes()
        except NotFound:
            return None

    def names(self, prefix: str) -> list[str]:
        return [b.name for b in self.bucket.client.list_blobs(self.bucket, prefix=prefix)]

    def delete(self, name: str) -> None:
        from google.api_core.exceptions import NotFound

        try:
            self.bucket.blob(name).delete()
        except NotFound:
            pass


# ---------------------------------------------------------------- the store

@dataclass
class CaseStore:
    blobs: Blobs
    key: bytes
    days: int = 30

    @classmethod
    def from_env(cls) -> CaseStore | None:
        key = os.environ.get("NYAYA_CASES_KEY", "").strip()
        bucket = os.environ.get("NYAYA_CASES_BUCKET", "").strip()
        folder = os.environ.get("NYAYA_CASES_DIR", "").strip()
        if not key or not (bucket or folder):
            return None
        raw = base64.b64decode(key)
        if len(raw) != 32:
            raise ValueError("NYAYA_CASES_KEY must be 32 bytes, base64-encoded")
        blobs: Blobs = GcsBlobs(bucket) if bucket else DirBlobs(Path(folder))
        return cls(blobs=blobs, key=raw, days=int(os.environ.get("NYAYA_CASES_DAYS", "30")))

    # names and encryption

    def _owner(self, owner: str) -> str:
        return hmac.new(self.key, f"owner:{owner}".encode(), hashlib.sha256).hexdigest()[:32]

    def _name(self, owner: str, case_id: str, part: str) -> str:
        return f"cases/{self._owner(owner)}/{case_id}.{part}"

    def _seal(self, owner: str, case_id: str, part: str, obj: object) -> bytes:
        nonce = secrets.token_bytes(12)
        aad = f"{owner}|{case_id}|{part}".encode()
        return b"N1" + nonce + AESGCM(self.key).encrypt(nonce, json.dumps(obj).encode(), aad)

    def _open(self, owner: str, case_id: str, part: str, data: bytes) -> object:
        if data[:2] != b"N1":
            raise CasesError("unreadable", "This saved case cannot be read.", 500)
        aad = f"{owner}|{case_id}|{part}".encode()
        try:
            return json.loads(AESGCM(self.key).decrypt(data[2:14], data[14:], aad))
        except InvalidTag as e:
            raise CasesError("unreadable", "This saved case cannot be read.", 500) from e

    @staticmethod
    def _check_id(case_id: str) -> None:
        if not CASE_ID.match(case_id):
            raise CasesError("bad_id", "Not a case id.")

    # operations

    def save(self, owner: str, case_id: str, title: str, state: dict,
             petition_type: str | None = None, court: str | None = None,
             versions: int = 0, now: datetime | None = None) -> CaseMeta:
        self._check_id(case_id)
        body = json.dumps(state)
        if len(body.encode()) > MAX_STATE_BYTES:
            raise CasesError("too_large", "This case is too large to save. Remove some of the "
                                          "added papers and try again.", 413)
        existing = {m.id for m in self.list(owner, now)}
        if case_id not in existing and len(existing) >= MAX_CASES:
            raise CasesError("too_many", f"You have {MAX_CASES} saved cases. Delete some in My "
                                         f"cases to save new ones.", 409)
        now = now or datetime.now(UTC)
        meta = CaseMeta(id=case_id, title=title.strip()[:200] or "Untitled case",
                        petition_type=petition_type, court=court, versions=versions, saved=now,
                        expires=now + timedelta(days=self.days))
        self.blobs.put(self._name(owner, case_id, "case"),
                       self._seal(owner, case_id, "case", state))
        self.blobs.put(self._name(owner, case_id, "meta"),
                       self._seal(owner, case_id, "meta", meta.model_dump(mode="json")))
        return meta

    def _meta(self, owner: str, case_id: str, now: datetime) -> CaseMeta | None:
        data = self.blobs.get(self._name(owner, case_id, "meta"))
        if data is None:
            return None
        meta = CaseMeta(**self._open(owner, case_id, "meta", data))
        if meta.expires <= now:
            self.delete(owner, case_id)
            return None
        return meta

    def list(self, owner: str, now: datetime | None = None) -> list[CaseMeta]:
        now = now or datetime.now(UTC)
        prefix = f"cases/{self._owner(owner)}/"
        ids = {n[len(prefix):].rsplit(".", 1)[0] for n in self.blobs.names(prefix)
               if n.endswith(".meta")}
        metas = [m for i in ids if CASE_ID.match(i) for m in [self._meta(owner, i, now)] if m]
        return sorted(metas, key=lambda m: m.saved, reverse=True)

    def load(self, owner: str, case_id: str,
             now: datetime | None = None) -> tuple[CaseMeta, dict] | None:
        self._check_id(case_id)
        meta = self._meta(owner, case_id, now or datetime.now(UTC))
        data = self.blobs.get(self._name(owner, case_id, "case")) if meta else None
        if meta is None or data is None:
            return None
        return meta, self._open(owner, case_id, "case", data)

    def delete(self, owner: str, case_id: str) -> None:
        self._check_id(case_id)
        for part in ("case", "meta"):
            self.blobs.delete(self._name(owner, case_id, part))
