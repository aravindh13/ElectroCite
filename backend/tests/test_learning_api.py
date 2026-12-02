"""The learning endpoints on a temporary database: fake retriever and model, real solver/FSRS."""

import pytest
from fastapi.testclient import TestClient

from app.learning import store
from app.main import app
from tests.conftest import FakeRetriever, make_chunk

BASE = "/api/v1/learning"
CARDS = [
    {"front": "What is the unit of resistance?", "back": "The ohm.", "category": "definition",
     "citations": ["C1"]},
    {"front": "State Ohm's law.", "back": "V = IR.", "category": "law", "citations": ["C2"]},
]
QUESTIONS = [
    {"kind": "mcq", "text": "Which law relates voltage, current and resistance?",
     "options": ["Ohm's law", "Lenz's law", "Faraday's law", "Coulomb's law"], "answer_index": 0,
     "explanation": "Ohm's law.", "citations": ["C1"]},
    {"kind": "true_false", "text": "Current rises when voltage rises.", "answer": True,
     "explanation": "V = IR.", "citations": ["C1"]},
    {"kind": "numerical", "text": "A 10 kΩ resistor has 20 V across it. Find the current.",
     "citations": ["C2"]},
]


@pytest.fixture
def api(tmp_path, monkeypatch):
    reply = {"items": CARDS}
    for name, value in {
        "retriever": FakeRetriever([(make_chunk(1), 0.8), (make_chunk(2), 0.7)]),
        "generate": lambda system, user: (dict(reply), {}),
        "learning_db": tmp_path / "learning.db",
        "generations": {},
    }.items():
        monkeypatch.setitem(app.state._state, name, value)
    client = TestClient(app)
    client.reply = reply
    client.headers["X-Learner-ID"] = client.post(f"{BASE}/learners").json()["token"]
    return client


def stranger(api):
    return {"X-Learner-ID": api.post(f"{BASE}/learners").json()["token"]}


def make_cards(api):
    api.reply["items"] = CARDS
    return api.post(f"{BASE}/flashcards/generate", json={"topic": "resistance"}).json()


def make_quiz(api, items=QUESTIONS):
    api.reply["items"] = items
    return api.post(f"{BASE}/quizzes/generate", json={"topic": "resistance"})


def key(quiz, right=True):
    out = {}
    for q in quiz["questions"]:
        if q["kind"] == "mcq":
            index = q["options"].index("Ohm's law")
            out[str(q["id"])] = index if right else (index + 1) % 4
        elif q["kind"] == "true_false":
            out[str(q["id"])] = right
        else:
            out[str(q["id"])] = "2 mA" if right else "2 A"
    return out


@pytest.mark.parametrize("token", ["", "guess", "x" * 100])
def test_unknown_learner_is_refused(api, token):
    assert api.get(f"{BASE}/flashcards", headers={"X-Learner-ID": token}).status_code == 401


def test_only_a_hash_of_the_token_is_stored(api):
    with store.connect(app.state.learning_db) as db:
        ids = [r["id"] for r in db.execute("SELECT id FROM learners")]
    assert api.headers["X-Learner-ID"] not in ids and len(ids[0]) == 64


def test_generated_cards_are_saved_with_sources_and_not_duplicated(api):
    batch = make_cards(api)
    assert [c["ref"]["page"] for c in batch["cards"]] == [78, 79]
    assert all(c["origin"] == "generated" and c["new"] for c in batch["cards"])
    again = make_cards(api)
    assert again["cards"] == [] and again["duplicates"] == 2
    assert len(api.get(f"{BASE}/flashcards").json()) == 2


