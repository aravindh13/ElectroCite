# Phase 4 engineering report: context and harness engineering

Status: implemented and tested. Two completion criteria are only partly met (see section 15):
follow-up routing and evidence preservation both have measured misses.

## 1. Existing architecture audit

Phases 1–3 provided page extraction and section-aware chunking, hybrid retrieval (BGE-M3 + FAISS,
BM25, RRF, reranker, evidence gate), citation validation from our own metadata, a SymPy + Pint
solver with a number guard, spelling correction, an answer cache and a React UI.

## 2. Problems identified

- `conversation_id` was returned but never used, so follow-up questions were answered blind.
- Every question type received the same context shape.
- A mixed question could let the model compute its own number next to the solver's.
- Orchestration lived in `main.py`.
- All model failures looked the same; a search failure was an unshaped 500.
- No request ID or error category; missing token counts were logged as 0; the spelling log
  contained the question text.
- A retry after a model failure repeated the whole retrieval (about 2.7 s on CPU).

## 3. Components reused

`Retriever.search`, `validate` / `make_source`, `solver` and `numerical`, `spell.correct`,
`classify`, `generate_json`, and the answer cache (generalised into a small LRU).

## 4. New components

`app/context.py`, `app/pipeline.py`, and the evaluations `eval/conversations.json`,
`eval/independent.json` and `eval/independent.py`.

## 5. Context engineering

- Rule-based task type: definition, explanation, comparison, formula, numerical, mixed.
- Labelled prompt sections: question, conversation context (previous student question only, marked
  as not evidence), textbook evidence, verified calculation, task instruction.
- Passages below the evidence gate are dropped; definitions and formulas use at most 3.
- Only whitespace is compressed. Earlier assistant answers are never sent to the model.
- Follow-ups are resolved by rules against the previous topic question, with fresh retrieval.

## 6. Harness engineering

Central pipeline; Pydantic contracts with additive fields (`request_id`, `task`, `follow_up_of`);
central citation and section-number validation; at most one regeneration; a final check that never
changes a solver result; ambiguous questions get a clarification without a model call.

## 7. Workflow

```
request -> spelling -> follow-up resolution -> classify + task type
  ambiguous            -> clarification (no retrieval, no model)
  conceptual / formula -> cache -> retrieval -> selection -> prompt -> model -> validation
  numerical            -> solver -> formula passages -> checked explanation
  mixed                -> both; the model is told not to calculate
-> finalize -> trace line
```

Native Python; no agent framework.

## 8. Error handling

| Situation | What the client sees |
|---|---|
| No evidence | `evidence_status: insufficient` |
| Model not configured, rate limited, timeout, unavailable | 502 with the kind |
| Invalid input | 422 |
| Unsupported or unsolvable numerical | `solution.status` |
| Search failure | 503 |
| Internal error | 500 with `request_id` |

Retries are bounded: 2 attempts per model call and at most 1 regeneration.

## 9. Observability

One `trace {json}` line per request: request ID, endpoint, route, task, follow-up, cache, stage
latencies, context size, tokens (`null` if not reported), citations kept and rejected,
regeneration, evidence and calculation status, error category. Question text, answers and keys
are not logged.

## 10. Token optimisation

On the 15-question set, average input tokens fell from 1835 to 1541 (about 16%) and context
passages from 5.0 to 4.1. Output tokens rose from 299 to 386 (another baseline run gave 321), so
no overall token saving is claimed. The model was not changed.

## 11. Files

| Change | Files |
|---|---|
| Created | `app/context.py`, `app/pipeline.py`, `eval/conversations.json`, `eval/independent.json`, `eval/independent.py`, `tests/test_context.py`, this report |
| Modified (backend) | `main.py`, `answer.py`, `numerical.py`, `llm.py`, `retrieval.py`, `schemas.py`, `eval/run.py`, `tests/conftest.py`, `tests/test_api.py`, `tests/test_hybrid.py`, `tests/test_citations.py` |
| Modified (other) | `frontend/src/api.ts`, `types.ts`, `components/AnswerMessage.tsx`, `README.md` |

## 12. Dependencies added

None.

## 13. Test results

145 backend tests pass, including those that load the textbooks and models. Ruff is clean.
`npm run build` passes (with the existing chunk-size warning). Browser checks passed: follow-up,
clarification, numerical card, misspelled question, backend-down error and Retry.

## 14. Regression results

| Check | Before | After |
|---|---|---|
| Retrieval hit rate, recall, MRR (15 questions) | README Phase 2 table | identical |
| Evidence status sufficient | 15/15 | 15/15 (one of two runs: 14/15) |
| Expected page cited | 15/15 | 15/15 |
| Numerical classification / status / accuracy | 31/31, 28/28, 22/22 | same |
| Explanations kept | 21/22 | 21/22 |
| Follow-up second turn, Hit@5 / Recall@5 / MRR (8 cases) | 0% / 0% / 0.00 | 100% / 94% / 0.62 |

The follow-up set was written after the rule was designed.

## 15. Independent evaluation

