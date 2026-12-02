"""/api/v1/learning: thin handlers over store, generate, srs and progress.

Learner identity is an anonymous random token kept by the browser (X-Learner-ID). It separates
learners' records; it is not authentication. Model calls happen outside database transactions.
"""

import json
import logging
import math
import time
from collections import deque
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request

from app.learning import generate, progress, srs, store
from app.learning.schemas import (
    Card,
    CardBatch,
    CardCreate,
    CardGenerate,
    CardPatch,
    Learner,
    PracticeBatch,
    PracticeGenerate,
    Quiz,
    QuizGenerate,
    QuizResult,
    QuizSummary,
    Review,
    ReviewIn,
    Submission,
    Topics,
)
from app.llm import LLMError
from app.retrieval import RetrievalError
from app.solver import parse_quantities

log = logging.getLogger("app.learning")
router = APIRouter(prefix="/api/v1/learning", tags=["learning"])

GENERATIONS_PER_MINUTE = 6  # per learner; the free model tier is shared
LATE_GRACE_S = 5


def clock() -> datetime:
    return datetime.now(UTC)


def database(request: Request, write: bool = False):
    return store.connect(request.app.state.learning_db, write)


def learner(request: Request, x_learner_id: Annotated[str | None, Header()] = None) -> str:
    if x_learner_id and len(x_learner_id) <= 64:
        found = store.learner_id(x_learner_id)
        with database(request) as db:
            if store.learner_exists(db, found):
                return found
    raise HTTPException(401, "Unknown learner. Create one with POST /api/v1/learning/learners.")


Me = Annotated[str, Depends(learner)]


def retriever_of(request: Request):
    if request.app.state.retriever is None:
        raise HTTPException(503, "The textbook index is not built yet.")
    return request.app.state.retriever


def allow_generation(request: Request, me: str) -> None:
    recent = request.app.state.generations.setdefault(me, deque())
    now = time.monotonic()
    while recent and now - recent[0] > 60:
        recent.popleft()
    if len(recent) >= GENERATIONS_PER_MINUTE:
        raise HTTPException(429, "Too many generation requests. Wait a minute and try again.")
    recent.append(now)


@contextmanager
def generation(request: Request, endpoint: str):
    """Error mapping and one trace line (counts and timings only) around a generation."""
    stats, start, error = {}, time.perf_counter(), None
    try:
        yield stats
    except generate.NoEvidence as exc:
        error = "no_evidence"
        raise HTTPException(422, str(exc)) from exc
    except generate.GenerationFailed as exc:
        error = "invalid_output"
        raise HTTPException(502, str(exc)) from exc
    except LLMError as exc:
        error = exc.kind
        raise HTTPException(502, str(exc)) from exc
    except RetrievalError as exc:
        error = "retrieval"
        raise HTTPException(503, "Textbook search failed. Please try again.") from exc
    finally:
        log.info("learning %s", json.dumps({
            "request_id": getattr(request.state, "request_id", None), "endpoint": endpoint,
            **{k: len(v) if isinstance(v, list) else v for k, v in stats.items()},
            "total_ms": round((time.perf_counter() - start) * 1000), "error": error,
        }))


def card_out(row: dict) -> Card:
    reference = (
        {k: row[k] for k in ("document", "chapter", "section", "page", "page_end")}
        if row["document"] else None
    )
    return Card(
        **{k: row[k] for k in (
            "id", "front", "back", "category", "difficulty", "origin", "created_at", "due",
        )},
        ref=reference, new=srs.is_new(row["fsrs_state"]),
        mastered=srs.is_mastered(row["fsrs_state"]),
    )


def new_card(me: str, fields: dict, origin: str) -> dict:
    now = clock()
    state, due = srs.new_state(now)
    return {
        **fields, "learner_id": me, "front_hash": generate.text_hash(fields["front"]),
        "origin": origin, "fsrs_state": state, "due": due, "created_at": now.isoformat(),
        "updated_at": now.isoformat(),
    }


def has_front(db, me: str, front: str, but: int | None = None) -> bool:
    found = store.rows(db, "cards", me, {"front_hash": generate.text_hash(front)})
    return any(c["id"] != but for c in found)


def card_or_404(db, me: str, card_id: int) -> dict:
    if row := store.one(db, "cards", me, card_id):
        return row
    raise HTTPException(404, "No such flashcard.")


