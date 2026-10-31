# PyCon journey web

## Objective

Turn the local PyCon demo web into a guided, animated case journey: first show how the chosen repository (huggingface/transformers v5.20.2) is composed and how complex it is, then walk through each analysis step as a simulated terminal playback next to the Python code that performs it, and finish with the existing live local-model run.

## Problem and why

- The current page shows conclusions, but it does not teach the case. The audience does not see the repository's scale, the reasons the question is hard, or what the code actually does at each step.
- The talk needs a presenter-driven flow with strong visuals that stays honest: every number comes from deterministic, reproducible data.

## Scope

- In:
  - A deterministic repository profile generator using the stdlib `ast` module, with a committed JSON snapshot.
  - An API that serves the profile and the AST-extracted source snippets of the analysis code.
  - three.js vendored locally (MIT, 0.187.0) with no CDN.
  - A chapter-based journey UI with a 3D repository graph and statistics.
  - Simulated TUI playback with a code panel and keyboard navigation for the presenter.
  - The live Ollama chapter, preserved.
  - Runbook and README updates, and visual QA.
- Out:
  - Changes to the evidence collector's semantics or to the committed evidence reports.
  - Cloud models.
  - Packaging and CI.

## Design decisions (defaults chosen by the orchestrator)

- **The journey replaces the current page flow.** The live Ollama panel and its run-state logic are preserved as a late chapter.
- **The TUI is a scripted playback.** It is built from the saved `report.json`, the repository profile, and the runbook commands, and it is labeled as a reproduction of a recorded run. It never pretends to execute live.
- **Code panels show real source.** Snippets are extracted with `ast` from `python/pudu_agent/*` at request time, so they cannot drift from the code.
- **WebGL fallbacks are required.** If WebGL is unavailable or `prefers-reduced-motion` is set, a static 2D/SVG view and stats are shown.
- **Copy and controls.** UI copy is in neutral Spanish (usted), matching the existing web. Keyboard: left/right arrows change chapters; space plays or pauses the playback.
- **Delivery.** Single feature branch `codex/pycon-demo-web`, fast-forwarded into `main` at the end (user instruction: everything ends on main). No PR chain.

## Constraints

- Local-only, offline at the venue. No network requests from the page.
- Keep the existing web security posture (exact-key route allowlist, confined file reads, loopback-only, `nosniff`); every new route is explicitly allowlisted and tested. The server currently sends no CSP; PJ-002 adds a strict same-origin CSP as hardening.
- Existing UI tests pin ids, copy, and phrases (test_pycon_web_ui.py, test_pycon_web.py, test_pycon_web_run_state.mjs, test_pycon_web_docs.py). Preserve them, or change them deliberately with RED first.
- Parsing all of src/transformers with `ast` takes about 5.4 s, so the repository profile is precomputed into a committed snapshot rather than computed per request.
- The fixture is read-only.
- RDD: off (clone-local).
- TDD: enabled (session Strict TDD). Runner: `PYTHONPATH=python python3 -m unittest discover -s python/tests`. Node checks for `run-state.mjs` per the repository convention.

## Tasks

- [x] PJ-001 — Repository profile generator (`pudu_agent.transformers_repo_profile`): composition by subpackage, file/line/class/function counts, model directory count, intra-package import edges between subpackages, AST complexity distribution and hotspots, a focus on `generation/`, and `GenerationMixin` inheritors. Committed snapshot `docs/demos/pycon-2026/evidence/repo-profile.json`. Route: delegated writer.
- [x] PJ-002 — Web API and assets: an allowlisted route for the repository profile, a code-snippet route extracted with `ast` from the analysis modules, vendored three.js plus its license, and CSP/allowlist updates. Route: delegated writer.
- [x] PJ-003 — Journey shell and chapter 1: chapter navigation, the 3D repository graph built with three.js (subpackages as clusters, import edges, complexity encoded in size and color), animated statistics, and the 2D fallback. Route: delegated writer.
- [x] PJ-004 — Step chapters: simulated TUI playback for identity, AST collection, locations, measurement, and limits; a synchronized code panel; animations; the live Ollama chapter; the closing chapter. Route: delegated writer.
- [x] PJ-006 — Talk data snapshot (`pudu_agent.talk_snapshot`): run fixed read-only pudu-ai commands (`hardware`, `models`, `doctor`, `history`, `recommend`, `tasks --for code`, all with `--json --no-network` via `npm run pudu-ai --`) plus `ollama show` for quantization. Redact `/Users/...`, `sha256-...`, `model.path`, and `runtime.command`. Write the deterministic `evidence/pudu-ai-snapshot.json` with honest capture and measurement dates. Extend `/api/journey/code` with text-anchored TypeScript snippets: the fit formula in `src/compatibility/local.ts`, the llama-bench invocation in `src/benchmark/engine.ts`, score weights in `src/benchmark/score.ts`, the presets, and the intent router. Route: delegated writer (after PJ-003/PJ-004 land).
- [x] PJ-007 — pudu-ai chapters before the repository chapter:
  - Core: "IA local en su máquina" (hardware plus inventory); "Estimar antes de medir" (fit formula and grades); "Medir de verdad" (llama-bench, pp vs tg, 5 real runs, estimated vs measured); "Elegir un modelo para una tarea"; "De modelos a repositorios" (rg vs ast-grep vs graph, the intent router, the python-small fixture with 8 nodes and 9 edges, the worker).
  - A talk-length mode (30 min core vs 60 min with optional chapters): run-to-run variance and presets, scoring weights, detected agents, and a live `task run` on the isolated Ollama.
  - Trim the case chapters to about 10 minutes.
  - The user liked the three.js repository animation and asked to reuse it for the local-model chapters. Proposed 3D scenes, all driven by snapshot data:
    - Unified memory (16 GB) drawn as a translucent volume. The weight blocks of the installed models fill it at their real sizes, and the quantization morph F16 → Q8 → Q4_K_M shrinks the block (parameters × GB-per-billion factor).
    - Token generation drawn as particles streaming from memory to the GPU. The stream rate is proportional to the measured tg t/s (qwen3:8b about 19 vs gemma3:1b about 101), which shows that generation is bound by memory bandwidth.
    - Estimated vs measured drawn as twin 3D bars per model, with swap pressure shown as overflow beyond the 16 GB volume.
    - Every scene keeps the 2D/SVG fallback and honors reduced motion.
  - Route: delegated writer.
