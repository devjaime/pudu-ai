"""Measured RAM footprint of every installed local Ollama model, for the PyCon talk.

Loads each model at each requested context size, strictly one at a time, and records the resident set size (RSS) of
the ``llama-server`` process measured with ``ps``. It never uses the ``/api/ps`` size as a RAM figure: that number is
the weights size reported by Ollama, not what the runner holds. ``/api/ps`` is only used for the CPU/GPU split and the
loaded context. Loopback Ollama only; cloud tags are never probed. Standard library only.
"""

import argparse
import json
import re
import subprocess
import time
from pathlib import Path

from pudu_agent.gemma4_smoke import (
    DEFAULT_MACHINE, DEFAULT_URL, EVIDENCE_DIR, _model_metadata, _number, _seconds, build_transport, scrub, utc_today,
)
from pudu_agent.model_client import OllamaError, _is_cloud_tag
from pudu_agent.talk_snapshot import find_forbidden
from pudu_agent.transformers_repo_profile import write_profile as write_canonical_json

MEMORY_SCHEMA = "pudu.model-memory/v1"
DEFAULT_OUTPUT = EVIDENCE_DIR / "model-memory.json"
DEFAULT_CONTEXTS = (4096, 32768)
RUNNER_NAME = "llama-server"
GIB = 1024 ** 3
REQUEST_TIMEOUT = 900.0
COMMAND_TIMEOUT = 10.0
UNLOAD_POLL_SECONDS = 0.5
UNLOAD_TIMEOUT = 90.0
MAX_ERROR_CHARS = 200
LOAD_PROMPT = "Responde solo: ok"
PS_COMMAND = ["ps", "-axo", "pid,rss,comm"]
PRESSURE_NAMES = {1: "normal", 2: "warn", 4: "critical"}
SWAP_RE = re.compile(r"\b(total|used|free)\s*=\s*([0-9.]+)\s*([MG])\b")
LABELS = {
    "measurement": "RSS of the llama-server process measured with ps; one load per configuration; system state "
                   "recorded; re-run on the presentation day after closing heavy apps",
    "units": "GB are GiB (1024^3 bytes), the same unit as the machine's 16 GB of RAM.",
    "context": "A context above the model's declared window is capped to it. A declared window is not a tested one.",
}


class ProbeError(Exception):
    """A single probe could not be measured; it is recorded in the document and the run continues."""


def run_command(argv):
    """Run one fixed command without a shell and return its stdout; this is the only subprocess boundary."""
    completed = subprocess.run(argv, capture_output=True, text=True, timeout=COMMAND_TIMEOUT, check=False)
    if completed.returncode != 0:
        raise OSError(f"{argv[0]} exited with status {completed.returncode}")
    return completed.stdout


def local_tags(tags_response):
    """Sorted local model tags from /api/tags; cloud tags and remote-hosted entries are excluded."""
    models = tags_response.get("models") if isinstance(tags_response, dict) else None
    names = []
    for item in models if isinstance(models, list) else []:
        name = item.get("name") if isinstance(item, dict) else None
        remote = isinstance(item, dict) and (item.get("remote_host") or item.get("remote_model"))
        if isinstance(name, str) and name and not remote and not _is_cloud_tag(name):
            names.append(name)
    return sorted(set(names))


def parse_contexts(text):
    """Parse a comma-separated list of positive context sizes into a sorted tuple without duplicates."""
    try:
        values = {int(part) for part in str(text).split(",")}
    except ValueError:
        raise ValueError("contexts must be a comma-separated list of positive integers") from None
    if not values or min(values) <= 0:
        raise ValueError("contexts must be positive integers")
    return tuple(sorted(values))


def cap_context(requested, declared):
    """Return (effective num_ctx, capped) so a request never exceeds the model's declared context window."""
    if _number(declared) is not None and declared > 0 and requested > declared:
        return int(declared), True
    return requested, False


