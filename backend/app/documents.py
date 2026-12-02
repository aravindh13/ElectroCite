"""Upload a PDF from the browser and add it to the index.

Uploads live beside the textbooks, in SOURCE_DIR/uploads/ (git-ignored), with their own list in
uploads.json, so the tracked sources.json is never rewritten. Indexing runs in one background
thread and reuses the loaded models; the old index keeps answering until the new one is ready.
"""

import json
import logging
import shutil
import threading
from pathlib import Path
from typing import Literal

import pymupdf
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from app.config import settings
from app.ingest.build import DOCS_DIR, build
from app.ingest.extract import file_sha256
from app.registry import Document, load_registry
from app.retrieval import load_retriever

log = logging.getLogger("app")
router = APIRouter(prefix="/api/v1/documents")
MAX_BYTES = 100 * 1024 * 1024
_busy = threading.Lock()  # one upload or removal at a time
Kind = Literal["textbook", "reference", "lecture_notes", "lab_manual"]


class Item(BaseModel):
    document_id: str
    title: str
    document_type: str
    uploaded: bool  # only uploads can be removed here
    searchable: bool


class Job(BaseModel):
    state: Literal["idle", "indexing", "error"] = "idle"
    title: str = ""
    detail: str = ""


class Listing(BaseModel):
    documents: list[Item]
    job: Job


def _uploads() -> list[Document]:
    path = settings.uploads_path
    return load_registry(path) if path.exists() else []


def _save(docs: list[Document]) -> None:
    path = settings.uploads_path
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps([d.model_dump() for d in docs], indent=2), encoding="utf-8")
    tmp.replace(path)


def _listing(state) -> Listing:
    indexed = state.retriever.manifest.get("documents", {}) if state.retriever else {}
    uploaded = {d.document_id for d in _uploads()}
    return Listing(
        documents=[
            Item(
                document_id=d.document_id, title=d.title, document_type=d.document_type,
                uploaded=d.document_id in uploaded, searchable=d.document_id in indexed,
            )
            for d in load_registry(settings.registry_path, settings.uploads_path)
            if d.enabled
        ],
        job=state.job,
    )


def _reindex(state, title: str, succeeded, failed) -> None:
    try:
        build(settings.sources_path, settings.data_path, state.retriever.embedder)
        state.retriever = load_retriever(settings, like=state.retriever)
        state.index_stale = False
        succeeded()
        state.job = Job()
    except Exception as exc:
        log.exception("indexing failed")
        failed()
        detail = (
            "No text could be read from that PDF. Scanned pages are not supported."
            if "no text could be extracted" in str(exc)
            else "Indexing failed. The previous index is unchanged; see the backend log."
        )
        state.job = Job(state="error", title=title, detail=detail)
    finally:
        _busy.release()


def _start(state, title: str, succeeded, failed) -> None:
    state.job = Job(state="indexing", title=title)
    threading.Thread(target=_reindex, args=(state, title, succeeded, failed), daemon=True).start()


def _claim(request: Request):
    state = request.app.state
    if state.retriever is None:
        raise HTTPException(503, "The textbook index is not built yet.")
    if not _busy.acquire(blocking=False):
        raise HTTPException(409, "Another document is being processed. Please wait.")
    return state


@router.get("", response_model=Listing)
def documents(request: Request):
    return _listing(request.app.state)


async def _receive(request: Request, path: Path) -> None:
    size = 0
    with open(path, "wb") as out:
        async for part in request.stream():
            size += len(part)
            if size > MAX_BYTES:
                raise HTTPException(413, "The PDF is larger than 100 MB.")
            out.write(part)


def _check_pdf(path: Path) -> None:
    with open(path, "rb") as f:
        if f.read(5) != b"%PDF-":
            raise HTTPException(400, "That file is not a PDF.")
    try:
        with pymupdf.open(path) as pdf:
            if pdf.needs_pass or not pdf.page_count:
                raise HTTPException(400, "The PDF is password protected or has no pages.")
    except pymupdf.FileDataError as exc:
        raise HTTPException(400, "The PDF is damaged and cannot be opened.") from exc


@router.post("", response_model=Listing, status_code=202)
async def upload(
    request: Request,
    title: str = Query(min_length=1, max_length=120),
    document_type: Kind = "textbook",
):
    """The request body is the PDF itself. Requiring its content type forces a CORS preflight."""
    if request.headers.get("content-type") != "application/pdf":
        raise HTTPException(415, "Send a PDF file.")
    title = " ".join(title.split())
    if not title:
        raise HTTPException(400, "Give the document a title.")
    state = _claim(request)
    started = False
    folder = settings.uploads_path.parent
    tmp = folder / "incoming.tmp"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        await _receive(request, tmp)
        _check_pdf(tmp)
        registry = load_registry(settings.registry_path, settings.uploads_path)
        digest = file_sha256(tmp)
        for d in registry:
            source = settings.sources_path / d.filename
            if source.exists() and file_sha256(source) == digest:
                raise HTTPException(409, f"This PDF is already added as “{d.title}”.")
        if title.casefold() in {d.title.casefold() for d in registry}:
            raise HTTPException(409, "A document with this title already exists.")
        doc_id = f"up_{digest[:12]}"
        doc = Document(
            document_id=doc_id, title=title, document_type=document_type,
            filename=f"uploads/{doc_id}.pdf",
        )
        pdf = settings.sources_path / doc.filename
        tmp.replace(pdf)
        before = _uploads()
        _save([*before, doc])

        def failed():
            _save(before)
            pdf.unlink(missing_ok=True)

        _start(state, title, lambda: None, failed)
        started = True
    finally:
        tmp.unlink(missing_ok=True)
        if not started:
            _busy.release()
    return _listing(state)


@router.delete("/{document_id}", response_model=Listing, status_code=202)
def remove(document_id: str, request: Request):
    state = _claim(request)
    before = _uploads()
    doc = next((d for d in before if d.document_id == document_id), None)
    if doc is None:
        _busy.release()
        raise HTTPException(404, "Only uploaded documents can be removed.")
    _save([d for d in before if d is not doc])

    def succeeded():
        (settings.sources_path / doc.filename).unlink(missing_ok=True)
        shutil.rmtree(settings.data_path / DOCS_DIR / doc.document_id, ignore_errors=True)

    _start(state, doc.title, succeeded, lambda: _save(before))
    return _listing(state)
