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

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel

from nyaya.analysis.case import CaseAnalysisResult, analyse_case
from nyaya.devtools.sample_fir import sample_fir_pdf
from nyaya.drafting.docx_export import to_docx
from nyaya.drafting.petition import Choices, Draft, Para, draft_petition
from nyaya.ingestion.cctns import CctnsFir, Field, parse_cctns
from nyaya.ingestion.pdf import DEFAULT_LIMITS, DocKind, IngestError, RawDocument, ingest
from nyaya.law.resolver import Regime, normalise_sections, resolve
from nyaya.llm import LLM, ClaudeLLM, LLMError, LLMNotConfigured, LLMRefused, ai_configured
from nyaya.llm.provider import MODEL, SETUP_HELP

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


def get_llm() -> LLM:
    return ClaudeLLM()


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


# ---------------------------------------------------------------- step 3: AI case analysis

class AnalyseRequest(BaseModel):
    """The page sends back what /api/ingest returned, so nothing is stored server-side."""

    document: RawDocument
    fir: CctnsFir | None = None


class DraftRequest(BaseModel):
    document: RawDocument
    fir: CctnsFir | None = None
    analysis: CaseAnalysisResult | None = None
    choices: Choices
    procedure: str | None = None  # "BNSS" / "CrPC" from the law view


class ExportRequest(BaseModel):
    paragraphs: list[Para]
    filename: str = "bail-petition-draft.docx"


@app.post("/api/draft", response_model=Draft)
def draft(req: DraftRequest, llm: Annotated[LLM, Depends(get_llm)]) -> Draft:
    if req.fir is None:
        raise HTTPException(422, {"code": "no_form", "message":
                                  "Drafting needs an FIR in the standard police form for now."})
    try:
        return draft_petition(req.document, req.fir, req.analysis, req.choices,
                              req.procedure, llm)
    except LLMNotConfigured as e:
        raise HTTPException(503, {"code": e.code, "message": str(e)}) from e
    except LLMRefused as e:
        raise HTTPException(422, {"code": e.code, "message": str(e)}) from e
    except LLMError as e:
        raise HTTPException(502, {"code": e.code, "message": str(e)}) from e


@app.post("/api/export-docx")
def export_docx(req: ExportRequest) -> Response:
    """Built in memory from the lawyer's edited text and returned; nothing is kept (ADR 0004)."""
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", req.filename).strip("-") or "petition.docx"
    if not name.endswith(".docx"):
        name += ".docx"
    return Response(
        to_docx(req.paragraphs),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@app.get("/api/ai-status")
def ai_status() -> dict:
    return {"configured": ai_configured(), "model": MODEL, "help": SETUP_HELP}


@app.post("/api/analyse", response_model=CaseAnalysisResult)
def analyse(req: AnalyseRequest, llm: Annotated[LLM, Depends(get_llm)]) -> CaseAnalysisResult:
    try:
        return analyse_case(req.document, req.fir, llm)
    except LLMNotConfigured as e:
        raise HTTPException(503, {"code": e.code, "message": str(e)}) from e
    except LLMRefused as e:
        raise HTTPException(422, {"code": e.code, "message": str(e)}) from e
    except LLMError as e:
        raise HTTPException(502, {"code": e.code, "message": str(e)}) from e
