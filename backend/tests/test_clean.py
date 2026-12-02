from app.ingest.clean import clean_pages


def block(text, y0, x0=58, height=14):
    return {"x0": x0, "y0": y0, "x1": x0 + 100, "y1": y0 + height, "size": 11, "lines": [text]}


def page(n, *blocks):
    return {"page": n, "status": "ok", "blocks": list(blocks)}


def texts(p):
    return [line for b in p["blocks"] for line in b["lines"]]


def test_furniture_removed_but_notation_kept():
    pages = [
        page(
            n,
            block("Running Header", 20),
            block(f"Resistance is  4.7 kΩ and β = 100, T − 25 ∘C ({n}.12)", 100),
            block(str(n), 720),
        )
        for n in range(1, 11)
    ]
    cleaned = clean_pages(pages)
    assert texts(cleaned[2]) == ["Resistance is 4.7 kΩ and β = 100, T − 25 ∘C (3.12)"]


def test_number_in_body_is_not_treated_as_page_number():
    assert texts(clean_pages([page(1, block("42", 300))])[0]) == ["42"]


def test_equation_fragments_on_one_line_are_joined():
    cleaned = clean_pages([page(1, block("RT =R25e", 322, 138), block("(2.12)", 320, 390))])
    assert texts(cleaned[0]) == ["RT =R25e (2.12)"]


def test_margin_caption_does_not_cut_a_running_sentence():
    cleaned = clean_pages(
        [page(1, block("Done.", 100), block("It runs", 200), block("Figure 1.1", 90, 440))]
    )
    assert texts(cleaned[0]) == ["Done.", "Figure 1.1", "It runs"]