`python -m eval.independent` runs 55 cases (`eval/independent.json`, sha256 `367376339572`)
through the whole pipeline with `gemini-3.5-flash-lite`. The set was fixed before its first run,
and **no code was changed in response to the results below**.

How independent it is: 17 review questions and 6 problems are copied from the textbooks'
exercises. The other 32 cases, and all expected page labels, were written by the assistant that
built the system, so they are separate from the development sets but not independent of its
author. There is no pre-Phase-4 run of this set.

| Group | Behaved as expected |
|---|---|
| Textbook review questions | 16/17 |
| Textbook problems (2 solvable, 4 to refuse) | 6/6 |
| Numerical, new wording | 5/8 |
| Misspelled | 4/4 |
| Abbreviations | 3/3 |
| Multi-concept | 3/3 |
| Follow-ups | 5/6 |
| Topic switch | 1/1 |
| Ambiguous | 3/3 |
| Off-topic | 4/4 |
| **All** | **50/55 (91%)** |

"Behaved as expected" means: answered with sources, refused, asked for clarification, or solved
to the right value and unit. It does not grade the wording of an answer.

| Metric | Result |
|---|---|
| Routing accuracy | 49/51 (96%) |
| Top-5 Hit Rate / Recall@5 / MRR | 97% / 60% / 0.70 |
| Answers citing an expected page | 30/32 (94%) |
| Cited sources on expected pages | 55/84 (65%) |
| Invented citation IDs | 0 |
| Context relevance: all retrieved passages on expected pages | 80/160 (50%) |
| Context relevance: passages sent to the model | 65/120 (54%) |
| Cases where selection dropped every expected-page passage | 2 (t02, b01) |
| Numerical accuracy, value and unit | 7/10 |
| Request failure rate (unhandled exceptions) | 0/62 |
| Input / output tokens per model request (38) | 1350 / 305 |
| p50 / p95 total, all cases | 4.3 s / 8.0 s |
| p50 / p95 total, cases that called the model | 4.7 s / 8.5 s |

Page labels are not exhaustive, so recall and the page-based shares are indicative. One numerical
explanation call failed with a network error; the verified result was still returned.

### Answer faithfulness

Every second answered case (16 answers) was compared with the full text of its cited passages.
The reviewer was the same assistant that built the system, not a person or a separate judge.

- 14 answers: claims supported by the cited passages.
- 2 answers with a small unsupported addition: t11 (a third-approximation equation, flagged by the
  answer itself as implied) and b01 (a justification of KVL not in the passage).
- 0 contradictions or invented citations found.
- Quality issues: s03 and m02 add a Zener regulator equation the question did not need; f04 has a
  malformed LaTeX delimiter and a thin explanation of how to find the Q point.

### Failures

| Case | What happened | Cause |
|---|---|---|
| t14 "Define Early voltage…" | Refused, although the right page was retrieved at rank 2 | Best reranker score below the 0.4 gate |
| v01 "A 4.7 k ohm resistor…" | `invalid_units` | A space between `k` and `ohm` is not parsed |
| v03 "…what is the overall resistance?" | `invalid_input`, with a misleading message | "overall resistance" is not recognised as the unknown ("total resistance" works) |
| v04 "What single resistance is equivalent to…" | Same | Same, for this phrasing |
| f02 "Can you give an example?" | Not treated as a follow-up; refused | "you" counts as a topic word |
| f05 "Which one uses only two terminals?" (routing only) | Not treated as a follow-up; answered correctly anyway | Rule does not cover "which one" |

No failed case returned a wrong number. Refusal messages for p04 (efficiency) and p05
(resistivity) were also imprecise, although refusing was correct.

## 16. Latency and tokens, before and after (15 questions)

| Metric | Before | After |
|---|---|---|
| Retrieval p50 | 2681 ms | 2830 ms |
| Model p50 / p95 | 1896 / 4196 ms | 2095 / 3921 ms |
| Total avg / p50 / p95 | 5082 / 4823 / 7548 ms | 4992 / 4735 / 6866 ms |
| Input / output tokens | 1835 / 299 | 1541 / 386 |

These differences in latency are within run-to-run variation; no speed improvement is claimed.

## 17. Remaining limitations

- The failures in section 15.
- Dropping below-gate passages can remove relevant evidence (2 of 32 answered cases).
- Conversation memory is one previous topic, held in one process, lost on restart.
- No numerical follow-ups. Only the 8 Phase 3 numerical categories.
- Faithfulness has not been reviewed by a person or an independent judge.
- `eval/independent.json` quotes textbook exercise questions; check the books' licence before
  publishing the repository.

## 18. Recommended next steps (not implemented)

1. Fix the small parsing gaps: `k ohm`, "overall / equivalent to" phrasing, "you" in the
   follow-up word list. Re-running this set afterwards is a regression check, no longer a held-out
   one, so collect new questions for the next measurement.
2. Keep at least the top 3 passages regardless of score, and measure tokens and citations again.
3. Tune the evidence gate on development data to reduce false refusals such as t14.
4. Have a person write questions and review faithfulness.
5. For Phase 5: persistent conversation state, numerical follow-ups, more circuit categories.
