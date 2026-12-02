# Electronics Book Assistant (Phase 4: Context and harness engineering)

Ask questions about James M. Fiore's *DC Electrical Circuit Analysis* and *Semiconductor
Devices*, and get answers grounded in the textbooks, with citations to the section and the
original PDF page.

## Architecture

```
Offline (per document, only when its PDF or registry entry changes)
  sources.json -> extract.py -> clean.py -> chunk.py -> data/processed/docs/<document_id>/
  enabled documents -> BGE-M3 (content-hash cache) -> FAISS index + manifest (index_version)

Online
  React UI -> POST /api/v1/chat -> pipeline.py (see Phase 4) -> answer cache (hit: return)
           -> retrieval.py:  BGE-M3 + FAISS top 30 | BM25 top 30   (run concurrently)
                             -> RRF (k=60) -> de-duplicate -> 15 candidates
                             -> cross-encoder reranker (bge-reranker-base) -> best 5
           -> evidence gate (reranker score) -> context.py prompt -> llm.py (Gemini | OpenAI)
           -> answer.py citation validation -> structured response -> UI
```

| Path | Role |
|---|---|
| `backend/app/ingest/` | Page extraction, cleaning, section-aware chunking, index build |
| `sources.json` | Document registry: id, title, author, filename, type, enabled, index_version |
| `backend/app/registry.py` | Registry validation (unique ids and filenames) and document fingerprints |
| `backend/app/retrieval.py` | BGE-M3 + FAISS, BM25, RRF, reranker, de-duplication, staleness check |
| `backend/eval/` | Evaluation questions (dev/test splits) and the benchmark script |
| `backend/app/llm.py` | The only vendor-specific code |
| `backend/app/answer.py` | System prompt, citation validation, one controlled regeneration, fallback |
| `backend/app/context.py` | Task type, follow-up resolution, evidence selection, sectioned prompt |
| `backend/app/pipeline.py` | The request harness: spelling, follow-up, routing, cache, finalize, trace |
| `backend/app/schemas.py` | API contract (mirrored in `frontend/src/types.ts`) |
| `backend/app/learning/` | Phase 5: practice, flashcards, FSRS review, quizzes, progress |
| `frontend/src/` | React + TypeScript + Tailwind interface |

## Setup

Requirements: Python 3.11+, Node 20+, about 3 GB of disk for the embedding model.

1. Put the textbook PDFs in `EDIO_SVCE_Challenge_Complete/` (or set `SOURCE_DIR`). They are
   git-ignored and must never be committed.
2. Backend:
   ```powershell
   cd backend
   python -m venv .venv; .\.venv\Scripts\Activate.ps1
   pip install -e ".[dev]"
   ```
3. Copy `.env.example` to `.env` in the repository root and add `GEMINI_API_KEY`
   (or set `LLM_PROVIDER=openai` and `OPENAI_API_KEY`, or `LLM_PROVIDER=anthropic` and
   `ANTHROPIC_API_KEY`, with `ANTHROPIC_MODEL` defaulting to `claude-haiku-5-5`).
4. Build the index (the first run downloads BGE-M3 and the reranker):
   ```powershell
   python -m app.ingest.build                   # ingest new or changed documents
   python -m app.ingest.build --document ID     # re-ingest one document
   python -m app.ingest.build --force           # re-ingest every enabled document
   ```
   Embeddings are cached by content, so a rebuild only embeds new or changed text.
   On a CPU-only machine the first build is slow; a CUDA build of PyTorch speeds it up.
5. Run the backend (from `backend/`): `uvicorn app.main:app --reload`
6. Run the frontend:
   ```powershell
   cd frontend
   npm install
   npm run dev      # http://localhost:5173
   ```

## Adding a textbook

1. Put the PDF in `SOURCE_DIR` (never in git).
2. Add an entry to `sources.json`: a unique lowercase `document_id`, `title`, `author`,
   `filename`, `document_type` (`textbook`, `reference`, `lecture_notes`, `lab_manual`),
   `enabled: true` and `index_version: "1"`.
