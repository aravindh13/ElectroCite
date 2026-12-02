"""Independent evaluation: eval/independent.json through the whole harness, with the real LLM.

    python -m eval.independent --dump OUT.json     # from backend/

--dump writes answers and the passages sent to the model, for manual faithfulness review.
It contains textbook text: keep it out of the repository.
"""

import argparse
import hashlib
import json
import logging
import math
import statistics
import sys
import time
from functools import partial
from pathlib import Path
from types import SimpleNamespace

from app.config import settings
from app.context import select_evidence
from app.llm import generate_json, model_name
from app.pipeline import run_chat
from app.retrieval import LRU, load_retriever
from app.schemas import ChatRequest
from eval.run import K, percentile, score, summarise

CASES = Path(__file__).with_name("independent.json")
PAUSE = 5.0  # Gemini free tier allows 15 requests per minute


class Traces(logging.Handler):
    last: dict = {}

    def emit(self, record):
        if record.getMessage().startswith("trace "):
            self.last = json.loads(record.getMessage()[6:])


def on_pages(item, case: dict) -> bool:
    """Does a chunk or source overlap the case's expected pages?"""
    return item.document == case["document"] and bool(
        set(range(item.page, item.page_end + 1)) & set(case["pages"])
    )


def behaved(case: dict, r) -> bool:
    """Did the response do what the case expects?"""
    s = r.solution
    if case["expect"] == "answer":
        return r.evidence_status != "insufficient" and bool(r.sources)
    if case["expect"] == "clarify":
        return r.task == "ambiguous"
    if case["expect"] == "refuse":
        return r.evidence_status == "insufficient" and not r.sources
    if case["expect"] == "solve":
        c = s and s.calculation
        return bool(c) and c.unit == case["unit"] and math.isclose(
            c.result, case["answer"], rel_tol=1e-3
        )
    # no_solve: outside the solver, so no result and no textbook answer posing as one
    return s.status != "success" if s else r.evidence_status == "insufficient"


def routed_correctly(case: dict, r, route: str) -> bool | None:
    expect = case["expect"]
    if expect == "refuse":
        return None  # off-topic questions have no correct route, only a correct outcome
    if expect == "clarify":
        ok = r.task == "ambiguous"
    elif expect == "answer":
        ok = route in ("conceptual", "formula", "mixed")
    else:
        ok = route in ("numerical", "unsupported")
    if "follow_up" in case:
        ok = ok and (r.follow_up_of is not None) == case["follow_up"]
    return ok


def share(flags: list) -> str:
    return f"{sum(flags)}/{len(flags)} ({100 * sum(flags) / max(1, len(flags)):.0f}%)"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dump")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    traces = Traces()
    logger = logging.getLogger("app.pipeline")
    logger.addHandler(traces)
    logger.setLevel(logging.INFO)
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    digest = hashlib.sha256(CASES.read_bytes()).hexdigest()[:12]
    retriever = load_retriever(settings)
    retriever.warm_up()
    state = SimpleNamespace(
        retriever=retriever, generate=partial(generate_json, settings),
        cache=LRU(256), conversations=LRU(512),
    )
    rows, requests, errors = [], 0, 0

    def ask(question, cid):
        nonlocal requests, errors
        requests += 1
        traces.last = {}
        try:
            response = run_chat(ChatRequest(question=question, conversation_id=cid), state, "eval")
        except Exception as exc:  # counted, not hidden
            errors += 1
            print(f"  ERROR {type(exc).__name__}: {exc}", flush=True)
            response = None
        if "llm_ms" in traces.last:
            time.sleep(PAUSE)
        return response, traces.last

    for case in cases:
        cid = f"eval-{case['id']}"
        if "first" in case:
            ask(case["first"], cid)
        r, trace = ask(case["question"], cid)
        row = {"case": case, "trace": trace, "ok": r is not None and behaved(case, r)}
        rows.append(row)
        if r is None:
            continue
        route = trace.get("route")
        if (routed := routed_correctly(case, r, route)) is not None:
            row["route_ok"] = routed
        row["response"] = r.model_dump()
        if case["expect"] == "answer":
            query = r.interpreted_question or case["question"]
            if r.follow_up_of:
                query = f"{r.follow_up_of} {query}"
            hits = retriever.search(query, K)
            kept = []
            if hits and hits[0][1] >= retriever.gate:
                kept = select_evidence(hits, r.task, retriever.gate, retriever.support)
            row["retrieval"] = score(hits, case)
            row["all_hits"] = [on_pages(c, case) for c, _ in hits]
            row["kept"] = [on_pages(c, case) for c, _ in kept]
            row["cited"] = [on_pages(src, case) for src in r.sources]
            row["evidence"] = {f"C{i}": c.content for i, (c, _) in enumerate(kept, start=1)}
        print(
            f"  {case['id']} {'ok  ' if row['ok'] else 'FAIL'} route={route} task={r.task} "
            f"status={r.evidence_status} calc={r.solution.status if r.solution else '-'}",
            flush=True,
        )

    if args.dump:
        Path(args.dump).write_text(json.dumps(rows, ensure_ascii=False, indent=1), "utf-8")
    print(f"\nModel: {model_name(settings)}, {len(cases)} cases, set sha256 {digest}\n")
    print("| Group | Expected behaviour |\n|---|---|")
    for group in dict.fromkeys(c["group"] for c in cases):
        print(f"| {group} | {share([x['ok'] for x in rows if x['case']['group'] == group])} |")
    print(f"| all | {share([x['ok'] for x in rows])} |")

    answered = [x for x in rows if "retrieval" in x]
    hit, recall, mrr = summarise([x["retrieval"] for x in answered])
    cited = [x["cited"] for x in answered if x["cited"]]
    sent = [x for x in answered if x["kept"]]
    lost = [x["case"]["id"] for x in sent if any(x["all_hits"]) and not any(x["kept"])]
    metrics = {
        "Routing accuracy": share([x["route_ok"] for x in rows if "route_ok" in x]),
        "Top-5 Hit Rate / Recall@5 / MRR": f"{hit:.0f}% / {recall:.0f}% / {mrr:.2f}",
        "Answers citing an expected page": share([any(c) for c in cited]),
        "Cited sources on expected pages": share([f for c in cited for f in c]),
        "Invented citation IDs removed": sum(
            x["trace"].get("citations_rejected", 0) for x in rows
        ),
        "Expected-page passages, all retrieved": share([f for x in sent for f in x["all_hits"]]),
        "Expected-page passages, sent to model": share([f for x in sent for f in x["kept"]]),
        "Cases where selection lost every expected passage": f"{len(lost)} {lost}",
        "Numerical accuracy (value and unit)": share(
            [x["ok"] for x in rows if x["case"]["expect"] == "solve"]
        ),
        "Request failure rate (exceptions)": f"{errors}/{requests}",
    }
    llm = [x["trace"] for x in rows if "llm_ms" in x["trace"]]
    for name in ("input_tokens", "output_tokens"):
        if values := [t[name] for t in llm if t.get(name) is not None]:
            metrics[f"{name} per LLM request (avg, n={len(values)})"] = round(
                statistics.mean(values)
            )
    for label, group in (("all cases", [x["trace"] for x in rows]), ("LLM cases", llm)):
        if values := [t["total_ms"] for t in group if "total_ms" in t]:
            metrics[f"p50 / p95 ms, {label}"] = (
                f"{percentile(values, 0.5)} / {percentile(values, 0.95)}"
            )
    print("\n| Metric | Result |\n|---|---|")
    for name, value in metrics.items():
        print(f"| {name} | {value} |")


if __name__ == "__main__":
    main()
