"""Nyaya AI API. Run: uvicorn nyaya.api.app:app --port 8000 (from backend/).

Reads an FIR, analyses it and drafts a bail petition. Files and case data are held in memory
for the request only and never stored (ADR 0004). Access for the pilot is by invite code
(nyaya.api.access); with no codes configured it is open, for local development.
"""
from __future__ import annotations

import re
import time
from importlib.resources import files
from typing import Annotated

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from nyaya.analysis.case import CaseAnalysisResult, analyse_case
from nyaya.api.access import Access, ai_call, get_access, tester
from nyaya.api.feedback import Feedback, record
from nyaya.devtools.sample_fir import sample_fir_pdf
from nyaya.drafting.docx_export import to_docx
from nyaya.drafting.petition import Choices, Draft, Para, draft_petition
from nyaya.drafting.revise import Revision, follow_ups, revise_draft
from nyaya.ingestion.cctns import CctnsFir, field_date, parse_cctns
from nyaya.ingestion.pdf import DEFAULT_LIMITS, DocKind, IngestError, RawDocument, ingest
from nyaya.law.resolver import Regime, normalise_sections, resolve
from nyaya.llm import LLM, ClaudeLLM, LLMError, LLMNotConfigured, LLMRefused, ai_configured
from nyaya.llm.provider import MODEL, SETUP_HELP

app = FastAPI(title="Nyaya AI", version="0.2.0", docs_url=None, redoc_url=None)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cache-Control": "no-store",
}


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    for k, v in SECURITY_HEADERS.items():
        response.headers.setdefault(k, v)
    return response

Tester = Annotated[str, Depends(tester)]
AiCall = Annotated[str, Depends(ai_call)]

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


