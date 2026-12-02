"""Statistics from fixed records."""

from datetime import UTC, datetime

from app.learning import progress, srs

NOW = datetime(2026, 3, 10, 12, tzinfo=UTC)


def marks(section, results):
    return [
        {"document": "D", "chapter": "Chapter 1", "section": section, "correct": c,
         "answered_at": f"2026-03-0{1 + i // 10}T00:00:{i:02d}+00:00", "attempt_id": 1,
         "question_id": i}
        for i, c in enumerate(results)
    ]


def test_empty_learner():
    out = progress.overview([], [], [], [], [], NOW)
    assert out["cards_total"] == out["quiz_attempts"] == 0
    assert out["average_score"] is None and out["highest_score"] is None
    assert len(out["activity"]) == 30 and out["activity"][-1]["date"] == "2026-03-10"
    assert progress.topics([]) == [] and progress.recommendations([], 0) == []


def test_totals():
    state, due = srs.new_state(NOW)
    reviewed, later = srs.review(state, "easy", NOW)
    out = progress.overview(
        [{"fsrs_state": state, "due": due}, {"fsrs_state": reviewed, "due": later}],
        [{"reviewed_at": NOW.isoformat()}], [1, 2, 3],
        [{"score": 1, "total": 2}, {"score": 3, "total": 3}], marks("S", [1, 0, 1]), NOW,
    )
    assert (out["cards_total"], out["cards_new"], out["cards_due"], out["cards_reviewed"]) == (
        2, 1, 1, 1,
    )
    assert (out["average_score"], out["highest_score"], out["quizzes_unfinished"]) == (75, 100, 1)
    assert (out["answers_correct"], out["answers_incorrect"]) == (2, 1)
    assert out["activity"][-1] == {"date": "2026-03-10", "reviews": 1, "answers": 0}


def test_section_status_needs_enough_answers():
    found = {t["section"]: t for t in progress.topics(
        marks("weak", [0, 0, 1]) + marks("strong", [1, 1, 1, 1, 0]) + marks("mid", [1, 1, 0])
        + marks("few", [0, 0])
    )}
    assert {k: t["status"] for k, t in found.items()} == {
        "weak": "weak", "strong": "strong", "mid": "developing", "few": "not_enough_data",
    }
    assert found["strong"]["accuracy"] == 80 and found["weak"]["improvement"] is None
    assert progress.chapters(marks("a", [1, 0]))[0]["accuracy"] == 50


def test_improvement_compares_the_last_two_windows():
    trend = progress.topics(marks("S", [1, 1, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1]))[0]["improvement"]
    assert trend == {"previous": 0, "latest": 100}


def test_weakest_section_and_recommendations_come_from_records():
    found = progress.topics(marks("A", [0, 0, 0]) + marks("B", [0, 0, 1]) + marks("C", [1, 1, 1]))
    assert progress.weakest(found)["section"] == "A"
    advice = progress.recommendations(found, 4)
    assert advice[0]["kind"] == "review" and "4" in advice[0]["message"]
    assert [a["section"] for a in advice[1:]] == ["A", "B"] and "0 of 3" in advice[1]["message"]
    assert progress.weakest(progress.topics(marks("D", [1, 0])))["section"] == "D"
    assert progress.weakest(progress.topics(marks("E", [1, 1]))) is None
