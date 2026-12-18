"""Pilot access: invite codes and a daily limit on AI calls per tester (#32).

Configured by environment, so nothing secret is in the repo:

    NYAYA_INVITE_CODES   comma-separated "label:code" pairs, e.g. "adv1:k3x9...,adv2:p7q2..."
                         Unset means open access (local development).
    NYAYA_DAILY_AI_LIMIT AI calls per tester per day (analysis, draft, each chat change and
                         each order or draft review count one). Default 40.
    NYAYA_USAGE_BUCKET   Google Cloud Storage bucket for the daily counts. When set, the
                         counts survive restarts and are shared by every instance, so the
                         service can run more than one. Unset: counted in memory (one
                         instance, counts reset when the instance stops).

The day is the Indian day (IST), so the limit resets at midnight for the lawyers.
A call that fails (the AI errors, or the request is refused before the AI runs) is given
back, so a lawyer is never charged for a draft they did not get.

If the bucket cannot be reached, the call is allowed and the failure is logged: a storage
hiccup must not block a lawyer mid-draft. The Anthropic spend limit stays the hard cap.

Codes are compared in constant time and never logged; only the label is used elsewhere.
"""
from __future__ import annotations

import hmac
import os
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Protocol

from fastapi import Depends, Header, HTTPException

HEADER = "X-Nyaya-Code"
IST = timezone(timedelta(hours=5, minutes=30))  # India has no daylight saving


def today_ist() -> date:
    return datetime.now(IST).date()


class Counter(Protocol):
    """Daily counts per tester. `take` adds one unless the limit is reached."""

    def take(self, label: str, day: date, limit: int) -> int | None:
        """The new count, or None when `limit` was already reached (nothing added)."""
        ...

    def give_back(self, label: str, day: date) -> None: ...


@dataclass
class MemoryCounter:
    _used: dict[tuple[str, date], int] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def take(self, label: str, day: date, limit: int) -> int | None:
        with self._lock:
            used = self._used.get((label, day), 0)
            if used >= limit:
                return None
            self._used[(label, day)] = used + 1
            return used + 1

    def give_back(self, label: str, day: date) -> None:
        with self._lock:
            key = (label, day)
            if self._used.get(key, 0) > 0:
                self._used[key] -= 1


class GcsCounter:
    """One small object per tester per day, `usage/<day>/<label>`, holding the count.

    Updates use the object's generation as a precondition (compare-and-set), so two
    instances adding at the same moment cannot lose a count: the loser re-reads and retries.
    Old objects are removed by the bucket's lifecycle rule (docs/deploy.md).
    """

    ATTEMPTS = 8

    def __init__(self, bucket):
        self.bucket = bucket

    @classmethod
    def from_name(cls, name: str) -> GcsCounter:
        from google.cloud import storage

        return cls(storage.Client().bucket(name))

    @staticmethod
    def name(label: str, day: date) -> str:
        return f"usage/{day.isoformat()}/{label}"

    def _update(self, label: str, day: date, change) -> int | None:
        from google.api_core.exceptions import NotFound, PreconditionFailed

        blob = self.bucket.blob(self.name(label, day))
        for _ in range(self.ATTEMPTS):
            try:
                blob.reload()
                gen = blob.generation
                used = int(blob.download_as_bytes(if_generation_match=gen) or b"0")
            except NotFound:
                gen, used = 0, 0  # generation 0 = "only if it does not exist yet"
            except PreconditionFailed:
                continue  # changed between reload and download
            new = change(used)
            if new is None or new == used:
                return None if new is None else used
            try:
                blob.upload_from_string(str(new), content_type="text/plain",
                                        if_generation_match=gen)
                return new
            except PreconditionFailed:
                continue  # someone else wrote first; read again
        raise RuntimeError("usage counter busy")

    def take(self, label: str, day: date, limit: int) -> int | None:
        return self._update(label, day, lambda used: None if used >= limit else used + 1)

    def give_back(self, label: str, day: date) -> None:
        self._update(label, day, lambda used: max(used - 1, 0))


@dataclass
class Access:
    codes: dict[str, str]  # code -> label
    daily_limit: int
    counter: Counter = field(default_factory=MemoryCounter)

    @classmethod
    def from_env(cls) -> Access:
        codes = {}
        for item in os.environ.get("NYAYA_INVITE_CODES", "").split(","):
            label, sep, code = item.strip().partition(":")
            if not sep:
                label, code = f"tester{len(codes) + 1}", label
            if code.strip():
                codes[code.strip()] = label.strip()
        bucket = os.environ.get("NYAYA_USAGE_BUCKET", "").strip()
        counter = GcsCounter.from_name(bucket) if bucket else MemoryCounter()
        return cls(codes=codes, daily_limit=int(os.environ.get("NYAYA_DAILY_AI_LIMIT", "40")),
                   counter=counter)

    @property
    def open(self) -> bool:
        return not self.codes

    @property
    def shared(self) -> bool:
        """True when counts are shared across instances and restarts."""
        return isinstance(self.counter, GcsCounter)

    def who(self, code: str | None) -> str:
        """The tester's label, or 401 for a missing or wrong code."""
        if self.open:
            return "local"
        for known, label in self.codes.items():
            if code and hmac.compare_digest(code.encode(), known.encode()):
                return label
        raise HTTPException(401, {"code": "no_access",
                                  "message": "Enter your invite code to use Nyaya AI."})

    def spend(self, label: str, today: date | None = None) -> int:
        """Count one AI call; 429 when the day's limit is used up. Returns calls left."""
        if self.open:
            return self.daily_limit
        day = today or today_ist()
        try:
            used = self.counter.take(label, day, self.daily_limit)
        except Exception as e:  # noqa: BLE001 - storage down: allow, and log it
            _log_counter_error("take", label, e)
            return self.daily_limit
        if used is None:
            raise HTTPException(429, {"code": "daily_limit", "message":
                f"You have used today's {self.daily_limit} AI runs. They reset at midnight."})
        return self.daily_limit - used

    def refund(self, label: str, today: date | None = None) -> None:
        """Give back one call that did not produce a result."""
        if self.open:
            return
        try:
            self.counter.give_back(label, today or today_ist())
        except Exception as e:  # noqa: BLE001 - a lost refund must not fail the request
            _log_counter_error("give_back", label, e)


def _log_counter_error(op: str, label: str, e: Exception) -> None:
    from nyaya.api.feedback import record

    record("usage_counter_error", label, op=op, error=type(e).__name__)


ACCESS = Access.from_env()


def get_access() -> Access:
    return ACCESS


def tester(access: Annotated[Access, Depends(get_access)],
           x_nyaya_code: Annotated[str | None, Header()] = None) -> str:
    """Route dependency: the tester's label (401 without a valid code)."""
    return access.who(x_nyaya_code)


def ai_call(access: Annotated[Access, Depends(get_access)],
            label: Annotated[str, Depends(tester)]) -> Iterator[str]:
    """Route dependency for AI routes: checks the code and counts one call.

    If the route fails (an AI error, or a 4xx before the AI ran), the call is given back.
    """
    day = today_ist()
    access.spend(label, day)
    try:
        yield label
    except Exception:
        access.refund(label, day)
        raise