def law_view(fir: CctnsFir) -> LawView:
    start, end = field_date(fir.occurrence_from), field_date(fir.occurrence_to)
    r = resolve(
        start,
        field_date(fir.fir_date),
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


def _page(name: str) -> str:
    return files("nyaya.api").joinpath(f"static/{name}").read_text(encoding="utf-8")


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return _page("index.html")


@app.get("/classic", response_class=HTMLResponse)
def classic() -> str:
    """The earlier detailed view: tabs for the summary, analysis, complaint and page text."""
    return _page("classic.html")


@app.get("/privacy", response_class=HTMLResponse)
def privacy() -> str:
    return _page("privacy.html")


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


@app.get("/api/access")
def access_status(access: Annotated[Access, Depends(get_access)],
                  x_nyaya_code: Annotated[str | None, Header()] = None) -> dict:
    """Whether a code is needed, and if one is sent, whether it works."""
    if access.open:
        return {"required": False, "ok": True, "daily_limit": access.daily_limit}
    try:
        access.who(x_nyaya_code)
    except HTTPException:
        return {"required": True, "ok": False, "daily_limit": access.daily_limit}
    return {"required": True, "ok": True, "daily_limit": access.daily_limit}


@app.post("/api/feedback")
def feedback(fb: Feedback, who: Tester) -> dict:
    record("feedback", who, **fb.model_dump())
    return {"ok": True}


@app.get("/sample-fir.pdf")
def sample() -> Response:
    return Response(
        sample_fir_pdf(),
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="synthetic-fir.pdf"'},
    )


@app.post("/api/ingest", response_model=IngestResponse)
async def ingest_upload(
    who: Tester,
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
    record("ingest", who, pages=doc.page_count, standard_form=fir is not None,
           missing_fields=len(fir.missing) if fir else None, warnings=len(doc.warnings))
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
    offences: str | None = None  # "BNS" / "IPC" from the law view or the lawyer's choice
    notes: str = Field(default="", max_length=2000)  # "anything else I should know?"


class ReviseRequest(BaseModel):
    """A follow-up in chat. The page sends the current version (with the lawyer's own edits)
    and keeps every version itself; the server keeps nothing (ADR 0004)."""

    document: RawDocument
    fir: CctnsFir | None = None
    draft: Draft
    request: str = Field(min_length=1, max_length=1000)
    procedure: str | None = None
    offences: str | None = None


class ExportRequest(BaseModel):
    paragraphs: list[Para]
    filename: str = "bail-petition-draft.docx"


def _tokens(llm: LLM) -> dict:
    """Token counts of the calls just made (ClaudeLLM records them; fakes do not)."""
    usage = getattr(llm, "usage", None) or []
    return {"tokens_in": sum(u["input"] for u in usage),
            "tokens_out": sum(u["output"] for u in usage)} if usage else {}


def _ai_errors(e: LLMError) -> HTTPException:
    status = 503 if isinstance(e, LLMNotConfigured) else 422 if isinstance(e, LLMRefused) else 502
    return HTTPException(status, {"code": e.code, "message": str(e)})


@app.post("/api/draft", response_model=Draft)
def draft(req: DraftRequest, llm: Annotated[LLM, Depends(get_llm)], who: AiCall) -> Draft:
    if req.fir is None:
        raise HTTPException(422, {"code": "no_form", "message":
                                  "Drafting needs an FIR in the standard police form for now."})
    t = time.monotonic()
    try:
        d = draft_petition(req.document, req.fir, req.analysis, req.choices, req.procedure, llm,
                           offences=req.offences, notes=req.notes)
    except LLMError as e:
        record("draft_failed", who, code=e.code)
        raise _ai_errors(e) from e
    d.follow_ups = follow_ups(req.fir)
    record("draft", who, seconds=round(time.monotonic() - t, 1), petition_type=d.petition_type,
           grounds=len(d.ground_sources), unverified=d.unverified_quotes,
           citations=len(d.citations), citation_problems=d.citation_problems,
           with_analysis=req.analysis is not None, with_notes=bool(req.notes.strip()),
           **_tokens(llm))
    return d


@app.post("/api/revise", response_model=Revision)
def revise(req: ReviseRequest, llm: Annotated[LLM, Depends(get_llm)], who: AiCall) -> Revision:
    if req.fir is None:
        raise HTTPException(422, {"code": "no_form", "message":
                                  "Revising needs an FIR in the standard police form for now."})
    t = time.monotonic()
    try:
        r = revise_draft(req.document, req.fir, req.draft, req.request, llm,
                         offences=req.offences, procedure=req.procedure)
    except LLMError as e:
        record("revise_failed", who, code=e.code)
        raise _ai_errors(e) from e
    # Counts only: never the request or the draft text.
    record("revise", who, seconds=round(time.monotonic() - t, 1), asked=r.asked,
           changed=r.draft is not None, refused=len(r.refused),
           citation_problems=r.draft.citation_problems if r.draft else None, **_tokens(llm))
    return r


@app.post("/api/export-docx")
def export_docx(req: ExportRequest, who: Tester) -> Response:
    """Built in memory from the lawyer's edited text and returned; nothing is kept (ADR 0004)."""
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", req.filename).strip("-") or "petition.docx"
    if not name.endswith(".docx"):
        name += ".docx"
    record("export", who, paragraphs=len(req.paragraphs))
    return Response(
        to_docx(req.paragraphs),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@app.get("/api/ai-status")
def ai_status() -> dict:
    return {"configured": ai_configured(), "model": MODEL, "help": SETUP_HELP}


@app.post("/api/analyse", response_model=CaseAnalysisResult)
def analyse(req: AnalyseRequest, llm: Annotated[LLM, Depends(get_llm)],
            who: AiCall) -> CaseAnalysisResult:
    t = time.monotonic()
    try:
        a = analyse_case(req.document, req.fir, llm)
    except LLMError as e:
        record("analysis_failed", who, code=e.code)
        raise _ai_errors(e) from e
    record("analysis", who, seconds=round(time.monotonic() - t, 1),
           unverified=a.unverified_quotes, points=len(a.observations), **_tokens(llm))
    return a
