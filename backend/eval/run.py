"""Retrieval evaluation and latency benchmark. From backend/:

    python -m eval.run                # Hit@5, Recall@5, MRR and latency for each retrieval mode
    python -m eval.run --e2e          # full answers through the LLM: stage latency and tokens
    python -m eval.run --split dev    # only the tuning questions (default: all, reported per split)
    python -m eval.run --numeric      # Phase 3 solver on eval/numerical.json, with the real LLM
    python -m eval.run --followups    # Phase 4: second-turn retrieval with vs without context
    python -m eval.run --calibrate    # Phase 4.1: evidence gate and support floor, dev data only
"""

import argparse
import json
import math
import statistics
import sys
import time
from functools import partial
from pathlib import Path

QUESTIONS = Path(__file__).with_name("questions.json")
NUMERICAL = Path(__file__).with_name("numerical.json")
CONVERSATIONS = Path(__file__).with_name("conversations.json")
GATE = Path(__file__).with_name("gate.json")
THRESHOLDS = (0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5)
K = 5


def load_questions(split: str | None = None) -> list[dict]:
    qs = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    return [q for q in qs if split in (None, q["split"])]


def score(hits: list, q: dict) -> tuple[bool, float, float]:
    """(hit, recall, reciprocal rank) of the expected pages within the first K hits."""
    expected, found, rr = set(q["pages"]), set(), 0.0
    for rank, (chunk, _) in enumerate(hits[:K], start=1):
        if chunk.document != q["document"]:
            continue
        matched = expected & set(range(chunk.page, chunk.page_end + 1))
        if matched and not rr:
            rr = 1 / rank
        found |= matched
    return bool(found), len(found) / len(expected), rr


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p * len(ordered)) - 1)]


def summarise(rows: list[tuple[bool, float, float]]) -> tuple[float, float, float]:
    n = len(rows)
    return (
        100 * sum(h for h, _, _ in rows) / n,
        100 * sum(r for _, r, _ in rows) / n,
        sum(rr for _, _, rr in rows) / n,
    )


def ms(seconds: float) -> str:
    return f"{seconds * 1000:.0f}"


def evaluate(search, questions: list[dict]) -> tuple[list, list[float], dict[str, str]]:
    """search(question) -> hits. Returns per-question scores, latencies and misses."""
    rows, latency, misses = [], [], {}
    for q in questions:
        start = time.perf_counter()
        hits = search(q["question"])
        latency.append(time.perf_counter() - start)
        rows.append(score(hits, q))
        if not rows[-1][0]:
            misses[q["id"]] = ", ".join(f"{c.document[:4]} p.{c.page}" for c, _ in hits[:K])
    return rows, latency, misses


def retrieval_report(retriever, modes: list[str], questions: list[dict]) -> None:
    print("| System | Split | Top-5 Hit Rate | Recall@5 | MRR | p50 ms | p95 ms |")
    print("|---|---|---|---|---|---|---|")
    all_misses = {}
    for mode in modes:
        retriever.search("warm up", K, mode=mode)
        retriever.embedder._query.cache_clear()  # every mode pays for its own query embeddings
        for split in ("dev", "test"):
            subset = [q for q in questions if q["split"] == split]
            if not subset:
                continue
            rows, lat, misses = evaluate(partial(retriever.search, k=K, mode=mode), subset)
            hit, recall, mrr = summarise(rows)
            print(
                f"| {mode} | {split} ({len(subset)}) | {hit:.0f}% | {recall:.0f}% | {mrr:.2f} "
                f"| {ms(percentile(lat, 0.5))} | {ms(percentile(lat, 0.95))} |"
            )
            all_misses.update({f"{mode} {k}": v for k, v in misses.items()})
    for name, got in all_misses.items():
        print(f"  miss {name}: top {K} = {got}")


