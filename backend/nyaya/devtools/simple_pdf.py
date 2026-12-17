"""Write minimal typed PDFs from plain text or ruled tables. For tests and synthetic
fixtures only."""
from __future__ import annotations

import textwrap


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _text_stream(text: str, width: int, x: int = 50, y: int = 800) -> str:
    lines: list[str] = []
    for para in text.split("\n"):
        lines.extend(textwrap.wrap(para, width) or [""])
    body = "".join(f"({_esc(ln)}) Tj T* " for ln in lines)
    return f"BT /F1 11 Tf 14 TL {x} {y} Td {body}ET"


def _table_stream(rows: list[list[str]], x0: int, y_top: int, col_w: int, row_h: int) -> str:
    """Draw every cell as a bordered box with its text inside, like a CCTNS form table."""
    ops = ["0.5 w"]
    for r, row in enumerate(rows):
        y = y_top - (r + 1) * row_h
        for c, cell in enumerate(row):
            x = x0 + c * col_w
            ops.append(f"{x} {y} {col_w} {row_h} re S")
            ops.append(f"BT /F1 9 Tf {x + 4} {y + 6} Td ({_esc(cell)}) Tj ET")
    return "\n".join(ops)


def _build(streams: list[bytes]) -> bytes:
    objs: list[bytes] = []
    n = len(streams)
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(n))
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode())
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i, stream in enumerate(streams):
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>".encode()
        )
        objs.append(
            f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream"
        )

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for num, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{num} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += (
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(out)


def _enc(s: str) -> bytes:
    return s.encode("latin-1", "replace")


def make_pdf(pages: list[str], width: int = 90) -> bytes:
    """Each string becomes one A4 page of 11pt Helvetica. Empty string -> blank page."""
    return _build([_enc(_text_stream(t, width)) if t else b"" for t in pages])


def make_table_pdf(
    intro: str, rows: list[list[str]], col_w: int = 120, row_h: int = 20
) -> bytes:
    """One page: a text paragraph, then a ruled table (first row = header)."""
    stream = _text_stream(intro, 90) + "\n" + _table_stream(rows, 50, 700, col_w, row_h)
    return _build([_enc(stream)])
