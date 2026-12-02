"""Page-by-page PDF text extraction with PyMuPDF. Page numbers are 1-based PDF pages."""

import hashlib
import re
from pathlib import Path

import pymupdf

LOW_TEXT_CHARS = 50


def file_sha256(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _is_figure_label(span: dict) -> bool:
    # Diagram labels are small Arial. Size alone is not safe: equation subscripts are ~6.6pt.
    return span["font"].startswith("Arial") and span["size"] < 10.5


def extract_page(page: pymupdf.Page) -> dict:
    blocks = []
    for block in page.get_text("dict")["blocks"]:
        lines, size = [], 0.0
        for line in block.get("lines", []):
            spans = [s for s in line["spans"] if not _is_figure_label(s)]
            text = "".join(s["text"] for s in spans)
            if text.strip():
                lines.append(text)
                size = max(size, *(s["size"] for s in spans))
        if lines:
            x0, y0, x1, y1 = block["bbox"]
            blocks.append({"x0": x0, "y0": y0, "x1": x1, "y1": y1, "size": size, "lines": lines})
    chars = sum(len(t.strip()) for b in blocks for t in b["lines"])
    if chars >= LOW_TEXT_CHARS:
        status = "ok"
    elif page.get_images() or page.get_drawings():
        status = "low_text"  # something is drawn but we could not read it
    elif chars:
        status = "ok"
    else:
        status = "blank"
    return {"status": status, "blocks": blocks}


# Symbol-font characters have a standard meaning. Other control and private-use characters are
# font-specific encodings (in some data sheets one of them is the micro sign): they are marked
# unreadable, never guessed.
SYMBOLS = {"": "°", "": "µ", "": "Ω", "": "•"}
UNREADABLE = "�"
GARBLED = re.compile("[\x00-\x08\x0b-\x1f-]")


def readable(text: str) -> str:
    return GARBLED.sub(lambda m: SYMBOLS.get(m[0], UNREADABLE), text)


def sorted_text(path: Path) -> list[str]:
    """One string per page in reading rows, so a table value stays beside its parameter."""
    with pymupdf.open(path) as doc:
        return [readable(page.get_text("text", sort=True)) for page in doc]


def extract_document(path: Path) -> dict:
    with pymupdf.open(path) as doc:
        pages = []
        for number in range(1, doc.page_count + 1):
            try:
                result = extract_page(doc[number - 1])
            except Exception as exc:  # one bad page must not lose the book
                result = {"status": "error", "blocks": [], "error": str(exc)}
            pages.append({"page": number, **result})
        return {
            "file": path.name,
            "sha256": file_sha256(path),
            "page_count": doc.page_count,
            "metadata": doc.metadata,
            "toc": doc.get_toc(),
            "pages": pages,
        }
