import pytest

from app.answer import FALLBACK, answer_question, validate
from app.llm import parse_json
from tests.conftest import FakeRetriever


def reply(text, citations=(), status="sufficient", **extra):
    data = {"answer_markdown": text, "citations": list(citations), "evidence_status": status}
    return data | extra


def test_sources_come_from_trusted_metadata_only(hits):
    data = reply("V = IR [C2].", ["C2"], sources=[{"page": 999, "document": "Made Up"}])
    _, sources, status = validate(data, hits)
    assert status == "sufficient"
    assert [(s.id, s.document, s.page) for s in sources] == [
        ("C2", "DC Electrical Circuit Analysis", 79)
    ]


def test_invented_ids_and_pages_are_removed(hits):
    text, sources, _ = validate(reply("A [C1, C9]. B [C7]. See page 512.", ["C9"]), hits)
    assert "C9" not in text and "C7" not in text and "512" not in text
    assert "[C1]" in text
    assert [s.id for s in sources] == ["C1"]


def test_section_numbers_are_kept_only_when_retrieved(hits):
    text, _, _ = validate(reply("By section 3.5 [C1], not Section 9.4.", ["C1"]), hits)
    assert "section 3.5" in text and "9.4" not in text


def test_verified_section_number_does_not_discard_an_explanation(hits):
    from app.numerical import check_numbers
    from app.solver import solve

    s = solve("Calculate the current through a 10 ohm resistor connected to a 20V supply.")
    assert check_numbers("By section 3.5 [C1], I = 20/10 = 2 A.", s) == set()
    assert check_numbers("The current is 3.5 A.", s) == {3.5}


@pytest.mark.parametrize(
    "data",
    [
        reply("No citations at all."),
        reply("Only invented [C9].", ["C9"]),
        reply("Guess [C1].", ["C1"], status="insufficient"),
        {"citations": ["C1"]},
        reply("", ["C1"]),
    ],
)
def test_unsupported_replies_fall_back(hits, data):
    assert validate(data, hits) == (FALLBACK, [], "insufficient")


def test_unknown_status_is_downgraded(hits):
    assert validate(reply("A [C1].", status="certain"), hits)[2] == "partial"


def test_malformed_json_falls_back(hits):
    def broken(system, user):
        raise ValueError("not json")

    assert answer_question("q", FakeRetriever(hits), broken, 5)[0] == FALLBACK


def test_weak_retrieval_never_calls_the_llm(hits):
    def must_not_run(system, user):
        raise AssertionError("LLM called")

    assert answer_question("q", FakeRetriever(hits, gate=0.9), must_not_run, 5)[2] == "insufficient"


def test_latex_with_single_backslashes_survives_json_parsing():
    # What the model sends: LaTeX with single backslashes, a real \n escape, and an escaped \\.
    raw = r'{"answer_markdown": "$I = \frac{V}{R}$, $\beta$, \(x\)\nnext\times", "x": "\\"}'
    data = parse_json(raw)
    assert data["answer_markdown"] == r"$I = \frac{V}{R}$, $\beta$, \(x\)" + "\nnext" + r"\times"
    assert data["x"] == "\\"


def test_timings_and_tokens_are_recorded(hits):
    def gen(system, user):
        return reply("V = IR [C1].", ["C1"]), {"input_tokens": 120, "output_tokens": 9}

    timings = {}
    assert answer_question("q", FakeRetriever(hits), gen, 5, timings)[2] == "sufficient"
    assert {"retrieval", "context", "llm", "validation"} <= set(timings)
    assert timings["input_tokens"] == 120
