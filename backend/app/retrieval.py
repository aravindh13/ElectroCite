"""Hybrid retrieval: BGE-M3 vectors (FAISS) + BM25 keywords, fused with RRF, then reranked.

    question -> [vector top N | BM25 top N] (concurrently) -> RRF -> dedupe -> top `candidates`
             -> cross-encoder reranker -> top k passages, metadata untouched
"""

import json
import os
import re
import threading
import time
import unicodedata
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import faiss
import numpy as np

from app.ingest.chunk import Chunk
from app.ingest.extract import file_sha256
from app.registry import Document, fingerprint
from app.spell import vocabulary

INDEX_FILE, CHUNKS_FILE, MANIFEST_FILE = "index.faiss", "chunks.jsonl", "manifest.json"
DUPLICATE_OVERLAP = 0.8
Hits = list[tuple[Chunk, float]]

_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="retrieval")


class RetrievalError(Exception):
    """Search or reranking failed. Never answered from unranked hits: their scores cannot
    be held to the evidence gate."""


class LRU:
    """Thread-safe in-process LRU map. Keys must carry everything that can change a value."""

    def __init__(self, size: int):
        self.size, self._data, self._lock = size, OrderedDict(), threading.Lock()

    def get(self, key):
        with self._lock:
            if key in self._data:
                self._data.move_to_end(key)
                return self._data[key]
        return None

    def put(self, key, value) -> None:
        with self._lock:
            self._data[key] = value
            self._data.move_to_end(key)
            while len(self._data) > self.size:
                self._data.popitem(last=False)


def _load_torch_model(factory):
    os.environ.setdefault("USE_TF", "0")  # torch only; skip TensorFlow
    import torch

    model = factory()
    if torch.cuda.is_available():
        model.half()  # fits a 4 GB GPU
    return model


class Embedder:
    """Loads BGE-M3 on first use. Passages and queries share this one configuration."""

    def __init__(self, model_name: str):
        self.model_name = model_name
        self._model = None
        self._lock = threading.Lock()
        # Repeated questions skip the model. Keyed on whitespace-normalised text.
        self._query = lru_cache(maxsize=1024)(lambda text: self.encode([text]))

    def encode(self, texts: list[str]) -> np.ndarray:
        with self._lock:
            if self._model is None:
                from sentence_transformers import SentenceTransformer

                self._model = _load_torch_model(lambda: SentenceTransformer(self.model_name))
                self._model.max_seq_length = 1024  # chunks are at most ~600 tokens
            out = self._model.encode(texts, batch_size=8, normalize_embeddings=True)
        vectors = np.asarray(out, dtype="float32")
        faiss.normalize_L2(vectors)
        return vectors

    def encode_query(self, text: str) -> np.ndarray:
        return self._query(" ".join(text.split()))


class Reranker:
    """Cross-encoder loaded once on first use. Scores are relevance, not correctness."""

    def __init__(self, model_name: str, max_length: int = 512):
        self.model_name, self.max_length = model_name, max_length
        self._model = None
        self._lock = threading.Lock()

    def score(self, question: str, chunks: list[Chunk]) -> list[float]:
        with self._lock:
            if self._model is None:
                from sentence_transformers import CrossEncoder

                self._model = _load_torch_model(
                    lambda: CrossEncoder(self.model_name, max_length=self.max_length)
                )
            pairs = [(question, f"{c.section}\n{c.content}") for c in chunks]
            return [float(s) for s in self._model.predict(pairs, batch_size=16)]


def embed_text(chunk: Chunk) -> str:
    return f"{chunk.document} - {chunk.section}\n{chunk.content}"


# --- BM25 -----------------------------------------------------------------------------------

STOPWORDS = frozenset(
    "a an and are as at be by can do does for from how in is it its of on or the this to "
    "what when where which why with you your".split()
)
# Words, part numbers (2n3904), subscripted names (v_ce), section/decimal numbers (3.5) and
# Greek/unit letters (β, ω) stay whole. Data-sheet notation such as VCE(sat) or VGS(th) is
# indexed whole *and* as its parts, so the exact term outranks pages that only say "VCE".
TOKEN = re.compile(r"\w+(?:\.\d+)*(?:\(\w{1,4}\))?")


def tokenize(text: str) -> list[str]:
    # NFKD + dropping combining marks: Thévenin -> thevenin, Ω (ohm sign) -> ω.
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()
    text = re.sub(r"['’]s\b", "", text)
    tokens = []
    for token in TOKEN.findall(text):
        if token.endswith(")"):
            tokens.extend(token.replace("(", " ").rstrip(")").split())
        tokens.append(token)
    return [t for t in tokens if t not in STOPWORDS]