def e2e_report(retriever, generate, questions: list[dict], model: str, pause=5.0) -> None:
    from app.answer import answer_question
    from app.config import settings

    retriever.warm_up()  # as the server does at startup; not counted
    retriever.embedder._query.cache_clear()
    stages: dict[str, list[float]] = {}
    tokens_in, tokens_out, statuses, cited_expected = [], [], [], 0
    for i, q in enumerate(questions):
        if i:
            time.sleep(pause)  # Gemini free tier allows 15 requests per minute
        timings: dict[str, float] = {}
        start = time.perf_counter()
        _, sources, status = answer_question(
            q["question"], retriever, generate, settings.top_k, timings=timings
        )
        timings["total"] = time.perf_counter() - start
        statuses.append(status)
        hit = any(
            s.document == q["document"] and set(range(s.page, s.page_end + 1)) & set(q["pages"])
            for s in sources
        )
        cited_expected += hit
        for name, value in timings.items():
            if name in ("input_tokens", "output_tokens"):
                if value is not None:
                    (tokens_in if name == "input_tokens" else tokens_out).append(value)
            elif isinstance(value, float):
                stages.setdefault(name, []).append(value)
        print(
            f"  {q['id']} {status:12} {len(sources)} sources, expected page cited: {hit}, "
            f"{timings['total']:.1f}s", flush=True,
        )
    print(f"\nModel: {model}, {len(questions)} questions")
    print(
        f"Evidence status: {statuses.count('sufficient')} sufficient, {statuses.count('partial')} "
        f"partial, {statuses.count('insufficient')} insufficient; expected page cited "
        f"{cited_expected}/{len(questions)}\n"
    )
    print("| Stage | avg ms | p50 ms | p95 ms |\n|---|---|---|---|")
    for name, values in stages.items():
        print(
            f"| {name} | {ms(statistics.mean(values))} | {ms(percentile(values, 0.5))} "
            f"| {ms(percentile(values, 0.95))} |"
        )
    if tokens_in:
        print(
            f"\nTokens per LLM call: input avg {statistics.mean(tokens_in):.0f}, "
            f"output avg {statistics.mean(tokens_out):.0f} ({len(tokens_in)} calls)"
        )


def followup_report(retriever) -> None:
    """Retrieval for the second turn of eval/conversations.json, with and without resolving
    the follow-up against the first question. Deterministic: no LLM."""
    from app.context import resolve_follow_up

    convs = json.loads(CONVERSATIONS.read_text(encoding="utf-8"))
    rows = {"without resolution": [], "with resolution": []}
    detected = 0
    for c in convs:
        query, previous, _ = resolve_follow_up(c["follow_up"], c["first"])
        detected += previous is not None
        for name, q in (("without resolution", c["follow_up"]), ("with resolution", query)):
            hit = score(retriever.search(q, K), c)
            rows[name].append(hit)
            print(f"  {c['id']} {name:18} hit={hit[0]} rr={hit[2]:.2f}", flush=True)
    print(f"\nFollow-ups detected: {detected}/{len(convs)}\n")
    print("| Second turn | Top-5 Hit Rate | Recall@5 | MRR |\n|---|---|---|---|")
    for name, r in rows.items():
        hit, recall, mrr = summarise(r)
        print(f"| {name} | {hit:.0f}% | {recall:.0f}% | {mrr:.2f} |")


def calibrate_report(retriever, questions: list[dict]) -> None:
    """Reranker scores on development data: eval/gate.json plus the two labelled dev sets.
    The scores rank passages; they are not probabilities. No LLM."""
    from app.context import resolve_follow_up

    gate = json.loads(GATE.read_text(encoding="utf-8"))
    convs = json.loads(CONVERSATIONS.read_text(encoding="utf-8"))
    labelled = [(q["question"], q) for q in questions]
    labelled += [(resolve_follow_up(c["follow_up"], c["first"])[0], c) for c in convs]
    on, off, expected, other = [], [], [], []
    for query, q in labelled:
        hits = retriever.search(query, K)
        on.append((hits[0][1], query))
        for chunk, s in hits[1:3]:  # the ranks a support floor can affect
            match = chunk.document == q["document"] and set(
                range(chunk.page, chunk.page_end + 1)
            ) & set(q["pages"])
            (expected if match else other).append(s)
    on += [(retriever.search(c["q"], K)[0][1], f"{c['type']}: {c['q']}") for c in gate["on_topic"]]
    off += [
        (retriever.search(c["q"], K)[0][1], f"{c['kind']}: {c['q']}") for c in gate["off_topic"]
    ]
    for title, rows in (("on-topic", sorted(on)), ("off-topic", sorted(off, reverse=True))):
        print(f"\nBest-passage score, {title} (hardest first)")
        for s, q in rows[:12]:
            print(f"  {s:.3f} {q}")
    print("\n| Gate | False refusals | False acceptances |\n|---|---|---|")
    for t in THRESHOLDS:
        print(
            f"| {t:.2f} | {sum(s < t for s, _ in on)}/{len(on)} "
            f"| {sum(s >= t for s, _ in off)}/{len(off)} |"
        )
    print("\n| Support floor (ranks 2-3) | Expected-page kept | Other kept |\n|---|---|---|")
    for t in (0.0, *THRESHOLDS):
        print(
            f"| {t:.2f} | {sum(s >= t for s in expected)}/{len(expected)} "
            f"| {sum(s >= t for s in other)}/{len(other)} |"
        )


