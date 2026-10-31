"""Redacted snapshot of real pudu-ai data for the PyCon talk chapters.

Only a fixed allowlist of read-only commands is ever run (never a benchmark, setup, launch or install).
Everything written is built from explicit fields, then redacted: no absolute paths, blob names, digests,
hostnames or user names. Formulas are parsed from the pudu-ai TypeScript sources, never hardcoded.
"""

import argparse
from collections import Counter
from datetime import date
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from pudu_agent.transformers_repo_profile import write_profile as write_canonical_json

SNAPSHOT_SCHEMA = "pudu.talk-snapshot/v1"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = PROJECT_ROOT / "docs/demos/pycon-2026/evidence/pudu-ai-snapshot.json"
COMMAND_TIMEOUT = 60
PUDU_PREFIX = ("npx", "--no-install", "tsx", "src/cli/index.ts")
FIXTURE = "tests/fixtures/repos/python-small"
SEARCH_QUERY = "validate_user"
PUDU_COMMANDS = {
    "hardware": ("hardware", "--json", "--no-network"),
    "models": ("models", "--json", "--no-network"),
    "doctor": ("doctor", "--json", "--no-network"),
    "history": ("history", "--json", "--no-network"),
    "recommend": ("recommend", "--json", "--no-network"),
    "tasks": ("tasks", "--for", "code", "--json", "--no-network"),
    "search": ("repo", "search", SEARCH_QUERY, "--repo", FIXTURE, "--json"),
}
GRAPH_SHAPE = ("repo", "graph", "--repo")
ALLOWED_PUDU_ARGS = frozenset(PUDU_COMMANDS.values())
TAG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
METHOD_COMMANDS = (
    "pudu-ai hardware --json --no-network",
    "pudu-ai models --json --no-network",
    "pudu-ai doctor --json --no-network",
    "pudu-ai history --json --no-network",
    "pudu-ai recommend --json --no-network",
    "pudu-ai tasks --for code --json --no-network",
    "ollama show <installed model tag>",
    f"pudu-ai repo search {SEARCH_QUERY} --repo {FIXTURE} --json",
    f"pudu-ai repo graph --repo <temporary copy of {FIXTURE}> --json",
)
DROP_KEYS = frozenset({"path", "command", "artifactPath", "digest", "sha256", "hostname", "host", "username",
                       "serial", "serialNumber"})
FORBIDDEN = ("/Users", "/private", "/Volumes", "/var/", "/tmp/", "/home/", "sha256-")
PATH_RE = re.compile(r"(?<![\w.])/(?:Users|private|var|Volumes|tmp|home|opt|etc|usr)(?:/[^\s\"',;]*)?")
BLOB_RE = re.compile(r"sha256[-:][0-9a-fA-F]{8,}")
GIB = 2 ** 30
SHOW_FIELDS = {"architecture": ("architecture", str), "parameters": ("parameters", str),
               "context length": ("context_length", int), "embedding length": ("embedding_length", int),
               "quantization": ("quantization", str)}
FORMULA_SOURCES = {"fit": "src/compatibility/local.ts", "score": "src/benchmark/score.ts",
                   "presets": "src/benchmark/presets.ts", "grade_points": "src/compatibility/grades.ts"}


def _unavailable(reason):
    return {"status": "unavailable", "reason": reason}


def check_allowed(argv):
    """Raise ValueError unless argv is one of the fixed read-only commands."""
    argv = tuple(argv)
    if argv[:4] == PUDU_PREFIX:
        rest = argv[4:]
        if rest in ALLOWED_PUDU_ARGS:
            return
        if len(rest) == 5 and rest[:3] == GRAPH_SHAPE and rest[3] and not rest[3].startswith("-") \
                and rest[4] == "--json":
            return
    elif len(argv) == 3 and argv[:2] == ("ollama", "show") and TAG_RE.fullmatch(argv[2]):
        return
    raise ValueError("command is not in the read-only allowlist")