def test_manual_cards_edit_and_delete(api):
    body = {"front": "What does a diode do?", "back": "Conducts one way."}
    made = api.post(f"{BASE}/flashcards", json=body)
    assert made.status_code == 201 and made.json()["origin"] == "manual"
    assert made.json()["ref"] is None
    assert api.post(f"{BASE}/flashcards", json=body).status_code == 409
    sourced = {"front": "Q2", "back": "A", "document": "DC Electrical Circuit Analysis"}
    assert api.post(f"{BASE}/flashcards", json={**sourced, "page": 78}).json()["ref"]["page"] == 78
    assert api.post(f"{BASE}/flashcards", json={**sourced, "page": 999}).status_code == 422
    card = make_cards(api)["cards"][0]
    edited = api.patch(f"{BASE}/flashcards/{card['id']}", json={"back": "Ohm (Ω)."}).json()
    assert edited["origin"] == "edited" and edited["ref"] == card["ref"]
    clash = api.patch(f"{BASE}/flashcards/{card['id']}", json={"front": body["front"]})
    assert clash.status_code == 409
    assert api.delete(f"{BASE}/flashcards/{card['id']}").status_code == 204
    assert api.delete(f"{BASE}/flashcards/{card['id']}").status_code == 404


def test_review_schedules_records_history_and_ignores_a_resend(api):
    card = make_cards(api)["cards"][0]
    send = {"card_id": card["id"], "rating": "easy", "key": "press-0001"}
    first = api.post(f"{BASE}/reviews", json=send).json()
    assert first["due"] > card["due"]
    assert api.post(f"{BASE}/reviews", json=send).json() == first
    assert len(api.get(f"{BASE}/reviews/history").json()) == 1
    due = api.get(f"{BASE}/flashcards/due").json()
    assert card["id"] not in [c["id"] for c in due] and len(due) == 1
    with store.connect(app.state.learning_db) as db:  # a fresh connection: it was persisted
        row = db.execute("SELECT * FROM reviews").fetchone()
        assert row["state_before"] != row["state_after"] and row["due_after"] == first["due"]
    api.delete(f"{BASE}/flashcards/{card['id']}")
    assert api.get(f"{BASE}/reviews/history").json() == []


def test_quiz_hides_answers_until_submitted(api):
    quiz = make_quiz(api).json()
    assert [q["kind"] for q in quiz["questions"]] == ["mcq", "true_false", "numerical"]
    for view in (quiz, api.get(f"{BASE}/quizzes/{quiz['id']}").json()):
        for q in view["questions"]:
            assert set(q) == {"id", "kind", "text", "options", "difficulty", "origin"}
    assert api.get(f"{BASE}/quizzes/{quiz['id']}/results").status_code == 409


def test_quiz_is_scored_once(api):
    quiz = make_quiz(api).json()
    url = f"{BASE}/quizzes/{quiz['id']}"
    answers = key(quiz)
    answers.pop(str(quiz["questions"][1]["id"]))  # unanswered counts as wrong
    result = api.post(f"{url}/submit", json={"answers": answers}).json()
    assert (result["score"], result["total"], result["late"]) == (2, 3, False)
    assert result["questions"][2]["correct_answer"] == "2 mA"
    assert result["questions"][1]["your_answer"] is None
    assert api.post(f"{url}/submit", json={"answers": key(quiz, False)}).json() == result
    assert api.get(f"{url}/results").json() == result
    progress = api.get(f"{BASE}/progress").json()
    assert progress["quiz_attempts"] == 1 and progress["answers_correct"] == 2
    assert progress["average_score"] == 67 and progress["answers_incorrect"] == 1


@pytest.mark.parametrize(("given", "right"), [
    ("2 mA", True), ("0.002 A", True), ("0.002", True), ("2.01 mA", True),
    ("2 A", False), ("2 MA", False), ("2 mV", False), ("2", False), ("two", False),
])
def test_numerical_scoring_respects_units(api, given, right):
    quiz = make_quiz(api).json()
    body = {"answers": {str(quiz["questions"][2]["id"]): given}}
    result = api.post(f"{BASE}/quizzes/{quiz['id']}/submit", json=body).json()
    assert result["questions"][2]["correct"] is right


def test_booleans_and_indexes_are_not_interchangeable(api):
    quiz = make_quiz(api).json()
    mcq, tf = quiz["questions"][0]["id"], quiz["questions"][1]["id"]
    url = f"{BASE}/quizzes/{quiz['id']}/submit"
    assert api.post(url, json={"answers": {"999999": 0}}).status_code == 422
    assert api.post(url, json={"answers": {str(mcq): True, str(tf): 1}}).json()["score"] == 0


