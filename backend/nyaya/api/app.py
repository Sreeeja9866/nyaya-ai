"""Nyaya AI API. Run: uvicorn nyaya.api.app:app --port 8000 (from backend/).

Reads an FIR, analyses it and drafts a bail petition. Files and case data are held in memory
for the request only and never stored (ADR 0004). Access for the pilot is by invite code
(nyaya.api.access); with no codes configured it is open, for local development.
"""
from __future__ import annotations

import html
import re
import secrets
import time
from importlib.resources import files
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from nyaya.analysis.case import CaseAnalysisResult, analyse_case
from nyaya.analysis.order import OrderSummary, read_order
from nyaya.api.access import Access, ai_call, get_access, tester
from nyaya.api.feedback import Feedback, record, request_id
from nyaya.devtools.sample_documents import sample_draft_docx, sample_order_pdf
from nyaya.devtools.sample_fir import sample_fir_pdf
from nyaya.drafting import templates
from nyaya.drafting.docx_export import to_docx
from nyaya.drafting.imported import (
    ReviewResult,
    check_draft,
    paragraphs_from_blocks,
    paragraphs_from_pdf,
    paragraphs_from_typed,
    review_draft,
)
from nyaya.drafting.petition import Choices, Draft, Para, draft_petition
from nyaya.drafting.revise import Revision, follow_ups, revise_draft
from nyaya.ingestion.cctns import CctnsFir, field_date, parse_cctns
from nyaya.ingestion.documents import classify, docx_blocks, from_text, is_docx
from nyaya.ingestion.pdf import DEFAULT_LIMITS, DocKind, IngestError, RawDocument, ingest
from nyaya.law.resolver import Regime, normalise_sections, resolve
from nyaya.llm import LLM, ClaudeLLM, LLMError, LLMNotConfigured, LLMRefused, ai_configured
from nyaya.llm.provider import MODEL, SETUP_HELP, cost_usd
from nyaya.storage.cases import CaseMeta, CasesError, CaseStore

app = FastAPI(title="Nyaya AI", version="0.2.0", docs_url=None, redoc_url=None)

# Refuse to start if a standard template was altered: every petition must come from the
# recorded, fixed text (#37). Raises TemplateError with what to do.
templates.all_templates()

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cache-Control": "no-store",
}


REQUEST_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    # A request id ties together the log records of one request, and the page can show it
    # when something fails. Taken from the caller only if it looks like an id.
    rid = request.headers.get("x-request-id", "")
    token = request_id.set(rid if REQUEST_ID.match(rid) else secrets.token_hex(8))
    try:
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id.get() or ""
    finally:
        request_id.reset(token)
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
    paragraphs: list[Para] | None = None  # when the document is the lawyer's own draft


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


@app.get("/sample-draft.docx")
def sample_draft() -> Response:
    return Response(
        sample_draft_docx(),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": 'attachment; filename="synthetic-draft.docx"'},
    )


# ---------------------------------------------------------------- My cases (ADR 0008)

CASES = CaseStore.from_env()


def get_cases() -> CaseStore | None:
    return CASES


Cases = Annotated[CaseStore | None, Depends(get_cases)]


def _cases_on(store: CaseStore | None) -> CaseStore:
    if store is None:
        raise HTTPException(404, {"code": "cases_off", "message": "Saved cases are not turned "
                                                                  "on for this service."})
    return store


def _cases_call(fn):
    try:
        return fn()
    except CasesError as e:
        raise HTTPException(e.status, {"code": e.code, "message": e.message}) from e


class SaveCase(BaseModel):
    title: str = Field(max_length=200)
    petition_type: str | None = Field(default=None, max_length=20)
    court: str | None = Field(default=None, max_length=20)
    versions: int = Field(default=0, ge=0, le=500)
    state: dict  # what the page needs to reopen the case; the server does not read it


@app.get("/api/cases/config")
def cases_config(store: Cases) -> dict:
    return {"enabled": store is not None, "days": store.days if store else None}


@app.get("/api/cases", response_model=list[CaseMeta])
def list_cases(store: Cases, who: Tester) -> list[CaseMeta]:
    return _cases_call(lambda: _cases_on(store).list(who))


@app.put("/api/cases/{case_id}", response_model=CaseMeta)
def save_case(case_id: str, req: SaveCase, store: Cases, who: Tester) -> CaseMeta:
    meta = _cases_call(lambda: _cases_on(store).save(
        who, case_id, req.title, req.state, petition_type=req.petition_type, court=req.court,
        versions=req.versions))
    record("case_saved", who, versions=req.versions)
    return meta


@app.get("/api/cases/{case_id}")
def open_case(case_id: str, store: Cases, who: Tester) -> dict:
    found = _cases_call(lambda: _cases_on(store).load(who, case_id))
    if found is None:
        raise HTTPException(404, {"code": "no_case", "message": "This case is no longer saved."})
    record("case_opened", who)
    return {"meta": found[0].model_dump(mode="json"), "state": found[1]}


