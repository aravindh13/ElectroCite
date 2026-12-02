import json

import pytest
from fastapi.testclient import TestClient

from app import numerical
from app.config import settings
from app.llm import LLMError, error_kind, generate_json
from app.main import app
from app.pipeline import finalize
from app.retrieval import LRU, RetrievalError
from app.spell import vocabulary
from tests.conftest import FakeRetriever, make_chunk


@pytest.fixture
def client(hits, monkeypatch):
    monkeypatch.setitem(app.state._state, "retriever", FakeRetriever(hits))
    monkeypatch.setitem(
        app.state._state,
        "generate",
        lambda s, u: (
            {
                "answer_markdown": "V = IR [C1].",
                "citations": ["C1"],
                "evidence_status": "sufficient",
            },
            {"input_tokens": 1, "output_tokens": 1},
        ),
    )
    monkeypatch.setitem(app.state._state, "cache", LRU(256))
    monkeypatch.setitem(app.state._state, "conversations", LRU(512))
    return TestClient(app)  # no `with`: the lifespan (model loading) does not run


def test_chat_contract(client):
    r = client.post("/api/v1/chat", json={"question": "Explain Ohm's law", "conversation_id": None})
    assert r.status_code == 200
    body = r.json()
    assert body["evidence_status"] == "sufficient" and body["conversation_id"]
    assert body["sources"][0]["page"] == 78


@pytest.mark.parametrize("question", ["", "   ", "x" * 1001])
def test_bad_questions_are_rejected(client, question):
    assert client.post("/api/v1/chat", json={"question": question}).status_code == 422


def test_llm_failure_is_an_error_not_an_answer(client, monkeypatch):
    def fail(system, user):
        raise LLMError("provider down")

    monkeypatch.setitem(app.state._state, "generate", fail)
    r = client.post("/api/v1/chat", json={"question": "q"})
    assert r.status_code == 502 and "provider down" in r.json()["detail"]


def test_missing_index_gives_503(client, monkeypatch):
    monkeypatch.setitem(app.state._state, "retriever", None)
    assert client.post("/api/v1/chat", json={"question": "q"}).status_code == 503
    assert client.get("/api/v1/health").json()["index_ready"] is False


def test_missing_key_is_reported_without_network():
    empty = settings.model_copy(update={"llm_provider": "openai", "openai_api_key": ""})
    with pytest.raises(LLMError, match="OPENAI_API_KEY"):
        generate_json(empty, "s", "u")


def test_repeated_question_is_served_from_cache(client, monkeypatch):
    first = client.post("/api/v1/chat", json={"question": "Explain Ohm's law"}).json()
    monkeypatch.setitem(app.state._state, "generate", lambda s, u: pytest.fail("LLM called"))
    again = client.post("/api/v1/chat", json={"question": "  explain OHM'S law "}).json()
    assert again["answer"] == first["answer"] and again["sources"] == first["sources"]
    assert app.state.retriever.searches == 1


def test_rebuilt_index_invalidates_cached_answers(client, hits, monkeypatch):
    client.post("/api/v1/chat", json={"question": "Explain Ohm's law"})
    monkeypatch.setitem(app.state._state, "retriever", FakeRetriever(hits, index_version="v2"))
    client.post("/api/v1/chat", json={"question": "Explain Ohm's law"})
    assert app.state.retriever.searches == 1  # the new index was searched, not the cache


def test_fallbacks_are_not_cached(client, hits, monkeypatch):
    monkeypatch.setitem(app.state._state, "retriever", FakeRetriever(hits, gate=0.99))
    for _ in range(2):
        assert client.post("/api/v1/chat", json={"question": "q"}).json()["sources"] == []
    assert app.state.retriever.searches == 2


# --- Phase 3: numerical routing, spelling ------------------------------------------------------

OHM = "Calculate the current through a 10 ohm resistor connected to a 20V supply."


