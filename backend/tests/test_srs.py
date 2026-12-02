"""Scheduling with the real FSRS implementation (fsrs package)."""

from datetime import UTC, datetime, timedelta

import pytest
from fsrs import Scheduler

from app.learning import srs

NOW = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture(autouse=True)
def exact_intervals(monkeypatch):
    monkeypatch.setattr(srs, "scheduler", Scheduler(enable_fuzzing=False))


def test_a_new_card_is_due_at_once():
    state, due = srs.new_state(NOW)
    assert due == NOW.isoformat() and srs.is_new(state) and not srs.is_mastered(state)


def intervals(state, now):
    return {
        rating: datetime.fromisoformat(srs.review(state, rating, now)[1]) - now
        for rating in srs.RATINGS
    }


def test_ratings_order_the_next_interval():
    first = intervals(srs.new_state(NOW)[0], NOW)
    assert first["again"] < first["hard"] < first["good"] < first["easy"]
    seasoned, due = srs.review(srs.new_state(NOW)[0], "easy", NOW)
    later = datetime.fromisoformat(due)
    second = intervals(seasoned, later)
    assert second["again"] < second["hard"] < second["good"] < second["easy"]
    assert second["again"] < timedelta(days=1) < second["hard"]


def test_repeated_good_reviews_lengthen_the_interval_until_mastered():
    state, now, gaps = srs.new_state(NOW)[0], NOW, []
    for _ in range(7):
        state, due = srs.review(state, "good", now)
        gaps.append(datetime.fromisoformat(due) - now)
        now = datetime.fromisoformat(due)
    assert gaps == sorted(gaps) and gaps[-1] > timedelta(days=srs.MASTERED_DAYS)
    assert srs.is_mastered(state) and not srs.is_new(state)
    forgotten, _ = srs.review(state, "again", now)
    assert not srs.is_mastered(forgotten)
