"""Validation of generated study material. A fake model; the real solver."""

import pytest

from app.learning import generate
from tests.conftest import FakeRetriever, make_chunk

EVIDENCE = [make_chunk(1), make_chunk(2)]
KINDS = ["mcq", "true_false", "short", "numerical"]
MCQ = {
    "kind": "mcq", "text": "Which law relates voltage, current and resistance?",
    "options": ["Ohm's law", "Lenz's law", "Faraday's law", "Coulomb's law"], "answer_index": 0,
    "explanation": "Ohm's law is V = IR [C1].", "citations": ["C1"],
}
CARD = {
    "front": "What is the unit of resistance?", "back": "The ohm.", "category": "definition",
    "citations": ["C2"],
}


def check(item, difficulty="medium"):
    return generate.question(item, EVIDENCE, KINDS, difficulty)


def test_a_good_mcq_keeps_its_correct_option_and_takes_pages_from_our_metadata():
    q = check(MCQ)
    assert q["options"][q["answer"]] == "Ohm's law"
    assert sorted(q["options"]) == sorted(MCQ["options"])
    assert q["page"] == 78 and q["section"] == "3.5 Ohm's Law"
    assert q["explanation"] == "Ohm's law is V = IR."  # evidence IDs mean nothing to a student


@pytest.mark.parametrize(("change", "why"), [
    ({"options": ["a", "b", "c"]}, "four"),
    ({"options": ["a", "b", "c", "a"]}, "repeat"),
    ({"options": ["a", "b", "c", "All of the above"]}, "above"),
    ({"options": ["a", "b", "c", ""]}, "empty"),
    ({"answer_index": 4}, "range"),
    ({"answer_index": True}, "range"),
    ({"answer_index": [0, 1]}, "range"),
    ({"explanation": None}, "missing"),
    ({"citations": []}, "citation"),
    ({"citations": ["C9"]}, "citation"),
    ({"text": "What is stated on page 78?"}, "page"),
    ({"kind": "essay"}, "type"),
])
def test_malformed_items_are_rejected(change, why):
    with pytest.raises(generate.Invalid, match=why):
        check({**MCQ, **change})


def test_numerical_answer_key_comes_from_the_solver_not_the_model():
    q = check({
        "kind": "numerical", "citations": ["C1"], "answer": 999, "explanation": "wrong",
        "text": "A 10 Ω resistor carries 2 A. Find the voltage.", "difficulty": "hard",
    })
    assert q["answer"] == {"value": 20.0, "unit": "V", "kind": "voltage", "display": "20 V"}
    assert q["difficulty"] == "easy" and "wrong" not in q["explanation"]


@pytest.mark.parametrize(("text", "level"), [
    ("100 Ω and 200 Ω are in series. Find the total resistance.", "medium"),
    ("R1 = 1 kΩ and R2 = 3 kΩ are in series across 8 V. Find the voltage across R2.", "medium"),
    ("100 Ω and 200 Ω are in series across 6 V. Find the current.", "hard"),
])
def test_numerical_difficulty_follows_the_laws_needed(text, level):
    assert generate.numerical_key(text)[2] == level


@pytest.mark.parametrize("text", [
    "Find the current through a 10 Ω resistor.",
    "Find the time constant of 10 Ω and 5 µF.",
    "Describe how a resistor limits current.",
])
def test_unsolvable_numerical_questions_are_rejected(text):
    with pytest.raises(generate.Invalid, match="solver"):
        check({"kind": "numerical", "text": text, "citations": ["C1"]})


def test_true_false_needs_a_boolean():
    item = {
        "kind": "true_false", "text": "Current rises with voltage.", "answer": True,
        "explanation": "V = IR.", "citations": ["C1"],
    }
    assert check(item)["answer"] is True
    with pytest.raises(generate.Invalid):
        check({**item, "answer": "true"})


