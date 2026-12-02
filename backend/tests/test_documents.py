"""Uploading a PDF: real extraction and index build, with a stub embedder."""

import json
import time

import numpy as np
import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import documents
from app.config import settings
from app.ingest.build import build
from app.main import app
from app.retrieval import Retriever


class Stub:
    model_name = "stub"

    def encode(self, texts):
        return np.ones((len(texts), 4), dtype="float32") / 2


def pdf(text):
    doc = pymupdf.open()
    page = doc.new_page()
    if text:
        page.insert_textbox((50, 50, 550, 750), text)
    return doc.tobytes()


@pytest.fixture
def client(tmp_path, monkeypatch):
    sources, data = tmp_path / "sources", tmp_path / "data"
    sources.mkdir()
    data.mkdir()
    (sources / "base.pdf").write_bytes(pdf("Ohm's law relates voltage and current. " * 20))
    registry = tmp_path / "sources.json"
    base = {"document_id": "base", "title": "Base", "filename": "base.pdf"}
    registry.write_text(json.dumps([base]))
    monkeypatch.setattr(settings, "source_dir", sources)
    monkeypatch.setattr(settings, "data_dir", data)
    monkeypatch.setattr(settings, "registry_file", registry)
    monkeypatch.setattr(
        documents, "load_retriever",
        lambda s, like=None: Retriever(s.data_path, Stub(), None, mode="vector"),
    )
    build(sources, data, Stub())
    monkeypatch.setitem(app.state._state, "retriever", documents.load_retriever(settings))
    monkeypatch.setitem(app.state._state, "job", documents.Job())
    return TestClient(app)


def send(client, body, title="Lab notes", content_type="application/pdf"):
    return client.post(
        "/api/v1/documents", params={"title": title}, content=body,
        headers={"Content-Type": content_type},
    )


def finished(client):
    for _ in range(200):
        listing = client.get("/api/v1/documents").json()
        if listing["job"]["state"] != "indexing" and not documents._busy.locked():
            return listing
        time.sleep(0.05)
    raise AssertionError("indexing did not finish")


def test_upload_is_searchable_then_removable(client):
    notes = pdf("A Zener diode regulates voltage in reverse breakdown. " * 20)
    assert send(client, notes).status_code == 202
    added = [d for d in finished(client)["documents"] if d["uploaded"]]
    assert added[0]["searchable"] and added[0]["title"] == "Lab notes"
    assert any("Zener" in c.content for c in app.state.retriever.chunks)
    assert send(client, notes, title="Again").status_code == 409

    path = settings.uploads_path.parent / f"{added[0]['document_id']}.pdf"
    assert client.delete(f"/api/v1/documents/{added[0]['document_id']}").status_code == 202
    assert [d["title"] for d in finished(client)["documents"]] == ["Base"]
    assert not path.exists()


def test_bad_files_are_refused(client):
    assert send(client, b"hello").status_code == 400
    assert send(client, pdf("x"), content_type="text/plain").status_code == 415
    assert client.delete("/api/v1/documents/base").status_code == 404
    assert not documents._busy.locked()


def test_pdf_without_text_leaves_the_index_unchanged(client):
    assert send(client, pdf("")).status_code == 202
    listing = finished(client)
    assert listing["job"]["state"] == "error" and "No text" in listing["job"]["detail"]
    assert [d["title"] for d in listing["documents"]] == ["Base"]
    assert not list(settings.uploads_path.parent.glob("*.pdf"))
