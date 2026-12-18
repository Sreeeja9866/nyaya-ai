"""PDF ingestion (#4): typed PDF -> RawDocument with page-numbered text. No LLM.

Behaviour (v0.1 reads typed, English-language PDFs only):
- Scanned or image-only PDF (little or no text) -> ScannedPdfError.
- Encrypted, damaged, empty, non-PDF or over-limit input -> its own IngestError subclass,
  each with a stable `code` and a message that can be shown to the lawyer as is.
- Regional-language text (Telugu, Devanagari and other Indic scripts):
  * a page where more than 20% of letters are Indic is kept and flagged with a warning,
    because the English reading of that page may be incomplete;
  * if more than 50% of all letters in the document are Indic, the document is rejected
    with RegionalLanguageError.
- Page numbers are 1-based and match the PDF.
- Nothing is written to disk: bytes are processed in memory (ADR 0004).
"""
from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel
from pypdf import PdfReader

from nyaya.ingestion.tables import extract_tables

DocKind = Literal["fir", "remand_report", "order", "draft", "other"]


@dataclass(frozen=True)
class IngestLimits:
    max_bytes: int = 20 * 1024 * 1024  # 20 MB
    max_pages: int = 60
    min_page_chars: int = 20  # less text than this: the page counts as having no text
    min_total_chars: int = 100  # less than this in the whole PDF: treated as scanned
    indic_page_flag: float = 0.20  # share of Indic letters that flags a page
    indic_doc_reject: float = 0.50  # share of Indic letters that rejects the document


DEFAULT_LIMITS = IngestLimits()


class Page(BaseModel):
    number: int  # 1-based, matches SourceRef.page
    text: str
    has_text: bool
    indic_share: float = 0.0  # share of letters in Indic scripts
    tables: list[list[list[str]]] = []  # ruled tables on this page; first row usually headers


class RawDocument(BaseModel):
    name: str
    kind: DocKind = "fir"
    pages: list[Page]
    page_count: int
    text_hash: str  # SHA-256 of the normalised text
    warnings: list[str] = []

    @property
    def text(self) -> str:
        return _joined(self.pages)


class IngestError(ValueError):
    code = "invalid"


class NotPdfError(IngestError):
    code = "not_pdf"


class TooLargeError(IngestError):
    code = "too_large"


class EncryptedPdfError(IngestError):
    code = "encrypted"


class CorruptPdfError(IngestError):
    code = "corrupt"


class EmptyPdfError(IngestError):
    code = "empty"


class ScannedPdfError(IngestError):
    code = "scanned"


class RegionalLanguageError(IngestError):
    code = "regional_language"


def ingest(
    source: bytes | str | Path,
    name: str | None = None,
    kind: DocKind = "fir",
    limits: IngestLimits = DEFAULT_LIMITS,
    layout: bool = False,
    tables: bool = False,
) -> RawDocument:
    """layout=True keeps the page's spacing. tables=True also detects ruled tables
    (CCTNS forms) so values stay attached to their column headings."""
    if isinstance(source, (str, Path)):
        path = Path(source)
        if path.stat().st_size > limits.max_bytes:
            raise TooLargeError(_too_large(limits))
        data = path.read_bytes()
        name = name or path.name
    else:
        data = source
    name = name or "upload.pdf"

    if len(data) > limits.max_bytes:
        raise TooLargeError(_too_large(limits))
    if not data.lstrip()[:5].startswith(b"%PDF"):
        raise NotPdfError("This file is not a PDF.")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise EncryptedPdfError("The PDF is password-protected. Please upload an unlocked copy.")
        n = len(reader.pages)
        if n == 0:
            raise EmptyPdfError("The PDF has no pages.")
        if n > limits.max_pages:
            raise TooLargeError(f"The PDF has more than {limits.max_pages} pages.")
        mode = {"extraction_mode": "layout"} if layout else {}
        raw = [(p.extract_text(**mode) or "") for p in reader.pages]
    except IngestError:
        raise
    except Exception as e:  # pypdf raises many types on malformed files
        raise CorruptPdfError("The PDF could not be read. It may be damaged.") from e

    pages = []
    for i, t in enumerate(raw, start=1):
        text = _clean(t, collapse_spaces=not layout)
        pages.append(Page(number=i, text=text, has_text=len(text) >= limits.min_page_chars,
                          indic_share=indic_share(text)))

    empty = [p.number for p in pages if not p.has_text]
    if sum(len(p.text) for p in pages) < limits.min_total_chars or len(empty) > n / 2:
        raise ScannedPdfError(
            "This looks like a scanned or photographed document: there is little or no "
            "text to read. Version 0.1 supports typed PDFs only."
        )

    all_text = _joined(pages)
    if indic_share(all_text) > limits.indic_doc_reject:
        raise RegionalLanguageError(
            "Most of this document is in Telugu, Hindi or another regional language. "
            "Version 0.1 reads English-language documents only."
        )

    warnings = [f"Page {p} has no readable text and was skipped." for p in empty]
    if tables:
        try:
            for page, found in zip(pages, extract_tables(data), strict=True):
                page.tables = found
        except Exception:  # noqa: BLE001 - tables are a bonus; never fail ingestion over them
            warnings.append("Tables could not be detected. The plain text is still complete.")
    warnings += [
        f"Page {p.number} contains regional-language text that version 0.1 cannot read. "
        "Please check this page yourself."
        for p in pages
        if p.has_text and p.indic_share > limits.indic_page_flag
    ]
    return RawDocument(
        name=name,
        kind=kind,
        pages=pages,
        page_count=n,
        text_hash=hashlib.sha256(all_text.encode("utf-8")).hexdigest(),
        warnings=warnings,
    )


def indic_share(text: str) -> float:
    """Share of letters in Indic scripts (U+0900-U+0DFF: Devanagari to Sinhala,
    which covers Telugu, Tamil, Kannada, Bengali and others)."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if "ऀ" <= c <= "෿") / len(letters)


def _too_large(limits: IngestLimits) -> str:
    return f"The file is larger than {limits.max_bytes // (1024 * 1024)} MB."


def _joined(pages: list[Page]) -> str:
    return "\n\n".join(p.text for p in pages)


_SPACES = re.compile(r"[ \t ]+")


def _clean(text: str, collapse_spaces: bool = True) -> str:
    """Normalise line endings, drop blank-line runs and, unless keeping the page layout,
    collapse the wide gaps that justified PDF text produces."""
    lines = text.replace("\r\n", "\n").split("\n")
    if collapse_spaces:
        lines = [_SPACES.sub(" ", ln).strip() for ln in lines]
    else:
        lines = [ln.rstrip() for ln in lines]
    out: list[str] = []
    for ln in lines:  # collapse runs of blank lines
        if ln or (out and out[-1]):
            out.append(ln)
    return "\n".join(out).strip()