@pytest.fixture
def fresh_formula_cache(monkeypatch):
    monkeypatch.setattr(numerical, "_cache", {})


def explanation(text):
    return lambda s, u: ({"answer_markdown": text, "citations": ["C1"]}, {"input_tokens": 3})


def test_numerical_question_is_solved_not_generated(client, fresh_formula_cache, monkeypatch):
    monkeypatch.setitem(app.state._state, "generate", explanation("By Ohm's law [C1], I = V/R."))
    body = client.post("/api/v1/chat", json={"question": OHM}).json()
    solution = body["solution"]
    assert solution["status"] == "success" and solution["calculation"]["result"] == 2
    assert solution["calculation"]["display"] == "2 A"
    assert solution["validation"] == {
        "mathematical": True, "units": True, "electrical": True, "notes": []
    }
    assert solution["sources"][0]["page"] == 78 and body["evidence_status"] == "sufficient"
    assert body["answer"] == solution["explanation"] == "By Ohm's law [C1], I = V/R."


def test_explanation_with_a_new_number_is_discarded(client, fresh_formula_cache, monkeypatch):
    monkeypatch.setitem(app.state._state, "generate", explanation("The current is 3 A [C1]."))
    body = client.post("/api/v1/chat", json={"question": OHM}).json()
    assert body["solution"]["explanation"] is None
    assert "**2 A**" in body["answer"] and "3 A" not in body["answer"]


def test_llm_failure_still_returns_the_calculation(client, fresh_formula_cache, monkeypatch):
    def fail(system, user):
        raise LLMError("provider down")

    monkeypatch.setitem(app.state._state, "generate", fail)
    r = client.post("/api/v1/chat", json={"question": OHM})
    assert r.status_code == 200 and r.json()["solution"]["calculation"]["result"] == 2


def test_solve_endpoint(client, fresh_formula_cache):
    r = client.post("/api/v1/solve", json={"question": OHM})
    assert r.status_code == 200 and r.json()["calculation"]["unit"] == "A"
    missing = client.post("/api/v1/solve", json={"question": "Find the current in 10 Ω"}).json()
    assert missing["status"] == "underdetermined" and missing["calculation"] is None


def test_unsupported_problem_is_not_calculated(client, monkeypatch):
    monkeypatch.setitem(app.state._state, "generate", lambda s, u: pytest.fail("LLM called"))
    body = client.post(
        "/api/v1/chat", json={"question": "Calculate the reactance of 10 µF at 50 Hz."}
    ).json()
    assert body["solution"]["status"] == "unsupported" and body["evidence_status"] == "insufficient"
    assert app.state.retriever.searches == 0


def test_misspelled_question_is_corrected_and_reported(client, monkeypatch):
    monkeypatch.setattr(app.state.retriever, "vocab", vocabulary(["explain ohm law current"]),
                        raising=False)
    body = client.post("/api/v1/chat", json={"question": "Explian Ohms law"}).json()
    assert body["interpreted_question"] == "Explain Ohm's law"
    plain = client.post("/api/v1/chat", json={"question": "Explain Ohm's law"}).json()
    assert plain["interpreted_question"] is None


def test_unclear_word_gets_a_did_you_mean(client, hits, monkeypatch):
    weak = FakeRetriever(hits, gate=0.99)
    weak.vocab = vocabulary(["zener zener diode explain"])
    monkeypatch.setitem(app.state._state, "retriever", weak)
    body = client.post("/api/v1/chat", json={"question": "explain zenor diodes"}).json()
    assert body["evidence_status"] == "insufficient" and "did you mean zener" in body["answer"]


# --- Phase 4: conversation, harness, errors, observability ----------------------------------


def capture(replies):
    """A fake model that returns replies in turn and records every user prompt."""
    prompts = []

    def gen(system, user):
        prompts.append(user)
        return replies[min(len(prompts), len(replies)) - 1], {"input_tokens": None}

    return gen, prompts