def _run(run, argv, cwd, parse_json=True):
    """Run one allowlisted command; return (output, None) or (None, short reason without local details)."""
    check_allowed(argv)
    try:
        result = run(list(argv), cwd=str(cwd), capture_output=True, text=True, timeout=COMMAND_TIMEOUT, check=False)
    except subprocess.TimeoutExpired:
        return None, f"timed out after {COMMAND_TIMEOUT} s"
    except FileNotFoundError:
        return None, "command not found"
    except OSError:
        return None, "command could not be started"
    if result.returncode != 0:
        return None, f"exit code {result.returncode}"
    if not parse_json:
        return result.stdout, None
    try:
        return json.loads(result.stdout), None
    except ValueError:
        return None, "invalid JSON output"


def parse_ollama_show(text):
    """Parse the 'Model' table of `ollama show` into typed fields."""
    fields, section = {}, None
    for line in text.splitlines():
        header = re.match(r"^ {2}(\S.*?)\s*$", line)
        if header:
            section = header.group(1)
            continue
        row = re.match(r"^ {4}([a-z ]+?)\s{2,}(\S.*?)\s*$", line)
        if section == "Model" and row and row.group(1) in SHOW_FIELDS:
            key, cast = SHOW_FIELDS[row.group(1)]
            try:
                fields[key] = cast(row.group(2))
            except ValueError:
                continue
    return fields


def find_forbidden(text):
    """Return the first forbidden fragment found in text, or None."""
    return next((fragment for fragment in FORBIDDEN if fragment in text), None)


def _redact_text(text, extra_terms):
    text = BLOB_RE.sub("[blob]", PATH_RE.sub("[path]", text))
    for term in extra_terms:
        if len(term) >= 3:
            text = re.sub(rf"\b{re.escape(term)}\b", "[user]", text)
    return text


def redact(value, extra_terms=()):
    """Drop sensitive keys and scrub paths, blob names and user names from every string."""
    if isinstance(value, dict):
        return {key: redact(child, extra_terms) for key, child in value.items() if key not in DROP_KEYS}
    if isinstance(value, (list, tuple)):
        return [redact(child, extra_terms) for child in value]
    if isinstance(value, str):
        return _redact_text(value, extra_terms)
    return value


def _number(text):
    number = float(text)
    return int(number) if number.is_integer() and "." not in text else number


def _read(root, relative):
    try:
        return (Path(root) / relative).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        raise ValueError(f"source file {relative} is not readable") from None


def _parse_fit(text):
    block = re.search(r"const quantFactor: Record<string, number> = \{(.*?)\};", text, re.DOTALL)
    factors = {name: _number(value) for name, value in re.findall(r"(\w+):\s*([0-9.]+),", block.group(1))} if block else {}
    default = re.search(r'function estimateModelRamGb\([^)]*quant = "(\w+)"', text)
    bands = [{"grade": grade, "max_ratio": _number(limit)}
             for limit, grade in re.findall(r'ratio <= ([0-9.]+)\) grade = "([SA-F])"', text)]
    last = re.search(r'else grade = "([A-F])"', text)
    speed = re.search(r"appleSilicon \? (\d+) : (\d+)", text)
    floor = re.search(r"Math\.max\((\d+), bandwidthGuess / Math\.max\(required, (\d+)\)\)", text)
    if not (factors and default and bands and last and speed and floor):
        raise ValueError("fit formula anchors were not found")
    bands.append({"grade": last.group(1), "min_ratio_exclusive": bands[-1]["max_ratio"]})
    return {
        "quantization_gb_per_billion": dict(sorted(factors.items())),
        "default_quantization": default.group(1),
        "required_gb": "paramsBillions * quantization_gb_per_billion",
        "grade_bands": bands,
        "ratio": "required_gb / total_memory_gb",
        "tokens_per_second": {
            "bandwidth_guess_apple_silicon": int(speed.group(1)), "bandwidth_guess_other": int(speed.group(2)),
            "minimum": int(floor.group(1)), "required_gb_floor": int(floor.group(2)),
            "expression": "max(minimum, bandwidth_guess / max(required_gb, required_gb_floor))",
            "none_for_grade_f": bool(re.search(r'grade === "F" \? undefined', text)),
        },
    }