def parse_runner_rss_gb(ps_text):
    """GiB held by llama-server processes in `ps -axo pid,rss,comm` output (RSS is in KiB), or None if absent."""
    total_kib, found = 0, False
    for line in str(ps_text).splitlines():
        parts = line.split(None, 2)
        if len(parts) != 3 or not parts[0].isdigit() or not parts[1].isdigit():
            continue
        if parts[2].strip().rsplit("/", 1)[-1] == RUNNER_NAME:
            total_kib += int(parts[1])
            found = True
    return round(total_kib / 1024 / 1024, 2) if found else None


def parse_swap(text):
    """(used, total) swap in GiB from `sysctl vm.swapusage`, or (None, None) when it cannot be parsed."""
    values = {}
    for key, amount, unit in SWAP_RE.findall(str(text)):
        values[key] = float(amount) / (1 if unit == "G" else 1024)
    if "used" not in values or "total" not in values:
        return None, None
    return round(values["used"], 2), round(values["total"], 2)


def pressure_name(level):
    return PRESSURE_NAMES.get(level, "unknown")


def processor_label(entry):
    """CPU/GPU split from an /api/ps entry: '100% GPU', '100% CPU' or e.g. '60%/40% CPU/GPU'; None if unknown."""
    if not isinstance(entry, dict):
        return None
    size, vram = _number(entry.get("size")), _number(entry.get("size_vram"))
    if not size or size <= 0 or vram is None or vram < 0:
        return None
    gpu = round(min(vram, size) / size * 100)
    if gpu >= 100:
        return "100% GPU"
    if gpu <= 0:
        return "100% CPU"
    return f"{100 - gpu}%/{gpu}% CPU/GPU"


def _sysctl(run, key):
    try:
        return run(["sysctl", "-n", key]).strip()
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def system_snapshot(run):
    """Total RAM, swap and memory pressure through the injected command runner; failures become nulls."""
    memsize = _sysctl(run, "hw.memsize")
    swap_used, swap_total = parse_swap(_sysctl(run, "vm.swapusage"))
    level = _sysctl(run, "kern.memorystatus_vm_pressure_level")
    level = int(level) if level is not None and level.isdigit() else None
    return {
        "total_ram_gb": round(int(memsize) / GIB, 2) if memsize is not None and memsize.isdigit() else None,
        "swap_used_gb": swap_used,
        "swap_total_gb": swap_total,
        "pressure_level": level,
        "pressure": pressure_name(level),
    }


def _loaded_entries(transport):
    models = transport("/api/ps").get("models")
    return [item for item in models if isinstance(item, dict)] if isinstance(models, list) else []


def unload_all(transport, sleep, timeout=UNLOAD_TIMEOUT):
    """Unload every loaded model (keep_alive 0) and wait until /api/ps is empty, or raise ProbeError."""
    requested = set()
    for _ in range(max(1, int(timeout / UNLOAD_POLL_SECONDS))):
        loaded = _loaded_entries(transport)
        if not loaded:
            return
        for entry in loaded:
            name = entry.get("model") or entry.get("name")
            if isinstance(name, str) and name not in requested:
                requested.add(name)
                transport("/api/generate", {"model": name, "keep_alive": 0})
        sleep(UNLOAD_POLL_SECONDS)
    raise ProbeError("model unload was not confirmed by /api/ps before the timeout")


def _load_payload(tag, num_ctx, thinking):
    payload = {"model": tag, "prompt": LOAD_PROMPT, "stream": False, "keep_alive": "1m",
               "options": {"num_ctx": num_ctx, "num_predict": 8}}
    if thinking:
        payload["think"] = False
    return payload


def _failed_run(requested, num_ctx, capped, error):
    return {"requested_context": requested, "num_ctx": num_ctx, "capped": capped, "status": "failed",
            "rss_gb": None, "processor": None, "load_seconds": None, "loaded_context": None,
            "pressure_level": None, "swap_used_gb": None, "error": str(error)[:MAX_ERROR_CHARS]}


