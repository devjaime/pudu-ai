# Gemma 4 and hybrid local + cloud chapters

## Objective

Add two optional chapters to the 60-minute talk mode of the PyCon journey web:

1. What a multimodal local model (Gemma 4 E4B) is actually useful for, with practical examples and animations backed by real measurements on this machine.
2. How to combine local models with cloud models without losing control of data, cost, or verification.

## Problem and why

- The talk explains how to estimate, measure, and choose local models, but it never shows what a modern local model can do beyond text completion.
- The audience will ask "when do I still need the cloud?". The talk needs an honest answer that is consistent with its "local first" framing.

## Scope

- In:
  - A reproducible Gemma 4 smoke-evidence generator and a committed evidence JSON (text, vision, tools, thinking; tok/s, wall time, outputs, `ollama show` capabilities, capture date).
  - Chapter "Gemma 4" (60-min only, optional): a three.js scene in the existing spec-scene system, plus practical example beats that use the recorded outputs.
  - Chapter "Local + cloud" (60-min only, optional): an animated routing scene, labeled as an illustrative design that does not run in this talk.
  - Rebalance the 60-minute budget so the total stays at 60. The 30-minute mode stays unchanged (user decision, 2026-10-31).
  - Runbook tables, "Qué decir", and the 60-minute sequence.
- Out:
  - Live cloud calls. The page stays loopback-only and the client keeps rejecting cloud tags.
  - A llama-bench run for gemma4 (possible follow-up; the smoke numbers are labeled as such).
  - Audio examples. The capability is declared by `ollama show` but not exercised, and the page says so.

## Evidence already captured (2026-10-31, Mac mini M4 16 GB, isolated Ollama 0.30.11 on 11435)

- `gemma4:e4b`: 7.5B parameters, Q4_K_M, 131072 context. Capabilities: completion, vision, audio, tools, thinking. Stored on Kingston through the `~/.ollama/models` symlink.
- Text: 21.2 tok/s, 13.3 s cold load.
- Vision on a screenshot of the talk's own chapter 16: 16.7 tok/s. The description was correct overall, with OCR slips ("Corida", "par elagir"). This illustrates "structural validity ≠ truth".
- Tools: a correct `search_code(pattern="def generate", path="src/transformers/generation")` call in 1.4 s.
- Thinking: 19.0 tok/s, about 2.5k thinking characters, 32.3 s wall time.

## Constraints

- Keep strict CSP, the asset allowlist, no inline styles or scripts, `textContent` rendering, and "usted" copy. UI copy is neutral Spanish. Code, comments, and docs are in English.
- Measured and illustrative data must be labeled differently ("medido" vs "ilustrativo"). Never present the cloud flow as executed.
- `journey-model.mjs` (109 KB) and `journey.js` (100 KB) must stay under the 256 KiB asset cap.
- Tests pin chapter order, counts, minutes, and runbook rows. Change them deliberately, with RED first.
- TDD: enabled (session Strict TDD). Runners:
  - `PYTHONPATH=python python3 -m unittest discover -s python/tests`
  - `node --test python/tests/test_journey_model.mjs python/tests/test_pycon_web_run_state.mjs`
- RDD: off (clone-local, per the previous tracker).
- Delivery: feature branch `codex/pycon-demo-web`, fast-forwarded into `main` at the end. Push is the user's decision.

## Tasks

- [x] GH-001 — Gemma 4 smoke evidence: `pudu_agent.gemma4_smoke` (stdlib only, loopback Ollama only) and the committed `docs/demos/pycon-2026/evidence/gemma4-e4b-smoke.json`, served through the presentation asset allowlist. Route: delegated writer.
- [x] GH-002 — Chapter "Gemma 4" (60-min, optional): a "senses" scene (text, image, tools, thinking into the memory volume; audio drawn as declared but not measured), plus example beats from the evidence JSON. Route: delegated writer.
- [x] GH-003 — Chapter "Local + cloud" (60-min, optional): a routing scene showing a task, local triage and redaction, cloud escalation with redacted evidence only, and local verification. Labeled illustrative. Route: delegated writer.
- [x] GH-005 — Measured RAM table for installed models (user request 2026-10-31): `pudu_agent.model_memory_probe` (stdlib only, loopback Ollama only; RSS of the `llama-server` process via `ps`, strictly one model at a time, 4K and 32K contexts capped to the declared window), the committed `docs/demos/pycon-2026/evidence/model-memory.json`, and the "¿Entra en mi máquina?" beat in the `gemma` chapter with the pre-talk memory checklist in the runbook. Route: delegated writer.
- [x] GH-004 — Runbook and closing: minutes tables, "Qué decir", the 60-minute sequence, visual QA at desktop and mobile widths, and a fast-forward of `main`. Route: inline plus a browser check.

## Acceptance criteria

- The 60-minute mode shows 23 chapters totaling 60 minutes. The 30-minute mode is unchanged (17 chapters, 30 minutes).
- Every Gemma 4 number on the page comes from the committed evidence JSON.
- The cloud chapter never claims execution, and the "Solo en este equipo" badge stays truthful.
- All Python and node suites pass. There is no horizontal overflow at 390 px. Reduced-motion and 2D fallbacks work.

## Progress

