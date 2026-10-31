"""Record one real local-model run per house scenario as fallback evidence for the PyCon finale.

Runs every scenario of `pudu_agent.house` sequentially against a loopback-only Ollama (fixed seed, temperature 0,
`num_ctx` 4096) and writes one deterministic, scrubbed JSON document. The model's success is judged by the
deterministic state checks, never by its own text, and failures are kept as they happened. Standard library only.

    PYTHONPATH=python python3 -m pudu_agent.house_record [--ollama-url URL] [--model TAG] [--seed N] [--out PATH]
"""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import time

from pudu_agent import house
from pudu_agent.gemma4_smoke import DEFAULT_MACHINE, DEFAULT_MODEL, DEFAULT_URL, EVIDENCE_DIR, scrub, validate_model
from pudu_agent.model_client import OllamaError, validate_endpoint
from pudu_agent.talk_snapshot import find_forbidden
from pudu_agent.tool_loop import ChatTransport
from pudu_agent.transformers_repo_profile import write_profile as write_canonical_json

RUNS_SCHEMA = "pudu.house-runs/v1"
DEFAULT_OUTPUT = EVIDENCE_DIR / "house-runs.json"
DEFAULT_SEED = house.DEFAULT_SEED
REQUEST_TIMEOUT = 300.0
NOTES = (
    "La primera corrida incluye la carga del modelo en memoria.",
    "El éxito se juzga con comprobaciones deterministas del estado final, no con el texto del modelo.",
    "Ninguna acción toca hardware real: los dispositivos son simulados.",
)


def _utc_today():
    return datetime.now(timezone.utc).date().isoformat()


def _utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _summary(run):
    totals, checks = run["totals"], run["checks"]
    return {"scenario": run["scenario"]["id"], "status": run["status"], "checks_passed": checks["passed"],
            "checks_total": checks["total"], "executed_calls": totals["executed_calls"],
            "rejected_calls": totals["rejected_calls"], "policy_violations": totals["policy_violations"],
            "applied_changes": totals["applied_changes"], "iterations": totals["iterations"],
            "wall_seconds": totals["wall_seconds"], "tokens_per_second": totals["tokens_per_second"]}


def collect_house_runs(transport, model, seed=DEFAULT_SEED, machine=DEFAULT_MACHINE, now=_utc_now,
                       today=_utc_today, clock=time.monotonic):
    """Run every scenario once, in catalog order, and return the scrubbed evidence document."""
    validate_model(model)
    runs = [house.run_house_scenario(transport, model, scenario_id=scenario.id, seed=seed, now=now, clock=clock)
            for scenario in house.SCENARIOS]
    document = {
        "schema": RUNS_SCHEMA,
        "label": f"corrida real con {model} sobre dispositivos simulados; una corrida por escenario; seed fijo",
        "captured": today(), "machine": machine, "model": model, "seed": seed,
        "num_ctx": getattr(transport, "num_ctx", None), "temperature": getattr(transport, "temperature", None),
        "notes": list(NOTES), "summary": [_summary(run) for run in runs], "runs": runs,
    }
    return scrub(document)


def serialize(document):
    """Canonical JSON text (sorted keys, two-space indent, trailing newline); refuses leaked local fragments."""
    text = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    fragment = find_forbidden(text)
    if fragment is not None:
        raise ValueError(f"house runs evidence contains forbidden fragment {fragment!r}")
    return text


def write_runs(document, path):
    serialize(document)
    return write_canonical_json(document, path)


def build_parser():
    parser = argparse.ArgumentParser(description="Record one real local-model run per simulated-house scenario.")
    parser.add_argument("--ollama-url", default=DEFAULT_URL, help="Loopback Ollama URL (default: %(default)s)")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Local model tag (default: %(default)s)")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="Sampling seed (default: %(default)s)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT, help="Output JSON path (default: %(default)s)")
    parser.add_argument("--machine", default=DEFAULT_MACHINE, help="Machine label (default: %(default)s)")
    return parser


def _default_transport(url, seed):
    return ChatTransport(url, num_ctx=4096, seed=seed, temperature=0, keep_alive="5m", timeout=REQUEST_TIMEOUT)


def main(argv=None, *, transport_factory=_default_transport):
    parser = build_parser()
    args = parser.parse_args(argv)
    transport = None
    try:
        url = validate_endpoint(args.ollama_url)
        validate_model(args.model)
        transport = transport_factory(url, args.seed)
        document = collect_house_runs(transport, args.model, seed=args.seed, machine=args.machine)
        path = write_runs(document, args.out)
        print(f"Wrote {path}")
        for row in document["summary"]:
            print(f"{row['scenario']}: {row['status']} checks {row['checks_passed']}/{row['checks_total']} "
                  f"executed {row['executed_calls']} rejected {row['rejected_calls']} "
                  f"policy {row['policy_violations']} wall {row['wall_seconds']}s tok/s {row['tokens_per_second']} "
                  f"({args.model})")
    except (OSError, ValueError, OllamaError) as exc:
        parser.error(str(exc))
    finally:
        if transport is not None:
            try:
                transport.unload(args.model)
            except (OSError, ValueError, OllamaError):
                pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
