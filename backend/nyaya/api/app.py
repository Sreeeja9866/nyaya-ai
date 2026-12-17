"""Local dev API. Run: uvicorn nyaya.api.app:app --port 8000 (from backend/).

Ingestion, the standard-form FIR reader and the law-version check exist so far. Files are
read in memory and never stored (ADR 0004). The page at / is a developer test page, not the
product UI (that is the chat UI, M2).
"""
from __future__ import annotations

import re
from datetime import date
from importlib.resources import files
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel

from nyaya.devtools.sample_fir import sample_fir_pdf
from nyaya.ingestion.cctns import CctnsFir, Field, parse_cctns
from nyaya.ingestion.pdf import DEFAULT_LIMITS, DocKind, IngestError, RawDocument, ingest
from nyaya.law.resolver import Regime, normalise_sections, resolve

app = FastAPI(title="Nyaya AI (dev)", version="0.1.0")

BAIL = {
    Regime.NEW: ("BNSS 480 / 483", "BNSS 482"),
    Regime.OLD: ("CrPC 437 / 439", "CrPC 438"),
}
CODE = {
    "substantive": {Regime.NEW: "BNS", Regime.OLD: "IPC"},
    "procedural": {Regime.NEW: "BNSS", Regime.OLD: "CrPC"},
}


class SectionView(BaseModel):
    act: str
    section: str
    as_written: str
    needs_confirmation: bool
    reason: str = ""


class LawView(BaseModel):
    offences: str | None  # "BNS" / "IPC" / None = lawyer must choose
    procedure: str | None  # "BNSS" / "CrPC"
    suggested_offences: str | None = None
    regular_bail: str | None = None
    anticipatory_bail: str | None = None
    questions: list[str] = []
    sections: list[SectionView] = []


class IngestResponse(BaseModel):
    document: RawDocument
    fir: CctnsFir | None = None
    law: LawView | None = None


def _date(f: Field | None) -> date | None:
    if f is None:
        return None
    m = re.search(r"(\d{1,2})[-./](\d{1,2})[-./](\d{4})", f.value)
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def law_view(fir: CctnsFir) -> LawView:
    start, end = _date(fir.occurrence_from), _date(fir.occurrence_to)
    r = resolve(
        start,
        _date(fir.fir_date),
        offence_end_date=end if end and end != start else None,
        fir_acts=[s.act for s in fir.sections],
    )
    norm = normalise_sections([(s.act, s.section) for s in fir.sections], r.substantive)
    regular, anticipatory = BAIL.get(r.procedural, (None, None)) if r.procedural else (None, None)
    return LawView(
        offences=CODE["substantive"].get(r.substantive) if r.substantive else None,
        procedure=CODE["procedural"].get(r.procedural) if r.procedural else None,
        suggested_offences=(
            CODE["substantive"][r.suggested_substantive] if r.suggested_substantive else None
        ),
        regular_bail=regular,
        anticipatory_bail=anticipatory,
        questions=list(r.reasons),
        sections=[
            SectionView(act=n.act, section=n.section, as_written=" ".join(n.as_written).strip(),
                        needs_confirmation=n.needs_confirmation, reason=n.reason)
            for n in norm
        ],
    )


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return files("nyaya.api").joinpath("static/index.html").read_text(encoding="utf-8")


@app.get("/sample-fir.pdf")
def sample() -> Response:
    return Response(
        sample_fir_pdf(),
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="synthetic-fir.pdf"'},
    )


@app.post("/api/ingest", response_model=IngestResponse)
async def ingest_upload(
    file: Annotated[UploadFile, File()],
    kind: Annotated[DocKind, Form()] = "fir",
    layout: Annotated[bool, Form()] = False,
    tables: Annotated[bool, Form()] = False,
) -> IngestResponse:
    data = await file.read(DEFAULT_LIMITS.max_bytes + 1)
    try:
        doc = ingest(data, file.filename or "upload.pdf", kind, layout=layout, tables=tables)
    except IngestError as e:
        raise HTTPException(422, {"code": e.code, "message": str(e)}) from e
    fir = parse_cctns(doc) if kind == "fir" else None
    return IngestResponse(document=doc, fir=fir, law=law_view(fir) if fir else None)
