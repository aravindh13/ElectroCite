"""Component cards and data sheet specifications, with fake retrieval and model."""

import pytest

from app import components
from app.context import find_parts
from app.pipeline import run_chat
from app.retrieval import LRU, RetrievalError
from app.schemas import ChatRequest
from app.solver import classify
from tests.conftest import FakeRetriever, make_chunk


def sheet(doc_id, part, ic, n=1):
    return make_chunk(
        n, chunk_id=f"{doc_id}_p001_{n:03d}", document_id=doc_id,
        document=f"{part} datasheet", chapter="Datasheet", section="MAXIMUM RATINGS",
        page=1, page_end=1,
        content=f"{part} NPN transistor\nMAXIMUM RATINGS\n"
                f"Collector Current - Continuous IC {ic} mAdc\n"
                "Collector-Emitter Voltage VCEO 40 Vdc",
    )


class Sheets(FakeRetriever):
    def __init__(self, hits, fail=False):
        super().__init__(hits)
        self.fail, self.sheet_searches = fail, []
        self.datasheets = {
            "ds_2n3904": {"parts": ["2N3903", "2N3904"], "source_url": "https://x.test/a.pdf"},
            "ds_2n3906": {"parts": ["2N3906"], "source_url": "https://x.test/b.pdf"},
        }
        self.sheets = {"ds_2n3904": sheet("ds_2n3904", "2N3904", 200),
                       "ds_2n3906": sheet("ds_2n3906", "2N3906", 150, 2)}

    def datasheet_search(self, question, doc_id):
        if self.fail:
            raise RetrievalError("boom")
        self.sheet_searches.append(doc_id)
        return [(self.sheets[doc_id], 0.9)]


def reply(**card):
    data = {"answer_markdown": "The 2N3904 is an NPN transistor [C1].", "citations": ["C1"],
            "evidence_status": "sufficient", "card": card}
    return lambda system, user: (data, {})


def spec(**kw):
    return {"part": "2N3904", "parameter": "Collector Current", "value": "200", "unit": "mA",
            "conditions": "", "rating": "absolute_maximum", "citation": "C1", **kw}


@pytest.mark.parametrize("question, parts", [
    ("Explain 2N3904", ["2N3904"]),
    ("max current of bc547", ["BC547"]),
    ("Explain a PN junction diode", []),
    ("Explain a Zener diode", []),
    ("Explain MOSFET", []),
    ("Describe the BJT", []),
])
def test_component_questions_are_detected(question, parts):
    assert find_parts(question) == parts
    assert components.wanted(question, classify(question), parts)


def test_ordinary_questions_are_not_component_questions():
    for q in ("What is Ohm's law?", "Explain how a diode clips a signal"):
        assert not components.wanted(q, "conceptual", [])


def test_micro_sign_part_number():
    assert find_parts("pinout of µA741") == ["UA741"]


def test_unknown_similar_part_is_unavailable_without_a_model_call(hits):
    def never(system, user):
        raise AssertionError("no model call")

    r = Sheets(hits)
    answer, sources, status, card = components.answer_component(
        "Explain 2N3905", ["2N3905"], r, never, 5, {}
    )
    assert status == "insufficient" and "No datasheet for **2N3905**" in answer
    assert not sources and card is None and not r.sheet_searches


def test_card_keeps_only_what_the_evidence_shows(hits):
    r = Sheets(hits)
    answer, sources, status, card = components.answer_component(
        "Explain 2N3904", ["2N3904"], r, reply(
            category={"text": "NPN transistor", "citations": ["C1"]},
            applications={"text": "Switching", "citations": ["C99"]},
            specs=[spec(), spec(value="250"), spec(unit="A"), spec(part="2N3906")],
        ), 5, {},
    )
    assert [(s.value, s.rating) for s in card.specs] == [("200", "absolute_maximum")]
    assert card.rejected_specs == 3
    assert card.fields["category"].text == "NPN transistor"
    assert card.fields["applications"] is None and card.fields["limitations"] is None
    assert r.sheet_searches == ["ds_2n3904"]
    assert sources[0].document_type == "datasheet" and sources[0].url == "https://x.test/a.pdf"


