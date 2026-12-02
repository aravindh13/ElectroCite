"""The request harness: one explicit path from student question to checked response.

validate (pydantic) -> spelling -> follow-up -> classify + task -> cache -> route
-> answer / solve -> finalize -> one structured trace line.
Every step is deterministic except the single LLM call (plus at most one regeneration).
"""

import json
import logging
import re
import time
import uuid

from app import components, numerical
from app.answer import FALLBACK, PROMPT_VERSION, answer_question
from app.config import settings
from app.context import (
    PRONOUN,
    TAMIL,
    detect_language,
    find_parts,
    resolve_follow_up,
    strip_language,
    task_type,
)
from app.llm import model_name
from app.schemas import ChatRequest, ChatResponse, Solution
from app.solver import classify
from app.spell import correct

log = logging.getLogger("app.pipeline")

CLARIFY = (
    "Your question refers to something earlier (\"it\", \"this\"), but this chat has no "
    "earlier question. Please name the topic, e.g. *Explain the limitations of Ohm's law*."
)
TRACE_KEYS = (  # numbers and labels only: never question text, answers or keys
    "route", "task", "follow_up", "spelling_corrected", "cache", "retrieval_cache",
    "passages", "context_chars", "input_tokens", "output_tokens", "citations_kept",
    "citations_rejected", "regenerated", "calculation_status", "evidence_status",
    "error_category", "language", "specs_kept", "specs_rejected", "translated",
)
ENGLISH_ONLY = "\n\n*Numerical solutions are currently written in English only.*"
TRANSLATE = (
    "Translate the student's electronics question into one short English search query. Keep "
    'part numbers, symbols, numbers and units unchanged. Reply with JSON: {"query": "..."}'
)


def answer_key(question: str, retriever) -> tuple:
    """Everything that can change an answer, so a rebuilt index, new prompt or different
    model never serves an old answer."""
    return (
        " ".join(question.casefold().split()),
        retriever.manifest.get("index_version") or retriever.manifest.get("built_at"),
        retriever.mode,
        settings.top_k,
        settings.candidates,
        settings.rrf_k,
        retriever.gate,
        PROMPT_VERSION,
        numerical.PROMPT_VERSION,
        components.PROMPT_VERSION,
        settings.llm_provider,
        model_name(settings),
    )


def interpret(question: str, retriever) -> tuple[str, dict[str, list[str]]]:
    """Spelling-corrected question, and the unrecognised words left as they were."""
    vocab = getattr(retriever, "vocab", None)
    if not vocab:
        return question, {}
    return correct(question, vocab)


def summary(solution: Solution) -> str:
    if solution.status != "success":
        return solution.message
    return (
        f"The {solution.unknown_variable} is **{solution.calculation.display}**. The worked "
        "solution below was calculated with SymPy and its units checked with Pint."
    )


def english_query(query: str, generate, timings: dict) -> str:
    """The retrieval models read English. A question in Tamil script costs one extra model
    call to make a search query; the student's own words still go to the answering call."""
    try:
        data, _ = generate(TRANSLATE, query)
    except ValueError:
        return query
    text = data.get("query")
    if not isinstance(text, str) or not text.strip() or len(text) > 300:
        return query
    timings["translated"] = True
    return text.strip()


def respond(question: str, route: str, task: str, state, timings: dict,
            query: str | None = None, previous: str | None = None,
            language: str = "en", parts: list[str] | None = None) -> tuple:
    """(answer, sources, evidence status, solution, component card) for one question."""
    retriever, generate, k = state.retriever, state.generate, settings.top_k
    if route in ("numerical", "unsupported"):
        solution = numerical.solve_question(
            strip_language(question), retriever, generate, k, timings
        )
        if solution.verified:
            status = "sufficient" if solution.sources else "partial"
        else:
            status = "partial" if solution.status == "success" else "insufficient"
        text = solution.explanation or summary(solution)
        if language != "en":
            text += ENGLISH_ONLY
        return text, solution.sources, status, solution, None
    if query and TAMIL.search(query):
        query = english_query(query, generate, timings)
    if task == "component":
        answer, sources, status, card = components.answer_component(
            question, parts or [], retriever, generate, k, timings,
            query=query, previous=previous, language=language,
        )
        return answer, sources, status, None, card
    answer, sources, status = answer_question(
        question, retriever, generate, k, timings, task=task, query=query, previous=previous,
        language=language,
    )
    solution = None
    if route == "mixed":  # the concept from the textbooks, the numbers from the solver
        solution = numerical.solve_question(strip_language(question), retriever, generate, k, {})
    return answer, sources, status, solution, None