def _thresholds(text):
    found = re.search(r"gradeFromThresholds\(\s*(.*?),\s*\{(.*?)\}\s*\)", text, re.DOTALL)
    if not found:
        return None, None
    values = {grade: _number(value) for grade, value in re.findall(r"([SABCDF]):\s*(-?[0-9.]+)", found.group(2))}
    return " ".join(found.group(1).split()), values


def _parse_score(text, grades_text):
    array = re.search(r"const dimensions: DimensionScore\[\] = \[(.*?)\n  \];", text, re.DOTALL)
    dimensions = []
    for name, block, weight in re.findall(r'key: "(\w+)"(.*?)weight: (\d+)', array.group(1) if array else "", re.DOTALL):
        expression, thresholds = _thresholds(block)
        if thresholds is None and name == "energy":
            expression, thresholds = _thresholds(text[text.find("function energyGrade"):])
            efficiency = re.search(r"const efficiency = (.+?);", text)
            expression = efficiency.group(1) if efficiency else expression
        dimensions.append({"dimension": name, "weight": int(weight), "input": expression, "thresholds": thresholds})
    if not dimensions or any(item["thresholds"] is None for item in dimensions):
        raise ValueError("score weights or thresholds were not found")
    points = re.search(r"\{\s*S:\s*(\d+),\s*A:\s*(\d+),\s*B:\s*(\d+),\s*C:\s*(\d+),\s*D:\s*(\d+),\s*F:\s*(\d+)\s*\}\[grade\]",
                       grades_text)
    combined = re.search(r"gradeToScore\(d\.grade!\) \* \(d\.weight / weightSum\)", text)
    return {
        "dimensions": dimensions,
        "grade_points": dict(zip("SABCDF", map(int, points.groups()))) if points else _unavailable("grade points not found"),
        "total": "sum(grade_points * weight / sum of measured weights), rounded" if combined else None,
    }


def _parse_presets(text):
    found = re.findall(r'(\w+): \{ name: "\1", promptTokens: (\d+), generationTokens: (\d+), repetitions: (\d+) \}', text)
    if not found:
        raise ValueError("presets were not found")
    return {name: {"prompt_tokens": int(prompt), "generation_tokens": int(generation), "repetitions": int(repetitions)}
            for name, prompt, generation, repetitions in found}


def parse_formulas(project_root):
    """Parse fit, score and preset constants from the pudu-ai TypeScript sources."""
    def section(parse, *relatives):
        try:
            return parse(*(_read(project_root, relative) for relative in relatives))
        except ValueError as error:
            return _unavailable(str(error))

    return {
        "fit": section(_parse_fit, FORMULA_SOURCES["fit"]),
        "score": section(_parse_score, FORMULA_SOURCES["score"], FORMULA_SOURCES["grade_points"]),
        "presets": section(_parse_presets, FORMULA_SOURCES["presets"]),
        "sources": dict(FORMULA_SOURCES),
    }


def _machine(hardware):
    cpu, memory = hardware.get("cpu") or {}, hardware.get("memory") or {}
    gpu = hardware.get("gpu") or {}
    machine = {
        "os": hardware.get("os"), "osVersion": hardware.get("osVersion"), "arch": hardware.get("arch"),
        "machineModel": hardware.get("machineModel"),
        "cpu": {key: cpu.get(key) for key in ("name", "physicalCores", "logicalCores", "performanceCores",
                                              "efficiencyCores")},
        "gpu": gpu.get("name"), "metal": gpu.get("metal"),
        "memoryGb": round(memory.get("totalBytes", 0) / GIB, 1), "unified": memory.get("unified"),
    }
    conditions = {
        "note": "These values describe the moment of capture, not a fixed property of the machine.",
        "memory_available_gb": round(memory.get("availableBytes", 0) / GIB, 1),
        "memory_pressure": memory.get("pressure"),
        "swap_used_gb": round(memory.get("swapUsedBytes", 0) / GIB, 2),
    }
    return machine, conditions


