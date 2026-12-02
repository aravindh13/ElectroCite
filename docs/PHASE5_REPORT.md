# Phase 5 report: personalised learning engine

Status: all six capabilities are implemented and covered by automated tests. Two things are not
fully verified with the real model, because the Gemini free tier started rate limiting:
**mistake-based practice** (tested with a fake model only) and the **55-question regression run**
(incomplete). Generated content has not been reviewed by a person.

## 1. Existing architecture audit

| Question | Finding before Phase 5 |
|---|---|
| Persistent database | None. An answer cache and conversation topics lived in process memory. |
| Authentication or student identity | None. Only a per-chat `conversation_id`. |
| Retrieval reusable | Yes: `Retriever.search`, the evidence gate, evidence selection, `generate_json`. |
| Solver usable for generated exercises | Yes: deterministic, and it also parses a typed answer such as "2 mA". |
| Caching | The retrieval cache is safe to reuse. Generated study material is not cached, since it depends on the learner. |
| Frontend | One chat view, no router; KaTeX, Tailwind and lucide already present. |

## 2. Database and learner identity

- **SQLite** through the standard library, in `data/learning.db` (git-ignored, separate from the
  index). Foreign keys and WAL are on; related writes share one transaction.
- **Tables:** `learners`, `cards`, `reviews`, `quizzes`, `questions`, `attempts`, `marks`.
  Cards and questions store citation metadata, not passage text.
- **Identity (MVP):** the browser gets a random 128-bit token and sends it as `X-Learner-ID`.
  Only its SHA-256 is stored; no personal data.
- **This is not authentication.** Clearing browser storage loses progress, there is no sync
  between devices, and anyone with the token can read that learner's records.

## 3. New components

`backend/app/learning/`: `store.py`, `srs.py`, `generate.py`, `progress.py`, `schemas.py`,
`api.py`. `frontend/src/learning/`: the Learn screens. `backend/eval/learning.py`.

Generation is one pipeline for cards, quizzes and practice: retrieval, evidence gate, evidence
selection, one batched model call, validation per item, duplicate check, one save transaction.

## 4. Flashcards

Generate (topic, textbook or chapter), write by hand, edit, delete with confirmation, grouped by
textbook, chapter and section. Eight categories. Page numbers come from our metadata. An edited
generated card is labelled "edited by you". Exact duplicate fronts are blocked by a database
constraint; near-duplicates (80% shared words) are dropped.

## 5. Spaced repetition (FSRS)

The `fsrs` package (py-fsrs) with its default parameters. Each card stores its FSRS state and due
date; a review applies one rating and records the state before and after. A resent button press
is recognised and not counted twice. "Mastered" means FSRS review state with stability of at
least 21 days (our definition). Tested against the real scheduler: new, Again < Hard < Good <
Easy, lengthening intervals, lapse, persistence.

## 6. Quizzes

Multiple choice, true or false and numerical; difficulty, count (up to 10), textbook, chapter,
topic and an optional time limit.

- Answers, explanations and even the section name are withheld until submission.
- Multiple choice needs exactly four distinct options, one answer index, no "all of the above".
- **Numerical answer keys come from the solver**, never the model; an unsolvable question is
  dropped.
- Scoring is deterministic. Numerical answers are compared in SI units within 1%.
- A quiz is scored once; resubmitting returns the stored result. Late submissions are flagged.

Validation cannot prove that a distractor is really wrong or that an explanation is true.

## 7. Similar question generation

From a topic, an existing question (also via "Practise this topic" under a chat answer), or the
learner's mistakes. Short-answer, multiple-choice, true/false and numerical. Every item is
labelled as generated practice, not a textbook exercise. Textbook exercises are not extracted.

Difficulty for numerical items is derived from the laws needed; for other items it is the level
requested from the model and is not checked.

## 8. Progress

Computed from stored records on each request: cards (total, due, reviewed, mastered), quiz
attempts, average and best score, right and wrong answers, 30-day activity, per-section and
per-chapter accuracy. A section is "weak" below 60% and "strong" from 80%, only after 3 answers.
Improvement compares the last five answers with the five before.

## 9. Mistake-based practice

