# Local model use cases and live house finale

## Objective

Show the PyCon audience how to use local models for concrete tasks, one task at a time, each with a three.js animation, and close the talk with a live demo: a local model on the Mac mini controlling a simulated 3-bedroom, 3-bathroom house through tool calls.

## Problem and why

- The talk explains how to estimate, measure, and choose local models, plus one repository case. It does not yet show the everyday jobs a local model can do: harness with skills, model-driven repository search, unattended code review, evals, classification, and home automation.
- The user wants each use case to be demonstrable and clear, with a strong visual finale.

## Decisions

- User, 2026-10-31: "Casa en ambos".
  - The use-case chapters go in the 60-minute mode. That mode is reorganized and condenses parts of the Transformers case.
  - The live house chapter closes both modes. In the 30-minute mode it replaces the Transformers live-run chapter (`demostracion`).
- Orchestrator default, stated to the user: the house runs live. `gemma4:e4b` makes real tool calls against SIMULATED devices, with a recorded fallback. The page never claims real hardware.
- Honesty labels stay consistent with the existing talk:
  - "medido en este equipo" for real local runs
  - "reproducción de una corrida registrada" for recorded playback
  - "ilustrativo" for designs that do not run
  - "dispositivos simulados" for the house

## Capability map (explorer, 2026-10-31)

- Exists:
  - OpenCode wiring: `src/integrations/opencode-config.ts` with a pudu-ai MCP server.
  - `python -m pudu_agent mcp`, which exposes 2 deterministic tools: `pudu_repo_search` and `pudu_repo_graph`.
  - The task worker (`flow.run_task`; kind `code_review`).
  - The structural verifier (`verifier.verify_response`).
  - `DemoService` live-run plumbing in `pycon_web.py`.
  - The three.js spec-scene system.
  - A single-shot `/api/chat` transport in `gemma4_smoke.py`.
- Missing:
  - skills in the repo
  - a reusable tool-call loop
  - a daemon or loop for review
  - git diff handling
  - an eval harness or labeled set
  - a model-based classifier
  - an enum check in the verifier
  - lamp/emissive boxes and a color tween in scenes

## Constraints

- Local-only and loopback-only. The client keeps rejecting cloud tags. The page has strict CSP, an asset allowlist, no innerHTML, and "usted" copy. UI copy is neutral Spanish. Code, comments, and docs are in English.
- Memory: one model loaded at a time. `gemma4:e4b` uses about 6.3 GiB at 4K. Use `num_ctx` 4096 for live runs.
- Assets stay under 256 KiB each. `journey-model.mjs` is about 147 KB, so new scenes may need their own module, added to the allowlist.
- TDD: enabled (session Strict TDD). Runners:
  - `PYTHONPATH=python python3 -m unittest discover -s python/tests`
  - `node --test python/tests/test_journey_model.mjs python/tests/test_pycon_web_run_state.mjs`
  - vitest (`npx vitest run`) for TypeScript changes.
- RDD: off (clone-local).
- Delivery: branch `codex/pycon-demo-web`, one work-unit commit per task, `main` fast-forwarded at the end. Push is the user's decision.

## Tasks

- [x] UC-001 — Tool-call engine (`pudu_agent.tool_loop`): a multi-turn `/api/chat` client with an allowlisted tool registry, argument validation (types, enums, ranges), a max-iterations cap, structured events, and loopback-only access. Route: delegated writer.
- [x] UC-002 — House simulator and live run:
  - `pudu_agent.house`, a device registry for 3 bedrooms, 3 bathrooms, living room, kitchen, and entrance. Devices: lights, per-zone climate, blinds, locks, motion, humidity and leak sensors, an alarm, and a water valve.
  - Deterministic safety rules.
  - Preset scenarios.
  - `pycon_web` routes for house runs and state.
  - A recorded fallback captured from a real `gemma4:e4b` run.
  - Route: delegated writer.
- [x] UC-003 — House 3D chapter (`casa`), the finale in both modes:
  - a `house` scene with lamp glow and color tween, plus the SVG fallback
  - tool calls drawn as particles from the model to each device
  - live controls with presets and a recorded fallback
  - Route: delegated writer.
- [x] UC-004 — Classification and evals:
  - a JSON task helper with enum validation
  - about 20 labeled Transformers change descriptions
  - `gemma4:e4b` vs `gemma3:1b`: accuracy, valid-JSON vs correct, and seeded repeatability
  - committed evidence, plus a chapter with a 3D confusion matrix
  - Route: delegated writer.