def test_a_spec_cited_to_another_parts_sheet_is_dropped():
    evidence = {"C1": sheet("ds_2n3906", "2N3906", 200)}
    assert components.check_spec(spec(), evidence, {"2N3904": "ds_2n3904"}) is None


def test_unproven_rating_category_and_unreadable_unit():
    chunk = sheet("ds_2n3904", "2N3904", 200)
    sheet_of = {"2N3904": "ds_2n3904"}
    got = components.check_spec(spec(rating="recommended"), {"C1": chunk}, sheet_of)
    assert got.rating == "unconfirmed"
    lost = chunk.model_copy(update={"content": "MAXIMUM RATINGS\nCollector Current 200 �A"})
    assert components.check_spec(spec(unit="A"), {"C1": lost}, sheet_of) is None


def test_two_figures_for_one_parameter_are_both_flagged():
    chunk = sheet("ds_2n3904", "2N3904", 200)
    other = chunk.model_copy(update={"content": chunk.content.replace("200 mAdc", "100 mAdc")})
    sheet_of = {"2N3904": "ds_2n3904"}
    both = [components.check_spec(spec(), {"C1": chunk}, sheet_of),
            components.check_spec(spec(value="100", citation="C2"), {"C2": other}, sheet_of)]
    assert [s.conflict for s in components.mark_conflicts(both)] == [True, True]


def test_invented_figure_in_the_answer_is_rejected(hits):
    def wrong(system, user):
        return {"answer_markdown": "It carries 900 mA [C1].", "citations": ["C1"],
                "evidence_status": "sufficient", "card": {}}, {}

    timings = {}
    *_, status, card = components.answer_component(
        "Explain 2N3904", ["2N3904"], Sheets(hits), wrong, 5, timings
    )
    assert status == "insufficient" and card is None and timings["regenerated"]


def test_datasheet_retrieval_failure_is_an_error(hits):
    with pytest.raises(RetrievalError):
        components.answer_component(
            "Explain 2N3904", ["2N3904"], Sheets(hits, fail=True), reply(), 5, {}
        )


class State:
    def __init__(self, retriever, generate):
        self.retriever, self.generate = retriever, generate
        self.cache, self.conversations = LRU(16), LRU(16)


def test_pipeline_returns_a_card_and_follows_the_part(hits):
    state = State(Sheets(hits), reply(specs=[spec()]))
    first = run_chat(ChatRequest(question="Explain 2N3904"), state, "r")
    assert first.task == "component" and first.component.parts == ["2N3904"]
    again = run_chat(ChatRequest(question="What is its collector current?",
                                 conversation_id=first.conversation_id), state, "r")
    assert again.component.parts == ["2N3904"]


def test_conceptual_question_never_searches_datasheets(hits):
    r = Sheets(hits)
    answer = run_chat(ChatRequest(question="What is Ohm's law?"), State(r, reply()), "r")
    assert answer.component is None and not r.sheet_searches


@pytest.mark.slow
def test_real_index_keeps_parts_apart():
    from app.config import settings
    from app.retrieval import load_retriever

    r = load_retriever(settings)
    sheet_of = {p: d for d, m in r.datasheets.items() for p in m["parts"]}
    passages = components.sheet_passages(
        r, "maximum collector current of 2N3904", sheet_of["2N3904"], 5
    )
    assert {c.document_id for c, _ in passages} == {sheet_of["2N3904"]}
    evidence = {f"C{i}": c for i, (c, _) in enumerate(passages, 1)}
    found = [components.check_spec(spec(citation=c), evidence, sheet_of) for c in evidence]
    assert "absolute_maximum" in {s.rating for s in found if s}
    assert not any(components.check_spec(spec(value="250", citation=c), evidence, sheet_of)
                   for c in evidence)
    ordinary = r.search("maximum collector current of 2N3904", 5)
    assert all(c.chapter != "Datasheet" for c, _ in ordinary)
