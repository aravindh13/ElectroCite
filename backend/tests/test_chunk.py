from app.ingest.chunk import MIN_CHARS, chunk_document, pack, split_sections

PROSE = "Current flows through the resistor when a voltage is applied across it. " * 8


def block(text, size=11):
    return {"size": size, "lines": text.split("\n")}


def page(n, *blocks):
    return {"page": n, "blocks": list(blocks)}


TOC = [
    [2, "1.1 Introduction . . . . . 10", 2],  # hyperlinked contents page: ignored
    [1, "1 Fundamentals", 10],
    [1, "1.1 Introduction", 10],
    [1, "1.2 Resistance", 11],
]
PAGES = [
    page(2, block("Table of contents " * 20)),
    page(10, block("1.1 Introduction", 18), block(PROSE)),
    page(11, block(PROSE.replace("Current", "Charge")), block("1.2 Resistance", 18), block(PROSE)),
]


def test_sections_split_mid_page_and_skip_front_matter():
    sections = split_sections("Book", TOC, PAGES)
    assert [(s["chapter"], s["section"]) for s in sections] == [
        ("Chapter 1", "1.1 Introduction"),
        ("Chapter 1", "1.2 Resistance"),
    ]
    assert [p for p, _ in sections[0]["paras"]] == [10, 10, 11]


def test_formula_stays_with_its_definitions():
    paras = [(1, PROSE * 2), (1, "V = I R (3.1)"), (1, "Where\nV is the voltage in volts.")]
    groups = pack(paras)
    with_formula = next(g for g in groups if any("(3.1)" in t for _, t in g))
    assert any(t.startswith("Where") for _, t in with_formula)


def test_small_chunks_are_merged():
    groups = pack([(1, PROSE * 3), (1, "A short closing line.")])
    assert len(groups) == 1
    assert all(sum(len(t) for _, t in g) >= MIN_CHARS for g in groups)


def test_metadata_is_complete_and_ids_unique():
    chunks = chunk_document("x", "Book", TOC, PAGES)
    assert len({c.chunk_id for c in chunks}) == len(chunks) >= 2
    for c in chunks:
        assert c.document == "Book" and c.chapter == "Chapter 1" and c.section
        assert 10 <= c.page <= c.page_end <= 11
        assert c.chunk_id.startswith("x_ch01_")