# --- fusion ---------------------------------------------------------------------------------


def rrf(rankings: list[Hits], k: int) -> Hits:
    """Reciprocal Rank Fusion: score(d) = sum over lists of 1 / (k + rank of d)."""
    scores: dict[str, float] = {}
    chunks: dict[str, Chunk] = {}
    for hits in rankings:
        for rank, (chunk, _) in enumerate(hits, start=1):
            scores[chunk.chunk_id] = scores.get(chunk.chunk_id, 0.0) + 1 / (k + rank)
            chunks.setdefault(chunk.chunk_id, chunk)
    order = sorted(scores, key=scores.get, reverse=True)
    return [(chunks[cid], scores[cid]) for cid in order]


def _words(text: str) -> set[str]:
    return set(text.lower().split())


def deduplicate(hits: Hits, k: int) -> Hits:
    kept: list[tuple[Chunk, float, set[str]]] = []
    for chunk, score in hits:
        words = _words(chunk.content)
        if any(len(words & w) / max(1, len(words | w)) > DUPLICATE_OVERLAP for _, _, w in kept):
            continue
        kept.append((chunk, score, words))
        if len(kept) == k:
            break
    return [(c, s) for c, s, _ in kept]


# --- index files ----------------------------------------------------------------------------


def read_manifest(data_dir: Path) -> dict | None:
    path = data_dir / MANIFEST_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def is_stale(manifest: dict, source_dir: Path, model_name: str, registry: list[Document]) -> bool:
    built = manifest.get("documents", {})
    enabled = [d for d in registry if d.enabled]
    if manifest.get("embed_model") != model_name or set(built) != {d.document_id for d in enabled}:
        return True
    for doc in enabled:
        path = source_dir / doc.filename
        # A missing PDF (e.g. a deployment that ships only the index) is not evidence of change.
        sha = file_sha256(path) if path.exists() else built[doc.document_id]["sha256"]
        if fingerprint(doc, sha) != built[doc.document_id]:
            return True
    return False


