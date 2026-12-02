# Phase 4.1 report: targeted reliability fixes

Five of the six Phase 4 weaknesses are fixed and tested. "Define Early voltage" is still refused,
and one of the two evidence-selection losses (t02) remains.

## 1. Root causes

| Failure | Root cause |
|---|---|
| "4.7 k ohm" rejected | The unit pattern needed the prefix touching the base unit; the stray `k` was then reported as an unknown unit. "kilohm" and "megohm" were not parsed either. |
| "overall resistance", "single resistance is equivalent to" | Not in the wordings for total resistance. They fell back to a plain "resistance", which added Ohm's law with two free values and produced a misleading `invalid_input`. |
| "Can you give an example?" | "you" counted as a topic word. |
| "Which one uses only two terminals?" | "which one" was not a reference, and "one" and "only" counted as topic words. |
| t02, b01 lost every expected-page passage | Every passage below the 0.4 gate was dropped. |
| t14 "Define Early voltage" refused | The reranker scores the right page (97) at 0.078. The best passage is a different page at 0.316, below the gate. |

## 2. Files modified

| File | Change |
|---|---|
| `app/solver.py` | Unit spellings, total-resistance wordings, failure statuses |
| `app/context.py` | Follow-up detection, evidence selection |
| `app/config.py`, `app/retrieval.py`, `app/answer.py` | Support floor for ranks 2–3 |
| `eval/run.py`, `eval/gate.json` (new) | `--calibrate` on development data |
| `eval/independent.py` | Uses the same evidence selection as the app |
| `tests/` | `test_solver.py`, `test_context.py`, `test_api.py`, `test_hybrid.py`, `test_ingest_real.py`, `conftest.py` |

No new dependency, no extra model call, no API or frontend change.

## 3. Fixes

- **Units:** one space or hyphen may separate a prefix from a spelled-out unit ("k ohm",
  "kilo-ohm"); "kilohm" and "megohm" parse. Symbols must stay attached, so `m` and `M` are not
  confused and "5 m wire" is still rejected.
- **Intent:** overall, net, total circuit and single (equivalent) resistance, and "resistance
  equivalent to", mean total resistance. A bare "resistance" with only resistor values now asks
  which one is wanted.
- **Statuses:** a missing value is `underdetermined`, not `invalid_input`. Unsupported,
  invalid unit, ambiguous, inconsistent and invalid input (zero or negative resistance) each keep
  their own status.
- **Follow-ups:** "which one", "that one", "the other/former/latter" are references; "you",
  "one", "only", "give" are not topic words. An example request with nothing before it gets a
  clarification. No model call is involved.
- **Evidence:** acceptance is unchanged (the best passage must reach the gate). Behind an accepted
  passage, ranks 2–3 are also kept from a score of 0.1. Lower ranks still need 0.4. Citation
  validation is unchanged.

## 4. Tests added

Every kΩ spelling; milli and mega forms; seven total-resistance wordings; one case per failure
status; the new follow-ups and unrelated new questions; the support floor (ranks, comparison,
never answering below the gate, citation validation); the retrieval scale of the floor; and a
textbook test that the Early-voltage page is retrieved in the top 5.

## 5. Test results

194 tests pass, including those that load the textbooks and models. Ruff is clean.
`npm run build` passes (with the existing chunk-size warning). Browser checks: "4.7 k ohm" solves
to 2 mA; "Can you give an example?" after a KVL question is shown as a follow-up.

## 6. Before and after

### Development evaluations

| Check | Phase 4 | Phase 4.1 |
|---|---|---|
| Retrieval hit rate, recall, MRR (15 questions) | Phase 2 table | identical |
| Follow-up second turn, Hit@5 / Recall@5 / MRR (8) | 100% / 94% / 0.62 | same |
| End to end: sufficient / expected page cited | 15/15, 15/15 | 15/15, 15/15 |
| Input / output tokens per answer | 1541 / 386 | 1579 / 418 |
| End to end total p50 / p95 | 4.7 / 6.9 s | 5.0 / 7.7 s |
| Numerical classification / status / accuracy | 31/31, 28/28, 22/22 | same |
| Numerical explanations kept | 21/22 | 21/22 |

