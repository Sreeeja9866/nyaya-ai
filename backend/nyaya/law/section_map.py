"""Old <-> new section mapping, loaded from data/section_map.csv.

Row status:
  advocate  - pair given one-to-one by the reviewing advocate
  inferred  - advocate gave a group; the per-section split is ours and needs sign-off
  disputed  - advocate's pair looks inconsistent; needs a follow-up answer
Every mapping is shown to the lawyer for confirmation before use (advocate review, Dec 2026).
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import cache
from importlib.resources import files

# Special statutes are not affected by the 2024 code change; keep sections as written.
REGIME_INDEPENDENT_ACTS = frozenset(
    {"NDPS Act", "POCSO Act", "SC/ST Act", "IT Act", "NI Act", "TSPDFE Act"}
)
OLD_ACTS = frozenset({"IPC", "CrPC", "IEA"})
NEW_ACTS = frozenset({"BNS", "BNSS", "BSA"})


@dataclass(frozen=True)
class MapRow:
    old_act: str
    old_section: str
    new_act: str
    new_section: str
    title: str
    kind: str
    status: str
    note: str


@cache
def rows() -> tuple[MapRow, ...]:
    text = files("nyaya.law").joinpath("data/section_map.csv").read_text(encoding="utf-8")
    return tuple(MapRow(**r) for r in csv.DictReader(text.splitlines()))


def to_new(act: str, section: str) -> list[MapRow]:
    return [r for r in rows() if (r.old_act, r.old_section) == (act, section)]


def to_old(act: str, section: str) -> list[MapRow]:
    return [r for r in rows() if (r.new_act, r.new_section) == (act, section)]
