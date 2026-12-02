"""The document registry (sources.json): which sources exist and which are searchable.

To add a textbook, put its PDF in SOURCE_DIR, add an entry and run: python -m app.ingest.build
"""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.ingest.chunk import CHUNKER_VERSION


class Document(BaseModel):
    document_id: str = Field(pattern=r"^[a-z0-9_]+$")
    title: str = Field(min_length=1)
    author: str = ""
    filename: str = Field(min_length=1)
    document_type: Literal[
        "textbook", "reference", "lecture_notes", "lab_manual", "datasheet"
    ] = "textbook"
    enabled: bool = True
    index_version: str = "1"  # bump to force re-ingesting just this document
    # datasheets only: who published it, where it was downloaded from, which parts it covers
    manufacturer: str = ""
    source_url: str = ""
    parts: list[str] = []

    @model_validator(mode="after")
    def _datasheet_fields(self):
        if self.document_type == "datasheet" and not (
            self.manufacturer and self.source_url.startswith("https://") and self.parts
        ):
            raise ValueError("a datasheet needs manufacturer, an https source_url and parts")
        return self


def load_registry(path: Path, uploads: Path | None = None) -> list[Document]:
    entries = json.loads(path.read_text(encoding="utf-8"))
    if uploads and uploads.exists():
        entries += json.loads(uploads.read_text(encoding="utf-8"))
    docs = [Document.model_validate(d) for d in entries]
    for key in ("document_id", "filename"):
        values = [getattr(d, key) for d in docs]
        if dupes := {v for v in values if values.count(v) > 1}:
            raise ValueError(f"Duplicate {key} in {path.name}: {sorted(dupes)}")
    return docs


def fingerprint(doc: Document, sha256: str) -> dict:
    """Everything that, if changed, means the document's chunks must be rebuilt."""
    extra = {}
    if doc.document_type == "datasheet":  # carried into the manifest, read by the retriever
        extra = {"manufacturer": doc.manufacturer, "source_url": doc.source_url,
                 "parts": doc.parts}
    return {
        **extra,
        "sha256": sha256,
        "title": doc.title,
        "author": doc.author,
        "index_version": doc.index_version,
        "chunker_version": CHUNKER_VERSION,
    }