def finalize(answer: str, sources: list, status: str, solution: Solution | None) -> tuple:
    """Last check, aware of the response type. Every [C#] must name a returned source; a
    textbook answer needs a source; an unverified calculation is never 'sufficient'.
    The calculation itself is never touched."""
    ids = {s.id for s in sources}
    answer = re.sub(r"\[(C\d+)\]", lambda m: m[0] if m[1] in ids else "", answer)
    if solution is None and status != "insufficient" and not sources:
        return FALLBACK, [], "insufficient", None
    if solution is not None and solution.status == "success" and not solution.verified:
        status = "partial" if status == "sufficient" else status
    return answer, sources, status, solution


def log_trace(request_id: str, endpoint: str, trace: dict) -> None:
    record = {"request_id": request_id, "endpoint": endpoint}
    for k, v in trace.items():
        if isinstance(v, float):
            record[f"{k}_ms"] = round(v * 1000)
        elif k in TRACE_KEYS:
            record[k] = v
    log.info("trace %s", json.dumps(record))


def run_chat(body: ChatRequest, state, request_id: str) -> ChatResponse:
    start = time.perf_counter()
    trace: dict = {}
    conversation_id = body.conversation_id or uuid.uuid4().hex
    try:
        question, uncertain = interpret(body.question, state.retriever)
        trace["spelling_corrected"] = question != body.question
        language = detect_language(question, body.language)
        asked = strip_language(question)
        topic = state.conversations.get(conversation_id)
        query, previous, ambiguous = resolve_follow_up(asked, topic)
        parts = find_parts(asked)
        if topic and not previous and not parts and PRONOUN.search(asked) and find_parts(topic):
            query, previous, ambiguous = f"{topic} {asked}", topic, False  # "its" is that part
        parts = parts or find_parts(previous or "")
        route = classify(asked)
        task = "ambiguous" if ambiguous else task_type(asked, route)
        if not ambiguous and components.wanted(asked, route, parts):
            task = "component"
        trace.update(route=route, task=task, follow_up=previous is not None, language=language)
        if ambiguous:  # nothing to retrieve with: ask, without calling the model
            result = (CLARIFY, [], "insufficient", None, None)
        else:
            state.conversations.put(conversation_id, previous or asked)
            key = (task, language, *answer_key(query, state.retriever))
            result = state.cache.get(key)
            trace["cache"] = "miss" if result is None else "hit"
            if result is None:
                *reply, card = respond(
                    question, route, task, state, trace, query, previous, language, parts
                )
                final = finalize(*reply)
                # the card goes with its answer: drop it if finalize replaced that answer
                replaced = final[2] == "insufficient" and reply[2] != "insufficient"
                result = (*final, None if replaced else card)
                if result[2] != "insufficient":  # fallbacks are cheap and may be a bad reply
                    state.cache.put(key, result)
        trace["evidence_status"] = result[2]
        trace["calculation_status"] = result[3].status if result[3] else None
    except Exception as exc:
        trace["error_category"] = getattr(exc, "kind", None) or type(exc).__name__
        raise
    finally:
        trace["total"] = time.perf_counter() - start
        log_trace(request_id, "chat", trace)

    answer, sources, status, solution, card = result
    if status == "insufficient" and uncertain:  # never guess: ask about unknown words
        words = "; ".join(
            f"*{w}*" + (f" (did you mean {' or '.join(c)}?)" if c else "")
            for w, c in uncertain.items()
        )
        answer += f"\n\nThese words were not recognised: {words}"
    return ChatResponse(
        answer=answer,
        sources=sources,
        evidence_status=status,
        conversation_id=conversation_id,
        interpreted_question=question if question != body.question else None,
        solution=solution,
        request_id=request_id,
        task=task,
        follow_up_of=previous,
        language=language,
        component=card,
    )


def run_solve(body: ChatRequest, state, request_id: str) -> Solution:
    start = time.perf_counter()
    trace: dict = {}
    try:
        question, _ = interpret(body.question, state.retriever)
        key = ("solve", *answer_key(question, state.retriever))
        solution = state.cache.get(key)
        trace["cache"] = "miss" if solution is None else "hit"
        if solution is None:
            solution = numerical.solve_question(
                question, state.retriever, state.generate, settings.top_k, trace
            )
            if solution.status == "success":
                state.cache.put(key, solution)
        trace["calculation_status"] = solution.status
    except Exception as exc:
        trace["error_category"] = getattr(exc, "kind", None) or type(exc).__name__
        raise
    finally:
        trace["total"] = time.perf_counter() - start
        log_trace(request_id, "solve", trace)
    return solution