def test_duplicates_ignore_wording_noise_but_not_numbers_or_prefixes():
    assert generate.is_duplicate("What is Ohm's law?", ["what is ohm's  LAW"])
    assert not generate.is_duplicate("What is Ohm's law?", ["What is Kirchhoff's current law?"])
    asked = "A 10 Ω resistor carries 2 mA. Find the voltage."
    assert not generate.is_duplicate(asked.replace("mA", "MA"), [asked], numerical=True)
    assert not generate.is_duplicate(asked.replace("10", "20"), [asked], numerical=True)
    assert generate.is_duplicate(asked, [asked], numerical=True)


def run(items, **kw):
    calls = []

    def model(system, user):
        calls.append(user)
        return {"items": items}, {"input_tokens": 5, "output_tokens": None}

    stats = {}
    retriever = FakeRetriever([(c, 0.8) for c in EVIDENCE])
    out = generate.flashcards(retriever, model, topic="resistance", stats=stats, **kw)
    return out, stats, calls


def test_batch_drops_invalid_and_duplicate_items_and_reports_them():
    other = {**CARD, "front": "State Ohm's law.", "back": "V = IR."}
    out, stats, calls = run(
        [CARD, other, dict(CARD), {**CARD, "category": "poem"}, {**CARD, "citations": ["C7"]}],
        existing=["State Ohm's law"],
    )
    assert [c["front"] for c in out] == [CARD["front"]] and out[0]["page"] == 79
    assert stats["duplicates"] == 2 and len(stats["rejected"]) == 2
    assert len(calls) == 1 and "EXISTING ITEMS" in calls[0] and "[C1]" in calls[0]
    assert stats["input_tokens"] == 5 and stats["output_tokens"] is None


def test_nothing_valid_is_an_error_not_an_empty_success():
    with pytest.raises(generate.GenerationFailed):
        run([{**CARD, "citations": []}])


def test_an_unusable_reply_is_retried_once():
    replies = iter([ValueError("not json"), {"items": [CARD]}])

    def model(system, user):
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return reply, {}

    retriever = FakeRetriever([(c, 0.8) for c in EVIDENCE])
    assert generate.flashcards(retriever, model, topic="resistance")
    with pytest.raises(generate.GenerationFailed):
        generate.flashcards(retriever, lambda s, u: ({}, {}), topic="resistance")


def test_weak_evidence_refuses_before_calling_the_model():
    weak = FakeRetriever([(make_chunk(1), 0.1)])
    with pytest.raises(generate.NoEvidence):
        generate.flashcards(weak, lambda s, u: pytest.fail("model called"), topic="tomato soup")
    strong = FakeRetriever([(make_chunk(1), 0.9)])
    with pytest.raises(generate.NoEvidence, match="selected"):
        generate.evidence_for(strong, "resistance", chapter="Chapter 9")


def test_a_chapter_without_a_topic_uses_its_own_passages():
    retriever = FakeRetriever([(make_chunk(1), 0.8), (make_chunk(2, chapter="Chapter 4"), 0.8)])
    found = generate.evidence_for(retriever, None, chapter="Chapter 4")
    assert [c.chapter for c in found] == ["Chapter 4"] and retriever.searches == 0


def test_problem_lists_and_appendices_are_not_used_as_evidence():
    hits = [(make_chunk(1, section="Problems"), 0.9), (make_chunk(2, section="Appendix C"), 0.8),
            (make_chunk(3), 0.7)]
    found = generate.evidence_for(FakeRetriever(hits), "resistance")
    assert [c.section for c in found] == ["3.5 Ohm's Law"]
    with pytest.raises(generate.NoEvidence):
        generate.evidence_for(FakeRetriever(hits[:2]), "resistance")


def test_unused_values_do_not_make_total_resistance_hard():
    text = "A 12 V source feeds R1 = 40 Ω and R2 = 20 Ω in series. Find the total resistance."
    assert generate.numerical_key(text)[2] == "medium"