@app.delete("/api/cases/{case_id}")
def delete_case(case_id: str, store: Cases, who: Tester) -> dict:
    _cases_call(lambda: _cases_on(store).delete(who, case_id))
    record("case_deleted", who)
    return {"ok": True}


@app.get("/api/templates")
def list_templates() -> list[dict]:
    """The standard petition templates, current and earlier versions (#37)."""
    cur = set(templates.manifest()["current"].values())
    return [{"key": t.key, "id": t.id, "version": t.version, "court": t.court, "title": t.title,
             "status": t.status, "sha256": e["sha256"], "added": e.get("added"),
             "current": t.key in cur}
            for e in templates.manifest()["templates"] for t in [templates.get(
                f"{e['id']}@{e['version']}")]]


@app.get("/templates/{tid}/v{version}.docx")
def template_docx(tid: str, version: int) -> Response:
    """The whole template in Word, every variant labelled, for the advocate to review."""
    t = templates.get(f"{tid}@{version}")
    if t is None:
        raise HTTPException(404, {"code": "no_template", "message": "No such template."})
    paras = [Para(style="center_bold", text=f"STANDARD TEMPLATE: {t.label.upper()}"),
             Para(style="center", text=f"Status: {t.status}"),
             *[Para(style=s, text=x) for s, x in templates.sample(t)]]
    return Response(
        to_docx(paras),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="template-{t.id}-v{t.version}.docx"'},
    )


@app.get("/templates", response_class=HTMLResponse)
def templates_page() -> str:
    esc = html.escape
    rows = []
    for t in list_templates():
        tpl = templates.get(t["key"])
        body = "".join(
            f'<p class="{s}">{esc(x)}</p>' for s, x in templates.sample(tpl))
        rows.append(
            f'<section><h2>{esc(t["title"])}, version {t["version"]}'
            f'{" <span class=tag>in use</span>" if t["current"] else " <span class=old>earlier version</span>"}</h2>'
            f'<p class="muted">{esc(t["status"])}. Added {esc(t["added"] or "")}. Fingerprint '
            f'<code>{t["sha256"][:16]}</code>. '
            f'<a href="/templates/{t["id"]}/v{t["version"]}.docx">Download as Word</a></p>'
            f'<div class="paper">{body}</div></section>')
    return _page("templates.html").replace("<!--TEMPLATES-->", "\n".join(rows))


@app.get("/sample-order.pdf")
def sample_order() -> Response:
    return Response(
        sample_order_pdf(), media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="synthetic-bail-order.pdf"'},
    )


@app.post("/api/ingest", response_model=IngestResponse)
async def ingest_upload(
    who: Tester,
    file: Annotated[UploadFile, File()],
    kind: Annotated[DocKind | Literal["auto"], Form()] = "fir",
    layout: Annotated[bool, Form()] = False,
    tables: Annotated[bool, Form()] = False,
) -> IngestResponse:
    """A PDF, or a Word file for the lawyer's own draft. kind="auto" detects what it is: the
    standard FIR form, a draft petition, a court order, a remand report or something else."""
    data = await file.read(DEFAULT_LIMITS.max_bytes + 1)
    name = file.filename or "upload.pdf"
    paragraphs = None
    try:
        if is_docx(data, name):
            paragraphs = paragraphs_from_blocks(docx_blocks(data, name))
            doc = from_text("\n\n".join(p.text for p in paragraphs), name,
                            "draft" if kind == "auto" else kind)
        else:
            doc = ingest(data, name, "other" if kind == "auto" else kind, layout=layout,
                         tables=tables)
    except IngestError as e:
        raise HTTPException(422, {"code": e.code, "message": str(e)}) from e
    fir = parse_cctns(doc) if doc.kind in ("fir", "other") and paragraphs is None else None
    if kind == "auto" and paragraphs is None:
        doc.kind = "fir" if fir else classify(doc)
    if doc.kind != "fir":
        fir = None
    if doc.kind == "draft" and paragraphs is None:
        paragraphs = paragraphs_from_pdf(doc)
    record("ingest", who, kind=doc.kind, pages=doc.page_count, standard_form=fir is not None,
           missing_fields=len(fir.missing) if fir else None, warnings=len(doc.warnings))
    return IngestResponse(document=doc, fir=fir, law=law_view(fir) if fir else None,
                          paragraphs=paragraphs)


MAX_PAPERS = 8  # other papers per request, each cut to 20,000 characters in the prompt


class CheckDraftRequest(BaseModel):
    """The lawyer's own draft: paragraphs from /api/ingest, or typed text."""

    paragraphs: list[Para] | None = Field(default=None, max_length=400)
    text: str | None = Field(default=None, max_length=200_000)
    document: RawDocument | None = None  # the FIR, if the lawyer added one
    fir: CctnsFir | None = None
    procedure: str | None = None
    offences: str | None = None


