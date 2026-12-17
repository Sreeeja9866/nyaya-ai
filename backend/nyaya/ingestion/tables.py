"""Table detection for form-style FIRs (CCTNS), using the drawn cell borders.

Plain text extraction flattens tables: headings and values end up on separate lines.
pdfplumber finds the ruled cells, so each value stays attached to its column heading.
Used alongside the page text, not instead of it. Failure here never fails ingestion.
"""
from __future__ import annotations

import io

import pdfplumber

Table = list[list[str]]


def extract_tables(data: bytes) -> list[list[Table]]:
    """Tables per page (index 0 = page 1). Empty rows dropped, cells whitespace-normalised."""
    out: list[list[Table]] = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            tables: list[Table] = []
            for raw in page.extract_tables():
                rows = [[_cell(c) for c in row] for row in raw]
                rows = [r for r in rows if any(r)]
                if rows:
                    tables.append(rows)
            out.append(tables)
    return out


def _cell(c: str | None) -> str:
    return " ".join((c or "").split())
