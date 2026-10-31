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
- [ ] UC-002 — House simulator and live run:
  - `pudu_agent.house`, a device registry for 3 bedrooms, 3 bathrooms, living room, kitchen, and entrance. Devices: lights, per-zone climate, blinds, locks, motion, humidity and leak sensors, an alarm, and a water valve.
  - Deterministic safety rules.
  - Preset scenarios.
  - `pycon_web` routes for house runs and state.
  - A recorded fallback captured from a real `gemma4:e4b` run.
  - Route: delegated writer.
- [ ] UC-003 — House 3D chapter (`casa`), the finale in both modes:
  - a `house` scene with lamp glow and color tween, plus the SVG fallback
  - tool calls drawn as particles from the model to each device
  - live controls with presets and a recorded fallback
  - Route: delegated writer.
- [ ] UC-004 — Classification and evals:
  - a JSON task helper with enum validation
  - about 20 labeled Transformers change descriptions
  - `gemma4:e4b` vs `gemma3:1b`: accuracy, valid-JSON vs correct, and seeded repeatability
  - committed evidence, plus a chapter with a 3D confusion matrix
  - Route: delegated writer.
- [ ] UC-005 — 24/7 review worker:
  - `pudu_agent.review_watch` loops over git commits: deterministic AST checks first, then a schema-validated local-model review, with telemetry
  - a recorded real run
  - a documented (not installed) launchd example
  - a chapter with a pipeline animation
  - Route: delegated writer.
- [ ] UC-006 — Model-driven repository search: `gemma4:e4b` uses the pudu-ai search tools through the tool loop on the Transformers fixture. A recorded real run, shown over the existing 3D repository graph. Route: delegated writer.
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
  - Route: delegated writer plus parent QA.

## Acceptance criteria

- Every use-case number comes from committed evidence produced by a reproducible generator.
- The house chapter works live against the isolated Ollama, and falls back to the recording when Ollama or the model is unavailable.
- The 30-minute and 60-minute totals stay exact. All suites pass. There is no horizontal overflow at 390 px. Reduced-motion and 2D fallbacks work.

## Progress

- 2026-10-31: Plan approved by the user ("ok avisame cuando termines"). Feature document created.
- 2026-10-31: UC-001 done in `bc250c4` (`feat(agent): add validated tool-call loop engine`). Route: delegated writer, writer trigger: 2+ non-trivial files. `pudu_agent.tool_loop` adds `Tool`, `ToolRegistry`, `ChatTransport` and `run_tool_loop`. TDD: RED (import error) then GREEN, 92 tests in the two suites with 1 live test skipped. Live smoke (`PUDU_LIVE_OLLAMA=1`, `gemma4:e4b`, `num_ctx` 4096, seed 7, temperature 0): `add(17, 25)` then `get_time_of_day()` both executed, final text "The sum is 42 and it is morning.", 3 model requests, 27.5 s wall (25.5 s first request includes the model load), 42 tokens at 30.7 tok/s. `/api/ps` is empty after unload. No live output committed.

## Next step

UC-002.