@app.post("/api/check-draft", response_model=Draft)
def check_own_draft(req: CheckDraftRequest, who: Tester) -> Draft:
    """Rule checks only, no AI: citations, the bail provision, figures not in the FIR."""
    paras = req.paragraphs if req.paragraphs else paragraphs_from_typed(req.text or "")
    if not paras:
        raise HTTPException(422, {"code": "empty", "message": "The draft has no text."})
    d = check_draft(paras, req.document, req.fir, req.offences, req.procedure)
    record("check_draft", who, paragraphs=len(d.paragraphs), typed=not req.paragraphs,
           with_fir=req.document is not None, citations=len(d.citations),
           citation_problems=d.citation_problems, notes=len(d.notes))
    return d


class ReviewDraftRequest(BaseModel):
    draft: Draft
    document: RawDocument  # the FIR
    fir: CctnsFir | None = None
    order: OrderSummary | None = None


@app.post("/api/review-draft", response_model=ReviewResult)
def review_own_draft(req: ReviewDraftRequest, llm: Annotated[LLM, Depends(get_llm)],
                     who: AiCall) -> ReviewResult:
    t = time.monotonic()
    try:
        r = review_draft(req.draft, req.document, req.fir, llm, req.order)
    except LLMError as e:
        record("review_draft_failed", who, code=e.code)
        raise _ai_errors(e) from e
    record("review_draft", who, seconds=round(time.monotonic() - t, 1),
           unverified=r.draft.unverified_quotes, notes=len(r.draft.notes),
           suggestions=len(r.suggestions), **_tokens(llm))
    return r


class OrderRequest(BaseModel):
    document: RawDocument


@app.post("/api/read-order", response_model=OrderSummary)
def read_earlier_order(req: OrderRequest, llm: Annotated[LLM, Depends(get_llm)],
                       who: AiCall) -> OrderSummary:
    t = time.monotonic()
    try:
        o = read_order(req.document, llm)
    except LLMError as e:
        record("read_order_failed", who, code=e.code)
        raise _ai_errors(e) from e
    record("read_order", who, seconds=round(time.monotonic() - t, 1), result=o.result,
           reasons=len(o.reasons), unverified=o.unverified_quotes, **_tokens(llm))
    return o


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
    order: OrderSummary | None = None  # an earlier bail order, read by /api/read-order
    own_draft: list[Para] | None = Field(default=None, max_length=400)  # to restructure
    extra: list[RawDocument] = Field(default=[], max_length=MAX_PAPERS)  # remand report, other papers


class ReviseRequest(BaseModel):
    """A follow-up in chat. The page sends the current version (with the lawyer's own edits)
    and keeps every version itself; the server keeps nothing (ADR 0004). Without an FIR (a
    draft the lawyer brought on its own) document and fir are empty."""

    document: RawDocument | None = None
    fir: CctnsFir | None = None
    draft: Draft
    request: str = Field(min_length=1, max_length=1000)
    procedure: str | None = None
    offences: str | None = None
    # papers the lawyer added (at the start or later in chat), e.g. a note of grounds
    extra: list[RawDocument] = Field(default=[], max_length=MAX_PAPERS)
    order: OrderSummary | None = None  # the earlier bail order, as read by /api/read-order


class ExportRequest(BaseModel):
    paragraphs: list[Para]
    filename: str = "bail-petition-draft.docx"


def _tokens(llm: LLM) -> dict:
    """Token counts of the calls just made (ClaudeLLM records them; fakes do not)."""
    usage = getattr(llm, "usage", None) or []
    return {"tokens_in": sum(u["input"] for u in usage),
            "tokens_out": sum(u["output"] for u in usage),
            "cache_read": sum(u.get("cache_read", 0) for u in usage),
            "cost_usd": cost_usd(usage)} if usage else {}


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
                           offences=req.offences, notes=req.notes, order=req.order,
                           own_draft=req.own_draft, extra=req.extra)
    except LLMError as e:
        record("draft_failed", who, code=e.code)
        raise _ai_errors(e) from e
    d.follow_ups = follow_ups(req.fir)
    record("draft", who, seconds=round(time.monotonic() - t, 1), petition_type=d.petition_type,
           grounds=len(d.ground_sources), unverified=d.unverified_quotes,
           citations=len(d.citations), citation_problems=d.citation_problems,
           with_analysis=req.analysis is not None, with_notes=bool(req.notes.strip()),
           court=req.choices.court, template=d.template, with_order=req.order is not None,
           restructured=bool(req.own_draft), extra=len(req.extra), **_tokens(llm))
    return d


@app.post("/api/revise", response_model=Revision)
def revise(req: ReviseRequest, llm: Annotated[LLM, Depends(get_llm)], who: AiCall) -> Revision:
    t = time.monotonic()
    try:
        r = revise_draft(req.document, req.fir, req.draft, req.request, llm,
                         offences=req.offences, procedure=req.procedure, papers=req.extra,
                         order=req.order)
    except LLMError as e:
        record("revise_failed", who, code=e.code)
        raise _ai_errors(e) from e
    # Counts only: never the request or the draft text.
    record("revise", who, seconds=round(time.monotonic() - t, 1), asked=r.asked,
           changed=r.draft is not None, refused=len(r.refused), papers=len(req.extra),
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