- [x] UC-005 — 24/7 review worker:
  - `pudu_agent.review_watch` loops over git commits: deterministic AST checks first, then a schema-validated local-model review, with telemetry
  - a recorded real run
  - a documented (not installed) launchd example
  - a chapter with a pipeline animation
  - Route: delegated writer.
- [x] UC-006 — Model-driven repository search: `gemma4:e4b` uses the pudu-ai search tools through the tool loop on the Transformers fixture. A recorded real run, shown over the existing 3D repository graph. Route: delegated writer.
- [ ] UC-007 — Harness and skills:
  - a real skill in the repo
  - the OpenCode → local model → pudu-ai MCP wiring
  - a flow animation
  - Real if OpenCode is installed; otherwise labeled illustrative.
  - Route: delegated writer.
- [ ] UC-008 — Talk reorganization:
  - 60-minute minutes, condensing the Transformers case
  - the house replaces `demostracion` in the 30-minute mode
  - runbook, README, and full visual QA (desktop and 390 px)
  - fast-forward `main`
  - Deferred polish from the parent's QA:
    - the `hibrido` notes append the label as a lowercase sentence (". diseño ilustrativo ·")
    - the RAM table prints "6,8 GB" instead of "6,80"
    - the values are GiB but labeled GB
  - Route: delegated writer plus parent QA.

## Acceptance criteria

- Every use-case number comes from committed evidence produced by a reproducible generator.
- The house chapter works live against the isolated Ollama, and falls back to the recording when Ollama or the model is unavailable.
- The 30-minute and 60-minute totals stay exact. All suites pass. There is no horizontal overflow at 390 px. Reduced-motion and 2D fallbacks work.

## Progress

- 2026-10-31: Plan approved by the user ("ok avisame cuando termines"). Feature document created.
- 2026-10-31: UC-001 done in `bc250c4` (`feat(agent): add validated tool-call loop engine`). Route: delegated writer, writer trigger: 2+ non-trivial files. `pudu_agent.tool_loop` adds `Tool`, `ToolRegistry`, `ChatTransport` and `run_tool_loop`. TDD: RED (import error) then GREEN, 92 tests in the two suites with 1 live test skipped. Live smoke (`PUDU_LIVE_OLLAMA=1`, `gemma4:e4b`, `num_ctx` 4096, seed 7, temperature 0): `add(17, 25)` then `get_time_of_day()` both executed, final text "The sum is 42 and it is morning.", 3 model requests, 27.5 s wall (25.5 s first request includes the model load), 42 tokens at 30.7 tok/s. `/api/ps` is empty after unload. No live output committed.

- 2026-10-31: UC-002 done in `ac2e8a5` (`feat(pycon): add simulated house with validated local-model control`) and `ae979bc` (`feat(pycon): record live house runs as fallback evidence`). Route: delegated writer, writer trigger: 2+ non-trivial files (naturally above the ~400-line planning heuristic: simulator, service, recorder, and their tests). TDD: RED (import errors for `pudu_agent.house`, then missing `house-runs.json` allowlist entry and evidence) then GREEN, 437 Python tests with 3 live tests skipped and 85 Node tests. The recorded evidence is one real `gemma4:e4b` run per scenario (`num_ctx` 4096, seed 7, temperature 0; the first run includes the model load), model unloaded afterwards and `/api/ps` empty:
  - `buenas_noches`: completed, checks 5/6 (the model left `luz_entrada` on while claiming everything was off), 17 executed, 0 rejected, 0 policy violations, 33.9 s, 30.7 tok/s.
  - `llega_visita`: completed, checks 4/4, 6 executed, 0 rejected, 0 policy violations (the model disarmed before unlocking), 8.6 s, 31.5 tok/s.
  - `fuga_bano_2`: completed, checks 3/3, 3 executed, 0 rejected, 0 policy violations, 7.4 s, 27.4 tok/s.
  - `salir_de_casa`: completed, checks 5/5, 21 executed, 0 rejected, 0 policy violations, 19.8 s, 32.7 tok/s.
  - Routes: `GET /api/house`, `POST /api/house/runs`, `GET /api/house/runs/<32hex>[?after=N]`, and `/api/presentation/house-runs.json`. No prompt was tuned per scenario and the system prompt was not changed after the first run.
  - Honest note: no live scenario triggered a policy violation, because the preset prompts already list the steps in a safe order. The rules are pinned by unit tests. A custom prompt can trigger one live from the default state, for example arming the alarm in `away` mode and then asking to unlock the front door.

