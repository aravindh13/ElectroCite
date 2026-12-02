"""English, Tamil and bilingual answers: mechanical checks, with a fake model."""

import pytest

from app.context import build_context, detect_language, resolve_follow_up, strip_language
from app.pipeline import ENGLISH_ONLY, run_chat
from app.schemas import ChatRequest
from app.spell import correct, vocabulary
from tests.conftest import FakeRetriever, make_chunk
from tests.test_components import State

TAMIL = "ஓம் விதி (Ohm's law): $V = IR$, V என்பது மின்னழுத்தம் [C1]."
ENGLISH = "**English**\nOhm's law says voltage equals current times resistance: $V = IR$ [C1]."
BOTH = f"{ENGLISH}\n\n**தமிழ்**\n{TAMIL}"


def model(*answers):
    calls = []

    def generate(system, user):
        if "search query" in system:
            return {"query": "What is Ohm's law?"}, {}
        calls.append(user)
        text = answers[min(len(calls), len(answers)) - 1]
        return {"answer_markdown": text, "citations": ["C1"], "evidence_status": "sufficient"}, {}

    return generate, calls


def ask(question, generate, **kw):
    state = State(FakeRetriever([(make_chunk(1), 0.8)]), generate)
    return run_chat(ChatRequest(question=question, **kw), state, "r"), state


@pytest.mark.parametrize("question, language", [
    ("Explain Ohm's law", "en"),
    ("Explain Ohm's law in Tamil", "ta"),
    ("ஓம் விதி என்றால் என்ன?", "ta"),
    ("ஓம் விதி explain in English", "en"),
    ("Explain a PN junction diode in both languages", "both"),
])
def test_language_detection(question, language):
    assert detect_language(question) == language
    assert detect_language(question, "ta") == "ta"  # an explicit choice wins


def test_prompt_carries_the_language_rules_and_english_does_not():
    evidence = {"C1": make_chunk(1)}
    assert "never translate" in build_context("q", evidence, language="ta")[0]
    assert "LANGUAGE" not in build_context("q", evidence)[0]
    assert strip_language("Explain Ohm's law in Tamil") == "Explain Ohm's law"


@pytest.mark.parametrize("question, answer", [
    ("Explain Ohm's law in Tamil", TAMIL),
    ("Explain Ohm's law in both languages", BOTH),
])
def test_good_answers_pass(question, answer):
    generate, calls = model(answer)
    response, _ = ask(question, generate)
    assert response.evidence_status == "sufficient" and len(calls) == 1
    assert "$V = IR$" in response.answer


@pytest.mark.parametrize("question, bad", [
    ("Explain Ohm's law in Tamil", ENGLISH),  # no Tamil
    ("Explain Ohm's law in Tamil", "மின்னழுத்தம் $V = மின் R$ [C1]."),  # translated formula
    ("Explain Ohm's law in both languages", f"{ENGLISH}\n\n**தமிழ்**\nவிதி $V = I/R$ [C1]."),
])
def test_bad_answers_are_regenerated_then_refused(question, bad):
    generate, calls = model(bad)
    response, _ = ask(question, generate)
    assert response.evidence_status == "insufficient" and len(calls) == 2


def test_tamil_script_question_is_searched_in_english():
    generate, calls = model(TAMIL)
    response, state = ask("ஓம் விதி என்றால் என்ன?", generate)
    assert state.retriever.queries == ["What is Ohm's law?"]
    assert "ஓம் விதி என்றால் என்ன?" in calls[0] and response.language == "ta"


def test_cache_is_keyed_by_language():
    generate, calls = model(ENGLISH, TAMIL)
    first, state = ask("Explain Ohm's law", generate)
    second = run_chat(ChatRequest(question="Explain Ohm's law", language="ta"), state, "r")
    assert len(calls) == 2 and first.answer != second.answer


@pytest.mark.parametrize("previous, question", [
    ("Explain Ohm's law", "ஓம் விதி என்றால் என்ன?"),
    ("ஓம் விதி என்றால் என்ன?", "What is a Zener diode?"),
])
def test_switching_language_does_not_glue_questions_together(previous, question):
    assert resolve_follow_up(question, previous)[1] is None


def test_spelling_correction_leaves_tamil_alone():
    vocab = vocabulary(["resistance voltage current"])
    assert correct("ஓம் விதி என்றால் என்ன?", vocab)[0] == "ஓம் விதி என்றால் என்ன?"


def test_numerical_answer_says_it_is_english_only():
    generate, _ = model(ENGLISH)
    response, _ = ask("Find the current when 10 V is across 5 ohm", generate, language="ta")
    assert response.answer.endswith(ENGLISH_ONLY)
