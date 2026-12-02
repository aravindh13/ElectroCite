"""Spaced repetition: a thin wrapper over the FSRS reference implementation (py-fsrs).

Intervals come from FSRS and its default parameters. A card's scheduling state is stored as
JSON, so a review loads one state and applies one rating; history is never replayed.
"""

import json
from datetime import datetime

from fsrs import Card, Rating, Scheduler, State

scheduler = Scheduler()
RATINGS = {"again": Rating.Again, "hard": Rating.Hard, "good": Rating.Good, "easy": Rating.Easy}
MASTERED_DAYS = 21  # a card in review whose memory is expected to hold at least this long


def new_state(now: datetime) -> tuple[str, str]:
    """(state JSON, due ISO time) of a card that has never been reviewed: due at once."""
    card = Card(due=now)
    return json.dumps(card.to_dict()), card.due.isoformat()


def review(state: str, rating: str, now: datetime) -> tuple[str, str]:
    card, _ = scheduler.review_card(Card.from_dict(json.loads(state)), RATINGS[rating], now)
    return json.dumps(card.to_dict()), card.due.isoformat()


def is_new(state: str) -> bool:
    return json.loads(state)["last_review"] is None


def is_mastered(state: str) -> bool:
    data = json.loads(state)
    return data["state"] == State.Review.value and (data["stability"] or 0) >= MASTERED_DAYS
