"""Offline pipeline: PDFs -> extraction -> cleaning -> chunks -> embeddings -> FAISS.

Each document in the registry (sources.json) is ingested on its own into
data/processed/docs/<document_id>/ and reused until its PDF, registry entry or the chunker
changes. The searchable index is then assembled from the enabled documents.

Usage (from backend/):
    python -m app.ingest.build                  # ingest new or changed documents, rebuild index
    python -m app.ingest.build --document ID    # re-ingest one document even if unchanged
    python -m app.ingest.build --force          # re-ingest every enabled document
"""

import argparse
import hashlib
import json
import shutil
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import faiss
import numpy as np

from app.config import settings
from app.ingest.chunk import Chunk, chunk_datasheet, chunk_document
from app.ingest.clean import clean_pages
from app.ingest.extract import extract_document, file_sha256, sorted_text
from app.registry import Document, fingerprint, load_registry
from app.retrieval import (
    CHUNKS_FILE,
    INDEX_FILE,
    MANIFEST_FILE,
    Embedder,
    embed_text,
    read_manifest,
)

CACHE_FILE, PAGES_FILE, DOC_FILE, DOCS_DIR = "emb_cache.npz", "pages.jsonl", "doc.json", "docs"


def embed_cached(chunks: list[Chunk], embedder, cache_path: Path) -> tuple[np.ndarray, int]:
    """Embed only text not seen before. Returns (vectors in chunk order, number newly embedded)."""
    texts = [embed_text(c) for c in chunks]
    keys = [hashlib.sha256(f"{embedder.model_name}\n{t}".encode()).hexdigest() for t in texts]
    cache: dict[str, np.ndarray] = {}
    if cache_path.exists():
        with np.load(cache_path) as stored:
            cache = dict(zip(stored["keys"].tolist(), stored["vectors"], strict=True))
    new = {k: t for k, t in zip(keys, texts, strict=True) if k not in cache}
    if new:
        cache.update(zip(new, embedder.encode(list(new.values())), strict=True))
        np.savez(cache_path, keys=np.array(list(cache)), vectors=np.stack(list(cache.values())))
    vectors = np.stack([cache[k] for k in keys]).astype("float32")
    return vectors, len(new)


def read_chunks(path: Path) -> list[Chunk]:
    with open(path, encoding="utf-8") as f:
        return [Chunk.model_validate_json(line) for line in f]


def ingest_document(doc: Document, pdf: Path, out: Path, meta: dict) -> list[Chunk]:
    """Extract and chunk one PDF into out/. Written beside it first, so a failure keeps the old."""
    tmp = out.with_name(out.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    extracted = extract_document(pdf)
    with open(tmp / PAGES_FILE, "w", encoding="utf-8") as raw:
        for page in extracted["pages"]:  # uncleaned text, kept for debugging and verification
            text = "\n\n".join("\n".join(b["lines"]) for b in page["blocks"])
            record = {"page": page["page"], "status": page["status"], "text": text}
            raw.write(json.dumps(record, ensure_ascii=False) + "\n")
    if doc.document_type == "datasheet":
        chunks = chunk_datasheet(doc.document_id, doc.title, sorted_text(pdf), doc.author)
    else:
        chunks = chunk_document(
            doc.document_id, doc.title, extracted["toc"], clean_pages(extracted["pages"]),
            doc.author,
        )
    if not chunks:
        raise ValueError(f"{pdf.name}: no text could be extracted")
    with open(tmp / CHUNKS_FILE, "w", encoding="utf-8") as f:
        f.writelines(c.model_dump_json() + "\n" for c in chunks)
    (tmp / DOC_FILE).write_text(
        json.dumps({**meta, "page_count": extracted["page_count"]}, indent=2), encoding="utf-8"
    )
    shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)

    statuses = Counter(p["status"] for p in extracted["pages"])
    print(f"{doc.title}: {extracted['page_count']} pages {dict(statuses)}, {len(chunks)} chunks")
    bad = [p["page"] for p in extracted["pages"] if p["status"] in ("low_text", "error")]
    if bad:
        print(f"  check these pages by eye (little or no text extracted): {bad}")
    return chunks


