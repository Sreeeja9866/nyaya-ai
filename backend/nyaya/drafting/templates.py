"""Standard petition templates (#37): the fixed text of every bail petition, one per court.

The court heading, cause title, parties, petition title, custody, undertaking, earlier
applications, prayer and signature lines come from a template file in templates/. The AI
writes only the facts and the grounds, which go into the template's {FACTS} and {GROUNDS}
slots. The format of the files is described at the top of each one.

Templates do not change:
- Each file's SHA-256 is recorded in templates/index.json. A file whose content does not
  match is refused when it is loaded, so a petition is never drafted from an altered template.
- To change a format, add a new file with the next version and a new entry; the old file and
  its entry stay, so every earlier draft can still say which template it came from.
- index.json names the version in use for each court. Every draft records it (Draft.template).

In chat revisions (revise.py) a paragraph that is template text may only have its [blanks]
filled; the lawyer can still edit anything directly in the draft.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

DIR = Path(__file__).parent / "templates"
STYLES = ("center_bold", "center", "body", "right", "left")
SLOTS = ("PETITIONERS", "FACTS", "GROUNDS")
NUMBERED_SLOTS = ("FACTS", "GROUNDS")
CONDITIONS = {"kind": ("regular", "anticipatory"), "earlier": ("none", "details", "order")}
COURTS = ("sessions", "high_court")


class TemplateError(RuntimeError):
    pass


@dataclass(frozen=True)
class Line:
    style: str  # one of STYLES, or "slot"
    text: str  # the paragraph text with {fields}, or the slot name
    numbered: bool = False
    when: tuple[tuple[str, str], ...] = ()

    @property
    def slot(self) -> str | None:
        return self.text if self.style == "slot" else None

    def applies(self, case: dict[str, str]) -> bool:
        return all(case.get(k) == v for k, v in self.when)


@dataclass(frozen=True)
class Template:
    id: str
    version: int
    court: str
    title: str
    status: str
    file: str
    lines: tuple[Line, ...]

    @property
    def key(self) -> str:
        return f"{self.id}@{self.version}"

    @property
    def label(self) -> str:
        return f"{self.title}, version {self.version}"


def fingerprint(data: bytes) -> str:
    """SHA-256 of the file with line endings made uniform, so a Windows checkout matches."""
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def parse(text: str, name: str = "template") -> tuple[Line, ...]:
    lines: list[Line] = []
    for n, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        if re.fullmatch(r"\{[A-Z_]+\}", s):
            slot = s[1:-1]
            if slot not in SLOTS:
                raise TemplateError(f"{name} line {n}: unknown slot {s}")
            lines.append(Line(style="slot", text=slot, numbered=slot in NUMBERED_SLOTS))
            continue
        m = re.fullmatch(r"\[([a-z_]+)((?:\s+[a-z]+(?:=[a-z_]+)?)*)\]\s+(.+)", s)
        if not m or m.group(1) not in STYLES:
            raise TemplateError(f"{name} line {n}: expected [style] text, got {s[:40]!r}")
        numbered, when = False, []
        for flag in m.group(2).split():
            if flag == "numbered":
                numbered = True
            elif "=" in flag and flag.split("=")[1] in CONDITIONS.get(flag.split("=")[0], ()):
                when.append(tuple(flag.split("=")))
            else:
                raise TemplateError(f"{name} line {n}: unknown flag {flag!r}")
        lines.append(Line(style=m.group(1), text=m.group(3), numbered=numbered, when=tuple(when)))
    for slot in SLOTS:
        if sum(1 for x in lines if x.slot == slot) != 1:
            raise TemplateError(f"{name}: slot {{{slot}}} must appear exactly once")
    return tuple(lines)


def load(entry: dict, folder: Path = DIR) -> Template:
    data = (folder / entry["file"]).read_bytes()
    if fingerprint(data) != entry["sha256"]:
        raise TemplateError(
            f"Template {entry['file']} has changed since it was recorded. Templates are fixed: "
            f"restore the file, or add the new text as a new version in index.json.")
    return Template(id=entry["id"], version=entry["version"], court=entry["court"],
                    title=entry["title"], status=entry["status"], file=entry["file"],
                    lines=parse(data.decode("utf-8"), entry["file"]))


@cache
def manifest() -> dict:
    return json.loads((DIR / "index.json").read_text(encoding="utf-8"))


@cache
def all_templates() -> dict[str, Template]:
    out = {}
    for entry in manifest()["templates"]:
        t = load(entry)
        out[t.key] = t
    return out


def get(key: str | None) -> Template | None:
    return all_templates().get(key) if key else None


def current(court: str) -> Template:
    """The template in use for a court ("sessions" or "high_court")."""
    return all_templates()[manifest()["current"][court]]


# ---------------------------------------------------------------- filling a template

_FIELD = re.compile(r"\{([^{}]+)\}")


def fill(text: str, fields: dict[str, str], many: bool) -> str:
    def one(m: re.Match) -> str:
        inner = m.group(1)
        if "|" in inner:
            single, plural = inner.split("|", 1)
            return plural if many else single
        if inner not in fields:
            raise TemplateError(f"unknown field {{{inner}}}")
        return fields[inner]
    return _FIELD.sub(one, text)


@dataclass
class Rendered:
    style: str
    text: str
    slot: str | None = None  # which slot the paragraph came from, if any
    index: int = 0  # its position within the slot
    number: int | None = None  # its paragraph number, if numbered


def render(t: Template, fields: dict[str, str], case: dict[str, str], many: bool,
           slots: dict[str, list[tuple[str, str]]]) -> list[Rendered]:
    """slots maps a slot name to (style, text) pairs. case holds the conditions, e.g.
    {"kind": "regular", "earlier": "none"}."""
    out: list[Rendered] = []
    n = 0
    for line in t.lines:
        if line.slot:
            for i, (style, text) in enumerate(slots.get(line.slot, [])):
                num = None
                if line.numbered:
                    n += 1
                    num = n
                    text = f"{n}. {text}"
                out.append(Rendered(style=style, text=text, slot=line.slot, index=i, number=num))
            continue
        if not line.applies(case):
            continue
        text = fill(line.text, fields, many)
        num = None
        if line.numbered:
            n += 1
            num = n
            text = f"{n}. {text}"
        out.append(Rendered(style=line.style, text=text, number=num))
    return out


SAMPLE_FIELDS = {
    "DISTRICT": "[District]", "DISTRICT_UPPER": "[DISTRICT]", "DISTRICT_NAME": "[District]",
    "PS": "[Police Station]", "CRIME": "[Crime No.]", "SECTIONS": "[sections as in the FIR]",
    "YEAR": "[year]", "SECTION": "[483 or 482 / 439 or 438]",
    "ACT_UPPER": "[THE BHARATIYA NAGARIK SURAKSHA SANHITA, 2023 / THE CODE OF CRIMINAL "
                 "PROCEDURE, 1973]",
    "ACCUSED": "Accused No. [ ]", "ACCUSED_UPPER": "ACCUSED NO. [ ]",
    "RELIEF_UPPER": "[REGULAR / ANTICIPATORY] BAIL", "EARLIER_DETAILS": "[details]",
    "ORDER_CASE": "[petition number]", "ORDER_COURT": "[court]", "ORDER_RESULT": "dismissed",
    "ORDER_DATE": "[date]",
}
_WHEN_LABEL = {("kind", "regular"): "Regular bail only",
               ("kind", "anticipatory"): "Anticipatory bail only",
               ("earlier", "none"): "No earlier bail petition",
               ("earlier", "details"): "Earlier bail petition, details given by the lawyer",
               ("earlier", "order"): "Earlier bail petition, order uploaded"}


def sample(t: Template) -> list[tuple[str, str]]:
    """The whole template as (style, text) for review: every variant, each labelled."""
    out = []
    n = 0
    for line in t.lines:
        if line.slot == "PETITIONERS":
            out.append(("left", "[Name], [S/o / D/o / W/o Name], aged [ ] years, R/o [address]."))
            continue
        if line.slot:
            n += 1
            what = ("Facts of the case, written from the FIR" if line.slot == "FACTS" else
                    "Grounds, one paragraph each, written from the FIR and your papers")
            out.append(("body", f"{n}{'' if line.slot == 'FACTS' else ' onwards'}. [{what}]"))
            continue
        text = fill(line.text, SAMPLE_FIELDS, many=False)
        if line.numbered:
            text = f"[N]. {text}"
        if line.when:
            text = f"({'; '.join(_WHEN_LABEL[w] for w in line.when)}) {text}"
        out.append((line.style, text))
    return out


# ---------------------------------------------------------------- recognising template text

def _flat(text: str) -> str:
    return " ".join(text.split())


def _pattern(text: str) -> re.Pattern:
    """Template text with every {field} and [blank] as a wildcard."""
    parts = re.split(r"(\{[^{}]+\}|\[[^\]]*\])", _flat(text))
    rx = "".join(".+?" if i % 2 else re.escape(p) for i, p in enumerate(parts))
    return re.compile(rf"(?:\d+\. )?{rx}")


@cache
def body_patterns(key: str) -> tuple[re.Pattern, ...]:
    t = get(key)
    if t is None:
        return ()
    return tuple(_pattern(x.text) for x in t.lines if not x.slot and x.style == "body")


def is_template_text(key: str | None, text: str) -> bool:
    """Is this paragraph (numbered or not) one of the template's own paragraphs?"""
    flat = _flat(text)
    return bool(key) and any(p.fullmatch(flat) for p in body_patterns(key))


def only_fills_blanks(old: str, new: str) -> bool:
    """True when new is old with some [blanks] filled in (briefly) and nothing else changed."""
    parts = re.split(r"(\[[^\]]*\])", _flat(old))
    rx = "".join(r".{1,120}?" if i % 2 else re.escape(p) for i, p in enumerate(parts))
    return re.fullmatch(rx, _flat(new)) is not None