def numeric_report(retriever, generate, model: str, pause=5.0) -> None:
    """Every case in numerical.json through classify + solve_question, with the real LLM."""
    from app import numerical
    from app.config import settings
    from app.solver import classify

    cases = json.loads(NUMERICAL.read_text(encoding="utf-8"))
    retriever.warm_up()
    counts = dict.fromkeys(("route", "status", "answer", "unit", "category", "cited"), 0)
    expected = dict(counts)
    stages: dict[str, list[float]] = {}
    tokens_in, tokens_out, explained, llm_calls = [], [], 0, 0
    for case in cases:
        route = classify(case["question"])
        expected["route"] += 1
        counts["route"] += route == case["route"]
        if "status" not in case:  # conceptual/formula: routing only, the RAG path is unchanged
            print(f"  {case['id']} route={route}", flush=True)
            continue
        if llm_calls:
            time.sleep(pause)  # Gemini free tier allows 15 requests per minute
        timings: dict[str, float] = {}
        start = time.perf_counter()
        s = numerical.solve_question(
            case["question"], retriever, generate, settings.top_k, timings
        )
        timings["total"] = time.perf_counter() - start
        expected["status"] += 1
        counts["status"] += s.status == case["status"]
        if case["status"] == "success":
            for k in ("answer", "unit", "category", "cited"):
                expected[k] += 1
            ok = s.calculation is not None
            counts["answer"] += ok and math.isclose(s.calculation.result, case["answer"],
                                                    rel_tol=1e-3)
            counts["unit"] += ok and s.calculation.unit == case["unit"]
            counts["category"] += s.problem_type == case["category"]
            counts["cited"] += any(
                set(range(src.page, src.page_end + 1)) & set(case["pages"]) for src in s.sources
            )
        if "llm" in timings:
            llm_calls += 1
            explained += s.explanation is not None
        for name, value in timings.items():
            if name in ("input_tokens", "output_tokens"):
                if value is not None:
                    (tokens_in if name == "input_tokens" else tokens_out).append(value)
            elif isinstance(value, float):
                stages.setdefault(name, []).append(value)
        result = s.calculation.display if s.calculation else "-"
        pages = ",".join(str(src.page) for src in s.sources)
        print(f"  {case['id']} {s.status:20} {result:12} pages {pages or '-'}", flush=True)

    print(f"\nModel: {model}, {len(cases)} cases\n")
    print("| Metric | Result |\n|---|---|")
    labels = {
        "route": "Query classification", "status": "Expected status (incl. refusals)",
        "answer": "Numerical accuracy (rel tol 1e-3)", "unit": "Unit accuracy",
        "category": "Formula category", "cited": "Citation from expected page",
    }
    for k, label in labels.items():
        print(f"| {label} | {counts[k]}/{expected[k]} |")
    print(f"| Explanations kept (citations + number guard) | {explained}/{llm_calls} |")
    print("\n| Stage | avg ms | p50 ms | p95 ms |\n|---|---|---|---|")
    for name, values in stages.items():
        print(
            f"| {name} | {ms(statistics.mean(values))} | {ms(percentile(values, 0.5))} "
            f"| {ms(percentile(values, 0.95))} |"
        )
    if tokens_in:
        print(
            f"\nTokens per LLM call: input avg {statistics.mean(tokens_in):.0f}, "
            f"output avg {statistics.mean(tokens_out):.0f} ({len(tokens_in)} calls)"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--e2e", action="store_true")
    parser.add_argument("--numeric", action="store_true")
    parser.add_argument("--followups", action="store_true")
    parser.add_argument("--calibrate", action="store_true")
    parser.add_argument("--split",choices=["dev", "test"])
    parser.add_argument("--modes", default="vector,hybrid_norerank,hybrid")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    from app.config import settings
    from app.llm import generate_json, model_name
    from app.retrieval import load_retriever

    retriever = load_retriever(settings)
    questions = load_questions(args.split)
    if args.calibrate:
        calibrate_report(retriever, questions)
    elif args.followups:
        followup_report(retriever)
    elif args.numeric:
        numeric_report(retriever, partial(generate_json, settings), model_name(settings))
    elif args.e2e:
        e2e_report(retriever, partial(generate_json, settings), questions, model_name(settings))
    else:
        retrieval_report(retriever, args.modes.split(","), questions)


if __name__ == "__main__":
    main()
