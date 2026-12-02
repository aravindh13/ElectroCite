"""Progress and recommendations, computed from stored records. Pure functions; no model.

A recommendation states what the records show ("2 of 6 correct"), never anything about the
student.
"""

from collections import defaultdict
from datetime import datetime, timedelta

from app.learning import srs

MIN_ANSWERS = 3  # fewer answers than this say too little about a section
WEAK_BELOW = 60
STRONG_FROM = 80
WINDOW = 5  # improvement compares the latest WINDOW answers with the WINDOW before them
ACTIVITY_DAYS = 30


def percent(correct: int, total: int) -> int:
    return round(100 * correct / total)


def overview(cards: list, reviews: list, quizzes: list, attempts: list, marks: list,
             now: datetime) -> dict:
    stamp = now.isoformat()
    scores = [percent(a["score"], a["total"]) for a in attempts]
    first = (now - timedelta(days=ACTIVITY_DAYS - 1)).date()
    days = {(first + timedelta(days=n)).isoformat(): [0, 0] for n in range(ACTIVITY_DAYS)}
    for column, records, field in ((0, reviews, "reviewed_at"), (1, marks, "answered_at")):
        for r in records:
            if (day := r[field][:10]) in days:
                days[day][column] += 1
    correct = sum(m["correct"] for m in marks)
    return {
        "cards_total": len(cards),
        "cards_new": sum(srs.is_new(c["fsrs_state"]) for c in cards),
        "cards_due": sum(c["due"] <= stamp for c in cards),
        "cards_reviewed": sum(not srs.is_new(c["fsrs_state"]) for c in cards),
        "cards_mastered": sum(srs.is_mastered(c["fsrs_state"]) for c in cards),
        "reviews": len(reviews),
        "quiz_attempts": len(attempts),
        "quizzes_unfinished": len(quizzes) - len(attempts),
        "average_score": round(sum(scores) / len(scores)) if scores else None,
        "highest_score": max(scores, default=None),
        "answers_correct": correct,
        "answers_incorrect": len(marks) - correct,
        "activity": [{"date": d, "reviews": r, "answers": a} for d, (r, a) in days.items()],
    }


def topics(marks: list) -> list[dict]:
    """Per textbook section, from every scored quiz answer."""
    groups = defaultdict(list)
    for m in sorted(marks, key=lambda m: (m["answered_at"], m["attempt_id"], m["question_id"])):
        groups[(m["document"], m["chapter"], m["section"])].append(m["correct"])
    out = []
    for (document, chapter, section), results in groups.items():
        total, correct = len(results), sum(results)
        accuracy = percent(correct, total)
        if total < MIN_ANSWERS:
            status = "not_enough_data"
        elif accuracy < WEAK_BELOW:
            status = "weak"
        else:
            status = "strong" if accuracy >= STRONG_FROM else "developing"
        trend = None
        if total >= 2 * WINDOW:
            trend = {
                "previous": percent(sum(results[-2 * WINDOW:-WINDOW]), WINDOW),
                "latest": percent(sum(results[-WINDOW:]), WINDOW),
            }
        out.append({
            "document": document, "chapter": chapter, "section": section, "answered": total,
            "correct": correct, "accuracy": accuracy, "status": status, "improvement": trend,
        })
    return sorted(out, key=lambda t: (t["accuracy"], -t["answered"]))


def chapters(marks: list) -> list[dict]:
    groups = defaultdict(list)
    for m in marks:
        groups[(m["document"], m["chapter"])].append(m["correct"])
    return [
        {"document": d, "chapter": c, "answered": len(r), "correct": sum(r),
         "accuracy": percent(sum(r), len(r))}
        for (d, c), r in sorted(groups.items())
    ]


def weakest(found: list[dict]) -> dict | None:
    """The section to practise: a weak one first, otherwise the one with most wrong answers."""
    weak = [t for t in found if t["status"] == "weak"]
    if weak:
        return weak[0]
    wrong = [t for t in found if t["correct"] < t["answered"]]
    return max(wrong, key=lambda t: t["answered"] - t["correct"]) if wrong else None


def recommendations(found: list[dict], cards_due: int) -> list[dict]:
    out = []
    if cards_due:
        out.append({"kind": "review", "section": None, "document": None,
                    "message": f"{cards_due} flashcard(s) are due for review."})
    for t in [t for t in found if t["status"] == "weak"][:3]:
        out.append({
            "kind": "practise", "section": t["section"], "document": t["document"],
            "message": f"{t['section']}: {t['correct']} of {t['answered']} quiz answers "
                       "correct. Revise it and practise from your mistakes.",
        })
    return out