class Retriever:
    def __init__(
        self,
        data_dir: Path,
        embedder: Embedder,
        reranker: Reranker | None = None,
        *,
        mode: str = "hybrid",
        retrieve_n: int = 30,
        rrf_k: int = 60,
        candidates: int = 15,
        gates: dict[str, float] | None = None,
        support_floor: float | None = None,
    ):
        missing = [
            f for f in (INDEX_FILE, CHUNKS_FILE, MANIFEST_FILE) if not (data_dir / f).exists()
        ]
        if missing:
            raise FileNotFoundError(
                f"Index not built ({', '.join(missing)} missing). Run: python -m app.ingest.build"
            )
        self.embedder, self.reranker = embedder, reranker
        self.mode, self.retrieve_n = mode, retrieve_n
        self.rrf_k, self.candidates = rrf_k, candidates
        # Minimum best-hit score per mode before the LLM is called (scales differ per mode).
        self.gates = gates or {"vector": 0.45, "hybrid_norerank": 0.0, "hybrid": 0.0}
        self.support_floor = support_floor
        self.manifest = read_manifest(data_dir)
        # One index per instance (a rebuild means a new Retriever), so hits cannot go stale.
        self._hits = LRU(256)
        self.index = faiss.read_index(str(data_dir / INDEX_FILE))
        with open(data_dir / CHUNKS_FILE, encoding="utf-8") as f:
            self._rows = [Chunk.model_validate_json(line) for line in f]  # FAISS row order
        if self.index.ntotal != len(self._rows):
            raise ValueError("Index and chunk file disagree. Rebuild with --force.")
        # Datasheets are looked up by part number (datasheet_search) and stay out of ordinary
        # search, so textbook answers, study material and spelling are unaffected by them.
        documents = (self.manifest or {}).get("documents", {})
        self.datasheets = {d: m for d, m in documents.items() if "parts" in m}
        self.chunks = [c for c in self._rows if c.document_id not in self.datasheets]
        self.sheet_chunks = [c for c in self._rows if c.document_id in self.datasheets]
        from rank_bm25 import BM25Okapi

        self.bm25 = BM25Okapi([tokenize(f"{c.section}\n{c.content}") for c in self.chunks])
        self.vocab = vocabulary(c.content for c in self.chunks)  # for spelling correction

    @property
    def gate(self) -> float:
        return self.gates[self.mode]

    @property
    def support(self) -> float:
        """Floor for supporting passages; the configured one is on the reranker's scale."""
        if self.mode == "hybrid" and self.support_floor is not None:
            return self.support_floor
        return self.gate

    def vector_search(self, question: str, n: int, timings: dict) -> Hits:
        start = time.perf_counter()
        query = self.embedder.encode_query(question)
        timings["embed"] = time.perf_counter() - start
        start = time.perf_counter()
        scores, rows = self.index.search(query, n + len(self.sheet_chunks))
        timings["faiss"] = time.perf_counter() - start
        pairs = zip(rows[0], scores[0], strict=True)
        hits = [(self._rows[i], float(s)) for i, s in pairs if i >= 0]
        return [h for h in hits if h[0].document_id not in self.datasheets][:n]

    def bm25_search(self, question: str, n: int, timings: dict | None = None) -> Hits:
        start = time.perf_counter()
        scores = self.bm25.get_scores(tokenize(question))
        top = np.argsort(-scores, kind="stable")[:n]
        hits = [(self.chunks[i], float(scores[i])) for i in top if scores[i] > 0]
        if timings is not None:
            timings["bm25"] = time.perf_counter() - start
        return hits

    def search(
        self, question: str, k: int, mode: str | None = None, timings: dict | None = None
    ) -> Hits:
        """Best k chunks, best first. Scores are cosine (vector), RRF (hybrid_norerank) or
        reranker relevance (hybrid). Repeated searches are served from an LRU."""
        timings = {} if timings is None else timings
        key = (question, k, mode or self.mode)
        if (hits := self._hits.get(key)) is not None:
            timings["retrieval_cache"] = "hit"
            return list(hits)
        try:
            hits = self._search(question, k, key[2], timings)
        except Exception as exc:
            raise RetrievalError(f"Textbook search failed: {type(exc).__name__}") from exc
        self._hits.put(key, hits)
        return list(hits)

    def _search(self, question: str, k: int, mode: str, timings: dict) -> Hits:
        if mode == "vector":
            return deduplicate(self.vector_search(question, k + 3, timings), k)

        vector = _pool.submit(self.vector_search, question, self.retrieve_n, timings)
        keyword = _pool.submit(self.bm25_search, question, self.retrieve_n, timings)
        rankings = [vector.result(), keyword.result()]
        start = time.perf_counter()
        fused = rrf(rankings, self.rrf_k)
        candidates = deduplicate(fused, self.candidates)
        timings["rrf"] = time.perf_counter() - start
        if mode == "hybrid_norerank" or self.reranker is None or not candidates:
            return candidates[:k]

        start = time.perf_counter()
        scores = self.reranker.score(question, [c for c, _ in candidates])
        ranked = sorted(zip(candidates, scores, strict=True), key=lambda x: x[1], reverse=True)
        timings["rerank"] = time.perf_counter() - start
        return [(chunk, score) for (chunk, _), score in ranked[:k]]

    def datasheet_search(self, question: str, document_id: str) -> Hits:
        """Every chunk of one datasheet, most relevant first. The caller already knows it is
        the right document (the part number matched exactly), so no gate applies."""
        chunks = [c for c in self.sheet_chunks if c.document_id == document_id]
        if not chunks or self.reranker is None:
            return [(c, 0.0) for c in chunks]
        try:
            scores = self.reranker.score(question, chunks)
        except Exception as exc:
            raise RetrievalError(f"Datasheet search failed: {type(exc).__name__}") from exc
        return sorted(zip(chunks, scores, strict=True), key=lambda x: x[1], reverse=True)

    def warm_up(self) -> None:
        """Load every model now, not on the first student question."""
        self.search("warm up", 1, mode="hybrid")


def load_retriever(settings, like: Retriever | None = None) -> Retriever:
    """like: an existing retriever whose loaded models are reused after a rebuild."""
    return Retriever(
        settings.data_path,
        like.embedder if like else Embedder(settings.embed_model),
        like.reranker if like else Reranker(settings.rerank_model, settings.rerank_max_length),
        mode=settings.retrieval_mode,
        retrieve_n=settings.retrieve_n,
        rrf_k=settings.rrf_k,
        candidates=settings.candidates,
        gates={
            "vector": settings.min_score,
            "hybrid_norerank": 0.0,
            "hybrid": settings.min_rerank_score,
        },
        support_floor=settings.min_support_score,
    )
