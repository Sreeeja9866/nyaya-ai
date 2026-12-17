"""Local dev API. Run: uvicorn nyaya.api.app:app --port 8000 (from backend/).

Only ingestion exists so far. Files are read in memory and never stored (ADR 0004).
The page at / is a developer test page, not the product UI (that is the chat UI, M2).
"""
from __future__ import annotations

from importlib.resources import files
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, Response

from nyaya.devtools.sample_fir import sample_fir_pdf
from nyaya.ingestion.pdf import DEFAULT_LIMITS, DocKind, IngestError, RawDocument, ingest

app = FastAPI(title="Nyaya AI (dev)", version="0.1.0")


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


@app.post("/api/ingest", response_model=RawDocument)
async def ingest_upload(
    file: Annotated[UploadFile, File()],
    kind: Annotated[DocKind, Form()] = "fir",
    layout: Annotated[bool, Form()] = False,
    tables: Annotated[bool, Form()] = False,
) -> RawDocument:
    data = await file.read(DEFAULT_LIMITS.max_bytes + 1)
    try:
        return ingest(data, file.filename or "upload.pdf", kind, layout=layout, tables=tables)
    except IngestError as e:
        raise HTTPException(422, {"code": e.code, "message": str(e)}) from e
