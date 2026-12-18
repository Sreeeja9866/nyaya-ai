"""The other documents a lawyer adds beside the FIR: their own draft (Word, PDF or typed), an
earlier bail order, a remand report. Read in memory only, never stored (ADR 0004).

- Word files are read paragraph by paragraph, with alignment and bold kept, Word's automatic
  numbering written out ("1.", "2."), and tables read row by row.
- `classify` guesses what a PDF that is not the standard FIR form is, from its wording. The
  lawyer sees the guess and can change it.
"""
from __future__ import annotations

import hashlib
import io
import re
import zipfile

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.table import Table
from docx.text.paragraph import Paragraph

from nyaya.ingestion.pdf import (
    DEFAULT_LIMITS,
    CorruptPdfError,
    DocKind,
    IngestError,
    Page,
    RawDocument,
    TooLargeError,
    indic_share,
)

MAX_DOCX_UNZIPPED = 60 * 1024 * 1024  # a .docx is a zip; refuse anything that inflates past this
MAX_TEXT = 200_000  # characters in a typed or Word draft


class NotSupportedError(IngestError):
    code = "not_supported"


def is_docx(data: bytes, name: str) -> bool:
    return data[:2] == b"PK" or name.lower().endswith(".docx")


def from_text(text: str, name: str, kind: DocKind) -> RawDocument:
    """A document that has no pages (Word, typed text) as one page."""
    text = text.replace("\r\n", "\n").strip()[:MAX_TEXT]
    return RawDocument(name=name, kind=kind,
                       pages=[Page(number=1, text=text, has_text=bool(text),
                                   indic_share=indic_share(text))],
                       page_count=1, text_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                       warnings=[])


def docx_blocks(data: bytes, name: str = "draft.docx") -> list[tuple[str, str]]:
    """(style, text) for each paragraph of a Word file, in order. Styles as in Para."""
    if name.lower().endswith(".doc") and data[:2] != b"PK":
        raise NotSupportedError("Old Word (.doc) files can't be read. Save it as .docx or PDF.")
    if len(data) > DEFAULT_LIMITS.max_bytes:
        raise TooLargeError(f"The file is larger than {DEFAULT_LIMITS.max_bytes // 2**20} MB.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_DOCX_UNZIPPED:
                raise TooLargeError("This Word file is too large to read.")
        doc = Document(io.BytesIO(data))
    except IngestError:
        raise
    except Exception as e:
        raise CorruptPdfError("The Word file could not be read. It may be damaged, or not "
                              "a .docx file.") from e

    out: list[tuple[str, str]] = []
    counters: dict[str, int] = {}
    for child in doc.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            block = _paragraph(Paragraph(child, doc), counters)
            if block:
                out.append(block)
        elif tag == "tbl":
            for row in Table(child, doc).rows:
                cells: list[str] = []
                for cell in row.cells:  # merged cells repeat; keep each text once
                    t = " ".join(p.text.strip() for p in cell.paragraphs if p.text.strip())
                    if t and t not in cells:
                        cells.append(t)
                if cells:
                    out.append(("left", "    ".join(cells)))
    return out


def _paragraph(p: Paragraph, counters: dict[str, int]) -> tuple[str, str] | None:
    text = re.sub(r"[ \t]+", " ", p.text).strip()
    if not text:
        return None
    ppr = p._p.pPr
    num = ppr.numPr if ppr is not None else None
    if num is None and p.style is not None:  # numbering set on the style ("List Number")
        sppr = p.style.element.pPr
        num = sppr.numPr if sppr is not None else None
    if num is not None and num.numId is not None:
        level = num.ilvl.val if num.ilvl is not None else 0
        key = f"{num.numId.val}:{level}"
        counters[key] = counters.get(key, 0) + 1
        if level == 0 and not re.match(r"^\d+[.)]\s", text):
            text = f"{counters[key]}. {text}"
    align = p.alignment
    if align is None and p.style is not None and p.style.paragraph_format is not None:
        align = p.style.paragraph_format.alignment
    runs = [r for r in p.runs if r.text.strip()]
    style_bold = bool(p.style is not None and p.style.font is not None and p.style.font.bold)
    bold = bool(runs) and all(r.bold or (r.bold is None and style_bold) for r in runs)
    if align == WD_ALIGN_PARAGRAPH.CENTER:
        return ("center_bold" if bold else "center", text)
    if align == WD_ALIGN_PARAGRAPH.RIGHT:
        return ("right", text)
    if align == WD_ALIGN_PARAGRAPH.LEFT and len(text) < 90:
        return ("left", text)
    return ("body", text)


# ---------------------------------------------------------------- what kind of document

_PETITION = re.compile(r"it is (?:therefore|hence)?\s*(?:most\s+)?(?:respectfully\s+)?prayed|"
                       r"(?:above\s+named|humbly|respectfully)\s+submits?", re.IGNORECASE)
_ORDER_RESULT = re.compile(r"\b(?:is|are|stands?|hereby)\s+(?:accordingly\s+)?"
                           r"(?:dismissed|rejected|allowed|granted|closed)\b|"
                           r"\bbail\s+(?:is|stands)\s+(?:refused|rejected|granted)", re.IGNORECASE)
_ORDER_HEAD = re.compile(r"\border\b|\bjudge\b|\bjustice\b|\bcourt\b", re.IGNORECASE)
_REMAND = re.compile(r"remand\s+(?:report|case\s+diary|requisition)|request(?:ed)?\s+(?:for|to)\s+"
                     r"remand|judicial\s+custody\s+(?:for|till)", re.IGNORECASE)


def classify(doc: RawDocument) -> DocKind:
    """A best guess for a PDF that is not the standard FIR form."""
    text = " ".join(p.text for p in doc.pages[:6])
    if _PETITION.search(text) and "bail" in text.lower():
        return "draft"
    if _ORDER_RESULT.search(text) and _ORDER_HEAD.search(text):
        return "order"
    if _REMAND.search(text):
        return "remand_report"
    return "other"