@router.post("/learners", response_model=Learner, status_code=201)
def create_learner(request: Request):
    with database(request, write=True) as db:
        return Learner(token=store.create_learner(db, clock().isoformat()))


@router.get("/catalog")
def catalog(request: Request, me: Me) -> dict[str, dict[str, list[str]]]:
    """Textbook -> chapter -> sections, from the index."""
    out: dict = {}
    for c in retriever_of(request).chunks:
        sections = out.setdefault(c.document, {}).setdefault(c.chapter, [])
        if c.section not in sections:
            sections.append(c.section)
    return out


# --- flashcards ------------------------------------------------------------------------------


@router.post("/flashcards/generate", response_model=CardBatch)
def generate_cards(body: CardGenerate, request: Request, me: Me):
    retriever = retriever_of(request)
    allow_generation(request, me)
    with database(request) as db:
        existing = [c["front"] for c in store.rows(db, "cards", me)]
    with generation(request, "flashcards") as stats:
        found = generate.flashcards(
            retriever, request.app.state.generate, **body.model_dump(),
            existing=existing, stats=stats,
        )
    saved, duplicates = [], stats["duplicates"]
    with database(request, write=True) as db:
        for fields in found:
            if has_front(db, me, fields["front"]):  # saved while the model was writing
                duplicates += 1
                continue
            row_id = store.insert(db, "cards", new_card(me, fields, "generated"))
            saved.append(card_out(store.one(db, "cards", me, row_id)))
    return CardBatch(cards=saved, rejected=len(stats["rejected"]), duplicates=duplicates)


@router.post("/flashcards", response_model=Card, status_code=201)
def create_card(body: CardCreate, request: Request, me: Me):
    fields = body.model_dump(exclude={"document", "page"})
    if body.document or body.page:  # a reference must point at text that is really indexed
        chunk = next((
            c for c in retriever_of(request).chunks
            if c.document == body.document and body.page
            and c.page <= body.page <= c.page_end
        ), None)
        if chunk is None:
            raise HTTPException(422, "That textbook page is not in the index.")
        fields |= {**generate.ref(chunk), "page": body.page, "page_end": body.page}
    with database(request, write=True) as db:
        if has_front(db, me, body.front):
            raise HTTPException(409, "You already have a card with this question.")
        row_id = store.insert(db, "cards", new_card(me, fields, "manual"))
        return card_out(store.one(db, "cards", me, row_id))


@router.get("/flashcards", response_model=list[Card])
def list_cards(
    request: Request, me: Me, document: str | None = None, chapter: str | None = None,
    section: str | None = None,
):
    filters = {"document": document, "chapter": chapter, "section": section}
    with database(request) as db:
        return [card_out(r) for r in store.rows(db, "cards", me, filters, "id DESC")]


