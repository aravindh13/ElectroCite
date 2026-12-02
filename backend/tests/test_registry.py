"""Multi-textbook registry and incremental ingestion, on tiny generated PDFs (no real models)."""

import json

import pymupdf
import pytest

from app.ingest import build as build_mod
from app.registry import Document, load_registry
from app.retrieval import INDEX_FILE, MANIFEST_FILE
from tests.test_hybrid import StubEmbedder

PARA = "This paragraph explains {topic} in plain words for students, page {page}. " * 4


def make_pdf(path, topic, pages=3):
    doc = pymupdf.open()
    for n in range(1, pages + 1):
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(50, 50, 550, 800), PARA.format(topic=topic, page=n))
    doc.set_toc([[1, "Chapter 1 Basics", 1], [2, f"1.1 {topic.title()}", 1]])
    doc.save(path)


def doc(doc_id, filename, version="1", enabled=True):
    return Document(
        document_id=doc_id, title=doc_id.title(), author="A", filename=filename,
        document_type="textbook", enabled=enabled, index_version=version,
    )


@pytest.fixture
def kb(tmp_path, monkeypatch):
    src, data = tmp_path / "src", tmp_path / "data"
    src.mkdir()
    data.mkdir()
    make_pdf(src / "a.pdf", "ohms law")
    make_pdf(src / "b.pdf", "zener diodes", pages=2)
    calls = []
    real = build_mod.extract_document
    monkeypatch.setattr(build_mod, "extract_document", lambda p: calls.append(p.name) or real(p))
    disabled = doc("off", "missing.pdf", enabled=False)
    registry = [doc("book_a", "a.pdf"), doc("book_b", "b.pdf"), disabled]

    def run(reg=None, **kw):
        calls.clear()
        return build_mod.build(src, data, StubEmbedder(), registry=reg or registry, **kw)

    return src, data, registry, run, calls


def chunks_of(data):
    return [json.loads(line) for line in (data / "chunks.jsonl").read_text("utf-8").splitlines()]


def test_two_documents_coexist_with_their_own_metadata(kb):
    _, data, _, run, calls = kb
    result = run()
    assert sorted(calls) == ["a.pdf", "b.pdf"] and result["ingested"] == ["book_a", "book_b"]
    chunks = chunks_of(data)
    by_doc = {c["document_id"]: c for c in chunks}
    assert set(by_doc) == {"book_a", "book_b"}  # disabled document left out
    assert by_doc["book_b"]["document"] == "Book_B" and by_doc["book_b"]["author"] == "A"
    assert all("zener" in c["content"] for c in chunks if c["document_id"] == "book_b")
    assert max(c["page_end"] for c in chunks if c["document_id"] == "book_b") <= 2
    assert run()["rebuilt"] is False and calls == []  # second run is a no-op


def test_changing_one_document_reingests_only_that_one(kb):
    src, _, _, run, calls = kb
    run()
    make_pdf(src / "b.pdf", "transistor biasing", pages=2)
    assert run()["ingested"] == ["book_b"] and calls == ["b.pdf"]


def test_index_version_bump_reingests_only_that_document(kb):
    _, data, registry, run, calls = kb
    run()
    before = json.loads((data / MANIFEST_FILE).read_text("utf-8"))["index_version"]
    bumped = [doc("book_a", "a.pdf", version="2"), *registry[1:]]
    assert run(bumped)["ingested"] == ["book_a"] and calls == ["a.pdf"]
    assert json.loads((data / MANIFEST_FILE).read_text("utf-8"))["index_version"] != before


def test_same_pdf_under_two_ids_is_rejected(kb):
    src, _, registry, run, _ = kb
    (src / "copy.pdf").write_bytes((src / "a.pdf").read_bytes())
    with pytest.raises(ValueError, match="same PDF"):
        run([*registry, doc("book_copy", "copy.pdf")])


def test_duplicate_ids_in_registry_file_are_rejected(tmp_path):
    entry = doc("book_a", "a.pdf").model_dump()
    path = tmp_path / "sources.json"
    path.write_text(json.dumps([entry, {**entry, "filename": "other.pdf"}]), encoding="utf-8")
    with pytest.raises(ValueError):
        load_registry(path)


def test_corrupt_pdf_leaves_previous_index_intact(kb):
    src, data, _, run, _ = kb
    run()
    files = {f: (data / f).read_bytes() for f in (INDEX_FILE, MANIFEST_FILE, "chunks.jsonl")}
    (src / "b.pdf").write_bytes(b"%PDF-1.7 not really a pdf")
    with pytest.raises(RuntimeError, match="book_b"):
        run()
    assert {f: (data / f).read_bytes() for f in files} == files
    assert (data / "docs" / "book_b" / "chunks.jsonl").exists()  # old per-document data kept
