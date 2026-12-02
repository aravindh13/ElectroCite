"""Context engineering: task types, follow-ups, evidence selection, prompt sections."""

import json
from pathlib import Path

import pytest

from app.context import build_context, resolve_follow_up, select_evidence, task_type
from app.solver import classify
from tests.conftest import make_chunk

QUESTIONS = json.loads((Path(__file__).parents[1] / "eval/questions.json").read_text("utf-8"))


@pytest.mark.parametrize(("question", "task"), [
    ("What is Ohm's law?", "definition"),
    ("Define avalanche breakdown.", "definition"),
    ("What is the difference between a series and a parallel circuit?", "comparison"),
    ("Compare silicon and germanium diodes", "comparison"),
    ("Explain how a Zener diode regulates voltage", "explanation"),
    ("What is the formula for power in a resistor?", "formula"),
    ("Find the current through a 10 Ω resistor with 20 V across it", "numerical"),
])
def test_task_types(question, task):
    assert task_type(question, classify(question)) == task


def test_every_eval_question_gets_a_task():
    for q in QUESTIONS:
        assert task_type(q["question"], classify(q["question"])) != "ambiguous"


@pytest.mark.parametrize("question", [
    "Explain its limitations", "What are its applications?", "Why does it saturate?",
    "And in parallel?", "What about germanium?", "Give an example", "What is the difference "
    "between them?",
])
def test_follow_ups_use_the_previous_question(question):
    query, previous, ambiguous = resolve_follow_up(question, "What is Ohm's law?")
    assert previous == "What is Ohm's law?" and query.startswith(previous) and not ambiguous


@pytest.mark.parametrize("question", [
    "Explain Zener breakdown", "What is a bipolar junction transistor?",
    "Explain Thevenin's theorem with an example", "What is a diode?",
])
def test_new_topics_are_not_follow_ups(question):
    assert resolve_follow_up(question, "What is Ohm's law?") == (question, None, False)


def test_a_reference_with_nothing_to_refer_to_is_ambiguous():
    assert resolve_follow_up("explain it", None) == ("explain it", None, True)
    assert resolve_follow_up("Explain its limitations", None)[2] is True
    assert resolve_follow_up("What is Ohm's law?", None)[2] is False


def test_eval_questions_are_never_follow_ups_or_ambiguous():
    for q in QUESTIONS:
        assert resolve_follow_up(q["question"], "What is a capacitor?")[1] is None, q["id"]


def test_select_evidence_drops_weak_passages_and_keeps_comparison_breadth():
    hits = [(make_chunk(i), s) for i, s in enumerate([0.9, 0.8, 0.7, 0.6, 0.2], start=1)]
    assert len(select_evidence(hits, "comparison", 0.4, 0.4)) == 4
    assert len(select_evidence(hits, "explanation", 0.4, 0.4)) == 4
    assert len(select_evidence(hits, "definition", 0.4, 0.4)) == 3
    assert select_evidence(hits[-1:], "explanation", 0.4, 0.4) == hits[-1:]  # never empty


def test_support_floor_applies_to_the_top_three_ranks_only():
    hits = [(make_chunk(i), s) for i, s in enumerate([0.9, 0.2, 0.05, 0.3, 0.5], start=1)]
    kept = select_evidence(hits, "explanation", 0.4, 0.1)
    # rank 2 supports; rank 3 is below the floor; rank 4 needs the full gate; rank 5 passes it
    assert [s for _, s in kept] == [0.9, 0.2, 0.5]


def test_comparison_keeps_the_second_concept_below_the_gate():
    hits = [(make_chunk(1), 0.8), (make_chunk(2), 0.15), (make_chunk(3), 0.12)]
    assert len(select_evidence(hits, "comparison", 0.4, 0.1)) == 3


def test_context_sections_in_order_and_no_assistant_text():
    chunk = make_chunk(1, content="V = I R\n\n\n   where   V in volts (V), R in Ω, for T < 25 °C")
    prompt, stats = build_context(
        "Explain its limitations", {"C1": chunk}, "explanation", previous="What is Ohm's law?",
    )
    order = ["STUDENT QUESTION", "CONVERSATION CONTEXT", "TEXTBOOK EVIDENCE", "TASK"]
    assert [prompt.index(s) for s in order] == sorted(prompt.index(s) for s in order)
    assert "not evidence" in prompt and "Previous student question: What is Ohm's law?" in prompt
    assert "V = I R\nwhere V in volts (V), R in Ω, for T < 25 °C" in prompt  # nothing lost
    assert "[C1] DC Electrical Circuit Analysis | 3.5 Ohm's Law | PDF page 78" in prompt
    assert stats == {"passages": 1, "context_chars": len(prompt)}


def test_mixed_task_forbids_calculating_and_numerical_carries_the_result():
    assert "Do not calculate" in build_context("q", {"C1": make_chunk()}, "mixed")[0]
    prompt = build_context("q", {"C1": make_chunk()}, "numerical", calculation='{"r": "2 A"}')[0]
    assert prompt.index("VERIFIED CALCULATION") > prompt.index("TEXTBOOK EVIDENCE")


@pytest.mark.parametrize("question", [
    "Can you give an example?", "Which one uses only two terminals?", "Can you explain that one?",
    "What are its units?", "How are those connected?",
])
def test_conversational_follow_ups(question):
    previous = "What is the difference between a potentiometer and a rheostat?"
    assert resolve_follow_up(question, previous)[1] == previous


@pytest.mark.parametrize("question", [
    "Can you explain Kirchhoff's current law?", "Which one is better, a BJT or a FET?",
    "Can you give an example of a clamper circuit?", "What is a depletion region?",
])
def test_unrelated_questions_start_a_new_topic(question):
    assert resolve_follow_up(question, "What is Ohm's law?") == (question, None, False)


def test_an_example_request_with_nothing_before_it_is_ambiguous():
    assert resolve_follow_up("Can you give an example?", None)[2] is True
    assert resolve_follow_up("Can you give an example of a clamper?", None)[2] is False
