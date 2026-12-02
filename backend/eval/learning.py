"""Phase 5 evaluation with the real model: what generation produces and what survives validation.

    python -m eval.learning --dump OUT.json      # from backend/

Topics are the concepts of the first questions in eval/questions.json (development data).
Passing validation means well formed, cited and (for numbers) solver-checked, not that the
prose is correct: --dump writes items with the prompts they came from for review. The dump
contains textbook text: keep it out of the repository.
"""

import argparse
import json
import statistics
import sys
import time
from collections import Counter
from functools import partial
from pathlib import Path

from app.config import settings
from app.learning import generate
from app.llm import LLMError, generate_json, model_name
from app.retrieval import load_retriever
from eval.run import load_questions, percentile

PAUSE = 5.0  # Gemini free tier allows 15 requests per minute
TOPICS = 8


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dump")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    retriever = load_retriever(settings)
    retriever.warm_up()
    prompts: list[str] = []

    def model(system, user):
        prompts.append(user)
        return generate_json(settings, system, user)

    dump, runs, reasons = [], [], Counter()

    def one(kind: str, question: dict, make, count: int, label: str = ""):
        stats: dict = {}
        start = time.perf_counter()
        items, error = [], None
        try:
            items = make(stats=stats)
        except (LLMError, generate.GenerationFailed, generate.NoEvidence) as exc:
            error = type(exc).__name__
        seconds = time.perf_counter() - start
        reasons.update(stats.get("rejected", []))
        on_page = sum(
            i["document"] == question["document"]
            and bool(set(range(i["page"], i["page_end"] + 1)) & set(question["pages"]))
            for i in items
        )
        runs.append({
            "kind": kind, "asked": count, "accepted": len(items), "error": error,
            "rejected": len(stats.get("rejected", [])), "duplicates": stats.get("duplicates", 0),
            "seconds": seconds, "on_page": on_page, "items": items, **{
                k: stats.get(k) for k in ("input_tokens", "output_tokens")
            },
        })
        dump.append({
            "kind": kind, "topic": question["concept"], "items": items,
            "prompt": prompts[-1] if prompts else "",
        })
        print(
            f"  {question['id']} {kind + label:18} accepted {len(items)}/{count} "
            f"rejected {runs[-1]['rejected']} duplicates {runs[-1]['duplicates']} "
            f"{seconds:.1f}s {error or ''}", flush=True,
        )
        time.sleep(PAUSE)
        return items

    for n, q in enumerate(load_questions(None)[:TOPICS]):
        make_cards = partial(
            generate.flashcards, retriever, model, topic=q["concept"], count=5
        )
        cards = one("flashcards", q, make_cards, 5)
        one("quiz", q, partial(
            generate.questions, retriever, model, topic=q["concept"], count=5,
            kinds=["mcq", "true_false", "numerical"],
        ), 5)
        one("practice", q, partial(
            generate.questions, retriever, model, topic=q["concept"], count=3,
            kinds=["short", "numerical"],
        ), 3)
        if n < 4 and cards:  # the same request again, told what already exists
            one("repeat", q, partial(make_cards, existing=[c["front"] for c in cards]), 5)

    if args.dump:
        Path(args.dump).write_text(json.dumps(dump, ensure_ascii=False, indent=1), "utf-8")
    print(f"\nModel: {model_name(settings)}, {TOPICS} topics\n")
    print("| Request | Runs (failed) | Items accepted / asked | Rejected | Duplicates removed "
          "| Items on expected pages | p50 / p95 s | Avg input / output tokens |")
    print("|---|---|---|---|---|---|---|---|")
    for kind in ("flashcards", "quiz", "practice", "repeat"):
        group = [r for r in runs if r["kind"] == kind]
        done = [r for r in group if not r["error"]]
        if not done:
            print(f"| {kind} | {len(group)} ({len(group)}) | - | - | - | - | - | - |")
            continue
        total = {k: sum(r[k] for r in done) for k in
                 ("accepted", "asked", "rejected", "duplicates", "on_page")}
        tokens = [
            round(statistics.mean(r[k] for r in done if r[k] is not None))
            for k in ("input_tokens", "output_tokens")
        ]
        seconds = [r["seconds"] for r in done]
        print(
            f"| {kind} | {len(group)} ({len(group) - len(done)}) "
            f"| {total['accepted']}/{total['asked']} | {total['rejected']} "
            f"| {total['duplicates']} | {total['on_page']}/{total['accepted']} "
            f"| {percentile(seconds, 0.5):.1f} / {percentile(seconds, 0.95):.1f} "
            f"| {tokens[0]} / {tokens[1]} |"
        )
    numerical = [
        i for r in runs for i in r["items"] if i.get("kind") == "numerical"
    ]
    print(f"\nNumerical questions accepted (solver-verified): {len(numerical)}")
    print("Rejection reasons:", dict(reasons.most_common()))


if __name__ == "__main__":
    main()
