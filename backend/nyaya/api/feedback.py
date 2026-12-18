"""Pilot feedback and usage events (#34), with no case content (ADR 0004).

Each record is one JSON line on stdout, which the host keeps in its logs (Cloud Run:
Logs Explorer, filter jsonPayload.event="feedback"). If NYAYA_FEEDBACK_FILE is set, lines
are also appended there. Records hold ratings, counts, timings and the tester's label only:
never FIR text, names or draft text. The free-text comment is written by the lawyer, who is
asked not to include case details.
"""
from __future__ import annotations

import json
import logging
import os
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

_log = logging.getLogger("nyaya.events")
if not _log.handlers:
    _h = logging.StreamHandler(sys.stdout)
    _h.setFormatter(logging.Formatter("%(message)s"))
    _log.addHandler(_h)
    _log.setLevel(logging.INFO)
    _log.propagate = False


# Set per request by the API middleware; every record carries it, so one lawyer's report
# ("the draft at 3:40 failed") can be traced through ingest, analysis, draft and export.
request_id: ContextVar[str | None] = ContextVar("request_id", default=None)


class Feedback(BaseModel):
    useful: Literal["yes", "partly", "no"]
    minutes_saved: int | None = Field(default=None, ge=0, le=600)
    changed: str = Field(default="", max_length=1500)
    petition_type: Literal["regular", "anticipatory"] | None = None
    grounds: int | None = Field(default=None, ge=0, le=50)
    unverified: int | None = Field(default=None, ge=0, le=50)
    blanks_left: int | None = Field(default=None, ge=0, le=500)
    paragraphs_changed: int | None = Field(default=None, ge=0, le=500)
    revisions: int | None = Field(default=None, ge=0, le=100)  # follow-ups asked in chat


def record(event: str, tester: str, **data: object) -> dict:
    """Write one content-free record. Returns it (for tests)."""
    line = {"event": event, "tester": tester,
            "at": datetime.now(UTC).isoformat(timespec="seconds"), **data}
    if (rid := request_id.get()) is not None:
        line.setdefault("request_id", rid)
    text = json.dumps(line, ensure_ascii=False)
    _log.info(text)
    path = os.environ.get("NYAYA_FEEDBACK_FILE")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    return line