3. Run `python -m app.ingest.build`. Only the new document is extracted and embedded.

The build rejects duplicate ids, duplicate filenames and the same PDF registered twice.
Changing a PDF, its registry entry or bumping `index_version` re-ingests that document only.
Setting `enabled: false` removes it from the index without deleting its processed data.
Each document is written to a temporary folder first, and the index and manifest are only
replaced after every document succeeds, so a corrupt PDF leaves the existing knowledge base
working and the build reports which document failed.

## API

`POST /api/v1/chat` with `{"question": "Explain Ohm's law", "conversation_id": null}` returns
`answer`, `sources[]` (`id`, `document`, `chapter`, `section`, `page`, `page_end`, `excerpt`,
`score`), `evidence_status` (`sufficient`, `partial`, `insufficient`) and `conversation_id`.
Phase 4 adds optional `request_id`, `task` and `follow_up_of`; send the returned
`conversation_id` back to ask follow-ups.

`GET /api/v1/health` reports whether the index is built and current, and whether an API key is set.

Errors: `422` invalid question, `502` LLM provider failure or missing key (the message says
which: not configured, rate limited, timeout, unavailable), `503` index not built or textbook
search failed, `500` internal error (`{"detail", "request_id"}`). Every response carries an
`X-Request-ID` header; the UI appends it to error messages as `(ref ...)`.

## How citations are kept honest

- The model receives chunks labelled `C1..Cn` and may only reference those IDs.
- Unknown IDs are removed and logged. An answer with no valid citation is replaced by the fallback.
- Document, chapter, section and page come from the ingestion metadata, never from model output.
- A page number written in the answer text that is not part of the retrieved evidence is removed.
- If the best reranker score is below `MIN_RERANK_SCORE` (or cosine below `MIN_SCORE` in
  `vector` mode), the LLM is not called at all. Reranker scores measure relevance, not
  correctness, and are used only for this gate.

This checks that citations point at real retrieved passages. It does not prove that every
sentence of an answer is supported by the cited passage, so verify important facts on the page shown.

## Evaluation

`backend/eval/questions.json` holds 15 questions over both textbooks: definitions, formulas,
conceptual questions, comparisons, abbreviations (`VCE(sat)`, `hFE`, `VGS(th)`), a part
number (`2N3904`) and specific facts. Every expected page was checked against the PDF text.
5 questions (`dev`) were used for tuning; the other 10 (`test`) are held out.

```powershell
cd backend
python -m eval.run          # retrieval quality and latency per mode
python -m eval.run --e2e    # full answers through the LLM: stage latency and tokens
python -m eval.run --followups   # follow-up retrieval, with and without context
```

Retrieval, top 5 passages (CPU, BGE-M3 + bge-reranker-base). Latency is retrieval only.

| System | Split | Top-5 Hit Rate | Recall@5 | MRR | p50 ms | p95 ms |
|---|---|---|---|---|---|---|
| Phase 1: vector only | dev (5) | 80% | 70% | 0.80 | 72 | 79 |
| Phase 1: vector only | test (10) | 90% | 90% | 0.59 | 72 | 81 |
| vector + BM25, RRF | dev (5) | 100% | 80% | 0.90 | 73 | 78 |
| vector + BM25, RRF | test (10) | 100% | 95% | 0.80 | 77 | 89 |
| vector + BM25, RRF + reranker | dev (5) | 100% | 80% | 0.77 | 2690 | 2787 |
| vector + BM25, RRF + reranker | test (10) | 100% | 100% | 0.78 | 2628 | 2793 |

What this shows, on a small set (one question is 10 points of hit rate):

- Hybrid retrieval fixed both vector-only misses: `VCE(sat)` (exact notation, found by BM25)
  and the silicon barrier potential (q11).