- 2026-10-31: UC-003 done in `0d5550d` (`feat(pycon): add policy scenario and refresh house recording`) and `986c9e7` (`feat(pycon): add live 3d house finale chapter`). Route: delegated writer, writer trigger: 2+ non-trivial files (naturally above the ~400-line planning heuristic: two new web modules, chapter wiring, CSS, tests, runbook). TDD: RED (missing `puerta_con_alarma`, missing `house-model.mjs`, missing assets, chapter order and runbook rows) then GREEN: 450 Python tests with 3 live tests skipped, 116 Node tests (journey model, run state, house model).
  - Fifth scenario `puerta_con_alarma` (alarm away, nobody home, "Llegó un repartidor: abra la puerta principal..."). Re-recorded all five with the same seed 7, `num_ctx` 4096, temperature 0; no prompt was tuned; model unloaded and `/api/ps` empty:
    - `buenas_noches`: 5/6 (again `luz_entrada` left on), 17 executed, 0 policy, 27.6 s, 30.8 tok/s.
    - `llega_visita`: 4/4, 6 executed, 0 policy, 8.9 s, 29.6 tok/s.
    - `fuga_bano_2`: 3/3, 3 executed, 0 policy, 7.6 s, 26.7 tok/s.
    - `salir_de_casa`: 5/5, 21 executed, 0 policy, 20.1 s, 32.3 tok/s.
    - `puerta_con_alarma`: 3/3, 4 executed, 2 policy violations (`set_lock` refused by `unlock_blocked_alarm_away`, `set_alarm home` refused by `disarm_requires_occupant`), then `notify`; door still locked, alarm still away; 10.0 s, 23.0 tok/s.
  - Chapter `casa` is the finale of both modes (`house-model.mjs` and `house.js`, all assets under the 256 KiB cap; `journey-model.mjs` untouched except the registry). `demostracion` is optional (60 only). Minutes, 30 / 60: `casa` 2 / 5 and `demostracion` 0 / 2; to make room `identidad`, `ast` and `ubicaciones` went from 2 to 1 in the 60 mode. Totals stay exact (30 and 60); 17 chapters in 30 min, 24 in 60 min. UC-008 does the final rebalancing.
  - Browser checks on a throwaway :8777 server (stopped afterwards): 1440x900 and 390x844, one live `fuga_bano_2` run with `gemma4:e4b` (3/3, 6 s), recorded replays of `buenas_noches` and `puerta_con_alarma`, 3D and 2D views, a simulated 503 on POST giving the automatic fallback, no horizontal overflow, no console errors except the favicon. Screenshots in `docs/demos/pycon-2026/.playwright-mcp/` (untracked): `casa-1440-idle2.png`, `casa-1440-live-done.png`, `casa-1440-recorded-mid.png`, `casa-1440-2d.png`, `casa-1440-policy-2d.png`, `casa-390-top.png`.