Chooses the weakest section from quiz records, retrieves fresh evidence for it, gives the model
up to five missed questions, and rejects repeats. Recommendations quote the records ("0 of 4
correct") and make no statement about the student. Improvement shows in section accuracy.

## 10. API endpoints

All under `/api/v1/learning`; all but the first need `X-Learner-ID`.

| Method and path | Purpose |
|---|---|
| `POST /learners` | New anonymous learner |
| `GET /catalog` | Textbooks, chapters, sections |
| `POST /flashcards/generate`, `POST /flashcards`, `GET /flashcards`, `GET /flashcards/due`, `PATCH` and `DELETE /flashcards/{id}` | Flashcards |
| `POST /reviews`, `GET /reviews/history` | FSRS reviews |
| `POST /quizzes/generate`, `GET /quizzes`, `GET /quizzes/{id}`, `POST /quizzes/{id}/submit`, `GET /quizzes/{id}/results` | Quizzes |
| `POST /practice/generate` | Similar questions and mistake practice |
| `GET /progress`, `GET /progress/topics`, `GET /recommendations` | Progress |

## 11. Frontend

A Chat / Learn switch in the header; Dashboard, Flashcards, Review, Quiz and Practice sections;
loading, empty and error states. No new frontend dependency.

## 12. Dependencies added

`fsrs>=6.3,<7` (MIT, pure Python). Scheduling algorithms should not be re-implemented by hand.

## 13. Test results

268 backend tests pass, including those that load the textbooks and models. Ruff is clean and
`npm run build` passes (with the existing chunk-size warning).

| Regression | Result |
|---|---|
| Retrieval hit rate, recall, MRR | identical to Phase 4.1 |
| Follow-up second turn (8) | 100% / 94% / 0.62, unchanged |
| Numerical classification / status / accuracy | 31/31, 28/28, 22/22 |
| Numerical explanations kept | 22/22 |
| 55-question set | **incomplete**: 40 of 62 model requests were rate limited. Only the 21 cases not blocked ran to a result besides t14: textbook problems 6/6, numerical 8/8, ambiguous 3/3, off-topic 4/4; t14 still refused |

The 15-question end-to-end run was not repeated.

**Browser checks (real model):** empty dashboard; generate, edit and delete cards; review with
"Good" and see the next date; take a 5-question quiz with answers hidden; dashboard update;
progress and results still there after restarting the server; "Practise this topic" prefill; a
solvable and a refused numerical question in chat; no horizontal overflow at 390 px. Not checked
in the browser: a successful practice generation (it hit the rate limit and showed the error),
a timed quiz and writing a card by hand.

### A serious bug found and fixed

The browser quiz showed numerical keys that were wrong yet marked verified. The cause was in the
**Phase 3 solver**, so chat answers were affected too:

| Question type | Before | Now |
|---|---|---|
| Series and parallel combined | treated as all parallel (or series); wrong number | `unsupported` |
| "current through the 20 Ω resistor" in a parallel pair | total current; wrong | asks to label the resistors |
| "voltage across / power in the 10 Ω resistor" (value repeated) | counted as an extra resistor; wrong | asks to label |
| Power in a labelled resistor R2 | total power; wrong | asks to label |

The earlier "numerical accuracy 22/22" was true for its cases but none covered these. The solver
now refuses what its equations do not describe, including some questions it could answer if
phrased with labels. The guard is rule-based: other wordings that describe a different circuit
may still slip through.

## 14. Quality evaluation

`python -m eval.learning`, `gemini-3.5-flash-lite`, 8 development topics. It ran before the two
small changes noted below.

| Request | Runs (failed) | Items accepted / asked | Rejected | Duplicates removed | On labelled pages |
|---|---|---|---|---|---|
| Flashcards | 8 (1) | 34/35 | 0 | 1 | 24/34 |
| Quiz | 8 (0) | 37/40 | 3 | 0 | 22/37 |
| Practice | 8 (2) | 14/18 | 4 | 0 | 9/14 |
| Same flashcard request again | 4 (0) | 19/20 | 0 | 1 | 10/19 |

- The three failed runs were model request errors.
- All 7 rejections were numerical questions the solver could not verify. 8 numerical questions
  were accepted; **all 8 keys are correct** on a hand check.
- Page labels come from the 15-question set and are not exhaustive.

**Content review** (by the assistant that built the system, not a person): 23 of the 77 accepted
non-numerical items against their passages. 20 were supported and usable. 3 were weak: one answer
added a definition its passage does not state, one asked about a particular worked example, one
was only loosely supported. All three came from answer appendices or problem lists.

**Changes after that run**, covered by unit tests but not re-measured with the model:
appendices, problem lists and review questions are no longer used as evidence; a total-resistance
question with an extra given voltage is no longer graded "hard".

## 15. Performance and tokens

| Generation | p50 / p95 | Avg input / output tokens |
|---|---|---|
| 5 flashcards | 4.9 / 6.5 s | 1862 / 415 |
| 5-question quiz | 3.2 / 5.5 s | 2037 / 678 |
| 3 practice questions | 2.6 / 3.8 s | 1909 / 382 |

One model call per request (one retry for an unusable reply). Scoring, scheduling and statistics
use no model. Latency of the non-generating endpoints was not measured.

## 16. Security

Every query is scoped to the learner; another learner's id returns 404. Parameterised SQL,
bounded request fields, answer keys absent from pre-submission responses, 6 generations per
minute per learner, logs with counts and timings only, no execution of model output.
Not covered: real authentication, a limit on creating learners, and encryption of the database.

## 17. Known limitations

- Anonymous per-browser identity (section 2).
- Generated prose, distractors and explanations are not verified for truth.
- Duplicate detection is word based; the same question reworded or revalued can pass.
- A topic can retrieve passages from a neighbouring section; progress is filed under the cited
  section, not the topic typed.
- Selecting a chapter without a topic samples random passages from it.
- The textbook filter looks only at the top 15 search results.
- Numerical exercises are limited to one series or parallel group and the Phase 3 categories.
- The rate limit and the free model tier make generation unreliable under load.
- `data/learning.db` has no migration step for future schema changes.

## 18. Recommendations for Phase 6

1. A person should review a sample of generated items and write a fresh evaluation set.
2. Re-run `eval.learning` and the 55-question set once the rate limit resets; try mistake
   practice in the browser.
3. Real accounts, with a way to move an anonymous record into one.
4. Proper circuit description (a netlist) before supporting combined networks.
5. A second check for multiple-choice items (is exactly one option correct?), measured first.
6. Extract the textbooks' own exercises and label them as such.
