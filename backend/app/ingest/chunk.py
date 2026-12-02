"""Section-aware chunking driven by the PDF bookmarks."""

import hashlib
import re

from pydantic import BaseModel, Field, model_validator

CHUNKER_VERSION = "2"  # 2: document_id and author on every chunk
TARGET_CHARS, MAX_CHARS, MIN_CHARS, DROP_CHARS = 1200, 2000, 200, 40
HEADING_SIZE = 14

SECTION_RE = re.compile(
    r"^(\d+\.\d+ |Appendix [A-Z]$|(Summary|Exercises|Review Questions|Problem Set|Problems|Notes)$)"
)


class Chunk(BaseModel):
    chunk_id: str
    document_id: str = Field(min_length=1)
    document: str = Field(min_length=1)
    author: str = ""
    chapter: str = Field(min_length=1)
    section: str = Field(min_length=1)
    page: int = Field(ge=1)
    page_end: int = Field(ge=1)
    content: str = Field(min_length=1)

    @model_validator(mode="after")
    def _page_order(self):
        if self.page_end < self.page:
            raise ValueError("page_end before page")
        return self


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def section_starts(toc: list) -> dict[int, list[str]]:
    """page -> section titles starting there. Hyperlinked table-of-contents entries are ignored."""
    starts: dict[int, list[str]] = {}
    for _level, title, page in toc:
        title = " ".join(title.split())
        if ". ." not in title and SECTION_RE.match(title):
            starts.setdefault(page, []).append(title)
    return starts


def split_sections(title: str, toc: list, pages: list[dict]) -> list[dict]:
    starts = section_starts(toc)
    sections: list[dict] = []
    chapter = "Front matter"

    def open_section(name: str):
        nonlocal chapter
        if match := re.match(r"(\d+)\.\d+ ", name):
            chapter = f"Chapter {match[1]}"
        elif name.startswith("Appendix"):
            chapter = name
        sections.append({"chapter": chapter, "section": name, "paras": []})

    if not starts:  # no bookmarks (reference pack): the whole document is one section
        chapter = title
        open_section(title)

    for page in pages:
        pending = list(starts.get(page["page"], []))
        headings = [_norm(b["lines"][0]) for b in page["blocks"] if b["size"] >= HEADING_SIZE]
        # Sections whose heading cannot be located on the page start at the top of it.
        for name in [n for n in pending if not any(h.startswith(_norm(n)) for h in headings)]:
            open_section(name)
            pending.remove(name)
        for block in page["blocks"]:
            if block["size"] >= HEADING_SIZE:
                head = _norm(block["lines"][0])
                for name in [n for n in pending if head.startswith(_norm(n))]:
                    open_section(name)
                    pending.remove(name)
            if sections:  # anything before the first section is front matter
                sections[-1]["paras"].append((page["page"], "\n".join(block["lines"])))
    return [s for s in sections if s["section"] != "Notes"]


def _is_equation(text: str) -> bool:
    last = text.rsplit("\n", 1)[-1]
    return bool(re.search(r"\(\d+\.\d+\)$", last)) or ("=" in last and len(last) < 80)


def _can_break(before: str, after: str) -> bool:
    """False when splitting would separate a formula or lead-in from what explains it,
    or cut a sentence (or dangling sub-heading) from what follows."""
    if _is_equation(before) or not before.endswith((".", "?", "!")):
        return False
    return not re.match(r"(where\b|\S{1,8} is the )", after, re.IGNORECASE)


def _split_long(page: int, text: str) -> list[tuple[int, str]]:
    if len(text) <= MAX_CHARS:
        return [(page, text)]
    parts, current = [], ""
    for line in text.split("\n"):
        if current and len(current) + len(line) > TARGET_CHARS:
            parts.append((page, current))
            current = ""
        current = f"{current}\n{line}" if current else line
    return parts + [(page, current)]


def _length(group: list[tuple[int, str]]) -> int:
    return sum(len(t) + 1 for _, t in group)


