"""BM25 tokenisation, RRF, candidate selection and reranking, with stub models."""

import json
import threading

import faiss
import numpy as np
import pytest

from app.retrieval import (
    CHUNKS_FILE,
    INDEX_FILE,
    MANIFEST_FILE,
    Embedder,
    RetrievalError,
    Retriever,
    rrf,
    tokenize,
)
from tests.conftest import make_chunk


def test_tokenizer_keeps_technical_tokens():
    tokens = tokenize("Ohm's law: 10 kΩ, β = 100, Thévenin, 2N3904, R1, V_CE, 3.5, VCE(sat)")
    expected = {"ohm", "kω", "β", "thevenin", "2n3904", "r1", "v_ce", "3.5", "vce(sat)", "vce"}
    assert expected | {"sat"} <= set(tokens)
    assert "the" not in tokenize("the law") and "'s" not in "".join(tokens)
    assert tokenize("10 kΩ") == tokenize("10 kΩ")  # ohm sign and Greek omega index alike


def test_rrf_sums_reciprocal_ranks_and_rewards_agreement():
    a, b, c = make_chunk(1), make_chunk(2), make_chunk(3)
    fused = rrf([[(a, 0.9), (b, 0.8)], [(c, 9.0), (b, 5.0)]], k=60)
    assert [x.chunk_id for x, _ in fused] == [b.chunk_id, a.chunk_id, c.chunk_id]
    assert fused[0][1] == pytest.approx(1 / 62 + 1 / 62)
    assert fused[1][1] == pytest.approx(1 / 61)
    assert fused[0][0] is b  # metadata object passed through untouched


class StubEmbedder(Embedder):
    """Deterministic 8-d bag-of-letters vectors; counts real encodes."""

    def __init__(self):
        super().__init__("stub")
        self.calls = 0

    def encode(self, texts):
        self.calls += 1
        out = np.zeros((len(texts), 8), dtype="float32")
        for i, t in enumerate(texts):
            for ch in t.lower():
                out[i, ord(ch) % 8] += 1
        faiss.normalize_L2(out)
        return out


class StubReranker:
    """Prefers passages that mention 'zener'; records what it was asked to score."""

    def __init__(self):
        self.seen = []
        self.loads = 0

    def score(self, question, chunks):
        self.seen.append(len(chunks))
        return [float("zener" in c.content.lower()) + i / 1000 for i, c in enumerate(chunks)]


@pytest.fixture
def corpus(tmp_path):
    texts = [f"Resistor network example {i} with series resistors and currents" for i in range(20)]
    texts[7] = "The 2N3904 NPN transistor data sheet lists hFE and VCE(sat)."
    texts[13] = "A Zener diode is used in reverse bias as a voltage regulator."
    chunks = [
        make_chunk(i + 1, content=t, document_id=f"doc{i % 2}", page=10 + i, page_end=10 + i)
        for i, t in enumerate(texts)
    ]
    embedder = StubEmbedder()
    index = faiss.IndexFlatIP(8)
    index.add(embedder.encode([c.content for c in chunks]))
    faiss.write_index(index, str(tmp_path / INDEX_FILE))
    (tmp_path / CHUNKS_FILE).write_text(
        "".join(c.model_dump_json() + "\n" for c in chunks), encoding="utf-8"
    )
    (tmp_path / MANIFEST_FILE).write_text(json.dumps({"index_version": "t"}), encoding="utf-8")
    embedder.calls = 0
    return tmp_path, chunks, embedder


def test_bm25_finds_exact_part_numbers_and_abbreviations(corpus):
    data_dir, chunks, embedder = corpus
    r = Retriever(data_dir, embedder)
    assert r.bm25_search("2N3904 data sheet", 3)[0][0].chunk_id == chunks[7].chunk_id
    assert r.bm25_search("What is VCE(sat)?", 3)[0][0].chunk_id == chunks[7].chunk_id
    assert r.bm25_search("photosynthesis", 3) == []  # no shared terms, no results


def test_hybrid_reranks_top_15_and_returns_best_5(corpus):
    data_dir, chunks, embedder = corpus
    reranker = StubReranker()
    r = Retriever(data_dir, embedder, reranker, retrieve_n=20, candidates=15)
    hits = r.search("zener regulator", 5, timings=(t := {}))
    assert reranker.seen == [15] and len(hits) == 5
    assert hits[0][0].chunk_id == chunks[13].chunk_id
    assert [s for _, s in hits] == sorted((s for _, s in hits), reverse=True)
    assert {c.document_id for c, _ in hits} <= {"doc0", "doc1"}  # metadata preserved
    assert {"embed", "faiss", "bm25", "rrf", "rerank"} <= set(t)


def test_fewer_candidates_than_15_is_fine(corpus):
    data_dir, _, embedder = corpus
    reranker = StubReranker()
    r = Retriever(data_dir, embedder, reranker, retrieve_n=3, candidates=15)
    hits = r.search("zener", 5)
    assert reranker.seen[0] <= 6 and len(hits) == min(5, reranker.seen[0])


def test_modes_and_deduplication_by_chunk_id(corpus):
    data_dir, _, embedder = corpus
    r = Retriever(data_dir, embedder, StubReranker())
    for mode in ("vector", "hybrid_norerank", "hybrid"):
        ids = [c.chunk_id for c, _ in r.search("series resistors 2N3904", 5, mode=mode)]
        assert len(ids) == len(set(ids)) == 5


def test_query_embeddings_are_cached(corpus):
    data_dir, _, embedder = corpus
    r = Retriever(data_dir, embedder, StubReranker())
    for q in ("zener diode", "  zener   diode ", "zener diode"):
        r.search(q, 5)
    assert embedder.calls == 1


def test_vector_and_bm25_run_concurrently(corpus, monkeypatch):
    data_dir, _, embedder = corpus
    r = Retriever(data_dir, embedder, StubReranker())
    both_running = threading.Barrier(2, timeout=5)  # deadlocks unless both run at once
    vector, bm25 = r.vector_search, r.bm25_search

    def wait_then(fn):
        return lambda *a: (both_running.wait(), fn(*a))[1]

    monkeypatch.setattr(r, "vector_search", wait_then(vector))
    monkeypatch.setattr(r, "bm25_search", wait_then(bm25))
    assert len(r.search("zener", 5)) == 5


def test_repeated_search_is_served_from_the_retrieval_cache(corpus):
    data_dir, _, embedder = corpus
    reranker = StubReranker()
    r = Retriever(data_dir, embedder, reranker)
    first = r.search("zener regulator", 5)
    second = r.search("zener regulator", 5, timings=(t := {}))
    assert second == first and second is not first and len(reranker.seen) == 1
    assert t == {"retrieval_cache": "hit"}
    r.search("zener regulator", 3)  # a different k is a different search
    assert len(reranker.seen) == 2


def test_reranker_failure_is_a_retrieval_error_not_unranked_hits(corpus):
    data_dir, _, embedder = corpus
    reranker = StubReranker()
    reranker.score = lambda q, chunks: 1 / 0
    r = Retriever(data_dir, embedder, reranker)
    with pytest.raises(RetrievalError, match="ZeroDivisionError"):
        r.search("zener", 5)


def test_support_floor_is_only_applied_on_the_reranker_scale(corpus):
    data_dir, _, embedder = corpus
    gates = {"vector": 0.45, "hybrid_norerank": 0.0, "hybrid": 0.4}
    r = Retriever(data_dir, embedder, StubReranker(), gates=gates, support_floor=0.1)
    assert r.support == 0.1
    r.mode = "vector"
    assert r.support == 0.45