GOOD = {"answer_markdown": "V = IR [C1].", "citations": ["C1"], "evidence_status": "sufficient"}


def test_follow_up_is_resolved_within_its_conversation_only(client, monkeypatch):
    gen, prompts = capture([GOOD])
    monkeypatch.setitem(app.state._state, "generate", gen)
    first = client.post("/api/v1/chat", json={"question": "What is Ohm's law?"}).json()
    cid = first["conversation_id"]
    assert first["task"] == "definition" and first["follow_up_of"] is None
    body = client.post(
        "/api/v1/chat", json={"question": "Explain its limitations", "conversation_id": cid}
    ).json()
    assert body["follow_up_of"] == "What is Ohm's law?" and body["sources"]
    assert app.state.retriever.queries[-1] == "What is Ohm's law? Explain its limitations"
    assert "Previous student question: What is Ohm's law?" in prompts[-1]
    assert "V = IR" not in prompts[-1].split("TEXTBOOK EVIDENCE")[0]  # no earlier answer
    other = client.post(
        "/api/v1/chat", json={"question": "Explain its limitations", "conversation_id": "x"}
    ).json()
    assert other["task"] == "ambiguous" and other["follow_up_of"] is None


def test_reference_without_context_asks_instead_of_answering(client, monkeypatch):
    monkeypatch.setitem(app.state._state, "generate", lambda s, u: pytest.fail("LLM called"))
    body = client.post("/api/v1/chat", json={"question": "explain it"}).json()
    assert body["evidence_status"] == "insufficient" and "name the topic" in body["answer"]
    assert app.state.retriever.searches == 0


def test_one_regeneration_when_no_citation_is_valid(client, monkeypatch):
    bad = {"answer_markdown": "V = IR [C9].", "citations": ["C9"], "evidence_status": "sufficient"}
    gen, prompts = capture([bad, GOOD])
    monkeypatch.setitem(app.state._state, "generate", gen)
    body = client.post("/api/v1/chat", json={"question": "Explain Ohm's law"}).json()
    assert len(prompts) == 2 and "CORRECTION" in prompts[1] and body["sources"]
    gen, prompts = capture([bad])
    monkeypatch.setitem(app.state._state, "generate", gen)
    body = client.post("/api/v1/chat", json={"question": "Explain resistance"}).json()
    assert len(prompts) == 2 and body["evidence_status"] == "insufficient"


def test_deliberate_insufficient_is_not_regenerated(client, monkeypatch):
    gen, prompts = capture([{"answer_markdown": "x", "evidence_status": "insufficient"}])
    monkeypatch.setitem(app.state._state, "generate", gen)
    client.post("/api/v1/chat", json={"question": "Explain Ohm's law"})
    assert len(prompts) == 1


def test_mixed_question_tells_the_model_not_to_calculate(client, fresh_formula_cache, monkeypatch):
    gen, prompts = capture([GOOD])
    monkeypatch.setitem(app.state._state, "generate", gen)
    q = "Explain Ohm's law and find the current when 10 V is applied across 5 Ω"
    body = client.post("/api/v1/chat", json={"question": q}).json()
    assert body["task"] == "mixed" and body["solution"]["calculation"]["result"] == 2
    assert "Do not calculate" in prompts[0]


def test_rate_limit_is_a_distinct_502_with_request_id(client, monkeypatch):
    def limited(system, user):
        raise LLMError("The gemini request failed (rate limited): ClientError", "rate_limited")

    monkeypatch.setitem(app.state._state, "generate", limited)
    r = client.post("/api/v1/chat", json={"question": "Explain Ohm's law"})
    assert r.status_code == 502 and "rate limited" in r.json()["detail"]
    assert len(r.headers["X-Request-ID"]) == 12


def test_provider_errors_are_classified():
    class ClientError(Exception):
        code = 429

    class ReadTimeout(Exception):
        pass

    assert error_kind(ClientError()) == "rate_limited"
    assert error_kind(ReadTimeout()) == "timeout"
    assert error_kind(ConnectionError()) == "unavailable"


