"""Checks against the real textbooks and the real embedding model. Run with: pytest -m slow"""

import numpy as np
import pytest

from app.config import settings
from app.ingest.build import build, embed_cached
from app.ingest.chunk import chunk_document
from app.ingest.clean import clean_pages
from app.ingest.extract import extract_document
from app.registry import load_registry
from app.retrieval import INDEX_FILE, Retriever, load_retriever

PRIMARY = [d for d in load_registry(settings.registry_path) if d.enabled]
pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(
        not all((settings.sources_path / d.filename).exists() for d in PRIMARY),
        reason="textbooks not available",
    ),
]


@pytest.fixture(scope="module")
def books():
    out = {}
    for d in PRIMARY:
        doc = extract_document(settings.sources_path / d.filename)
        chunks = chunk_document(d.document_id, d.title, doc["toc"], clean_pages(doc["pages"]))
        out[d.document_id] = (doc, chunks)
    return out


def test_both_books_extract_with_original_page_numbers(books):
    for doc, chunks in books.values():
        assert [p["page"] for p in doc["pages"]] == list(range(1, doc["page_count"] + 1))
        assert not [p for p in doc["pages"] if p["status"] == "error"]
        assert len(chunks) > 400
        assert len({c.chunk_id for c in chunks}) == len(chunks)
        assert all(1 <= c.page <= c.page_end <= doc["page_count"] for c in chunks)


def test_ohms_law_section_is_on_its_real_pages(books):
    doc, chunks = books["dc_electrical_circuit_analysis"]
    ohm = [c for c in chunks if c.section.startswith("3.5 ")]
    assert ohm and ohm[0].chapter == "Chapter 3" and ohm[0].page == 78
    page_text = " ".join(t for b in doc["pages"][77]["blocks"] for t in b["lines"])
    assert "3.5 Ohm" in page_text


def test_symbols_and_equations_survive_cleaning(books):
    text = "".join(c.content for _, chunks in books.values() for c in chunks)
    for symbol in ("Ω", "β", "μ", "="):
        assert symbol in text
    dc_chunks = books["dc_electrical_circuit_analysis"][1]
    thermistor = next(c for c in dc_chunks if "(2.12)" in c.content and "Where" in c.content)
    assert thermistor.page == 61


class CountingStub:
    model_name = "stub"
    calls = 0

    def encode(self, texts):
        self.calls += len(texts)
        return np.ones((len(texts), 4), dtype="float32") / 2


def test_rebuild_is_a_no_op_and_cache_prevents_re_embedding(tmp_path):
    stub = CountingStub()
    first = build(settings.sources_path, tmp_path, stub)
    again = build(settings.sources_path, tmp_path, stub)
    forced = build(settings.sources_path, tmp_path, stub, force=True)
    assert first["rebuilt"] and not again["rebuilt"]
    assert forced["embedded"] == 0 and stub.calls == first["embedded"]
    assert len(first["ingested"]) == len(PRIMARY) and again["ingested"] == []
    assert len(Retriever(tmp_path, stub).chunks) == first["chunks"] == forced["chunks"]


def test_cache_only_embeds_new_text(tmp_path, books):
    stub = CountingStub()
    chunks = books["dc_electrical_circuit_analysis"][1]
    embed_cached(chunks[:3], stub, tmp_path / "c.npz")
    assert embed_cached(chunks[:5], stub, tmp_path / "c.npz")[1] == 2


@pytest.fixture(scope="module")
def retriever():
    if not (settings.data_path / INDEX_FILE).exists():
        pytest.skip("index not built")
    return load_retriever(settings)


@pytest.mark.parametrize(
    "question, document, chapter",
    [
        ("Explain Ohm's law", "DC Electrical Circuit Analysis", "Chapter 3"),
        (
            "How does a PN junction behave under forward bias?",
            "Semiconductor Devices: Theory and Application",
            "Chapter 2",
        ),
    ],
)
def test_real_retrieval(retriever, question, document, chapter):
    hits = retriever.search(question, settings.top_k)
    assert hits[0][1] >= retriever.gate
    assert (document, chapter) in {(c.document, c.chapter) for c, _ in hits}


def test_misspelt_question_passes_the_gate_after_correction(retriever):
    from app.spell import correct

    fixed, _ = correct("difrence betwenn AC nad DC man", retriever.vocab)
    assert fixed.startswith("difference between AC")
    assert retriever.search(fixed, settings.top_k)[0][1] >= retriever.gate


def test_formula_sources_come_from_the_expected_sections(retriever):
    from app.numerical import FORMULA_SOURCES, formula_hits

    for category, (_, sections) in FORMULA_SOURCES.items():
        hits = formula_hits(retriever, [category], settings.top_k)
        assert hits and all(c.section.startswith(sections) for c, _ in hits), category


def test_early_voltage_is_retrieved_even_though_the_gate_may_refuse_it(retriever):
    """Known limit: the right page ranks in the top 5 but scores under the gate (Phase 4.1)."""
    hits = retriever.search("Define Early voltage. What is its significance?", settings.top_k)
    assert any(
        c.document.startswith("Semiconductor") and {96, 97} & set(range(c.page, c.page_end + 1))
        for c, _ in hits
    )
    print("best score", hits[0][1])