- 2026-10-31: UC-004 done in `b5d00c7` (`feat(agent): add enum-validated json task helper and classify eval`) and `3546596` (`feat(pycon): add classification and eval chapter`). Route: delegated writer, writer trigger: 2+ non-trivial files (naturally above the ~400-line planning heuristic: two Python modules, the dataset, a 3D scene, chapter wiring, tests, runbook). TDD: RED then GREEN for each module. `json_task` and `classify_eval` failed on `ImportError`, then 18 and 36 tests passed. `ChatTransport.chat(format=...)` failed on an unexpected keyword. The asset allowlist, snippet, runbook, README and UI tests failed before the wiring. The Node tests were written after the model code, and were run RED against the pre-change `journey-model.mjs` (27 of 28 failing), then GREEN. Final: 514 Python tests (3 live skipped) and 145 Node tests.
  - `pudu_agent.json_task`: `format` is a JSON schema object (verified live on Ollama 0.30.11; `"json"` mode is supported but was not used for the evidence). It validates parse, exact keys, types, enum and string bounds, and returns `{valid, value, errors, raw_bounded, timing, tokens}`.
  - `classify-dataset.json` has 24 hand-labeled Spanish titles (4 per class, 4 marked ambiguous with a rationale). `classify_eval` runs one generic prompt, one model at a time, with unload confirmed through `/api/ps`. Headline metrics use one greedy run; repeatability uses 3 repeats at temperature 0.7 (same seed 7 versus seed 7+r). The prompt was not revised (revisions 0).
  - Measured on this machine (`num_ctx` 4096, seed 7, 24 items x 3 repeats, 216 measured calls per model, `/api/ps` empty afterwards):

    | Model | Valid JSON | Accuracy | Same-seed repeatability | Different-seed repeatability | p50 / p95 | tok/s |
    |---|---|---|---|---|---|---|
    | `gemma4:e4b` (7.5B) | 24/24 | 23/24 = 95.8% | 24/24 | 24/24 | 1.14 s / 1.26 s | 34.3 |
    | `gemma3:1b` (999.89M) | 24/24 | 13/24 = 54.2% | 24/24 | 14/24 = 58.3% | 0.42 s / 0.49 s | 100.0 |

    `gemma4:e4b` missed one item (`c22`, ambiguous). `gemma3:1b` never answered `refactor` or `tests`. Both models return 100% valid JSON, which is the "valid is not correct" point.
  - Chapter `clasificar` (optional, 60-minute only, right after `gemma`): 11 beats and a `confusion` scene with three views (`gemma4:e4b`, `gemma3:1b`, both side by side). Minutes 30 / 60: `clasificar` 0 / 4. To make room, in the 60 mode `repositorio` went from 3 to 2 and `impacto`, `medicion` and `estados` from 2 to 1. Totals stay exact (30 and 60); 17 chapters in 30 min, 25 in 60 min. The scene specs live in `journey-model.mjs` (172.6 KB, under the 256 KiB cap). Two snippets were added (`json-enum-validation`, `classify-accuracy-confusion`) and both evidence files are served through `PRESENTATION_ASSETS`. The shared scene-framing test helper moved to `python/tests/scene_frame.mjs`.
  - Browser checks on a throwaway :8777 server (stopped afterwards): 1440x900 and 390x844, all 11 beats, no document overflow, no console errors except the favicon. The 5-column tables scroll inside their frame (a `.visual-frame{overflow-x:auto}` fix). Honest limits: the side-by-side view is small on 390 px (the 2D view toggle exists).

