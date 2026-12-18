"""Build the statute knowledge base (#9) from official texts.

    python -m nyaya.kb.build <folder with the source PDFs>

Sources (public Acts of Parliament; reproduction allowed under s. 52(1)(q) Copyright Act):
    bns.pdf   Bharatiya Nyaya Sanhita, 2023, Gazette of India copy (PRS mirror)
    bnss.pdf  Bharatiya Nagarik Suraksha Sanhita, 2023, Gazette of India copy (PRS mirror)
    ipc.pdf   Indian Penal Code, 1860, India Code text as amended to 2013 (IIT Kanpur mirror);
              the Criminal Law (Amendment) Act, 2018 is added from its Gazette text (IPC_2018)
    crpc.pdf  Code of Criminal Procedure, 1973, India Code text as amended to 2018
              (government s3waas mirror)

Gazette pages have the section text in a central column and each section's heading in the
margin, level with the section's first line; headings are matched to sections by position.
India Code copies put the heading inline ("41A. Heading.—text") with footnotes per page.

Output: nyaya/kb/data/statutes.jsonl.gz (one section per line) and sources.json.
The PDFs are treated as untrusted input: only text is read from them.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import re
import sys
from dataclasses import asdict, dataclass, replace
from datetime import date
from itertools import pairwise
from pathlib import Path

import pdfplumber
from pypdf import PdfReader

OUT = Path(__file__).parent / "data"


@dataclass
class Section:
    act: str
    section: str
    heading: str
    text: str
    note: str = ""  # a later amendment the source copy does not show
    source: str = ""  # set when the text is not from the act's main source
    state_amendments: str = ""  # as printed under the section in the India Code copy
    in_force_from: str = ""  # ISO date when known; empty = in force before our copy's date


_IC = "https://indiacode.gov.in/server/api/core/bitstreams/"
SOURCES = {
    "BNS": ("bns.pdf", "gazette", ("https://prsindia.org/files/bills_acts/bills_parliament/2023/"
                                   "The%20Bharatiya%20Nyaya%20Sanhita,%202023.pdf")),
    "BNSS": ("bnss.pdf", "gazette", ("https://prsindia.org/files/bills_acts/bills_parliament/"
                                     "2023/The%20Bharatiya%20Nagarik%20Suraksha%20Sanhita,"
                                     "%202023.pdf")),
    "IPC": ("ipc.pdf", "india_code", "https://www.iitk.ac.in/gc/pdf/IPC_186045.pdf"),
    "CrPC": ("crpc.pdf", "india_code", ("https://cdnbbsr.s3waas.gov.in/s3ec044a11654ad1e1e4835"
                                        "2252859ff30/uploads/2023/11/2023110156.pdf")),
    # Special statutes (#29), from India Code itself (current text, "As on" date recorded).
    "DP Act": ("dp.pdf", "india_code", _IC + "62b128dc-7764-48dc-a95d-7b137fde39b3/content"),
    "NDPS Act": ("ndps.pdf", "india_code", _IC + "a3e9b820-d14b-4202-8ac5-bb98722a1038/content"),
    "POCSO Act": ("pocso.pdf", "india_code", _IC + "520a6c63-50ce-499d-860a-c2ed2797300a/content"),
    "SC/ST Act": ("scst.pdf", "india_code", _IC + "d67f4b4f-ad81-4c64-9e89-215892887fa3/content"),
    "IT Act": ("it.pdf", "india_code", _IC + "770a7d02-48f2-4274-bab9-10d0f48ee264/content"),
    "NI Act": ("ni.pdf", "india_code", _IC + "82bf1927-5e52-4aab-a876-50552c5952cd/content"),
}
EXPECTED_LAST = {"BNS": "358", "BNSS": "531", "IPC": "511", "CrPC": "484", "DP Act": "10",
                 "NDPS Act": "83", "POCSO Act": "46", "SC/ST Act": "23", "IT Act": "94",
                 "NI Act": "148"}
# Both Sanhitas came into force on 1 July 2024 (the resolver's cutover date).
IN_FORCE = {"BNS": "2024-07-01", "BNSS": "2024-07-01"}

# The IPC copy predates the Criminal Law (Amendment) Act, 2018 (No. 22 of 2018, in force from
# 21-4-2018). Its new sections are copied here from the Gazette of India, Part II, Section 1,
# No. 35, 11 August 2018 (PRS mirror), and section 376 carries a note of the changes.
ACT_22_2018 = ("https://prsindia.org/files/bills_acts/bills_parliament/2018/"
               "Criminal%20Law%20(A)%20Act,%202018.pdf")
_PROVISOS = ("\nProvided that such fine shall be just and reasonable to meet the medical expenses "
             "and rehabilitation of the victim:\nProvided further that any fine imposed under "
             "this section shall be paid to the victim.")
IPC_2018 = [
    Section("IPC", "376AB", "Punishment for rape on woman under twelve years of age",
            "376AB. Whoever, commits rape on a woman under twelve years of age shall be punished "
            "with rigorous imprisonment for a term which shall not be less than twenty years, but "
            "which may extend to imprisonment for life, which shall mean imprisonment for the "
            "remainder of that person's natural life, and with fine or with death:" + _PROVISOS),
    Section("IPC", "376DA", "Punishment for gang rape on woman under sixteen years of age",
            "376DA. Where a woman under sixteen years of age is raped by one or more persons "
            "constituting a group or acting in furtherance of a common intention, each of those "
            "persons shall be deemed to have committed the offence of rape and shall be punished "
            "with imprisonment for life, which shall mean imprisonment for the remainder of that "
            "person's natural life, and with fine:" + _PROVISOS),
    Section("IPC", "376DB", "Punishment for gang rape on woman under twelve years of age",
            "376DB. Where a woman under twelve years of age is raped by one or more persons "
            "constituting a group or acting in furtherance of a common intention, each of those "
            "persons shall be deemed to have committed the offence of rape and shall be punished "
            "with imprisonment for life, which shall mean imprisonment for the remainder of that "
            "person's natural life, and with fine, or with death:" + _PROVISOS),
]
IPC_376_NOTE = (
    "Amended by the Criminal Law (Amendment) Act, 2018 (in force from 21-4-2018), after the "
    "text above: in sub-section (1) the minimum became ten years (was seven); clause (i) of "
    "sub-section (2) was omitted; and sub-section (3) was inserted: \"(3) Whoever, commits rape "
    "on a woman under sixteen years of age shall be punished with rigorous imprisonment for a "
    "term which shall not be less than twenty years, but which may extend to imprisonment for "
    "life, which shall mean imprisonment for the remainder of that person's natural life, and "
    "shall also be liable to fine\" (with the same two provisos as section 376AB).")


# A section starts a line: "103. (1) Whoever…" or "2.In this…". A stray letter from a margin
# note can sit in front of it ("e 44. If in the exercise…").
_START = re.compile(r"^(?:[a-z]{1,3} )?(\d{1,3}[A-Z]{0,2})\.\s*[(A-Z“\"�]")
_BAD = "�"  # what pdfplumber gives for this font's dashes and curly quotes


def fix_glyphs(line: str) -> str:
    """Restore dashes and quotes in one gazette line: an opening quote before a word, a
    closing quote after one when a quote is open on the line, an apostrophe in a
    possessive, and otherwise an em dash ('Explanation.—In', 'committed by—')."""
    out = []
    open_q = False
    for i, ch in enumerate(line):
        if ch != _BAD:
            out.append(ch)
            continue
        before = line[i - 1] if i else " "
        after = line[i + 1] if i + 1 < len(line) else ""
        if before.isalpha() and after == "s" and (i + 2 >= len(line) or not line[i + 2].isalpha()):
            out.append("’")
        elif (before in " ([—" or i == 0) and (after.isalnum() or after in "(["):
            out.append("“")
            open_q = True
        elif open_q and (before.isalnum() or before in ".,;:)]") and (after in " ,.;:)]" or not after):
            out.append("”")
            open_q = False
        else:
            out.append("—")
    return "".join(out)
_ACT_REF = re.compile(r"^\d+ of \d{4}\.?$")


def _num(s: str) -> tuple[int, str]:
    m = re.match(r"(\d+)([A-Z]*)", s)
    return int(m.group(1)), m.group(2)


def _next_ok(prev: str | None, cur: str) -> bool:
    """Section numbers only go up, by small steps (a missed match must not stop the
    parse), or the same number with a later letter (498 -> 498A). Gaps are reported."""
    (cn, cl) = _num(cur)
    if prev is None:
        return cn <= 3 and not cl
    (pn, pl) = _num(prev)
    return (pn < cn <= pn + 15) or (cn == pn and cl > pl)


def gaps(sections: list[Section]) -> list[str]:
    out = []
    for a, b in pairwise(sections):
        an, bn = _num(a.section)[0], _num(b.section)[0]
        if bn > an + 1:
            out += [str(n) for n in range(an + 1, bn)]
    return out


# ---------------------------------------------------------------- gazette (BNS, BNSS)

def _gazette(path: Path, act: str) -> list[Section]:
    sections: list[Section] = []
    cur: Section | None = None
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            w = page.width
            left, right = 110, 484 if w < 600 else w * 0.81
            body = page.crop((left, 75, right, page.height - 40))
            lines = body.extract_text_lines()
            notes = _margin_notes(page, left, right)
            for ln in lines:
                text = fix_glyphs(ln["text"].strip())
                if not text or set(text) <= {"_", "—", "-"}:
                    continue
                if re.match(r"^(THE )?(FIRST|SECOND|THIRD) SCHEDULE", text) or text.startswith(
                        "THE SCHEDULE"):
                    return _finish(sections, cur)
                if ln["x0"] > 190 and len(text) < 80 and (
                        text.isupper() or text.startswith(("Of ", "CHAPTER")) or
                        re.match(r"^[A-Z]\.?—", text)):
                    continue  # chapter titles and sub-headings
                m = _START.match(text)
                if m and _next_ok(cur.section if cur else None, m.group(1)):
                    if cur:
                        sections.append(cur)
                    heading = _note_at(notes, ln["top"])
                    cur = Section(act, m.group(1), heading, re.sub(r"^[a-z]{1,3} ", "", text))
                elif cur:
                    cur.text += "\n" + text
    return _finish(sections, cur)


def _margin_notes(page, left: float, right: float) -> list[tuple[float, str]]:
    words = [x for x in page.extract_words() if (x["x1"] <= left or x["x0"] >= right)
             and 75 < x["top"] < page.height - 40]
    words.sort(key=lambda x: (round(x["top"]), x["x0"]))
    notes: list[list] = []
    last_bottom = None
    for x in words:
        next_line = last_bottom is not None and x["top"] - last_bottom < 4
        if notes and (next_line or abs(x["top"] - notes[-1][2]) < 2):  # or the same line
            notes[-1][1] += " " + x["text"]
        else:
            notes.append([x["top"], x["text"], x["top"]])
        notes[-1][2] = x["top"]
        last_bottom = x["bottom"]
    return [(t, fix_glyphs(re.sub(r"\s+", " ", s).strip())) for t, s, _ in notes
            if not _ACT_REF.match(s)]


def _note_at(notes: list[tuple[float, str]], top: float) -> str:
    """The margin note level with the section's first line; failing that, the nearest one
    a little above or below (some notes are set a line off)."""
    near = sorted((abs(t - top), s) for t, s in notes if abs(t - top) < 14)
    return near[0][1].rstrip(".") if near else ""


def _finish(sections: list[Section], cur: Section | None) -> list[Section]:
    if cur:
        sections.append(cur)
    for s in sections:
        s.text = _paragraphs(s.text)
    return sections


# ---------------------------------------------------------------- India Code layout (IPC, CrPC)
#
# Legislative Department text: "41A. Notice of appearance before police officer.—(1) The …".
# Amended text is in brackets with a footnote number in front ("3[41A. …", "4[The police
# officer shall]"); the footnotes sit under a blank rule at the foot of each page.

def _india_code_text(path: Path) -> str:
    pages = []
    for page in PdfReader(str(path)).pages:
        lines = (page.extract_text() or "").split("\n")
        if lines and re.fullmatch(r"\s*\d+\s*", lines[0]):
            lines = lines[1:]  # page number
        body = []
        for ln in lines:
            if len(ln) >= 20 and not ln.strip():
                break  # the rule above the footnotes
            body.append(fix_glyphs(ln.rstrip()))
        pages.append("\n".join(body))
    return "\n".join(pages)


_IC_START = r"(?m)^[ \t]*(?:\d{1,3} ?\[)?[ \t]*(NUM) ?\.DOT[ \t]*(?=[A-Z“‘\"\[])"


def _ic_start(num: str, dot: str = "") -> re.Pattern:
    return re.compile(_IC_START.replace("NUM", num).replace("DOT", dot))
# A heading is one line or two, ends ".—", and never runs into a new sentence or entry.
# Most copies end a heading with an em dash; some (the IT Act) with an en dash.
_IC_HEAD = re.compile(r"((?:(?!\.\s+[A-Z0-9(])(?!\n\s*\d{1,3}[A-Z]{0,3}\.)[\s\S]){2,300}?)\.?\s*[—–]")
# Second pass only: a heading of two sentences ("Fine leviable within six years…. Death not to
# discharge property from liability.—").
_IC_HEAD_LOOSE = re.compile(r"((?:(?!\n\s*\d{1,3}[A-Z]{0,3}\.)[\s\S]){2,300}?)\.?\s*[—–]")
_IC_REPEALED = re.compile(r"\[([^\]]{3,300})\]\s*[—–-]?\s*((?:Rep\.|Repealed|Omitted)[^\n]*)")
_IC_RANGE = re.compile(r"(?m)^[ \t]*(\d{1,3}) to (\d{1,3})([A-Z]?)\.\s*((?:Rep\.|Omitted)[^\n]*)")
_SCHEDULE = re.compile(r"(?m)^\s*THE (?:FIRST )?SCHEDULE\s*$")


def _india_code(path: Path, act: str) -> list[Section]:
    text = _india_code_text(path)
    hits: list[tuple[str, int, int, str]] = []  # number, start, body start, heading
    prev = None
    for m in _ic_start(r"\d{1,3}[A-Z]{0,3}").finditer(text):
        num = m.group(1)
        if not _next_ok(prev, num):
            # A footnote digit can sit against the number with no bracket ("266A." is note 2
            # on section 66A); accept the number without it if that fits the sequence.
            num = next((num[i:] for i in (1, 2) if prev and len(num) > i
                        and num[i] in "123456789" and _next_ok(prev, num[i:])
                        and _num(num[i:])[0] - _num(prev)[0] in (0, 1)), None)
            if num is None:
                continue
        found = _ic_heading(text, m.end())
        if found:
            hits.append((num, m.start(), *found))
            prev = num
    hits = _ic_fill_gaps(text, hits)
    out = []
    for i, (num, _start, body_start, heading) in enumerate(hits):
        end = hits[i + 1][1] if i + 1 < len(hits) else len(text)
        if end <= body_start:  # one line for a repealed run ("161 to 165A. Rep. by …")
            end = text.find("\n", body_start) % (len(text) + 1)
        sched = _SCHEDULE.search(text, body_start, end)
        raw = text[body_start:sched.start() if sched else end]
        body, *states = re.split(r"\n\s*STATE AMENDMENTS?\s*\n", raw, maxsplit=1)
        out.append(Section(act, num, _ic_clean(heading).rstrip("."), f"{num}. {_ic_clean(body)}",
                           state_amendments=_ic_clean(states[0]) if states else ""))
    return out


def _ic_heading(text: str, pos: int, loose: bool = False) -> tuple[int, str] | None:
    rep = _IC_REPEALED.match(text, pos)
    if rep:
        return rep.start(2), re.sub(r"\s+", " ", rep.group(1)).strip()
    hd = (_IC_HEAD_LOOSE if loose else _IC_HEAD).match(text, pos)
    if not hd:
        return None
    return hd.end(), re.sub(r"\s+", " ", hd.group(1)).strip()


def _ic_fill_gaps(text: str, hits: list[tuple[str, int, int, str]]) -> list:
    """Second pass for numbers missed between two found sections: the source sometimes
    drops the full stop after the number ("1[17 “Government”.—"), a heading can have two
    sentences, and repealed runs are printed as one line ("161 to 165A. Rep. by …")."""
    out = list(hits[:1])
    for a, b in pairwise(hits):
        lo = a[2]
        rng = _IC_RANGE.search(text, lo, b[1])
        for n in range(_num(a[0])[0] + 1, _num(b[0])[0]):
            m = _ic_start(str(n), "?").search(text, lo, b[1])
            found = m and _ic_heading(text, m.end(), loose=True)
            if found:
                out.append((str(n), m.start(), *found))
                lo = found[0]
            elif rng and int(rng.group(1)) <= n <= int(rng.group(2)):
                out.append((str(n), rng.start(), rng.start(4), "Repealed"))
        if rng and rng.group(3) and _num(b[0])[0] > int(rng.group(2)):
            out.append((rng.group(2) + rng.group(3), rng.start(), rng.start(4), "Repealed"))
        out.append(b)
    return out


_TRAILING = re.compile(r"\n\s*(?:\[?CHAPTER ?[IVXLC\d]+[A-Z]?|[A-Z]\.—[A-Z ,]+|Of [A-Za-z ,’'-]+)\s*$")


def _ic_clean(s: str) -> str:
    s = re.sub(r"(?<![\w(])\d{1,3}(?=\[|\*)", "", s)  # footnote numbers
    s = re.sub(r"(?m)^\d{1,3} (?=\[)", "", s)  # "1 [148. …" in some copies
    s = re.split(r"\n\s*\[?CHAPTER ?[IVXLC\d]+[A-Z]?[ \t\d]*\n", s)[0]  # the next chapter's title
    while (t := _TRAILING.search(s)):
        s = s[:t.start()]
    return _paragraphs(s)


_COMPOUND = r"(?<!\bsub)(?<!\bnon)(?<!\bself)(?<!\bco)(?<!\bex)(?<!\bcross)(?<!\bcounter)"


def _paragraphs(s: str) -> str:
    """Re-flow wrapped lines; a new line is kept before clauses, provisos and explanations.
    A word broken at a line end is re-joined unless it is a compound ("sub-section")."""
    s = re.sub(_COMPOUND + r"-\n(?=[a-z])", "", s.strip())
    s = re.sub(r"-\n(?=[a-z])", "-", s)
    s = re.sub(r"[ \t]*\n(?![ \t]*(?:\[?\(\w{1,5}\)|Provided|Explanation|Illustration|Exception|\*))"
               r"[ \t]*", " ", s)
    s = re.sub(r"\n[ \t]+", "\n", s)
    s = re.sub(r"^(\d{1,3}[A-Z]{0,3})\.(?=[(A-Z“])", r"\1. ", s)  # "483.(1)" -> "483. (1)"
    s = re.sub(r"(?<=\()\s+(?=\w)", "", s)  # "( 1)" -> "(1)"
    s = re.sub(r"(?<=\(\w\))(?=[A-Za-z])|(?<=\(\w\w\))(?=[A-Za-z])", " ", s)  # "(a)that"
    return re.sub(r"[ \t]{2,}", " ", s)


# ---------------------------------------------------------------- build

# Margin notes the position match cuts short or misses (the note wraps past the next
# section, or part of it falls inside the text column). Each must occur in the source PDF's
# text, which the build checks, so none of these is typed from memory.
HEADING_REPAIRS = {
    ("BNS", "166"): "Abetment of act of insubordination by soldier, sailor or airman",
    ("BNS", "175"): "False statement in connection with an election",
    ("BNS", "179"): "Using as genuine, forged or counterfeit coin, Government stamp, "
                    "currency-notes or bank-notes",
    ("BNS", "180"): "Possession of forged or counterfeit coin, Government stamp, "
                    "currency-notes or bank-notes",
    ("BNS", "340"): "Forged document or electronic record and using it as genuine",
    ("BNSS", "169"): "Information of design to commit cognizable offences",
    ("BNSS", "279"): "Non-appearance or death of complainant",
    ("BNSS", "489"): "Discharge of sureties",
}


def _repair_headings(path: Path, act: str, secs: list[Section]) -> list[Section]:
    fixes = {sec: h for (a, sec), h in HEADING_REPAIRS.items() if a == act}
    if not fixes:
        return secs
    flat = re.sub(r"\s+", " ", " ".join(p.extract_text() or "" for p in PdfReader(str(path)).pages))
    for h in fixes.values():
        if h not in flat:
            raise ValueError(f"{act}: repair heading not in the source: {h!r}")
    return [replace(s, heading=fixes[s.section]) if s.section in fixes else s for s in secs]


def _as_on(path: Path) -> str | None:
    """The date India Code says its text is current to ("[As on the 27th June, 2025]")."""
    first = PdfReader(str(path)).pages[0].extract_text() or ""
    m = re.search(r"\[As on (?:the )?([^\]]{6,40})\]", first)
    return m.group(1).strip() if m else None


def _amend_ipc(secs: list[Section]) -> list[Section]:
    """Add the 2018 sections after the ones they follow and note the change to 376."""
    after = {"376A": "376AB", "376D": "376DA"}
    new = {s.section: replace(s, source=ACT_22_2018, in_force_from="2018-04-21")
           for s in IPC_2018}
    if any(s.section in new for s in secs):
        return secs  # the copy already has them
    out = []
    for s in secs:
        if s.section == "376":
            s = replace(s, note=IPC_376_NOTE)
        out.append(s)
        if s.section in after:
            out.append(new[after[s.section]])
            if after[s.section] == "376DA":
                out.append(new["376DB"])
    return out


def build(folder: Path) -> dict:
    OUT.mkdir(exist_ok=True)
    all_secs: list[Section] = []
    meta = {"built": date.today().isoformat(), "acts": {}}
    for act, (name, kind, url) in SOURCES.items():
        path = folder / name
        secs = _gazette(path, act) if kind == "gazette" else _india_code(path, act)
        secs = _repair_headings(path, act, secs)
        if act in IN_FORCE:
            secs = [replace(s, in_force_from=IN_FORCE[act]) for s in secs]
        if act == "IPC":
            secs = _amend_ipc(secs)
        all_secs += secs
        meta["acts"][act] = {
            "source": url, "file_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "as_on": _as_on(path) if kind == "india_code" else None,
            "sections": len(secs), "last": secs[-1].section if secs else None,
            "with_heading": sum(1 for s in secs if s.heading),
            "missing": gaps(secs),
        }
        print(f"{act}: {len(secs)} sections, last {secs[-1].section if secs else None} "
              f"(expected {EXPECTED_LAST[act]}), headings {meta['acts'][act]['with_heading']}, "
              f"missing {meta['acts'][act]['missing'][:20]}")
    meta["acts"]["IPC"]["supplement"] = {
        "source": ACT_22_2018, "sections": [s.section for s in IPC_2018], "noted": ["376"]}
    with gzip.open(OUT / "statutes.jsonl.gz", "wt", encoding="utf-8") as f:
        for s in all_secs:
            f.write(json.dumps(asdict(s), ensure_ascii=False) + "\n")
    (OUT / "sources.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


if __name__ == "__main__":
    build(Path(sys.argv[1]))