- [x] PJ-005 — Runbook and README updates, and visual QA on desktop and mobile with screenshots. Then a fast-forward of `main`. Route: inline + Playwright.

## Acceptance criteria

- The profile generator is deterministic: two runs produce byte-identical JSON. Its unit tests cover a tiny synthetic package.
- Every new route is allowlisted and tested, and unknown paths still return 404.
- The page works offline, with no external URLs in its HTML or JS.
- Chapters are navigable by keyboard and controls, and the live Ollama run still works end to end.
- All Python and Node tests pass, and visual QA screenshots are reviewed.

## Progress and evidence

- Exploration: a delegated mapping finished. Routes are exact-key dicts (`PRESENTATION_UI_ASSETS` with a 256 KB hard cap, and `PRESENTATION_ASSETS` with per-file caps), and there is no CSP. Fixture composition: `models` holds 2,464 of 2,764 source files; `generation` has 25 files and 19,912 lines; 531 model directories. A full AST parse finds 14,866 classes and 36,500 functions.
- Writer routing: one backend writer for PJ-001 and PJ-002 (2+ non-trivial files), then one frontend writer for PJ-003 and PJ-004.

- PJ-001 (`b6b4601`):
  - TDD: RED was an ImportError; GREEN with 23 new tests.
  - Determinism: the snapshot was generated twice and `cmp` found the outputs identical, with no absolute paths.
  - Totals: 2,764 source files and 1,166,534 lines; 1,709 test files; 14,866 classes; 36,500 functions; 531 model directories; 0 parse failures.
  - Graph data: 53 import edges; `GenerationMixin` is defined at `generation/utils.py:495` and has 408 direct subclasses.
  - Complexity hotspots: EnglishNumberNormalizer.process_words 87, AutoTokenizer.from_pretrained 78, GenerationConfig.validate 72.
- PJ-002 (`7f6c588`):
  - TDD: RED was 29 errors and 1 failure; GREEN with both web modules at 46 OK.
  - New routes: `/api/presentation/repo-profile.json` and `/api/journey/code` (9 AST-resolved snippets).
  - Security: per-entry size caps, plus a CSP and `Referrer-Policy` on every response, error paths included.
  - three.js: 0.187.0 ships no `.min.js`, so the real `three.module.js` and `three.core.js` are vendored and allowlisted, with hashes in `web/vendor/README.md`.
- Orchestrator spot check: full suite 140 OK (skipped=1); profile totals match the mapped facts; the snapshot contains no URLs.

## Scope change (2026-10-31, user)

The user said the current chapters cover only about 10 minutes, while the talk is 20 to 30 minutes, possibly 60. The journey must start earlier: measuring local models with pudu-ai, then choosing a model for a task, then moving from models to repositories (Agent Lab), and only then the Transformers case.

Default structure, chosen by the orchestrator:
- A 30-minute core path.
- Optional deep-dive chapters marked "opcional" that extend the talk toward 60 minutes.
- Every number must come from real data captured on this presentation laptop, redacted before commit.

A delegated read-only mapping of the pudu-ai CLI and its existing data is in progress. New tasks (PJ-006 and later) will be added from its results.

- PJ-003 (`9bec0c6`) and PJ-004 (`0ae4355`), frontend writer:
  - TDD: RED was a missing module plus 4 failures and 2 errors, then 8 node failures and 2 UI failures. GREEN at 148 Python tests OK (skipped=1) and 21 node tests.
  - Deliberate pinned-test change: the section order is now repositorio < impacto < metodo (user instruction).
  - Result: 11 chapters, keyboard and hash navigation, a three.js graph with an SVG fallback, terminal playback with real code panels, and the live Ollama chapter preserved. The copy was normalized to usted.
  - Writer QA: Playwright at 1920x1080 and 390x844 found no console or CSP errors.
