"""Lightweight cleaning. Only whitespace, page furniture and doubled lines are removed;
symbols, equations and equation numbers are left as extracted."""

import re
from collections import Counter

TOP_EDGE, BOTTOM_EDGE = 50, 700  # points on a 792pt page
SIDE_COLUMN_X = 435  # figure captions sit right of this


def _tidy(lines: list[str]) -> list[str]:
    out: list[str] = []
    for line in lines:
        line = re.sub(r"[ \t ]+", " ", line).strip()
        if line and (not out or out[-1] != line):  # headings are drawn twice
            out.append(line)
    return out


def _at_edge(block: dict) -> bool:
    return block["y1"] < TOP_EDGE or block["y0"] > BOTTOM_EDGE


def _edge_key(line: str) -> str:
    return re.sub(r"\d+", "#", line)


def clean_pages(pages: list[dict]) -> list[dict]:
    tidied = [
        {**p, "blocks": [{**b, "lines": _tidy(b["lines"])} for b in p["blocks"]]} for p in pages
    ]
    counts = Counter(
        key
        for p in tidied
        for key in {_edge_key(t) for b in p["blocks"] if _at_edge(b) for t in b["lines"]}
    )
    limit = max(3, 0.3 * len(tidied))
    repeated = {key for key, n in counts.items() if n > limit}

    for page in tidied:
        kept: list[dict] = []
        for block in page["blocks"]:
            lines = block["lines"]
            if _at_edge(block):
                lines = [t for t in lines if not t.isdigit() and _edge_key(t) not in repeated]
            if not lines:
                continue
            block = {**block, "lines": lines}
            prev = kept[-1] if kept else None
            # An equation comes out as several blocks on one visual line: join them.
            if (
                prev
                and prev["x0"] < block["x0"] < SIDE_COLUMN_X
                and min(prev["y1"], block["y1"]) - max(prev["y0"], block["y0"]) > 2
            ):
                prev["lines"] = [" ".join(prev["lines"] + lines)]
                prev["y0"] = min(prev["y0"], block["y0"])
                prev["y1"] = max(prev["y1"], block["y1"])
                prev["x1"] = max(prev["x1"], block["x1"])
                continue
            kept.append(block)
        page["blocks"] = _place_captions(kept)
    return tidied


def _place_captions(blocks: list[dict]) -> list[dict]:
    """Put margin captions after the last finished sentence, so they never cut a paragraph
    that runs on to the next page."""
    body = [b for b in blocks if b["x0"] < SIDE_COLUMN_X]
    captions = [b for b in blocks if b["x0"] >= SIDE_COLUMN_X]
    cut = next(
        (i + 1 for i in range(len(body) - 1, -1, -1) if body[i]["lines"][-1].endswith(".")), 0
    )
    return body[:cut] + captions + body[cut:]
