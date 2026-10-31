# Evidence snapshot

`report.json` and `report.md` are deterministic projections generated from one
bounded source-evidence collection. Regenerate them from the pinned Transformers
checkout with:

```sh
PYTHONPATH=python python3 -m pudu_agent.transformers_report /path/to/transformers --output-dir docs/demos/pycon-2026/evidence
```

The report distinguishes direct source facts from inferred candidate impact and
unresolved runtime behavior. `MODEL_ANALYSIS` and `RUNTIME_TESTS` are `NOT_RUN`;
no model inference or Transformers tests are executed by this command. Context
reduction reports metadata bytes versus the full bytes of cited source files,
not tokens or semantic equivalence.

## Gemma 4 smoke evidence

`gemma4-e4b-smoke.json` (schema `pudu.gemma4-smoke/v1`) records one text, vision, tools, and thinking
probe against a loopback Ollama, with `gemma4-vision-input.png` as the vision input. It is a single smoke
run, not a llama-bench benchmark, and audio is declared by capabilities but not exercised. The thinking text
is never stored, only its character count. Regenerate it with:

```sh
PYTHONPATH=python python3 -m pudu_agent.gemma4_smoke --ollama-url http://127.0.0.1:11435 --model gemma4:e4b
```