- Orchestrator spot check: Python suite OK (skipped=1); node 21 pass, 0 fail; no voseo found in `web/`. Reviewed the repository and ubicaciones screenshots.
  - Defect found: the "1.166.534" stat tile wraps onto two lines. Fix it in PJ-007.

- PJ-006 (`319926f`, `e2332b4`), snapshot writer:
  - TDD: RED was an ImportError, then 3 failures and 58 errors. GREEN is 32 snapshot tests plus 43 web tests; the full suite is 188 OK (skipped=1).
  - The command allowlist is enforced (no benchmark, launch, or `--yes`). The snapshot `pudu.talk-snapshot/v1` was captured on 2026-10-31. It contains 5 measured runs dated 2026-09-07, estimates, recommendations, the task plan, the Agent Lab search and graph from a temporary fixture copy, and formulas parsed from the TypeScript sources.
  - `/api/journey/code` now serves 17 snippets with a `language` field; 5 of them are TypeScript.
  - Pinned test `test_sources_are_only_fixed_pudu_agent_modules` was deliberately widened to the exact new path set.
- Orchestrator spot check: no `/Users`, `/private`, `/Volumes`, `sha256-`, or name strings in the snapshot. No attribution trailers in the commits. Suite OK (skipped=1).
  - Note: 90 iCloud-dataless git objects were observed. Materialize them before the final push.

- PJ-007 (`4d85376`), frontend writer:
  - TDD: RED was 24 of 42 node tests and 12 failures plus 10 UI errors. GREEN is 47 node tests and 26 UI tests; the full Python suite is OK (skipped=1).
  - Chapters: 17 in the 30-minute mode and 21 in the 60-minute mode. Six local-model chapters come before the repository chapter: maquina, estimar, medir, contraste, elegir, agentlab. Four optional chapters: variacion, puntaje, lanzamiento, trabajador.
  - Scenes and data: three 3D scenes (memory volume with a quantization morph, token stream at measured tg, estimated vs measured with swap overflow), each with an SVG fallback. The score of 53 or 81 is reproduced exactly from grade points × weights.
  - Fixes and tests: TypeScript highlighting added; counters no longer wrap. Pinned order tests were deliberately updated.
  - QA: keyboard walk at three viewports with no console or CSP errors.
- Orchestrator spot check: tests OK (Python OK skipped=1; node 47/0); no voseo; fixture clean; no attribution.
  - Defect: in the `contraste` scene at 1920x1080 the qwen3:8b row is clipped at the bottom of the canvas. Fix it in PJ-005.

- PJ-005 (`e8bb589`, `908dce4`), docs and framing writer:
  - Fix: a pure `fitCamera` frames every box and label in each 3D beat. TDD: RED was 3 node failures plus a CSS cascade test; GREEN, with the fix checked at the real canvas sizes for 1920, 1366, and 390 widths.
  - Docs: the runbook now has the "Recorrido web de la charla" section, the 30- and 60-minute chapter tables (one test keeps them in sync with `CHAPTERS`), data regeneration steps, the `npm run pudu-ai --` note (`npx pudu-ai` resolves to an old global 0.2.18), and preflight additions. The READMEs describe the talk arc.
  - Docs TDD: 6 new docs tests went RED, then GREEN.
- Orchestrator final verification:
  - Python 202 OK (skipped=1), node 50/0, Remotion 12/12, root vitest 73/73.
  - The contraste screenshot at 1920 shows all three model rows.
  - No attribution trailers.
- Known follow-up: at 390 px, labels in the wide 3D scenes are cramped but not clipped. "Vista 2D" is the fallback.

## pudu-ai mapping (2026-10-31)

- Real measured history exists: 5 llama-bench quick runs (512/128/3) dated 2026-09-07 UTC.
  - qwen3:8b: tg 17.8–20.2 t/s, pp 219–230 t/s, peak memory 13.8–14.3/16 GB, swap 2.8–3.2 GB, score 53.
  - gemma3:1b: tg 99.9–102.7 t/s, score 81.
  - The core path needs no new benchmark. qwen3.5:4b was never measured, so it is shown as estimated only.
- Estimated vs measured story: qwen3:8b is estimated at grade S, 5.2 GB, 19.2 t/s. Measured tokens/s match the estimate, but memory and swap grades are C and D.
- Machine: Apple M4 Mac mini, 16 GB unified memory, memory pressure "Warn" at capture time.
- Gaps on this machine:
  - `npx pudu-ai` does not work because there is no `dist/` and no bin link. Use `npm run pudu-ai --`, or build `dist/` before the talk.
  - ast-grep is not installed, so structural search reports "unavailable". Show it from recorded fixtures.
  - The Agent Lab MP4 does not exist; it can be regenerated with `npm run render`.
- Privacy: `history` and `models` outputs contain `/Users/<name>` paths and blob hashes. They must be redacted before commit.

## Next step

All tasks complete. The local `main` is fast-forwarded to the feature branch. Pushing to origin requires the user's confirmation.