def _range(values):
    return {"min": round(min(values), 2), "max": round(max(values), 2)}


def _preset_name(record, presets):
    shape = {"prompt_tokens": record["benchmark"].get("promptTokens"),
             "generation_tokens": record["benchmark"].get("generationTokens"),
             "repetitions": record["benchmark"].get("repetitions")}
    return next((name for name, preset in presets.items() if preset == shape), "custom")


def _benchmarks(history, presets):
    runs = []
    for record in history:
        bench, resources, score = record["benchmark"], record.get("resources") or {}, record.get("score") or {}
        runs.append((record["timestamp"], {
            "model": record["model"]["id"], "preset": _preset_name(record, presets) if presets else None,
            "prompt_tokens": bench.get("promptTokens"), "gen_tokens": bench.get("generationTokens"),
            "repetitions": bench.get("repetitions"), "pp_tps": round(bench["promptTokensPerSecond"], 2),
            "tg_tps": round(bench["generationTokensPerSecond"], 2),
            "peak_memory_gb": resources.get("peakMemoryGb"), "peak_swap_gb": resources.get("peakSwapGb"),
            "peak_rss_gb": resources.get("peakProcessRssGb"), "score": score.get("total"),
            "grades": {key: value for key, value in score.items() if key != "total"},
            "elapsed_seconds": round(bench.get("elapsedSeconds", 0), 2), "measured_on": record["timestamp"][:10],
            "origin": record.get("origin", "measured")}))
    return [run for _, run in sorted(runs, key=lambda item: (item[0], item[1]["model"]))]


def _measured_summary(runs):
    if not runs:
        return None
    return {
        "runs": len(runs), "measured_on": sorted({run["measured_on"] for run in runs}),
        "tg_tps": _range([run["tg_tps"] for run in runs]), "pp_tps": _range([run["pp_tps"] for run in runs]),
        "peak_memory_gb": _range([run["peak_memory_gb"] for run in runs]),
        "peak_swap_gb": _range([run["peak_swap_gb"] for run in runs]),
        "peak_rss_gb": _range([run["peak_rss_gb"] for run in runs]),
        "latest": {"score": runs[-1]["score"], "grades": runs[-1]["grades"]},
    }


def _models(rows, shows, runs_by_model, history_reason):
    models = []
    for row in rows:
        local, tag = row["local"], row["local"]["id"]
        fit, parsed, reason = row.get("compatibility"), shows.get(tag), None
        if parsed is None:
            reason = "ollama show was not available"
        elif not parsed:
            reason = "no model table in ollama show output"
        elif isinstance(parsed, str):
            reason, parsed = parsed, {}
        parsed = parsed if isinstance(parsed, dict) else {}
        models.append({
            "tag": tag, "size_bytes": local.get("sizeBytes"), "architecture": parsed.get("architecture"),
            "parameters": parsed.get("parameters"), "quantization": parsed.get("quantization"),
            "context_length": parsed.get("context_length"),
            "catalog_params_billions": (row.get("catalog") or {}).get("paramsBillions"),
            "ollama_show": {"status": "ok"} if reason is None else _unavailable(reason),
            "estimate": None if not fit else {
                "grade": fit.get("grade"), "required_gb": fit.get("estimatedRamGb"),
                "est_tokens_per_second": fit.get("estimatedTokensPerSecond"), "source": "estimated"},
            "measured": _unavailable(history_reason) if history_reason else _measured_summary(runs_by_model.get(tag, [])),
        })
    return sorted(models, key=lambda item: item["tag"])


