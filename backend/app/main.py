"""FastAPI application. Run from backend/:  uvicorn app.main:app --reload

Endpoints, middleware and error mapping only; the request flow lives in app.pipeline."""

import logging
import uuid
from contextlib import asynccontextmanager
from functools import partial

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.documents import Job
from app.documents import router as documents
from app.learning.api import router as learning
from app.llm import LLMError, generate_json
from app.llm import ready as llm_ready
from app.pipeline import run_chat, run_solve
from app.registry import load_registry
from app.retrieval import LRU, RetrievalError, is_stale, load_retriever
from app.schemas import ChatRequest, ChatResponse, Health, Solution

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        retriever = load_retriever(settings)
        retriever.warm_up()
        app.state.index_stale = is_stale(
            retriever.manifest,
            settings.sources_path,
            settings.embed_model,
            load_registry(settings.registry_path, settings.uploads_path),
        )
        if app.state.index_stale:
            log.warning("Index is out of date. Run: python -m app.ingest.build")
        app.state.retriever = retriever
    except (FileNotFoundError, ValueError) as exc:
        log.error("%s", exc)
    yield


app = FastAPI(title="Electronics Book Assistant", version="0.3.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "X-Learner-ID"],
    expose_headers=["X-Request-ID"],
)
app.state.retriever = None
app.state.index_stale = False
app.state.generate = partial(generate_json, settings)
app.state.cache = LRU(256)  # validated answers and solutions
app.state.conversations = LRU(512)  # conversation_id -> its topic question; no answers kept
app.state.learning_db = settings.learning_path
app.state.generations = {}  # learner -> recent generation times, for the rate limit
app.state.job = Job()  # the upload being indexed, if any
app.include_router(learning)
app.include_router(documents)


@app.middleware("http")
async def request_id(request: Request, call_next):
    request.state.request_id = uuid.uuid4().hex[:12]
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    return response


@app.exception_handler(Exception)
async def internal_error(request: Request, exc: Exception):
    rid = getattr(request.state, "request_id", None)
    log.exception("internal error request_id=%s", rid)
    return JSONResponse(
        {"detail": "Internal error. Please try again.", "request_id": rid},
        status_code=500,
        headers={"X-Request-ID": rid or ""},
    )


@app.get("/api/v1/health", response_model=Health)
def health(request: Request):
    state = request.app.state
    retriever = state.retriever
    return Health(
        status="ok",
        index_ready=retriever is not None,
        index_stale=state.index_stale,
        chunks=len(retriever.chunks) if retriever else 0,
        documents=list(retriever.manifest.get("titles", {}).values()) if retriever else [],
        retrieval_mode=retriever.mode if retriever else settings.retrieval_mode,
        llm_provider=settings.llm_provider,
        llm_configured=llm_ready(settings),
    )


def ready(request: Request):
    state = request.app.state
    if state.retriever is None:
        raise HTTPException(503, "The textbook index is not built yet.")
    return state, request.state.request_id


@app.post("/api/v1/chat", response_model=ChatResponse)
def chat(body: ChatRequest, request: Request):
    state, rid = ready(request)
    try:
        return run_chat(body, state, rid)
    except LLMError as exc:  # 502: the model provider, not us; the message says which failure
        log.error("llm %s request_id=%s", exc.kind, rid)
        raise HTTPException(502, str(exc)) from exc
    except RetrievalError as exc:
        log.error("retrieval failed request_id=%s", rid, exc_info=exc)
        raise HTTPException(503, "Textbook search failed. Please try again.") from exc


@app.post("/api/v1/solve", response_model=Solution)
def solve(body: ChatRequest, request: Request):
    """Numerical problems only: the deterministic solution with its formula sources."""
    state, rid = ready(request)
    try:
        return run_solve(body, state, rid)
    except RetrievalError as exc:
        raise HTTPException(503, "Textbook search failed. Please try again.") from exc