- RRF without the reranker is about as good as with it here, and 2.5 s faster on CPU. The
  reranker raised held-out recall to 100% but did not improve MRR. Its clearest benefit is the
  evidence gate: on 10 off-topic questions its best score was at most 0.29, against at least
  0.49 for on-topic ones, while cosine similarity let "How do I bake a chocolate cake?" (0.62)
  through the old 0.45 gate. Set `RETRIEVAL_MODE=hybrid_norerank` for speed, at the cost of
  that gate (the LLM's own `insufficient` judgment remains).
End to end, all 15 questions, `gemini-3.5-flash-lite`, models warmed up, answer cache off:

| Stage | Phase 1 avg / p50 / p95 ms | Phase 2 (hybrid + reranker) avg / p50 / p95 ms |
|---|---|---|
| retrieval | 74 / 75 / 83 | 2407 / 2571 / 2698 (reranker 2330 / 2493 / 2627) |
| LLM + validation | 3012 / 2077 / 7405 | 2282 / 2247 / 3813 |
| total | 3086 / 2148 / 7472 | 4690 / 4433 / 6511 |

Tokens per call: Phase 1 avg 1988 in / 319 out, Phase 2 avg 1835 in / 350 out. Phase 1
returned the fallback for 1 of 15 questions (malformed JSON from LaTeX backslashes, now
repaired); Phase 2 answered all 15 with validated citations. The LLM stage varies with Gemini
load between runs. A repeated question is served from the answer cache without retrieval or an
LLM call; the cache key includes the index version, retrieval settings, prompt version and model.

- Decisions made after looking at results, disclosed: the tokenizer was changed to keep
  notation such as `VCE(sat)` whole after a dev miss; the expected pages for q04 gained p.106,
  which explains VCE(sat), after inspecting that miss (the original label was incomplete);
  `RERANK_MAX_LENGTH=256` was tried (2x faster) and reverted to 512 because it cut off the
  q11 evidence on the held-out split.

## Phase 3: Numerical problem solving

The LLM explains, SymPy calculates, Pint checks units, retrieval cites the formula. A number shown
to the student never comes from the LLM.

```
question -> spelling correction (textbook vocabulary, no LLM) -> rule classifier (no LLM)
  conceptual / formula -> the Phase 2 RAG pipeline, unchanged
  numerical            -> solver.py: regex + Pint quantities -> SymPy equations -> solve
                          -> verify (residuals, Pint dimensions, electrical sanity)
                       -> numerical.py: formula passages from fixed sections (cached per index)
                          -> one LLM call words the explanation; any number not in the
                             calculation, or an invalid citation, discards it
  mixed                -> RAG answer for the concept + the solver for the numbers
  unsupported          -> a clear refusal, no calculation, no LLM call
```

**Supported (implemented and tested):** Ohm's law, power, series and parallel resistance,
voltage divider, current divider, KCL, KVL. Formulas are cited from DC Electrical Circuit
Analysis sections 2.5, 3.4, 3.5, 3.6, 3.7, 4.3, 4.4 and 4.5. Everything else (capacitors,
inductors, AC, diodes, transistors...) is refused as unsupported.

**Spelling:** words the textbooks never use are replaced only when one textbook word is clearly
closest (`difrence betwenn AC nad DC man` -> `difference between AC and DC`). Abbreviations and
part numbers (AC, VCE, hFE, 2N3904) and British spellings are left alone; doubtful words are kept
and offered as "did you mean". The UI shows "Showing results for: ..." when a question changed.
All 46 evaluation questions pass through unchanged.

`POST /api/v1/solve` with `{"question": "Calculate the current through a 10 ohm resistor connected to a 20V supply."}`
returns a `Solution`: `status` (`success`, `needs_clarification`, `unsupported`, `invalid_units`,
`invalid_input`, `underdetermined`, `inconsistent`), `message`, `problem_type`, `given_values`,
`unknown_variable`, `equations`, `steps`, `calculation` (`result` in SI, `unit`, `display`
e.g. `2 A`), `validation` (`mathematical`, `units`, `electrical`), `sources` and `explanation`.
`/chat` returns the same object in `solution` for numerical and mixed questions, plus
`interpreted_question` when spelling was corrected. The UI shows it as sections A-E (problem,
formula, calculation, result with validation badges, sources).

### Numerical evaluation

`python -m eval.run --numeric` runs the 31 cases in `eval/numerical.json` (21 solvable problems
including textbook Examples 3.5 and 3.6, 1 mixed question, 6 that must be refused or questioned,
3 routing-only), with gemini-3.5-flash-lite and a 5 s pause between LLM calls:

| Metric | Result |
|---|---|
| Query classification | 31/31 |
| Expected status (including refusals) | 28/28 |
| Numerical accuracy (rel tol 1e-3) | 22/22 |
| Unit accuracy | 22/22 |
| Formula category | 22/22 |
| Citation from the expected page | 22/22 |
| Explanations kept (citations + number guard) | 21/22 |

| Stage | avg ms | p50 ms | p95 ms |
|---|---|---|---|
| solve (SymPy + Pint) | 14 | 8 | 42 |
| formula retrieval (first use per category, then cached) | 1001 | 0 | 2816 |
| LLM explanation | 1316 | 1090 | 2072 |
| total | 1834 | 1230 | 4862 |

Tokens per explanation: input avg 1249, output avg 178. The one discarded explanation (n11) fell
back to the deterministic steps; the answer was unaffected. These cases were written alongside
the solver, so they show that it works as designed, not how it generalises to unseen phrasing.

### Phase 3 limitations

Phase 5 testing found that questions combining series and parallel resistors, or asking about
one resistor by its value, returned wrong numbers marked verified. The solver now refuses the
first and asks for labels (R1, R2) in the second.

- Only the 8 categories above. Extraction is regex-based, with no LLM fallback: phrasing must name
  the topology (`in series`, `in parallel`), the divider output (`across R2`), and KCL/KVL
  direction words (`enter`/`leave`, `source`/`drop`). Otherwise the solver asks for
  clarification rather than guessing.
- One unknown per question, resistive DC circuits only; no circuit diagrams or netlists.
- For mixed questions the concept text comes from the LLM via RAG; only the numbers are
  guaranteed by the solver.
- The number guard is strict, so a correct explanation that restates a number in another form
  (e.g. 0.005 vs 5 mA) is discarded and the plain steps are shown.

## Phase 4: Context and harness engineering

```
request (request_id) -> spelling correction -> follow-up resolution (previous topic question)
  -> rule classifier + task type
       ambiguous ("explain it", nothing before) -> ask what is meant (no retrieval, no LLM)
  -> answer cache -> route:
       conceptual / formula -> retrieval -> evidence selection -> sectioned prompt -> LLM
                               -> citation validation (at most one regeneration)
       numerical            -> solver.py -> formula passages -> checked explanation
       mixed                -> both; the LLM is told not to calculate
  -> finalize (citations resolve, status matches the evidence) -> one trace log line
```

**Audit before the change.** Retrieval, citation validation, the solver, spelling correction and
the answer cache were reused. The gaps were: `conversation_id` was ignored, so follow-ups were
answered blind; every question got the same context; orchestration lived in `main.py`; every LLM
failure looked the same; a search failure was an unshaped 500; and logs had no request ID and
contained the question text in the spelling message.

**Context.** The task type (definition, explanation, comparison, formula, numerical, mixed) is
chosen by rules. The prompt has labelled sections: student question, conversation context (the
previous *student* question only, marked as not evidence), textbook evidence, verified
calculation, and a one-line task instruction. The best passage must pass the evidence gate (0.4);
behind it, ranks 2-3 are kept from 0.1 and lower ranks need the gate. Definitions and formulas
use at most 3. Only whitespace is compressed; no passage text is
summarised or cut. Earlier assistant answers are never sent to the model.

**Follow-ups.** A question is a follow-up if it starts with "and / also / what about", has no
topic word of its own, or says "it / this / they" with at most two topic words. The previous
topic question is then prefixed to the retrieval query, and retrieval runs again. Send back the
returned `conversation_id`; "New chat" starts a new one.

**Harness.** Citations are validated centrally. Section numbers in the text must belong to a
retrieved passage, like page numbers. An unparseable reply, or one with no valid citation, is
regenerated once; a deliberate "insufficient" is not. LLM wording never replaces a solver
result.

**Caching.** In memory: answers (256 entries; keyed by task, standalone question, index version,
retrieval settings, prompt versions and model), retrieval results (256, per loaded index) and the
previous topic per conversation (512). A rebuilt index is loaded by restarting the backend, which
also empties them. Insufficient answers are not cached. The model is unchanged.

**Observability.** Each request logs one `trace {json}` line: request ID, endpoint, route, task,
follow-up, cache hit or miss, stage latencies, passages and context size, token counts (`null`
when the provider does not report them), citations kept and rejected, regeneration, evidence
and calculation status, and error category. Question text, answers and keys are not logged.

### Phase 4 evaluation

The same 15 questions as Phase 2, run before and after the change on the same machine:

| Metric | Before | After |
|---|---|---|
| Evidence status sufficient | 15/15 | 15/15 |
| Expected page cited | 15/15 | 15/15 |
| Context passages per question (avg) | 5.0 | 4.1 |
| Input tokens per call (avg) | 1835 | 1541 |
| Output tokens per call (avg) | 299 | 386 |
| LLM p50 / p95 ms | 1896 / 4196 | 2095 / 3921 |
| Total p50 / p95 ms | 4823 / 7548 | 4735 / 6866 |

Input tokens fell about 16%. Output tokens rose (an earlier baseline run gave 321), so no overall
token saving is claimed. The latency differences are within run-to-run variation. One of the two
runs after the change rated q15 `partial` (14/15 sufficient); all its passages are above the gate,
so evidence selection had removed none.

Retrieval hit rate, recall and MRR are identical to the Phase 2 table above.

`python -m eval.run --numeric`, compared with the Phase 3 figures below: classification, status,
accuracy, units, category and citations are unchanged, and explanations kept are 21/22 as before
(p50 / p95 total 1569 / 4881 ms; 1264 tokens in, 196 out). A first run after the change kept only
18/22, because the model cited section numbers that the number guard rejected; section numbers are
now verified against the retrieved passages instead.

`python -m eval.run --followups` measures retrieval for the second turn of the 8 conversations in
`eval/conversations.json` (no LLM). All 8 were detected as follow-ups:

| Second turn | Top-5 Hit Rate | Recall@5 | MRR |
|---|---|---|---|
| without resolution | 0% | 0% | 0.00 |
| with resolution | 100% | 94% | 0.62 |

This set is small and was written after the rule was designed, so it shows the mechanism works,
not how often real follow-ups are recognised.

`python -m eval.independent` runs 55 further cases, 23 of them copied from the textbooks'
exercises, through the whole pipeline: 50/55 behaved as expected, routing 49/51, Top-5 Hit Rate
97%, numerical 7/10, no unhandled errors. The failures, the faithfulness review and the caveats
are in [docs/PHASE4_REPORT.md](docs/PHASE4_REPORT.md).

Phase 4.1 then fixed unit spellings, total-resistance wording, two follow-up forms and part of the
evidence selection. As a regression check only (the set had been inspected, and Gemini errors
split it across two runs), 54/55 now behave as expected:
[docs/PHASE4_1_REPORT.md](docs/PHASE4_1_REPORT.md).

### Phase 4 limitations

- The previous topic is held in the backend process: it is lost on restart and is not shared
  between multiple workers.
- Only the previous topic question is used, not earlier answers or older topics.
- Follow-up detection is rule-based; unusual phrasing is treated as a new question.
- Numerical follow-ups ("what if V is 40 V?") are not supported.

## Phase 5: Personalised learning

The **Learn** tab offers flashcards with FSRS spaced repetition, quizzes (multiple choice, true or
false, numerical), practice questions, a progress dashboard and practice from your own mistakes.
Material is written from retrieved textbook passages, validated item by item and cited; numerical
answer keys come from the solver. It is labelled generated practice, and its wording is not
verified for truth.

Records are kept in `data/learning.db` (SQLite). There are no accounts: the browser holds an
anonymous token (`X-Learner-ID`), so clearing browser storage loses progress. Run
`pip install -e ".[dev]"` in `backend` again to get the added dependency (`fsrs`). API under `/api/v1/learning`.
`python -m eval.learning` measures generation with the real model. Results and limits:
[docs/PHASE5_REPORT.md](docs/PHASE5_REPORT.md).

## Phase 6: Components, datasheets, English/Tamil and a local model

- Component questions ("Explain 2N3904", "Explain a Zener diode") return a card: each field is
  cited or marked unavailable, and a figure is shown only if it is found, with its unit, in the
  cited passage.
- Ten manufacturer datasheets are registered in `sources.json`. The PDFs are not in this
  repository: download each from its `source_url` into `<SOURCE_DIR>/datasheets/`, then run
  `python -m app.ingest.build`.
- Answers in English, Tamil or both (selector beside the question box, or "in Tamil").
- A local model through LM Studio. Start LM Studio's server, load a model, then set in `.env`:

  ```env
  LLM_PROVIDER=lmstudio
  LMSTUDIO_BASE_URL=http://localhost:1234/v1
  LMSTUDIO_API_KEY=lm-studio
  LMSTUDIO_MODEL=qwen/qwen2.5-coder-14b
  ```

  To go back to Gemini set `LLM_PROVIDER=gemini`. Restart the backend after either change.

Phase 6 is not complete: real answers from the local model are not yet verified. Measurements,
limitations and remaining work: [docs/FUTURE_PLAN.md](docs/FUTURE_PLAN.md).

## Uploading documents

The **Documents** page adds a PDF (up to 100 MB, with selectable text) to the index and removes
uploaded ones. Files stay in `<SOURCE_DIR>/uploads/`, which is git-ignored. Indexing a large book
can take many minutes and cannot yet be cancelled from the page.

## Tests

```powershell
cd backend
pytest -m "not slow"   # fast, no model or network (includes every numerical.json case)
pytest                 # includes the real textbooks, BGE-M3 and the reranker
ruff check .
cd ..\frontend; npm run build
```

## Known limitations

- Equations are linearised by PDF text extraction (fractions and subscripts can read oddly).
  The excerpt and page number let you check the original.
- Text inside figures and equation images is not extracted. The build lists pages with little or
  no extractable text.
- `page` is the first PDF page of a chunk; chunks that cross a page break show a page range.
- Follow-ups are resolved against the previous topic question only (see Phase 4 limitations).
- `npm audit` reports a low-severity KaTeX advisory through `rehype-katex`; the `trust` option
  it concerns is left off.
- If Gemini returns "503 high demand" or answers take minutes, set `GEMINI_MODEL=gemini-3.5-flash-lite`
  in `.env` and restart the backend.
- `parse_json` repairs LaTeX backslashes the model forgets to escape, but `\n` (always) and
  `\t`, `\b`, `\f`, `\r` before a non-letter are kept as JSON escapes, so a rare `\nu`-style
  command can still be mangled.
- Responses are not streamed: citations are validated only once the full answer arrives.
- The reranker runs on CPU here (about 2.6 s for 15 passages); see the evaluation below.
- Learner identity is anonymous and per browser (see Phase 5). Numerical limits are under Phase 3.