def _estimate_vs_measured(models):
    pairs = []
    for model in models:
        estimate, measured = model["estimate"], model["measured"]
        if estimate and measured and "runs" in measured:
            pairs.append({
                "model": model["tag"],
                "estimated": {"grade": estimate["grade"], "required_gb": estimate["required_gb"],
                              "tokens_per_second": estimate["est_tokens_per_second"]},
                "measured": {key: measured[key] for key in ("tg_tps", "peak_rss_gb", "peak_memory_gb", "peak_swap_gb")}
                | {"grades": measured["latest"]["grades"]}})
    return pairs


def _recommendations(data):
    return [{"use_case": item.get("useCase"), "model_id": item["model"]["id"], "model_name": item["model"]["name"],
             "params_billions": item["model"].get("paramsBillions"), "grade": item.get("grade"),
             "est_tokens_per_second": item.get("estimatedTokensPerSecond"), "source": "estimated"}
            for item in data["recommendations"]]


def _task_plans(data):
    plans = [{"model": plan["modelId"], "installed": plan.get("installed"), "origin": plan.get("origin"),
              "grade": plan.get("grade"), "kinds": plan.get("kinds"),
              "tasks": [{"id": task["id"], "harness_id": task.get("harnessId"), "kind": task.get("kind"),
                         "title": task.get("title"), "prompt": task.get("prompt")} for task in plan.get("tasks", [])]}
             for plan in data["plans"]]
    return {"answers": data["answers"], "plans": plans}


def _relative(file, repo):
    relative = os.path.relpath(file, repo)
    return os.path.basename(file) if relative.startswith("..") else relative


def _search_summary(data):
    repo = data.get("repo", "")
    matches = sorted((_relative(item["file"], repo), item["line"]) for item in data.get("matches", []))
    return {"query": data.get("query"), "intent": data.get("intent"), "engine": data.get("strategy"),
            "match_count": (data.get("metrics") or {}).get("matchCount", len(matches)),
            "matches": [f"{file}:{line}" for file, line in matches]}


def _graph_summary(data):
    metrics, effort = data.get("metrics") or {}, data.get("effort") or {}
    calls = sorted((edge["file"], edge["line"], edge["source"].split(":")[-1]) for edge in data["edges"]
                   if edge["type"] == "calls" and edge["target"].startswith("def:")
                   and edge["target"].endswith(f":{SEARCH_QUERY}"))
    return {"backend": data.get("backend"), "node_count": metrics.get("nodeCount", len(data["nodes"])),
            "edge_count": metrics.get("edgeCount", len(data["edges"])),
            "edge_kinds": dict(sorted(Counter(edge["type"] for edge in data["edges"]).items())),
            "calls_into_validate_user": [{"from": name, "file": file, "line": line} for file, line, name in calls],
            "token_estimate": {"value": metrics.get("tokenEstimate"), "origin": metrics.get("tokenOrigin")},
            "effort": {"label": effort.get("label"), "score": effort.get("score0to100"), "origin": effort.get("origin")}}


def _agent_lab(run, root):
    search, reason = _run(run, PUDU_PREFIX + PUDU_COMMANDS["search"], root)
    summary = {"search": _unavailable(reason) if reason else _search_summary(search)}
    graph_reason = "fixture not found"
    graph = None
    fixture = Path(root) / FIXTURE
    if fixture.is_dir():
        with tempfile.TemporaryDirectory(prefix="pudu-snapshot-") as directory:
            copy = Path(directory) / fixture.name
            shutil.copytree(fixture, copy, ignore=shutil.ignore_patterns(".pudu-ai"))
            graph, graph_reason = _run(run, PUDU_PREFIX + GRAPH_SHAPE + (str(copy), "--json"), root)
    summary["graph"] = _unavailable(graph_reason) if graph_reason else _graph_summary(graph)
    tools = (search or {}).get("tools") or {}
    summary["structural_available"] = None if reason else bool((tools.get("astGrep") or {}).get("available"))
    return summary