Keeping supporting passages adds about 2% input tokens. Latency differences include model-service
variation (the service returned errors that day).

### The 55-question set (regression check only)

The set was inspected before these fixes, so this is **not** an independent measurement and says
nothing about unseen questions.

Both Phase 4.1 runs were disrupted by Gemini server errors (17 and 12 cases got no answer). The
errors hit different cases, so every case ran in at least one run, and no case passed in one run
and failed in the other. There is no single clean run.

| | Phase 4 | 4.1 run A | 4.1 run B |
|---|---|---|---|
| Cases behaving as expected | 50/55 | 37 of 38 that ran | 42 of 43 that ran |
| Routing accuracy | 49/51 | 34/34 | 39/39 |
| Numerical accuracy | 7/10 | 10/10 | 10/10 |
| Answers citing an expected page | 30/32 | 15/16 | 21/21 |
| Cited sources on expected pages | 55/84 (65%) | 27/42 (64%) | 38/57 (67%) |
| Sent passages on expected pages | 65/120 (54%) | 31/57 (54%) | 47/87 (54%) |
| Input / output tokens | 1350 / 305 | 1249 / 286 | 1409 / 301 |
| Invented citation IDs | 0 | 0 | 0 |

Combined across both runs: **54/55**; the one failure is t14. Answer faithfulness was not
reviewed again.

## 7. Retrieval and evidence-threshold measurements

`python -m eval.run --calibrate`, development data only: 42 on-topic questions (the 15-question
set, the 8 follow-ups and 19 in `eval/gate.json`) and 21 off-topic ones.

| Gate | False refusals | False acceptances |
|---|---|---|
| 0.10 to 0.25 | 0/42 | 1/21 |
| 0.30 to 0.50 | 0/42 | 0/21 |

The lowest on-topic best score was 0.535 and the highest off-topic one 0.294 (a baking question).
Every gate from 0.30 to 0.50 behaves the same on this data, so **0.4 is kept**. The 55-question set
was not used to choose it. Reranker scores order passages; they are not probabilities.

| Support floor (ranks 2–3) | Expected-page passages kept | Other passages kept |
|---|---|---|
| 0.10 to 0.15 | 15/15 | 31/31 |
| 0.20 to 0.30 | 15/15 | 30/31 |
| 0.40 (previous behaviour) | 15/15 | 28/31 |

The development data shows **no measured gain** from the lower floor: no expected-page passage at
ranks 2–3 scored under 0.4 there. 0.1 was chosen as just above the usual off-topic noise (at most
0.093 apart from the baking question). One development question was mislabelled at first
("electron mobility" is not in either book) and was moved to the off-topic list.

On the two Phase 4 losses, inspected after the choice:

| Case | Expected-page passages | Result |
|---|---|---|
| b01 "What does KVL state?" | rank 2, score 0.337 | now kept |
| t02 charge, current and voltage | ranks 4 and 5, scores 0.311 and 0.256 | still dropped |
| t14 Early voltage | rank 2, score 0.078 (best passage 0.316, wrong page) | still refused |

## 8. Remaining limitations

- t14: the reranker ranks the right page poorly. A lower gate would accept an unrelated best
  passage, so a threshold change would not fix it.
- t02: relevant passages at ranks 4–5 below the gate are still dropped.
- A follow-up asking for an example is detected, but in the browser check the answer restated the
  law instead of giving a worked example.
- The development gate set was written by the assistant that built the system, and its on-topic
  and off-topic scores are far apart, so it cannot place the gate precisely.
- "kilohm"-style words rely on two special prefixes, not a units dictionary.
- Only the eight Phase 3 numerical categories.

## 9. Recommendations for Phase 5 and later

1. Have a person write a fresh evaluation set and review answers against their sources.
2. For t14-type misses, try query expansion or a different reranker, measured on development data.
3. Add a task instruction for example requests and check it on development questions.
4. Collect real near-miss questions to calibrate the gate where it matters.