def build(
    source_dir: Path,
    data_dir: Path,
    embedder,
    registry: list[Document] | None = None,
    force: bool = False,
    only: str | None = None,
) -> dict:
    """Bring the index up to date with the enabled documents. Raises without touching the
    existing index if any document fails."""
    if registry is None:
        registry = load_registry(settings.registry_path, settings.uploads_path)
    docs = [d for d in registry if d.enabled]
    if only and only not in {d.document_id for d in docs}:
        raise ValueError(f"{only} is not an enabled document in the registry")
    missing = [str(source_dir / d.filename) for d in docs if not (source_dir / d.filename).exists()]
    if missing:
        raise FileNotFoundError("Source PDF(s) not found: " + ", ".join(missing))

    hashes = {d.document_id: file_sha256(source_dir / d.filename) for d in docs}
    owners: dict[str, str] = {}
    for doc_id, digest in hashes.items():
        if digest in owners:
            raise ValueError(f"{doc_id} and {owners[digest]} are the same PDF; register it once")
        owners[digest] = doc_id
    metas = {d.document_id: fingerprint(d, hashes[d.document_id]) for d in docs}

    manifest = read_manifest(data_dir)
    if (
        not force
        and not only
        and manifest
        and manifest.get("documents") == metas
        and manifest.get("embed_model") == embedder.model_name
        and (data_dir / INDEX_FILE).exists()
    ):
        print("Index is up to date. Use --force to rebuild.")
        return {**manifest, "rebuilt": False, "embedded": 0, "ingested": []}

    chunks: list[Chunk] = []
    ingested, failures = [], {}
    for doc in docs:
        out = data_dir / DOCS_DIR / doc.document_id
        stored, meta = out / DOC_FILE, metas[doc.document_id]
        current = (
            stored.exists()
            and (out / CHUNKS_FILE).exists()
            and {k: v for k, v in json.loads(stored.read_text("utf-8")).items() if k in meta}
            == meta
        )
        try:
            if current and not force and only != doc.document_id:
                chunks.extend(read_chunks(out / CHUNKS_FILE))
            else:
                chunks.extend(ingest_document(doc, source_dir / doc.filename, out, meta))
                ingested.append(doc.document_id)
        except Exception as exc:  # report every failure, then stop before touching the index
            failures[doc.document_id] = f"{type(exc).__name__}: {exc}"
    if failures:
        raise RuntimeError(f"Ingestion failed, existing index left unchanged: {failures}")

    if len({c.chunk_id for c in chunks}) != len(chunks):
        raise ValueError("Duplicate chunk IDs")
    vectors, embedded = embed_cached(chunks, embedder, data_dir / CACHE_FILE)
    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(vectors)

    # The manifest goes last (and the old one first), so an interrupted build is never trusted.
    (data_dir / MANIFEST_FILE).unlink(missing_ok=True)
    faiss.write_index(index, str(data_dir / INDEX_FILE))
    with open(data_dir / CHUNKS_FILE, "w", encoding="utf-8") as f:
        f.writelines(c.model_dump_json() + "\n" for c in chunks)
    manifest = {
        "documents": metas,
        "titles": {d.document_id: d.title for d in docs},
        "embed_model": embedder.model_name,
        "chunks": len(chunks),
        # Identifies this exact knowledge base; cache keys use it so a rebuild invalidates them.
        "index_version": hashlib.sha256(
            json.dumps([metas, embedder.model_name], sort_keys=True).encode()
        ).hexdigest()[:16],
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    (data_dir / MANIFEST_FILE).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(
        f"Indexed {len(chunks)} chunks from {len(docs)} documents "
        f"({len(ingested)} re-ingested, {embedded} newly embedded) in {data_dir}"
    )
    return {**manifest, "rebuilt": True, "embedded": embedded, "ingested": ingested}


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--force", action="store_true", help="re-ingest every enabled document")
    parser.add_argument("--document", metavar="ID", help="re-ingest one document")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        build(
            settings.sources_path,
            settings.data_path,
            Embedder(settings.embed_model),
            force=args.force,
            only=args.document,
        )
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        sys.exit(f"Build failed: {exc}")


if __name__ == "__main__":
    main()
