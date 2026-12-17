"""Word export (#23): the lawyer's edited paragraphs -> .docx, in memory.

Formatting is a common Indian court-filing default (Times New Roman 12, 1.5 spacing,
justified body, one-inch margins). Replace with the advocate's template when we have it.
"""
from __future__ import annotations

import io

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt

from nyaya.drafting.petition import Para

ALIGN = {
    "center_bold": WD_ALIGN_PARAGRAPH.CENTER,
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "body": WD_ALIGN_PARAGRAPH.JUSTIFY,
    "right": WD_ALIGN_PARAGRAPH.RIGHT,
    "left": WD_ALIGN_PARAGRAPH.LEFT,
}


def to_docx(paragraphs: list[Para]) -> bytes:
    doc = Document()
    for s in doc.sections:
        s.left_margin = s.right_margin = s.top_margin = s.bottom_margin = Inches(1)
    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(12)
    for p in paragraphs:
        text = p.text.strip()
        if not text:
            continue
        para = doc.add_paragraph()
        para.alignment = ALIGN[p.style]
        para.paragraph_format.line_spacing = 1.5
        para.paragraph_format.space_after = Pt(8)
        run = para.add_run(text)
        run.bold = p.style == "center_bold"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
