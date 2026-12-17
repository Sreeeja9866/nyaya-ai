"""Old <-> new section mapping, loaded from data/section_map.csv.

Row status:
  advocate  - pair given one-to-one by the reviewing advocate
  official  - advocate gave a group; the per-section pair is taken from the official table
  inferred  - our reading where the official table does not list the section by number
  disputed  - the pair looks inconsistent; needs a follow-up answer

Column `verified` says which rows were checked against the correspondence table published by
the Bureau of Police Research and Development, MHA (BNS to IPC and BNSS to CrPC, compiled at
CAPT Bhopal): "BPR&D" for an exact match, "BPR&D section" when only the section number (not
the sub-section) is in the table. See docs/section-map-verification.md.

Sections are matched with their sub-sections: "318(4)" finds the 318(4) row; a bare "318"
finds every 318 row; "351(3)" falls back to a section-level "351" row if there is one.
Every mapping is shown to the lawyer for confirmation before use (advocate review, Dec 2026).
"""
from __future__ import annotations

import csv
import re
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
    verified: str
    note: str


@cache
def rows() -> tuple[MapRow, ...]:
    text = files("nyaya.law").joinpath("data/section_map.csv").read_text(encoding="utf-8")
    return tuple(MapRow(**r) for r in csv.DictReader(text.splitlines()))


def base(section: str) -> str:
    """'318(4)' -> '318'; '498A' -> '498A'."""
    m = re.match(r"\s*(\d+[A-Z]*)", section)
    return m.group(1) if m else section.strip()


def _match(pairs: list[tuple[str, str, MapRow]], act: str, section: str) -> list[MapRow]:
    section = section.replace(" ", "")
    same_act = [(s, r) for a, s, r in pairs if a == act]
    exact = [r for s, r in same_act if s == section]
    if exact:
        return exact
    if section == base(section):  # bare section: every sub-section row
        return [r for s, r in same_act if base(s) == section]
    return [r for s, r in same_act if s == base(section)]  # sub-section: section-level row


def to_new(act: str, section: str) -> list[MapRow]:
    return _match([(r.old_act, r.old_section, r) for r in rows()], act, section)


def to_old(act: str, section: str) -> list[MapRow]:
    return _match([(r.new_act, r.new_section, r) for r in rows()], act, section)