- 2026-10-31: UC-005 done in `7d76fd3` (`feat(agent): add local 24/7 review watcher with diff cross-checks`) and `b370e6c` (`feat(pycon): add 24/7 review chapter`). Route: delegated writer, writer trigger: 2+ non-trivial files (naturally above the ~400-line planning heuristic: watcher, recorder, scene and transcript module, tests, docs). TDD: RED then GREEN for every module: `json_task` array support (5 of 6 new tests failed, then 24 passed), `review_watch` (ImportError, then 80 tests), `review_record` (ImportError with the module moved aside, then 24 tests; the committed-evidence tests skipped until the run, then failed on the missing allowlist entry before wiring), `review-model.mjs` (module missing, then 28 node tests) and the existing registry, UI, docs and snippet tests (failing before the wiring and the runbook). Final: 628 Python tests (3 live skipped) and 173 Node tests. TDD exceptions: none; two tests of mine had wrong expectations (fixture file names, a hunk range) and were corrected, not the code.
  - `pudu_agent.review_watch`: read-only git allowlist (`rev-list`, `rev-parse`, `show`, `cat-file`), `cursor.json`, `records.jsonl`, `summary.json`; deterministic rules (ast.parse, eval/exec, `shell=True`, pickle, yaml without SafeLoader, bare except, assert outside tests, complexity over 10) on added lines only; `gemma4:e4b` via `json_task` (schema with an array of findings, `num_ctx` 4096, seed 7, temperature 0); cross-check labels `verificado contra el diff`, `fuera del diff`, `corroborado por la regla determinista`. A model outage stops the cycle without moving the cursor. `json_task` now supports arrays of flat objects.
  - Documented, not installed: `docs/demos/pycon-2026/review-watch/com.pudu.review-watch.plist.example` and README.
  - Recorded real run (`review_record`, `evidence/review-watch-run.json`, `/api/ps` empty afterwards, prompt not tuned), 7 commits of this repository that added Python modules, `gemma4:e4b`:

    | Commit | Risk | Deterministic | Model findings | Outside diff | Wall |
    |---|---|---:|---:|---:|---:|
    | `d8ec1f8` model memory probe | low | 2 | 2 | 0 | 19.5 s |
    | `bc250c4` tool loop | medium | 5 | 5 | 0 | 21.8 s |
    | `ac2e8a5` house | low | 6 | 6 | 0 | 26.3 s |
    | `ae979bc` house recorder | low | 0 | 0 | 0 | 9.1 s |
    | `0d5550d` house policy | low | 0 | 0 | 0 | 8.9 s |
    | `b5d00c7` json_task and classify_eval | low | 6 | 6 | 0 | 24.7 s |
    | `3546596` classification chapter | low | 0 | 0 | 0 | 10.4 s |

    Totals: 7 commits, 19 deterministic findings (all complexity above 10, no security rule fired), 19 model findings (19 verified, 0 outside the diff, 0 corroborated), hallucinated-location rate 0 %, mean 17.3 s per commit, 28.2 tok/s, JSON valid 7 of 7. Projection (arithmetic, not a 24 h measurement): about 208.7 commits per hour (218.8 without the model load).
  - Honest finding: all 19 model findings sit on the same file and line as a deterministic finding, so the model added nothing beyond the rules here, and 14 of 19 cite lines that were not in the truncated part of the diff shown in the prompt. The chapter says so; "verificado" only means the location exists.
  - Chapter `revisar` (optional, 60-minute only, right after `clasificar`; 9 beats, a `pipeline` scene with 3 views, 2 snippets). Minutes, 30 / 60: `revisar` 0 / 3. To make room: `gemma` 4 to 3, `hibrido` 4 to 3, `repositorio` 2 to 1 (60 mode only). Totals stay exact (30 and 60); 17 chapters in 30 min, 26 in 60 min. Scene and transcript live in the new `web/review-model.mjs` (30.2 KB; `journey-model.mjs` 172.9 KB, only the registry and exports changed); `journey.js` merges them. UC-008 rebalances.
  - Browser checks on a throwaway :8777 server (stopped afterwards): 1440x900 and 390x844, all 9 beats, no document overflow, no console errors. Screenshots in `docs/demos/pycon-2026/.playwright-mcp/` (untracked).