@router.get("/flashcards/due", response_model=list[Card])
def due_cards(
    request: Request, me: Me, document: str | None = None, chapter: str | None = None,
    section: str | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    """Overdue first, then the rest in due order; new cards are due from the moment they exist."""
    filters = {"document": document, "chapter": chapter, "section": section}
    now = clock().isoformat()
    with database(request) as db:
        found = store.rows(db, "cards", me, filters, "due, id")
    return [card_out(r) for r in found if r["due"] <= now][:limit]


@router.patch("/flashcards/{card_id}", response_model=Card)
def edit_card(card_id: int, body: CardPatch, request: Request, me: Me):
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(422, "Nothing to change.")
    with database(request, write=True) as db:
        row = card_or_404(db, me, card_id)
        if "front" in changes:
            if has_front(db, me, changes["front"], but=card_id):
                raise HTTPException(409, "You already have a card with this question.")
            changes["front_hash"] = generate.text_hash(changes["front"])
        if row["origin"] == "generated" and ("front" in changes or "back" in changes):
            changes["origin"] = "edited"  # no longer the checked, generated wording
        changes["updated_at"] = clock().isoformat()
        sets = ", ".join(f"{column} = ?" for column in changes)
        db.execute(
            f"UPDATE cards SET {sets} WHERE id = ? AND learner_id = ?",
            [*changes.values(), card_id, me],
        )
        return card_out(store.one(db, "cards", me, card_id))


@router.delete("/flashcards/{card_id}", status_code=204)
def delete_card(card_id: int, request: Request, me: Me):
    with database(request, write=True) as db:
        card_or_404(db, me, card_id)
        db.execute("DELETE FROM cards WHERE id = ? AND learner_id = ?", (card_id, me))


# --- reviews ---------------------------------------------------------------------------------


def review_out(row: dict) -> Review:
    return Review(
        id=row["id"], card_id=row["card_id"], rating=row["rating"],
        reviewed_at=row["reviewed_at"], due=row["due_after"],
    )


@router.post("/reviews", response_model=Review)
def add_review(body: ReviewIn, request: Request, me: Me):
    with database(request, write=True) as db:
        if done := store.rows(db, "reviews", me, {"submission_key": body.key}):
            return review_out(done[0])
        card = card_or_404(db, me, body.card_id)
        now = clock()
        state, due = srs.review(card["fsrs_state"], body.rating, now)
        row_id = store.insert(db, "reviews", {
            "card_id": body.card_id, "learner_id": me, "submission_key": body.key,
            "rating": body.rating, "reviewed_at": now.isoformat(),
            "state_before": card["fsrs_state"], "state_after": state, "due_after": due,
        })
        db.execute(
            "UPDATE cards SET fsrs_state = ?, due = ?, updated_at = ? WHERE id = ?",
            (state, due, now.isoformat(), body.card_id),
        )
        return review_out(store.one(db, "reviews", me, row_id))


@router.get("/reviews/history", response_model=list[Review])
def history(
    request: Request, me: Me, card_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50, offset: Annotated[int, Query(ge=0)] = 0,
):
    with database(request) as db:
        found = store.rows(db, "reviews", me, {"card_id": card_id}, "id DESC")
    return [review_out(r) for r in found[offset : offset + limit]]


# --- quizzes ---------------------------------------------------------------------------------


def public(row: dict) -> dict:
    keys = ("id", "kind", "text", "options", "difficulty", "origin")
    return {k: row[k] for k in keys}


def shown(question: dict, value) -> str:
    """An answer as the student reads it."""
    if question["kind"] == "mcq":
        return question["options"][value]
    if question["kind"] == "true_false":
        return "True" if value else "False"
    return value["display"] if question["kind"] == "numerical" else str(value)


def mark(question: dict, given) -> bool:
    """Deterministic scoring. Numerical answers are compared in SI units within 1%."""
    key, kind = question["answer"], question["kind"]
    if kind == "mcq":
        return type(given) is int and given == key
    if kind == "true_false":
        return type(given) is bool and given == key
    if type(given) is bool:
        return False
    written = str(given).strip()
    try:
        value = float(written)  # a bare number is read in the answer's SI unit
    except ValueError:
        quantities, problems = parse_quantities(written)
        if problems or len(quantities) != 1 or quantities[0].kind != key["kind"]:
            return False
        value = float(quantities[0].si)
    return math.isclose(value, key["value"], rel_tol=0.01, abs_tol=1e-12)


def quiz_questions(db, me: str, quiz_id: int) -> list[dict]:
    return [store.question_row(r) for r in store.rows(db, "questions", me, {"quiz_id": quiz_id})]


def quiz_or_404(db, me: str, quiz_id: int) -> dict:
    if row := store.one(db, "quizzes", me, quiz_id):
        return row
    raise HTTPException(404, "No such quiz.")


def quiz_out(db, me: str, row: dict, rejected: int = 0) -> Quiz:
    return Quiz(
        **{k: row[k] for k in ("id", "topic", "difficulty", "time_limit_s", "created_at")},
        submitted=bool(store.rows(db, "attempts", me, {"quiz_id": row["id"]})),
        questions=[public(q) for q in quiz_questions(db, me, row["id"])], rejected=rejected,
    )


def question_rows(me: str, found: list[dict], quiz_id: int | None, now: str) -> list[dict]:
    return [{
        **q, "quiz_id": quiz_id, "learner_id": me, "origin": "generated",
        "options": json.dumps(q["options"]) if q["options"] else None,
        "answer": json.dumps(q["answer"]), "prompt_version": generate.PROMPT_VERSION,
        "text_hash": generate.text_hash(q["text"], q["kind"] == "numerical"), "created_at": now,
    } for q in found]


def asked_before(db, me: str) -> list[str]:
    return [q["text"] for q in store.rows(db, "questions", me)]


@router.post("/quizzes/generate", response_model=Quiz, status_code=201)
def generate_quiz(body: QuizGenerate, request: Request, me: Me):
    retriever = retriever_of(request)
    allow_generation(request, me)
    with database(request) as db:
        existing = asked_before(db, me)
    with generation(request, "quiz") as stats:
        found = generate.questions(
            retriever, request.app.state.generate, topic=body.topic, document=body.document,
            chapter=body.chapter, count=body.count, kinds=list(dict.fromkeys(body.kinds)),
            difficulty=body.difficulty, existing=existing, stats=stats,
        )
        if not found:
            raise generate.GenerationFailed(
                "Only questions you have already seen were written. Try another topic."
            )
    now = clock().isoformat()
    title = body.topic or " · ".join(filter(None, (body.document, body.chapter)))
    with database(request, write=True) as db:
        quiz_id = store.insert(db, "quizzes", {
            "learner_id": me, "topic": title, "document": body.document,
            "chapter": body.chapter, "difficulty": body.difficulty,
            "question_count": len(found), "time_limit_s": body.time_limit_s, "created_at": now,
        })
        for row in question_rows(me, found, quiz_id, now):
            store.insert(db, "questions", row)
        return quiz_out(db, me, store.one(db, "quizzes", me, quiz_id), len(stats["rejected"]))


@router.get("/quizzes", response_model=list[QuizSummary])
def list_quizzes(request: Request, me: Me):
    with database(request) as db:
        done = {a["quiz_id"]: a for a in store.rows(db, "attempts", me)}
        found = store.rows(db, "quizzes", me, order="id DESC")
    return [
        QuizSummary(
            **{k: q[k] for k in ("id", "topic", "difficulty", "question_count", "created_at")},
            score=done.get(q["id"], {}).get("score"), total=done.get(q["id"], {}).get("total"),
        )
        for q in found
    ]


@router.get("/quizzes/{quiz_id}", response_model=Quiz)
def get_quiz(quiz_id: int, request: Request, me: Me):
    with database(request) as db:
        return quiz_out(db, me, quiz_or_404(db, me, quiz_id))


def results(db, me: str, quiz_id: int, attempt: dict) -> QuizResult:
    given = json.loads(attempt["answers"])
    out = []
    for q in quiz_questions(db, me, quiz_id):
        mine = given.get(str(q["id"]))
        if mine is None:
            text = None
        elif q["kind"] == "mcq":
            text = q["options"][mine] if type(mine) is int and 0 <= mine < 4 else str(mine)
        else:
            text = shown(q, mine) if q["kind"] == "true_false" else str(mine)
        out.append({
            **public(q), "your_answer": text, "correct": mine is not None and mark(q, mine),
            "correct_answer": shown(q, q["answer"]), "explanation": q["explanation"],
            "ref": {k: q[k] for k in ("document", "chapter", "section", "page", "page_end")},
        })
    return QuizResult(
        quiz_id=quiz_id, score=attempt["score"], total=attempt["total"],
        late=bool(attempt["late"]), submitted_at=attempt["submitted_at"], questions=out,
    )


@router.post("/quizzes/{quiz_id}/submit", response_model=QuizResult)
def submit(quiz_id: int, body: Submission, request: Request, me: Me):
    """Scored once. A repeated submission returns the stored result and counts nothing."""
    with database(request, write=True) as db:
        quiz = quiz_or_404(db, me, quiz_id)
        if done := store.rows(db, "attempts", me, {"quiz_id": quiz_id}):
            return results(db, me, quiz_id, done[0])
        questions = quiz_questions(db, me, quiz_id)
        if unknown := set(body.answers) - {q["id"] for q in questions}:
            raise HTTPException(422, f"Not questions of this quiz: {sorted(unknown)}")
        now = clock()
        marks = {
            q["id"]: q["id"] in body.answers and mark(q, body.answers[q["id"]])
            for q in questions
        }
        limit = quiz["time_limit_s"]
        late = bool(limit) and now - datetime.fromisoformat(quiz["created_at"]) > timedelta(
            seconds=limit + LATE_GRACE_S
        )
        attempt_id = store.insert(db, "attempts", {
            "learner_id": me, "quiz_id": quiz_id, "answers": json.dumps(body.answers),
            "score": sum(marks.values()), "total": len(questions), "late": int(late),
            "started_at": quiz["created_at"], "submitted_at": now.isoformat(),
        })
        for q in questions:
            store.insert(db, "marks", {
                "attempt_id": attempt_id, "question_id": q["id"], "learner_id": me,
                "correct": int(marks[q["id"]]), "document": q["document"],
                "chapter": q["chapter"], "section": q["section"],
                "answered_at": now.isoformat(),
            })
        return results(db, me, quiz_id, store.one(db, "attempts", me, attempt_id))


@router.get("/quizzes/{quiz_id}/results", response_model=QuizResult)
def get_results(quiz_id: int, request: Request, me: Me):
    with database(request) as db:
        quiz_or_404(db, me, quiz_id)
        done = store.rows(db, "attempts", me, {"quiz_id": quiz_id})
        if not done:
            raise HTTPException(409, "Submit the quiz before asking for its answers.")
        return results(db, me, quiz_id, done[0])


# --- practice --------------------------------------------------------------------------------


@router.post("/practice/generate", response_model=PracticeBatch)
def practice(body: PracticeGenerate, request: Request, me: Me):
    retriever = retriever_of(request)
    topic, document, missed, focus = body.topic, body.document, [], None
    with database(request) as db:
        existing = asked_before(db, me)
        if body.from_mistakes:
            filters = {"document": body.document, "chapter": body.chapter}
            weak = progress.weakest(progress.topics(store.rows(db, "marks", me, filters, "rowid")))
            if weak is None:
                raise HTTPException(409, "No wrong quiz answers are recorded yet. Take a quiz.")
            focus = weak["section"]
            topic, document = focus, weak["document"]
            missed = [
                f"{q['text']} (correct answer: {shown(q, q['answer'])})"
                for q in store.recent_misses(db, me, focus)
            ]
    allow_generation(request, me)
    with generation(request, "practice") as stats:
        found = generate.questions(
            retriever, request.app.state.generate, topic=topic, document=document,
            chapter=None if body.from_mistakes else body.chapter, count=body.count,
            kinds=list(dict.fromkeys(body.kinds)), difficulty=body.difficulty,
            existing=existing, base=None if body.from_mistakes else body.question,
            missed=missed, stats=stats,
        )
    now = clock().isoformat()
    out = []
    with database(request, write=True) as db:
        for q, row in zip(found, question_rows(me, found, None, now), strict=True):
            row_id = store.insert(db, "questions", row)
            out.append({
                **q, "id": row_id, "origin": "generated", "answer": shown(q, q["answer"]),
                "ref": {k: q[k] for k in ("document", "chapter", "section", "page", "page_end")},
            })
    return PracticeBatch(
        questions=out, rejected=len(stats["rejected"]), duplicates=stats["duplicates"],
        focus=focus,
    )


# --- progress --------------------------------------------------------------------------------


def records(request: Request, me: str, filters: dict) -> tuple:
    with database(request) as db:
        cards = store.rows(db, "cards", me, filters)
        ids = {c["id"] for c in cards}
        reviews = [r for r in store.rows(db, "reviews", me) if r["card_id"] in ids]
        marks = store.rows(db, "marks", me, filters, "rowid")
        attempts = store.rows(db, "attempts", me)
        quizzes = store.rows(db, "quizzes", me)
    if any(filters.values()):  # keep the quizzes that have an answer inside the selection
        chosen = {m["attempt_id"] for m in marks}
        attempts = [a for a in attempts if a["id"] in chosen]
        quizzes = [q for q in quizzes if q["id"] in {a["quiz_id"] for a in attempts}]
    return cards, reviews, quizzes, attempts, marks


@router.get("/progress")
def get_progress(
    request: Request, me: Me, document: str | None = None, chapter: str | None = None,
    section: str | None = None,
) -> dict:
    filters = {"document": document, "chapter": chapter, "section": section}
    return progress.overview(*records(request, me, filters), clock())


@router.get("/progress/topics", response_model=Topics)
def get_topics(
    request: Request, me: Me, document: str | None = None, chapter: str | None = None,
):
    marks = records(request, me, {"document": document, "chapter": chapter})[4]
    return Topics(sections=progress.topics(marks), chapters=progress.chapters(marks))


@router.get("/recommendations")
def get_recommendations(request: Request, me: Me) -> list[dict]:
    cards, _, _, _, marks = records(request, me, {})
    now = clock().isoformat()
    return progress.recommendations(
        progress.topics(marks), sum(c["due"] <= now for c in cards)
    )
