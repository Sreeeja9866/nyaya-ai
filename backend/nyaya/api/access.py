"""Pilot access: invite codes and a daily limit on AI calls per tester (#32).

Configured by environment, so nothing secret is in the repo:

    NYAYA_INVITE_CODES   comma-separated "label:code" pairs, e.g. "adv1:k3x9...,adv2:p7q2..."
                         Unset means open access (local development).
    NYAYA_DAILY_AI_LIMIT AI calls per tester per day (analysis and draft each count one).
                         Default 40, about 20 FIRs.

The counter is in memory, so the pilot runs as a single instance (see docs/deploy.md).
Codes are compared in constant time and never logged; only the label is used elsewhere.
"""
from __future__ import annotations

import hmac
import os
import threading
from dataclasses import dataclass, field
from datetime import date
from typing import Annotated

from fastapi import Depends, Header, HTTPException

HEADER = "X-Nyaya-Code"


@dataclass
class Access:
    codes: dict[str, str]  # code -> label
    daily_limit: int
    _used: dict[tuple[str, date], int] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @classmethod
    def from_env(cls) -> Access:
        codes = {}
        for item in os.environ.get("NYAYA_INVITE_CODES", "").split(","):
            label, sep, code = item.strip().partition(":")
            if not sep:
                label, code = f"tester{len(codes) + 1}", label
            if code.strip():
                codes[code.strip()] = label.strip()
        return cls(codes=codes, daily_limit=int(os.environ.get("NYAYA_DAILY_AI_LIMIT", "40")))

    @property
    def open(self) -> bool:
        return not self.codes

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
        key = (label, today or date.today())
        with self._lock:
            used = self._used.get(key, 0)
            if used >= self.daily_limit:
                raise HTTPException(429, {"code": "daily_limit", "message":
                    f"You have used today's {self.daily_limit} AI runs. They reset tomorrow."})
            self._used[key] = used + 1
            return self.daily_limit - used - 1


ACCESS = Access.from_env()


def get_access() -> Access:
    return ACCESS


def tester(access: Annotated[Access, Depends(get_access)],
           x_nyaya_code: Annotated[str | None, Header()] = None) -> str:
    """Route dependency: the tester's label (401 without a valid code)."""
    return access.who(x_nyaya_code)


def ai_call(access: Annotated[Access, Depends(get_access)],
            label: Annotated[str, Depends(tester)]) -> str:
    """Route dependency for AI routes: checks the code and counts one call."""
    access.spend(label)
    return label