- 2026-10-31: `gemma4:e4b` pulled and smoke-tested (see evidence above). Feature document created.
- 2026-10-31: GH-001 done in `c132803` (route: delegated writer, writer trigger: 3+ non-trivial files). Evidence JSON `gemma4-e4b-smoke.json` (warm model, load 0.2-0.3 s): text 18.7 tok/s (4.4 s wall), vision 16.7 tok/s (12.5 s), tools 32.0 tok/s with a correct `search_code(pattern="def generate", path="src/transformers/generation")` call (1.6 s), thinking 19.1 tok/s (32.2 s, 2326 thinking chars). Served as `gemma4-e4b-smoke.json` and `gemma4-vision-input.png` through the presentation allowlist. Python suite 239 tests OK (1 skipped), node 50/50. The earlier 21.2 tok/s cold-load text number is not in the committed JSON.

- 2026-10-31: GH-002 done in `2650f9a` (route: delegated writer, writer trigger: 2+ non-trivial files). Chapter `gemma` (60-min only, optional, 4 min) inserted between `lanzamiento` and `agentlab`: 22 chapters in 60 min, 17 in 30 min unchanged. 60-minute trims to keep the total at 60: `medir` 5 to 4, `repositorio` 4 to 3, `demostracion` 6 to 4. New `senses` scene (weights estimated as 7.5 x 0.65 = 4.88 GB, four measured input streams plus audio drawn as an outline labeled "declarado, no probado", declared context window against the installed models), a `vision` visual with the screenshot thumbnail and a "lo que inventó" callout (slips derived from the recorded answer, pinned by a test), and snippets `gemma-probe-payload` and `gemma-tokens-per-second`. RED first (node 14 failing, Python 7 failures and 8 errors), then GREEN: Python 240 tests OK (1 skipped), node 62/62. Runbook table, "Qué decir" and the 60-minute sequence updated. Note: a pycon_web process started before GH-001 returns 404 for `gemma4-e4b-smoke.json`; restart it to see the chapter.

- 2026-10-31: GH-003 done in `36eaa51` (route: delegated writer, writer trigger: 2+ non-trivial files). Chapter `hibrido` (60-min only, optional, 4 min, "Local + cloud") inserted between `trabajador` and `repositorio`: 23 chapters in 60 min, 17 in 30 min unchanged. 60-minute trims to keep the total at 60: `maquina` 4 to 3, `variacion` 3 to 2, `puntaje` 3 to 2, `trabajador` 3 to 2 (GH-002 trims untouched). New `hybrid` scene (4 views: machine plus frontier plus cloud outline, local triage with measured rates and a redaction filter, one thin redacted-evidence stream across the frontier, answer returning to local AST/rg/tests and a human), 9 beats all labeled "diseño ilustrativo · no se ejecuta en esta charla", snippets `redaction-scrub` and `cloud-tag-guard`. Only measured local figures (32 t/s, 1,6 s, 18,7, 16,7) are shown; the redaction example is pinned against the real `scrub()` in the Python suite. RED first (node 18 failing, Python 8 failures and 9 errors), then GREEN: Python 242 tests OK (1 skipped), node 75/75. Runbook table, "Qué decir", trims and the 60-minute sequence updated; READMEs say six optional chapters.

- 2026-10-31: GH-005 done in `d8ec1f8` (route: delegated writer, writer trigger: 2+ non-trivial files). Answers "is it really true that everything runs on a Mac mini M4 with 16 GB?" with measurements from `pudu_agent.model_memory_probe`, one load per configuration, Ollama 0.30.11 on 11435, RSS in GiB: gemma3:1b 0,91 GB at 4K and 1,03 GB at 32K; gemma4:e4b 6,28 and 6,80 GB; qwen3.5:4b 3,76 and 4,73 GB; qwen3:8b 5,45 and 9,06 GB; all 100% GPU, 0 failures. Loading qwen3:8b at 32K took swap from 6,63 to 7,64 GB of 8 GB and memory pressure to level 4 (critical); gemma4:e4b at 32K reached level 2 (warn). The two largest models together would need 11,73 GB at 4K and 15,86 GB at 32K of 16 GB. gemma4:e4b load took 3,4 to 9,5 s. The `gemma` chapter has a ninth beat (table plus four notes) shown only when `model-memory.json` loads; minutes stay 4. RED first (Python import error, then 5 failures and 1 error on the allowlist/docs/UI contracts; node 9 failing), then GREEN: Python 281 tests OK (1 skipped), node 85/85. Restart any pycon_web process started before this commit to serve `model-memory.json`.

- 2026-10-31: GH-004 closed by the parent (route: inline plus browser check). The runbook rows, "Qué decir" and the 60-minute sequence were already updated by GH-002/003/005. Visual QA on the restarted server (8766): at 1440x900, `gemma` beats 1, 3, 5, 6 and 8 (RAM table rows match `model-memory.json`) and `hibrido` views 1 and 4 render; at 390x844, neither chapter overflows horizontally; the 30-minute mode still shows 17 chapters and skips both. Polish deferred to UC-008 in `odd/tasks/local-model-use-cases.md`: the `hibrido` notes append the label as a lowercase sentence (". diseño ilustrativo ·"); the RAM table prints "6,8 GB" instead of "6,80"; values are GiB but labeled GB. The fast-forward of `main` moves to UC-008, so both features land together.

## Next step

Feature complete; delivery continues in `odd/tasks/local-model-use-cases.md` (UC-008).