def test_learners_cannot_see_or_change_each_others_records(api):
    card = make_cards(api)["cards"][0]
    quiz = make_quiz(api).json()
    other = stranger(api)
    assert api.get(f"{BASE}/flashcards", headers=other).json() == []
    assert api.get(f"{BASE}/quizzes", headers=other).json() == []
    for call in (
        api.patch(f"{BASE}/flashcards/{card['id']}", json={"back": "x"}, headers=other),
        api.delete(f"{BASE}/flashcards/{card['id']}", headers=other),
        api.post(f"{BASE}/reviews", headers=other,
                 json={"card_id": card["id"], "rating": "good", "key": "press-0002"}),
        api.get(f"{BASE}/quizzes/{quiz['id']}", headers=other),
        api.post(f"{BASE}/quizzes/{quiz['id']}/submit", json={"answers": {}}, headers=other),
        api.get(f"{BASE}/quizzes/{quiz['id']}/results", headers=other),
    ):
        assert call.status_code == 404
    assert api.get(f"{BASE}/progress", headers=other).json()["cards_total"] == 0


def test_practice_from_mistakes_targets_the_weakest_section(api, monkeypatch):
    assert api.post(f"{BASE}/practice/generate", json={"from_mistakes": True}).status_code == 409
    quiz = make_quiz(api).json()
    api.post(f"{BASE}/quizzes/{quiz['id']}/submit", json={"answers": key(quiz, False)})
    prompts = []
    new = {"kind": "short", "text": "Why does a larger resistance reduce current?",
           "answer": "Because I = V/R.", "explanation": "Ohm's law.", "citations": ["C1"]}

    def model(system, user):
        prompts.append(user)
        return {"items": [{**QUESTIONS[2], "kind": "numerical"}, new]}, {}

    monkeypatch.setitem(app.state._state, "generate", model)
    searches = app.state.retriever.searches
    body = api.post(f"{BASE}/practice/generate", json={"from_mistakes": True}).json()
    assert body["focus"] == "3.5 Ohm's Law" and app.state.retriever.searches > searches
    assert [q["text"] for q in body["questions"]] == [new["text"]] and body["duplicates"] == 1
    assert body["questions"][0]["answer"] == "Because I = V/R."
    assert "ANSWERED WRONGLY" in prompts[0] and "correct answer:" in prompts[0]
    assert api.headers["X-Learner-ID"] not in prompts[0]


def test_generation_is_rate_limited_per_learner(api):
    codes = [make_quiz(api).status_code for _ in range(7)]
    assert codes[0] == 201 and codes[-1] == 429
    assert make_cards(api)["detail"].startswith("Too many")


def test_a_failed_generation_stores_nothing(api):
    api.reply["items"] = [{**CARDS[0], "citations": []}]
    r = api.post(f"{BASE}/flashcards/generate", json={"topic": "resistance"})
    assert r.status_code == 502 and api.get(f"{BASE}/flashcards").json() == []
    assert api.post(f"{BASE}/flashcards/generate", json={}).status_code == 422


def test_logs_carry_no_token_or_content(api, caplog):
    with caplog.at_level("INFO", logger="app.learning"):
        make_cards(api)
    assert '"endpoint": "flashcards"' in caplog.text
    assert api.headers["X-Learner-ID"] not in caplog.text and "Ohm" not in caplog.text


def test_a_transaction_rolls_back_on_error(api):
    with pytest.raises(RuntimeError):
        with store.connect(app.state.learning_db, write=True) as db:
            store.create_learner(db, "now")
            raise RuntimeError("boom")
    with store.connect(app.state.learning_db) as db:
        assert db.execute("SELECT COUNT(*) FROM learners").fetchone()[0] == 1


def test_catalog_lists_books_chapters_and_sections(api):
    assert api.get(f"{BASE}/catalog").json() == {
        "DC Electrical Circuit Analysis": {"Chapter 3": ["3.5 Ohm's Law"]}
    }