def _section(source, build):
    """Build one section from a (data, reason) pair, or mark it unavailable with the command's reason."""
    data, reason = source
    return _unavailable(reason) if reason else build(data)


def collect_snapshot(run=subprocess.run, project_root=PROJECT_ROOT, today=date.today, user_name=None):
    """Run the allowlisted commands and return the redacted snapshot dictionary."""
    root = Path(project_root)
    raw = {name: _run(run, PUDU_PREFIX + PUDU_COMMANDS[name], root)
           for name in ("hardware", "models", "doctor", "history", "recommend", "tasks")}
    formulas = parse_formulas(root)
    presets = formulas.get("presets") or {}
    presets = {} if "status" in presets else presets

    hardware, reason = raw["hardware"]
    machine, conditions = (_unavailable(reason),) * 2 if reason else _machine(hardware)

    history, history_reason = raw["history"]
    runs = [] if history_reason else _benchmarks(history, presets)
    runs_by_model = {}
    for run_record in runs:
        runs_by_model.setdefault(run_record["model"], []).append(run_record)

    rows, models_reason = raw["models"]
    if models_reason:
        models = _unavailable(models_reason)
    else:
        shows = {}
        for row in rows:
            if row["local"].get("source") == "ollama" and TAG_RE.fullmatch(row["local"]["id"]):
                output, show_reason = _run(run, ("ollama", "show", row["local"]["id"]), root, parse_json=False)
                shows[row["local"]["id"]] = show_reason if show_reason else parse_ollama_show(output)
        models = _models(rows, shows, runs_by_model, history_reason)

    doctor, doctor_reason = raw["doctor"]
    runtimes = _unavailable(doctor_reason) if doctor_reason else {
        item["id"]: {"detected": bool(item.get("detected")), "version": item.get("version")}
        for item in sorted(doctor["runtimes"], key=lambda item: item["id"])}
    agents = doctor["agents"] if not doctor_reason else (raw["recommend"][0] or {}).get("agents")
    if estimate_reason := (models_reason or history_reason):
        estimate_vs_measured = _unavailable(estimate_reason)
    else:
        estimate_vs_measured = _estimate_vs_measured(models)

    snapshot = {
        "schema": SNAPSHOT_SCHEMA, "captured_on": today().isoformat(),
        "method": {"commands": list(METHOD_COMMANDS), "benchmark_run_during_capture": False,
                   "note": "Read-only commands only; benchmark values were measured earlier and keep their own dates."},
        "machine": machine, "capture_conditions": conditions, "runtimes": runtimes, "models": models,
        "benchmarks": _unavailable(history_reason) if history_reason else runs,
        "estimate_vs_measured": estimate_vs_measured,
        "recommendations": _section(raw["recommend"], _recommendations),
        "task_plans": _section(raw["tasks"], _task_plans),
        "agents_detected": sorted(item["label"] for item in agents if item.get("detected"))
        if agents is not None else _unavailable("agent inventory was not available"),
        "agent_lab": _agent_lab(run, root), "formulas": formulas,
    }
    return redact(snapshot, (user_name if user_name is not None else Path.home().name,))


def write_snapshot(snapshot, path):
    """Write canonical JSON atomically, refusing any content that still holds a local path or blob name."""
    leak = find_forbidden(json.dumps(snapshot, ensure_ascii=False))
    if leak:
        raise ValueError(f"snapshot still contains a forbidden fragment: {leak}")
    return write_canonical_json(snapshot, path)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Capture a redacted pudu-ai snapshot for the PyCon talk.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Snapshot JSON path (default: %(default)s)")
    args = parser.parse_args(argv)
    try:
        snapshot = collect_snapshot()
        print(f"Wrote {write_snapshot(snapshot, args.output)}")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