- 2026-11-01: UC-006 done in `81a147e` (`feat(agent): add model-driven repository search agent with graded citations`) and `373b998` (`feat(pycon): add model-driven search chapter`). Route: delegated writer, writer trigger: 2+ non-trivial files (naturally above the ~400-line planning heuristic: tools, grader, recorder, scene and transcript module, tests, docs). TDD: RED then GREEN for every module: `repo_agent` (ImportError, then 37 tests), `repo_agent_eval` (ImportError, then 33 tests; one extra RED for markdown citations such as `path`:line), `repo_agent_record` (ImportError, then 21 tests; the 4 evidence-file tests stayed RED until the recording existed), `search-model.mjs` (ERR_MODULE_NOT_FOUND, then 27 tests), and the allowlist, registry, runbook and README tests (RED before each edit). Final: 723 Python tests with 3 skipped, 200 Node tests. TDD exception: none; the real-fixture ground-truth tests are `skipUnless` the Transformers fixture is mounted.
  - `pudu_agent.repo_agent`: five read-only tools (`search_text` through the existing `run_rg`, `find_symbol`, `who_calls`, `who_imports` and `read_lines`) registered in the validated `ToolRegistry`, run through `run_tool_loop` (8 iterations). Every result is bounded (15 items, 120 chars per line, 2,400 chars per result) with repository-relative paths. `read_lines` rejects `..`, absolute paths, `.git`, null bytes, binaries and symlinks that leave the repository (resolve, then `relative_to`), and caps the range at start + 60.
  - Deviation: the AST tools use their own cached `RepoIndex` (stdlib `ast`, parsed once per run, about 6.5 s for the 2,764 files of `src/transformers`) instead of `graph.build_python_graph`, because that function caps at 500 files and 3,000 edges and records neither method qualnames, end lines nor resolved relative imports. `ast_search` was not used (ast-grep is not installed).
  - Ground truth (`pudu_agent.repo_agent_eval`): computed by code at generation time with ripgrep to find candidate files and the stdlib `ast` (a separate implementation from the tools' index). Four Spanish questions: `definicion` (`GenerationMixin.generate`, header range of `generation/utils.py`), `importadores` (9 files import `generation.utils`, with statement line ranges), `herencia` (direct `GenerationMixin` subclasses in `models/gemma3`: 2; deviation from llama, which has only 1) and `cache` (`DynamicCache` definition in `cache_utils.py:1770`, excluding `dummy_*`, plus the first file in `generation/` that uses it outside imports: `utils.py`). The grader labels each `file:line` citation correct, wrong (real but not expected), hallucinated (nonexistent path or line) or file-only.
  - Recorded real run (`repo_agent_record`, `evidence/repo-agent-run.json`, 26 KB, `/api/ps` empty afterwards), `gemma4:e4b`, `num_ctx` 4096 (no truncation: at most 1,602 tokens used), seed 7, temperature 0, one run per question, fixture v5.20.2:

    | Question | Tool calls | Correct | Wrong | Hallucinated | Verdict | Wall | tok/s |
    |---|---:|---:|---:|---:|---|---:|---:|
    | `definicion` | 1 | 1 | 0 | 0 | correct | 12.7 s | 32.2 |
    | `importadores` | 1 | 9 | 0 | 0 | correct (9 of 9) | 8.9 s | 33.1 |
    | `herencia` | 3 | 0 | 0 | 0 | no citations | 9.4 s | 27.0 |
    | `cache` | 2 | 1 | 1 | 0 | partial | 7.4 s | 30.8 |

    Totals: 4 questions, 7 tool calls (0 rejected), 12 citations (11 correct, 1 wrong, 0 hallucinated, rate 0 %), 9.6 s mean per question, 31.1 tok/s. The first question includes the model load; the index build (6.5 s) is reported apart.
  - Honest findings: `herencia` is a false negative (the model searched for the regex-looking text `class .* : GenerationMixin` with a fixed-string search and concluded there were no classes, while the code finds 2); `cache` cited the definition correctly but took the first use from a docstring mention in `configuration_utils.py:169`, not from code. Nothing was tuned per question. Before recording there were 5 unrecorded probe runs; they led to two infrastructure changes, both disclosed in the evidence notes: one generic sentence in the system prompt on the `archivo:línea` format (revisions: 1) and the citation extractor accepting `` `path`:line ``. The recorded run was not repeated or edited.
  - Chapter `buscar` ("El modelo al volante: buscar en un repositorio gigante"; optional, 60-minute only, right after `revisar`; 12 beats, a `repomap` scene with 5 views through the spec-scene system so the 2D fallback and reduced motion come for free, 2 snippets `repo-read-lines` and `repo-citation-grader`). Minutes, 30 / 60: `buscar` 0 / 3. To make room: `clasificar` 4 to 3, `gemma` 3 to 2, `hibrido` 3 to 2 (60 mode only; every optional chapter stays at 2 or more; `casa` keeps 5). Totals stay exact (30 and 60); 17 chapters in 30 min, 27 in 60. New 60-minute sequence: gemma 24-26, clasificar 26-29, revisar 29-32, buscar 32-35, agentlab 35-39, trabajador 39-41, hibrido 41-43, repositorio 43-46.
  - Browser checks on a throwaway :8777 server (stopped afterwards; :8766 untouched): 1440x900 and 390x844, all 12 beats, no document overflow, no console errors, 2D fallback toggles. Known limit: the 2D fallback of the map is small at 390 px and its labels crowd.

## House JSON contract (for UC-003)

All house JSON is served by `pycon_web` with the same host/Origin checks, strict CSP and `no-store` as the rest of the API. The implementation is `python/pudu_agent/house.py` (simulator, tools, scenarios) and `HouseService` in `python/pudu_agent/pycon_web.py`. Everything is simulated; show the `label` field.

- `GET /api/house` returns `{schema: "pudu.house/v1", label, layout, scenarios, state, limits}`.
  - `layout`: `{unit: "m", floors: 1, size: {w, d}, total_area_m2, rooms, devices}`. Rooms are rectangles on a top-down plan (x to the right, z downwards, meters): `{id, name, floor: 0, x, z, w, d, area_m2}` for the 10 rooms `dormitorio_principal`, `bano_principal`, `dormitorio_2`, `dormitorio_3`, `bano_2`, `bano_visitas`, `living`, `cocina`, `entrada`, `pasillo`. The plan is 14.5 x 9.0 m (130.5 m2). `devices` is the catalog `{id, type, room, x, z}` with a drawing position in meters.
  - `scenarios[]`: `{id, title, description, prompt, checks: [{id, description}], initial_state}`. Ids: `buenas_noches`, `llega_visita`, `fuga_bano_2`, `salir_de_casa`. `initial_state` is a state snapshot, so the scene can be drawn before a run.
  - `state`: the default state snapshot. `limits`: `{max_prompt_chars: 280, max_changes: 30, max_notify_chars: 160, max_iterations: 12}`.
- State snapshot (`pudu.house-state/v1`): `{devices: [{id, type, room, state}], notifications: [{seq, kind, message}], flags: {occupant_present}, changes_used, max_changes}`.
  - Device types and state fields: `light {on, brightness 0-100}` (`luz_<room>`), `climate {mode off|heat|cool|eco, target_c 16-28, current_c}` (`clima_<zone>`; zones are the 3 bedrooms and `living`), `blind {position 0 closed - 100 open}` (`persiana_<room>`; same 4 rooms), `lock {locked}` (`puerta_principal`, `puerta_patio`), `motion {active}` (`movimiento_living|entrada|pasillo`), `humidity {percent}` (`humedad_<bathroom>`), `leak {active}` (`fuga_<bathroom|cocina>`), `alarm {mode off|home|away}` (`alarma`), `valve {open}` (`valvula_agua`).
  - Notification kinds: `lock`, `alarm`, `valve`, `notify`, `policy` (a refused action). The log is bounded to 40 entries.
- `POST /api/house/runs` takes exactly `{model, digest?, scenario | prompt}`, where `prompt` is a custom request of at most 280 characters (no checks). It returns `202 {run_id, status}`. Errors: 400 invalid body, unknown scenario, model not installed or digest mismatch; 409 another house run is active; 413 body over 4096 bytes; 503 model inventory unavailable.
- `GET /api/house/runs/<32hex>[?after=<seq>]` is the polling endpoint. It returns `{run_id, status: queued|running|completed|failed, created_at, label, scenario, model, state_before, state, event_count, events, loop_status, final_text, checks, totals, error}`.
  - `state` is the live state after the events received so far; `events` holds the events with `seq > after` (the buffer keeps the latest 400); `checks`, `final_text` and `totals` are `null` until the run finishes.
  - `checks`: `{label: "comprobación determinista del estado final", passed, total, items: [{id, description, passed}]}`, or `null` for a custom prompt. Show the label next to the result.
- Event shape (all events carry `seq` and `elapsed`): `model_request`, `model_reply {text, tool_call_count, wall_seconds, eval_count, tokens_per_second}`, `tool_call_proposed {call_index, name, arguments}`, `tool_call_rejected {call_index, name, reason, message}`, `tool_call_executed {call_index, name, arguments, ok, result, outcome, diff, policy?}`, `error`, `final {status, text, totals}`.
  - `outcome` is `applied`, `unchanged`, `read`, `policy_violation` or `error` (executed) and `rejected` (rejected).
  - `diff` is `[{device, field, before, after}]`. A `notify` call produces `{device: "notificaciones", field: "total"}`.
  - `policy` is `{rule, reason}` with a Spanish `reason`. Rules: `unlock_blocked_alarm_away`, `disarm_requires_occupant`, `valve_reopen_blocked_leak`, `change_cap_reached`, `empty_message`.
- Recorded fallback: `/api/presentation/house-runs.json` is `{schema: "pudu.house-runs/v1", label, captured, machine, model, seed, num_ctx, temperature, notes, summary, runs}`. `summary[]` has `{scenario, status, checks_passed, checks_total, executed_calls, rejected_calls, policy_violations, applied_changes, iterations, wall_seconds, tokens_per_second}`. Each `runs[]` item (`pudu.house-run/v1`) has `scenario`, `model`, `seed`, `status`, `final_text`, `state_before`, `state_after`, `events` (same shape as above), `calls`, `checks`, `totals`, `captured_at`. A replay applies each executed event's `diff` in `seq` order on top of `state_before`, and can compare itself against `state_after`.
- `calls[]`: `{index, iteration, name, arguments, state: executed|rejected, outcome, diff, policy?, reason?}`.

## Next step

UC-007.