def test_search_failure_is_503(client, monkeypatch):
    def broken(*a, **k):
        raise RetrievalError("Textbook search failed: RuntimeError")

    monkeypatch.setattr(app.state.retriever, "search", broken)
    r = client.post("/api/v1/chat", json={"question": "Explain Ohm's law"})
    assert r.status_code == 503 and "search failed" in r.json()["detail"]


def test_unexpected_error_is_a_500_with_request_id(client, monkeypatch):
    def crash(system, user):
        raise RuntimeError("bug")

    monkeypatch.setitem(app.state._state, "generate", crash)
    r = TestClient(app, raise_server_exceptions=False).post(
        "/api/v1/chat", json={"question": "Explain Ohm's law"}
    )
    assert r.status_code == 500 and r.json()["request_id"] and "bug" not in r.text


def test_trace_is_one_json_line_without_student_text(client, monkeypatch, caplog):
    gen, _ = capture([GOOD])
    monkeypatch.setitem(app.state._state, "generate", gen)
    with caplog.at_level("INFO"):
        r = client.post("/api/v1/chat", json={"question": "Explain zener secretword"})
    traces = [m for m in caplog.messages if m.startswith("trace ")]
    assert len(traces) == 1 and "secretword" not in caplog.text
    trace = json.loads(traces[0][6:])
    assert trace["request_id"] == r.headers["X-Request-ID"] and trace["input_tokens"] is None
    assert trace["citations_kept"] == 1 and trace["evidence_status"] == "sufficient"
    assert {"retrieval_ms", "llm_ms", "total_ms", "passages", "context_chars"} <= trace.keys()


def test_finalize_drops_unknown_markers_and_unsourced_answers(hits):
    from app.answer import make_source

    src = [make_source("C1", *hits[0])]
    answer, sources, status, _ = finalize("A [C1] B [C7].", src, "sufficient", None)
    assert answer == "A [C1] B ." and status == "sufficient"
    assert finalize("A.", [], "partial", None)[2] == "insufficient"


# --- Phase 4.1: supporting evidence ----------------------------------------------------------


def test_a_lower_support_floor_never_answers_below_the_gate(client, monkeypatch):
    weak = FakeRetriever([(make_chunk(1), 0.3), (make_chunk(2), 0.2)], gate=0.4)
    weak.support = 0.1
    monkeypatch.setitem(app.state._state, "retriever", weak)
    monkeypatch.setitem(app.state._state, "generate", lambda s, u: pytest.fail("LLM called"))
    body = client.post("/api/v1/chat", json={"question": "Explain Ohm's law"}).json()
    assert body["evidence_status"] == "insufficient" and body["sources"] == []


def test_supporting_passages_are_sent_and_their_citations_validated(client, monkeypatch):
    retriever = FakeRetriever([(make_chunk(1), 0.8), (make_chunk(2), 0.2)], gate=0.4)
    retriever.support = 0.1
    monkeypatch.setitem(app.state._state, "retriever", retriever)
    gen, prompts = capture([{
        "answer_markdown": "V = IR [C1][C2] and more [C3].", "citations": ["C1", "C2", "C3"],
        "evidence_status": "sufficient",
    }])
    monkeypatch.setitem(app.state._state, "generate", gen)
    body = client.post("/api/v1/chat", json={"question": "Explain Ohm's law"}).json()
    assert "Part 2." in prompts[0]
    assert [s["page"] for s in body["sources"]] == [78, 79] and "[C3]" not in body["answer"]


def test_example_request_without_a_topic_asks_instead_of_answering(client, monkeypatch):
    monkeypatch.setitem(app.state._state, "generate", lambda s, u: pytest.fail("LLM called"))
    body = client.post("/api/v1/chat", json={"question": "Can you give an example?"}).json()
    assert body["task"] == "ambiguous" and app.state.retriever.searches == 0