def pack(paras: list[tuple[int, str]]) -> list[list[tuple[int, str]]]:
    groups: list[list[tuple[int, str]]] = []
    current: list[tuple[int, str]] = []
    for page, text in (p for para in paras for p in _split_long(*para)):
        if current:
            size = _length(current) + len(text)
            if size > MAX_CHARS or (size > TARGET_CHARS and _can_break(current[-1][1], text)):
                groups.append(current)
                current = []
        current.append((page, text))
    if current:
        groups.append(current)
    merged: list[list[tuple[int, str]]] = []
    for group in groups:
        small = merged and (_length(group) < MIN_CHARS or _length(merged[-1]) < MIN_CHARS)
        if small and _length(merged[-1]) + _length(group) <= MAX_CHARS + MIN_CHARS:
            merged[-1] = merged[-1] + group
        else:
            merged.append(group)
    return merged


def chunk_document(
    doc_id: str, title: str, toc: list, pages: list[dict], author: str = ""
) -> list[Chunk]:
    chunks: list[Chunk] = []
    seen: set[str] = set()
    for index, section in enumerate(split_sections(title, toc, pages), start=1):
        number = re.match(r"(?:Chapter|Appendix) (\w+)$", section["chapter"])
        chapter_key = f"ch{number[1].zfill(2)}" if number else "ch00"
        count = 0
        for group in pack(section["paras"]):
            content = "\n".join(text for _, text in group)
            digest = hashlib.sha256(" ".join(content.split()).encode()).hexdigest()
            if len(content) < DROP_CHARS or digest in seen:
                continue
            seen.add(digest)
            count += 1
            chunks.append(
                Chunk(
                    chunk_id=f"{doc_id}_{chapter_key}_s{index:03d}_{count:03d}",
                    document_id=doc_id,
                    document=title,
                    author=author,
                    chapter=section["chapter"],
                    section=section["section"],
                    page=min(p for p, _ in group),
                    page_end=max(p for p, _ in group),
                    content=content,
                )
            )
    return chunks


# datasheet table headings; the group that matched says what kind of figures follow
DATASHEET_HEADING = re.compile(
    r"^\s*(?:\d+(?:\.\d+)*\s+)?(?:(?P<absolute_maximum>(?:absolute\s+)?maximum\s+ratings)"
    r"|(?P<electrical_characteristic>electrical\s+characteristics)"
    r"|(?P<recommended>recommended\s+operating)"
    r"|(?P<other>thermal\s+(?:characteristics|data|information)|ordering\s+information"
    r"|esd\s+ratings|typical\s+(?:\w+\s+)*characteristics))",
    re.IGNORECASE,
)


def chunk_datasheet(doc_id: str, title: str, pages: list[str], author: str = "") -> list[Chunk]:
    """Datasheets are tables: chunk them page by page, line by line. A chunk that continues a
    table repeats its heading, so a rating is never read without knowing which table it is."""
    chunks: list[Chunk] = []
    for number, text in enumerate(pages, start=1):
        lines = [re.sub(r" {3,}", "   ", ln.strip()) for ln in text.splitlines() if ln.strip()]
        groups: list[list[str]] = [[]]
        heading = ""
        for line in lines:
            if groups[-1] and sum(len(x) + 1 for x in groups[-1]) + len(line) > MAX_CHARS - 200:
                groups.append([f"{heading} (continued)"] if heading else [])
            if DATASHEET_HEADING.match(line):
                heading = line
            groups[-1].append(line)
        for count, group in enumerate(groups, start=1):
            content = "\n".join(group)
            if len(content) < MIN_CHARS:
                continue
            found = next((ln for ln in group if DATASHEET_HEADING.match(ln)), "")
            chunks.append(Chunk(
                chunk_id=f"{doc_id}_p{number:03d}_{count:03d}", document_id=doc_id,
                document=title, author=author, chapter="Datasheet",
                section=" ".join(found.split())[:60] or "Datasheet page",
                page=number, page_end=number, content=content,
            ))
    return chunks
