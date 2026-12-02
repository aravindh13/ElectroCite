import pytest

from app.ingest.chunk import Chunk


def make_chunk(n: int = 1, **kw) -> Chunk:
    fields = {
        "chunk_id": f"dc_ch03_s001_{n:03d}",
        "document_id": "dc_electrical_circuit_analysis",
        "document": "DC Electrical Circuit Analysis",
        "chapter": "Chapter 3",
        "section": "3.5 Ohm's Law",
        "page": 77 + n,
        "page_end": 77 + n,
        "content": f"Ohm's law relates voltage, current and resistance. Part {n}.",
    }
    return Chunk(**{**fields, **kw})


@pytest.fixture
def hits():
    return [(make_chunk(1), 0.71), (make_chunk(2), 0.66)]


class FakeRetriever:
    """Stands in for app.retrieval.Retriever: fixed hits, no models."""

    def __init__(self, hits, gate=0.45, index_version="v1"):
        self.hits, self.chunks, self.gate = hits, [c for c, _ in hits], gate
        self.support = gate  # no lower floor unless a test sets one
        self.mode, self.manifest, self.searches = "hybrid", {"index_version": index_version}, 0
        self.queries = []

    def search(self, question, k, mode=None, timings=None):
        self.searches += 1
        self.queries.append(question)
        return self.hits
