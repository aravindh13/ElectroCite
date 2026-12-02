"""SQLite persistence for learner records. Every read and write is scoped by learner_id.

One connection per unit of work: `with connect(path, write=True) as db:` commits on success and
rolls back on any exception. Progress is derived from these rows; there are no counters to keep.
"""

import hashlib
import json
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS learners (id TEXT PRIMARY KEY, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cards (
  id INTEGER PRIMARY KEY, learner_id TEXT NOT NULL REFERENCES learners(id) ON DELETE CASCADE,
  front TEXT NOT NULL, back TEXT NOT NULL, front_hash TEXT NOT NULL, category TEXT NOT NULL,
  difficulty TEXT NOT NULL, origin TEXT NOT NULL, document TEXT, chapter TEXT, section TEXT,
  page INTEGER, page_end INTEGER, fsrs_state TEXT NOT NULL, due TEXT NOT NULL,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE (learner_id, front_hash));
CREATE INDEX IF NOT EXISTS cards_due ON cards (learner_id, due);
CREATE TABLE IF NOT EXISTS reviews (
  id INTEGER PRIMARY KEY, card_id INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
  learner_id TEXT NOT NULL, submission_key TEXT NOT NULL, rating TEXT NOT NULL,
  reviewed_at TEXT NOT NULL, state_before TEXT NOT NULL, state_after TEXT NOT NULL,
  due_after TEXT NOT NULL, UNIQUE (learner_id, submission_key));
CREATE INDEX IF NOT EXISTS reviews_time ON reviews (learner_id, reviewed_at);
CREATE TABLE IF NOT EXISTS quizzes (
  id INTEGER PRIMARY KEY, learner_id TEXT NOT NULL REFERENCES learners(id) ON DELETE CASCADE,
  topic TEXT NOT NULL, document TEXT, chapter TEXT, difficulty TEXT NOT NULL,
  question_count INTEGER NOT NULL, time_limit_s INTEGER, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS questions (
  id INTEGER PRIMARY KEY, quiz_id INTEGER REFERENCES quizzes(id) ON DELETE CASCADE,
  learner_id TEXT NOT NULL REFERENCES learners(id) ON DELETE CASCADE, kind TEXT NOT NULL,
  text TEXT NOT NULL, options TEXT, answer TEXT NOT NULL, explanation TEXT NOT NULL,
  difficulty TEXT NOT NULL, origin TEXT NOT NULL, text_hash TEXT NOT NULL, document TEXT,
  chapter TEXT, section TEXT, page INTEGER, page_end INTEGER, prompt_version TEXT NOT NULL,
  created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS questions_quiz ON questions (learner_id, quiz_id);
CREATE TABLE IF NOT EXISTS attempts (
  id INTEGER PRIMARY KEY, learner_id TEXT NOT NULL REFERENCES learners(id) ON DELETE CASCADE,
  quiz_id INTEGER NOT NULL UNIQUE REFERENCES quizzes(id) ON DELETE CASCADE,
  answers TEXT NOT NULL, score INTEGER NOT NULL, total INTEGER NOT NULL, late INTEGER NOT NULL,
  started_at TEXT NOT NULL, submitted_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS marks (
  attempt_id INTEGER NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
  question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
  learner_id TEXT NOT NULL, correct INTEGER NOT NULL, document TEXT, chapter TEXT,
  section TEXT, answered_at TEXT NOT NULL, PRIMARY KEY (attempt_id, question_id));
CREATE INDEX IF NOT EXISTS marks_section ON marks (learner_id, section);
"""

_ready: set[str] = set()


@contextmanager
def connect(path: Path, write: bool = False):
    db = sqlite3.connect(path if path.exists() else _create(path), timeout=10)
    try:
        db.row_factory = sqlite3.Row
        db.isolation_level = None  # transactions are explicit below
        db.execute("PRAGMA foreign_keys = ON")
        if str(path) not in _ready:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(SCHEMA)
            _ready.add(str(path))
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        try:
            yield db
        except BaseException:
            db.execute("ROLLBACK")
            raise
        db.execute("COMMIT")
    finally:
        db.close()


def _create(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ready.discard(str(path))
    return path


def insert(db, table: str, row: dict) -> int:
    """Table and column names come from this codebase, never from a request."""
    columns, marks = ", ".join(row), ", ".join("?" * len(row))
    return db.execute(
        f"INSERT INTO {table} ({columns}) VALUES ({marks})", list(row.values())
    ).lastrowid


def rows(db, table: str, learner: str, filters: dict | None = None, order: str = "id"):
    """The learner's rows of a table, optionally filtered by equality on known columns."""
    where, values = ["learner_id = ?"], [learner]
    for column, value in (filters or {}).items():
        if value is not None:
            where.append(f"{column} = ?")
            values.append(value)
    sql = f"SELECT * FROM {table} WHERE {' AND '.join(where)} ORDER BY {order}"
    return [dict(r) for r in db.execute(sql, values)]


def one(db, table: str, learner: str, row_id: int) -> dict | None:
    found = rows(db, table, learner, {"id": row_id})
    return found[0] if found else None


# --- learners --------------------------------------------------------------------------------


def learner_id(token: str) -> str:
    """Only a hash of the browser's token is stored."""
    return hashlib.sha256(token.encode()).hexdigest()


def create_learner(db, now: str) -> str:
    token = secrets.token_hex(16)
    db.execute("INSERT INTO learners (id, created_at) VALUES (?, ?)", (learner_id(token), now))
    return token


def learner_exists(db, learner: str) -> bool:
    return db.execute("SELECT 1 FROM learners WHERE id = ?", (learner,)).fetchone() is not None


# --- questions -------------------------------------------------------------------------------


def question_row(row: dict) -> dict:
    return {
        **row,
        "options": json.loads(row["options"]) if row["options"] else None,
        "answer": json.loads(row["answer"]),
    }


def recent_misses(db, learner: str, section: str, limit: int = 5) -> list[dict]:
    found = db.execute(
        "SELECT q.* FROM marks m JOIN questions q ON q.id = m.question_id "
        "WHERE m.learner_id = ? AND m.section = ? AND m.correct = 0 "
        "ORDER BY m.answered_at DESC LIMIT ?",
        (learner, section, limit),
    )
    return [question_row(dict(r)) for r in found]