def _measure(transport, run, sleep, clock, tag, thinking, requested, num_ctx, capped, unload_timeout):
    try:
        unload_all(transport, sleep, unload_timeout)
        started = clock()
        reply = transport("/api/generate", _load_payload(tag, num_ctx, thinking))
        wall = clock() - started
        entry = next((item for item in _loaded_entries(transport) if (item.get("model") or item.get("name")) == tag), None)
        rss = parse_runner_rss_gb(run(PS_COMMAND))
        if rss is None:
            raise ProbeError(f"no {RUNNER_NAME} process was found while the model was loaded")
        state = system_snapshot(run)
        load = _seconds(reply.get("load_duration"))
        return {"requested_context": requested, "num_ctx": num_ctx, "capped": capped, "status": "ok",
                "rss_gb": rss, "processor": processor_label(entry),
                "load_seconds": load if load is not None else round(wall, 1),
                "loaded_context": _number((entry or {}).get("context_length")),
                "pressure_level": state["pressure_level"], "swap_used_gb": state["swap_used_gb"]}
    except (OllamaError, ProbeError, OSError, subprocess.SubprocessError) as exc:
        return _failed_run(requested, num_ctx, capped, exc)
    finally:
        try:
            unload_all(transport, sleep, unload_timeout)
        except (OllamaError, ProbeError):
            pass  # The next probe unloads again first, and records the failure if the model is still stuck.


def _probe_model(transport, run, sleep, clock, tag, contexts, unload_timeout):
    try:
        metadata = _model_metadata(tag, transport("/api/show", {"model": tag}))
    except OllamaError as exc:
        runs = [_failed_run(context, context, False, exc) for context in contexts]
        return {"tag": tag, "parameter_size": None, "quantization": None, "context_length": None,
                "thinking": False, "runs": runs}
    declared = metadata["context_length"]
    thinking = "thinking" in metadata["capabilities"]
    runs = []
    for requested in contexts:
        num_ctx, capped = cap_context(requested, declared)
        runs.append(_measure(transport, run, sleep, clock, tag, thinking, requested, num_ctx, capped, unload_timeout))
    return {"tag": tag, "parameter_size": metadata["parameter_size"], "quantization": metadata["quantization"],
            "context_length": declared, "thinking": thinking, "runs": runs}


def collect_memory(transport, contexts, machine=DEFAULT_MACHINE, run=run_command, today=utc_today,
                   clock=time.monotonic, sleep=time.sleep, user_name=None, unload_timeout=UNLOAD_TIMEOUT):
    """Probe every local model at every context, one at a time, and return the redacted document."""
    contexts = tuple(contexts)
    version = transport("/api/version").get("version")
    tags = local_tags(transport("/api/tags"))
    try:
        unload_all(transport, sleep, unload_timeout)
    except (OllamaError, ProbeError):
        pass  # Every probe unloads first and records its own failure.
    before = system_snapshot(run)
    models = [_probe_model(transport, run, sleep, clock, tag, contexts, unload_timeout) for tag in tags]
    after = system_snapshot(run)
    document = {
        "schema": MEMORY_SCHEMA,
        "captured": today(),
        "machine": machine,
        "ollama_version": version,
        "contexts": list(contexts),
        "system": {"before": before, "after": after},
        "models": models,
        "labels": dict(LABELS),
    }
    return scrub(document, (user_name if user_name is not None else Path.home().name,))


def write_memory(document, path):
    """Write canonical JSON atomically, refusing any content that still holds a local path or blob name."""
    leak = find_forbidden(json.dumps(document, ensure_ascii=False))
    if leak:
        raise ValueError(f"memory evidence still contains a forbidden fragment: {leak}")
    return write_canonical_json(document, path)


def build_parser():
    parser = argparse.ArgumentParser(description="Measure the RAM footprint of installed local Ollama models.")
    parser.add_argument("--ollama-url", default=DEFAULT_URL, help="Loopback Ollama URL (default: %(default)s)")
    parser.add_argument("--contexts", default=",".join(str(value) for value in DEFAULT_CONTEXTS),
                        help="Comma-separated num_ctx values (default: %(default)s)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT, help="Output JSON path (default: %(default)s)")
    parser.add_argument("--machine", default=DEFAULT_MACHINE, help="Machine label (default: %(default)s)")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        transport = build_transport(args.ollama_url, REQUEST_TIMEOUT)
        contexts = parse_contexts(args.contexts)
        document = collect_memory(transport, contexts, machine=args.machine, run=run_command, sleep=time.sleep)
        print(f"Wrote {write_memory(document, args.out)}")
    except (OSError, ValueError, OllamaError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
