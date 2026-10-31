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

## Model memory evidence

`model-memory.json` (schema `pudu.model-memory/v1`) records the RAM that every installed local model holds when
loaded at 4096 and 32768 tokens of context (capped to the model's declared window), one model at a time. The figure
is the RSS of the `llama-server` process measured with `ps`, not the weights size that `ollama ps` shows. It also
stores the CPU/GPU split, the load seconds, and the swap and memory pressure before, during, and after. It is one
load per configuration on one machine; re-run it on the presentation day after closing heavy apps:

```sh
PYTHONPATH=python python3 -m pudu_agent.model_memory_probe --ollama-url http://127.0.0.1:11435
```

## Simulated house runs

`house-runs.json` (schema `pudu.house-runs/v1`) records one real `gemma4:e4b` run per scenario of the simulated
house (`pudu_agent.house`), at `num_ctx` 4096, temperature 0 and a fixed seed. The devices are simulated: no
action touches real hardware. Success is graded by deterministic predicates over the final state
("comprobación determinista del estado final"), never by the model's own text, and failed checks are kept as they
happened. The first run includes the model load. Regenerate it with:

```sh
PYTHONPATH=python python3 -m pudu_agent.house_record --ollama-url http://127.0.0.1:11435 --model gemma4:e4b --seed 7
```
