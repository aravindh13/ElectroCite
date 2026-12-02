# Future plan

Work stopped here on 2 December 2026. The Phase 6 code is in the repository, but Phase 6 is **not
complete**.

## Where it stands

| Item | State |
| --- | --- |
| Component cards, datasheet retrieval, English/Tamil/both, LM Studio provider | Implemented |
| Fast tests | 306 passed, 11 slow tests deselected; `ruff check` passed |
| Frontend `npm run build` | Passed |
| LM Studio connection with `qwen/qwen2.5-coder-14b` | A small real JSON request succeeded |
| Real component question on the local model | **Not yet successful** (see below) |
| Slow tests after the Phase 6 changes | **Not completed** (the last run was stopped) |

## Measured so far

Test machine: 24 GB RAM, RTX 3050 4 GB, i5-12450H.

- "Explain 2N3904" on the local model failed after 359.5 s (322.6 s in the model). LM Studio logged
  `Channel Error` at about 800 generated tokens. RAM was 21.3 GB used with other jobs running, so
  memory pressure is likely but not proven. The component prompt was then shortened and error
  handling improved. This has not been re-run.
- Generation speed under load: about 2.7 tokens/s.
- Datasheet figure checks against the real index: 14 of 15 correct. The miss is the 1N4733A 5.1 V
  figure, rejected because that table gives units only in the column header.
- Tamil questions passed the evidence gate without translation in only 2 of 6 cases, so Tamil-script
  questions are first translated into an English search query.

## To do

1. Run the slow tests (`pytest -m slow`) while the local model is idle.
2. Run real questions on the local model, one job at a time: 2N3904, BC547 maximum collector
   current, Ohm's law in Tamil, PN junction diode in both languages, Zener diode, BJT vs MOSFET.
   Record latency, memory, tokens, citation status and structured-output validity.
3. Re-run retrieval and follow-up evaluation, since datasheets joined the index.
4. Compare with Gemini on the same questions and evidence.
5. Have a Tamil speaker review answer quality.
6. Deal with slow local replies: at 2.7 tokens/s a 1400-token answer takes almost 9 minutes, longer
   than a browser is likely to wait. Options: lower `LMSTUDIO_MAX_TOKENS`, a smaller model, or
   streaming.
7. Write `docs/PHASE6_LOCAL_LLM_REPORT.md` from the measured results.
8. Add component and Tamil examples to the chat suggestions.
9. Pending from Phase 5: real-model checks of practice from mistakes, the 55-question rerun and
   `python -m eval.learning`.

## Known limitations

- A specification is checked for its value and unit in the cited passage; that the value belongs to
  the named parameter is not machine-verified.
- Datasheet tables with units only in column headers are not shown as figures.
- Some PDF symbols (such as µ) extract unreadably, and those figures are rejected.
- A component card is produced for part numbers and bare "explain <component>" questions. Others,
  such as "Compare BJT and MOSFET", use the ordinary textbook answer.
- Numerical solutions and fallback messages are English only.
- Tamil checks are mechanical (script present, formulas preserved), not a judgement of quality.
- P2N2222A and 2N2222A differ in pinout and collector current rating; they are kept as separate parts.
