"""Statute knowledge base (#9, #29): official section text for BNS, BNSS, IPC and CrPC, and
for the special statutes most often seen with bail (Dowry Prohibition, NDPS, POCSO, SC/ST,
IT and NI Acts).

Built offline by nyaya.kb.build from public copies of the Acts and shipped with the package
(nyaya/kb/data/statutes.jsonl.gz). Two ways in, both deterministic:

    section("BNS", "318(4)")   exact lookup; a sub-section returns that sub-section's text
    search("anticipatory bail", act="BNSS")   SQLite FTS5 keyword search over headings and text

A section that is not in the file is reported as "not found in our copy", never as "does not
exist": the copies have known limits, listed in sources().
"""
from __future__ import annotations

import gzip
import json
import re
import sqlite3
from dataclasses import dataclass
from functools import cache
from importlib.resources import files

CODES = ("BNS", "BNSS", "IPC", "CrPC")
SPECIAL = ("DP Act", "NDPS Act", "POCSO Act", "SC/ST Act", "IT Act", "NI Act")
ACTS = CODES + SPECIAL
_ALIASES = {
    "bns": "BNS", "bharatiya nyaya sanhita": "BNS",
    "bnss": "BNSS", "bharatiya nagarik suraksha sanhita": "BNSS",
    "ipc": "IPC", "indian penal code": "IPC",
    "crpc": "CrPC", "cr.p.c": "CrPC", "code of criminal procedure": "CrPC",
}
# Special statutes are written many ways in FIRs ("D.P. Act", "SC/ST (PoA) Act", "N.I. Act").
_PATTERNS = [
    (r"^(?:the )?dowry prohibition act$|^d\.?\s?p\.?\s?act$", "DP Act"),
    (r"^(?:the )?narcotic drugs and psychotropic substances act$|^n\.?\s?d\.?\s?p\.?\s?s\.?\s?act$",
     "NDPS Act"),
    (r"^(?:the )?protection of children from sexual offences act$|^pocso act$", "POCSO Act"),
    (r"scheduled castes and (?:the )?scheduled tribes|^sc\s?(?:/|&|and)\s?st\b.*act$", "SC/ST Act"),
    (r"^(?:the )?information technology act$|^i\.?\s?t\.?\s?act$", "IT Act"),
    (r"^(?:the )?negotiable instruments act$|^n\.?\s?i\.?\s?act$", "NI Act"),
]


@dataclass(frozen=True)
class Provision:
    act: str
    section: str  # as asked for, e.g. "318(4)"
    heading: str  # the section's heading
    text: str  # the sub-section's text when one was asked for and found, else the section's
    section_text: str  # the whole section
    note: str = ""  # a later amendment our copy does not show
    state_amendments: str = ""
    source: str = ""
    in_force_from: str = ""  # ISO date when known

    @property
    def cite(self) -> str:
        return f"Section {self.section}, {self.act}"


def act_name(act: str) -> str | None:
    """'Cr.P.C.' -> 'CrPC'; unknown acts -> None."""
    key = re.sub(r"[\s.,]+$", "", act.strip().lower()).replace(",", "")
    key = re.sub(r"\s*,?\s*(18|19|20)\d\d$", "", key)
    if key in _ALIASES:
        return _ALIASES[key]
    for pattern, name in _PATTERNS:
        if re.search(pattern, key):
            return name
    return next((a for a in ACTS if a.lower() == key.replace(".", "")), None)


def split_section(section: str) -> tuple[str, list[str]]:
    """'318(4)(b)' -> ('318', ['4', 'b']); '498A' -> ('498A', [])."""
    s = section.replace(" ", "").upper()
    m = re.match(r"(\d{1,3}[A-Z]{0,3})((?:\([0-9A-Z]{1,5}\))*)$", s)
    if not m:
        return s, []
    return m.group(1), [p.lower() if p.isalpha() else p for p in re.findall(r"\(([^)]+)\)", m.group(2))]


@cache
def _rows() -> dict[tuple[str, str], dict]:
    raw = files("nyaya.kb").joinpath("data/statutes.jsonl.gz").read_bytes()
    out = {}
    for line in gzip.decompress(raw).decode("utf-8").splitlines():
        r = json.loads(line)
        out[(r["act"], r["section"])] = r
    return out


@cache
def sources() -> dict:
    return json.loads(files("nyaya.kb").joinpath("data/sources.json").read_text(encoding="utf-8"))


def section(act: str, number: str) -> Provision | None:
    """Exact lookup. None when the act is not covered or the section is not in our copy."""
    name = act_name(act)
    if not name:
        return None
    base, subs = split_section(number)
    r = _rows().get((name, base))
    if not r:
        return None
    text = r["text"]
    if subs:
        text = _sub(r["text"], subs[0]) or r["text"]
    return Provision(name, number.replace(" ", ""), r["heading"], text, r["text"],
                     r.get("note", ""), r.get("state_amendments", ""), r.get("source", ""),
                     r.get("in_force_from", ""))


def _sub(text: str, sub: str) -> str | None:
    """The text of sub-section (sub): from its marker to the next numbered sub-section."""
    # Amended sub-sections are bracketed: "437. [(1) When …".
    start = re.search(rf"(?:^\d{{1,3}}[A-Z]{{0,3}}\.\s*|\n)\[?\({re.escape(sub)}\)\s", text)
    if not start:
        return None
    nxt = re.search(r"\n\[?\(\d{1,3}[A-Z]?\)\s", text[start.end():])
    end = start.end() + nxt.start() if nxt else len(text)
    return text[start.start():end].strip()


def exists(act: str, number: str) -> bool:
    return section(act, number) is not None


def sections(act: str) -> list[str]:
    name = act_name(act)
    return [s for (a, s) in _rows() if a == name]


@cache
def _fts() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:", check_same_thread=False)
    db.execute("CREATE VIRTUAL TABLE s USING fts5(act UNINDEXED, section UNINDEXED, heading, text,"
               " tokenize='porter unicode61')")
    db.executemany("INSERT INTO s VALUES (?,?,?,?)",
                   [(a, n, r["heading"], r["text"]) for (a, n), r in _rows().items()])
    return db


def search(query: str, act: str | None = None, limit: int = 10) -> list[Provision]:
    """Keyword search, best first; a word in the heading weighs far more than one in the
    text. Sections with every word come first, then sections with any of them. Words are
    stemmed; punctuation and FTS syntax in the query are ignored."""
    words = re.findall(r"[A-Za-z0-9]+", query)
    name = act_name(act) if act else None
    if not words or (act and not name):
        return []
    found: list[tuple[str, str]] = []
    for joiner in (" AND ", " OR "):
        if len(found) >= limit:
            break
        sql = "SELECT act, section FROM s WHERE s MATCH ?"
        args: list = [joiner.join(f'"{w}"' for w in words)]
        if name:
            sql += " AND act = ?"
            args.append(name)
        sql += " ORDER BY bm25(s, 0, 0, 20.0, 1.0) LIMIT ?"
        args.append(limit)
        found += [r for r in _fts().execute(sql, args).fetchall() if r not in found]
    return [p for a, n in found[:limit] if (p := section(a, n))]
