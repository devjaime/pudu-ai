import contextlib
import copy
from datetime import date
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from pudu_agent import talk_snapshot

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FAKE_BLOB = "/Users/tester/.ollama/models/blobs/sha256-" + "ab" * 32
FAKE_BENCH = "/opt/homebrew/bin/llama-bench"


def _machine():
    return {"os": "macos", "arch": "arm64", "model": "Mac mini", "cpu": "Apple M4", "memoryGb": 16, "unified": True}


def _record(model, stamp, tg, pp, memory, swap, rss, total, grades, elapsed):
    return {
        "schemaVersion": 1, "timestamp": stamp, "machine": _machine(),
        "model": {"id": model, "name": model, "source": "ollama", "path": FAKE_BLOB},
        "runtime": {"name": "llama-bench", "command": [FAKE_BENCH, "-m", FAKE_BLOB, "-p", "512", "-n", "128",
                                                         "-r", "3", "-o", "json"]},
        "benchmark": {"promptTokens": 512, "generationTokens": 128, "repetitions": 3,
                      "promptTokensPerSecond": pp, "generationTokensPerSecond": tg, "elapsedSeconds": elapsed},
        "resources": {"peakMemoryGb": memory, "peakSwapGb": swap, "avgCpuPercent": 12.5, "peakProcessRssGb": rss},
        "score": dict(zip(("total", "speed", "memory", "swap"), (total,) + grades)),
        "origin": "measured",
    }


HISTORY = [
    _record("big:8b", "2026-09-07T01:16:20.901Z", 19.926969, 228.929628, 14.34, 2.78, 4.94, 53, ("C", "C", "D"), 36.349),
    _record("big:8b", "2026-09-07T02:50:22.249Z", 17.78495, 218.715002, 13.77, 2.91, 4.94, 53, ("C", "C", "D"), 38.682),
    _record("tiny:1b", "2026-09-07T03:27:24.992Z", 102.738296, 2052.34127, 11.47, 2.74, 0.91, 81, ("S", "B", "D"), 5.212),
]
HARDWARE = {
    "os": "macos", "osVersion": "26.3.1", "arch": "arm64", "machineModel": "Mac mini",
    "cpu": {"name": "Apple M4", "physicalCores": 10, "logicalCores": 10, "performanceCores": 4,
            "efficiencyCores": 6, "appleSilicon": {"generation": "M4", "variant": "base"}},
    "gpu": {"name": "Apple M4", "metal": True},
    "memory": {"totalBytes": 17179869184, "availableBytes": 7809253376, "unified": True,
               "swapUsedBytes": 3285649981.44, "pressure": "Nominal"},
}
CATALOG = {
    "big:8b": {"id": "big-8b", "name": "Big 8B", "paramsBillions": 8, "url": "https://example.invalid/big"},
    "tiny:1b": {"id": "tiny-1b", "name": "Tiny 1B", "paramsBillions": 1, "url": "https://example.invalid/tiny"},
}
SIZES = {"big:8b": 5200000000, "tiny:1b": 815000000, "plain:4b": 3400000000}
ESTIMATES = {"big:8b": ("S", 5.2, 19.2), "tiny:1b": ("S", 0.65, 100)}


def _row(tag):
    row = {"local": {"id": tag, "name": tag, "source": "ollama", "digest": "8648f39daa8f",
                     "sizeBytes": SIZES[tag], "modifiedAt": "6 weeks ago"}}
    if tag in CATALOG:
        row["catalog"] = CATALOG[tag]
        grade, ram, tps = ESTIMATES[tag]
        row["compatibility"] = {"modelId": CATALOG[tag]["id"], "source": "estimated", "grade": grade,
                                "estimatedRamGb": ram, "estimatedTokensPerSecond": tps, "notes": ["note"]}
    runs = [item for item in HISTORY if item["model"]["id"] == tag]
    if runs:
        row["lastBenchmark"] = runs[-1]
    return row


MODELS = [_row("big:8b"), _row("plain:4b"), _row("tiny:1b")]
RUNTIMES = [
    {"id": "ollama", "label": "Ollama", "detected": True, "version": "0.40.13"},
    {"id": "llamacpp", "label": "llama.cpp", "detected": True},
    {"id": "lmstudio", "label": "LM Studio", "detected": False},
    {"id": "mlx", "label": "MLX", "detected": False},
    {"id": "llama-bench", "label": "llama-bench", "detected": True},
    {"id": "docker", "label": "Docker", "detected": True},
]
AGENTS = [
    {"id": "opencode", "label": "OpenCode", "bin": "opencode", "launch": "ollama launch opencode",
     "docs": "https://example.invalid/docs", "detected": True},
    {"id": "other", "label": "Other", "bin": "other", "detected": False},
]
DOCTOR = {"hardware": HARDWARE, "runtimes": RUNTIMES, "models": [row["local"] for row in MODELS],
          "catalog": [], "rows": MODELS, "recommendations": [], "history": HISTORY,
          "llamaBench": True, "networkUsed": False, "agents": AGENTS}
RECOMMEND = {"recommendations": [
    {"useCase": "Coding", "model": {"id": "phi-4-14b", "name": "Phi-4 14B", "provider": "Microsoft",
                                    "family": "Phi", "paramsBillions": 14, "url": "https://example.invalid/phi"},
     "grade": "B", "estimatedTokensPerSecond": 11},
    {"useCase": "Lightweight", "model": {"id": "llama3.2-1b", "name": "Llama 3.2 1B", "provider": "Meta",
                                         "family": "Llama", "paramsBillions": 1, "url": "https://example.invalid/l"},
     "grade": "S", "estimatedTokensPerSecond": 100},
], "agents": AGENTS}
TASKS = {"answers": {"kinds": ["code"], "scope": "installed", "priority": "balanced"}, "plans": [
    {"modelId": "big:8b", "modelName": "big:8b", "installed": True, "origin": "measured", "grade": "S",
     "kinds": ["code"], "tasks": [
         {"id": "code-review", "harnessId": "H-CODE-REVIEW", "kind": "code", "title": "Review a local diff",
          "prompt": "In OpenCode: open a git diff and ask this model to list bugs."}]}]}
SHOW = """  Model
    architecture        qwen3
    parameters          8.2B
    context length      40960
    embedding length    4096
    quantization        Q4_K_M

  Capabilities
    completion

  Parameters
    temperature       0.6
    stop              "<|im_start|>"
"""
SHOW_SMALL = SHOW.replace("8.2B", "999.89M").replace("40960", "32768").replace("qwen3", "gemma3")


def _search(repo):
    base = repo + "/"
    return {"schemaVersion": 1, "ok": True, "op": "search", "repo": repo, "query": "validate_user", "intent": "TEXT",
            "strategy": "rg", "matches": [
                {"file": base + "notes.txt", "line": 2, "text": "Do not confuse validate_user."},
                {"file": base + "auth.py", "line": 1, "text": "def validate_user(username):"},
                {"file": base + "auth.py", "line": 7, "text": "    return validate_user(username)"}],
            "tools": {"rg": {"available": True, "path": "/opt/homebrew/bin/rg", "version": "ripgrep 15.1.0"},
                      "astGrep": {"available": False, "path": None, "version": None},
                      "graph": {"available": True, "path": "python-ast", "version": "stdlib"}},
            "errors": [], "metrics": {"durationMs": 12, "matchCount": 3, "origin": "MEASURED"}, "unavailable": []}


def _edge(source, target, kind, line, confidence="EXTRACTED"):
    return {"source": source, "target": target, "type": kind, "confidence": confidence, "file": "auth.py",
            "line": line, "symbol": target.split(":")[-1], "backend": "python-ast"}


def _graph(repo):
    names = ["auth.py", "auth", "validate_user", "authenticate", "UserService", "check"]
    nodes = [{"id": f"x:{name}", "type": "function", "name": name} for name in names]
    edges = [_edge("file:auth.py", "module:auth", "definitions", 1),
             _edge("file:auth.py", "def:auth.py:validate_user", "definitions", 1),
             _edge("def:auth.py:validate_user", "name:bool", "calls", 3),
             _edge("def:auth.py:authenticate", "def:auth.py:validate_user", "calls", 7, "RESOLVED"),
             _edge("def:auth.py:check", "def:auth.py:validate_user", "calls", 12, "RESOLVED")]
    return {"schemaVersion": 1, "ok": True, "op": "graph", "repo": repo, "writtenTo": repo + "/.pudu-ai/code-graph.json",
            "backend": "python-ast", "nodes": nodes, "edges": edges,
            "metrics": {"fileCount": 1, "nodeCount": 6, "edgeCount": 5, "tokenEstimate": 80,
                        "tokenOrigin": "ESTIMATED", "durationMs": 0, "origin": "MEASURED"},
            "effort": {"label": "LOW", "score0to100": 3, "origin": "DERIVED"}, "errors": []}


PUDU_PREFIX = ("npx", "--no-install", "tsx", "src/cli/index.ts")
EXPECTED_PUDU = {
    "hardware --json --no-network", "models --json --no-network", "doctor --json --no-network",
    "history --json --no-network", "recommend --json --no-network", "tasks --for code --json --no-network",
    "repo search validate_user --repo tests/fixtures/repos/python-small --json",
}


class FakeRunner:
    """Injectable subprocess.run replacement that serves canned, redaction-test-friendly output."""

    def __init__(self, fail=None, show=None):
        self.calls = []
        self.fail = fail or {}
        self.show = show if show is not None else {"big:8b": SHOW, "tiny:1b": SHOW_SMALL}
        self.graph_copy_seen = None

    def __call__(self, argv, **kwargs):
        argv = tuple(argv)
        self.calls.append(argv)
        key = " ".join(argv[len(PUDU_PREFIX):]) if argv[:4] == PUDU_PREFIX else " ".join(argv)
        for needle, outcome in self.fail.items():
            if needle in key:
                if isinstance(outcome, BaseException):
                    raise outcome
                return SimpleNamespace(returncode=outcome[0], stdout=outcome[1], stderr="/Users/tester/secret")
        if key.startswith("ollama show "):
            tag = key.split(" ", 2)[2]
            if tag not in self.show:
                return SimpleNamespace(returncode=1, stdout="", stderr="not found")
            return SimpleNamespace(returncode=0, stdout=self.show[tag], stderr="")
        payload = {"hardware --json --no-network": HARDWARE, "models --json --no-network": MODELS,
                   "doctor --json --no-network": DOCTOR, "history --json --no-network": HISTORY,
                   "recommend --json --no-network": RECOMMEND,
                   "tasks --for code --json --no-network": TASKS}.get(key)
        if key.startswith("repo search "):
            payload = _search(str(PROJECT_ROOT / "tests/fixtures/repos/python-small"))
        elif key.startswith("repo graph "):
            repo = argv[argv.index("--repo") + 1]
            self.graph_copy_seen = (repo, os.path.isfile(os.path.join(repo, "auth.py")), kwargs.get("cwd"))
            payload = _graph(repo)
        if payload is None:
            return SimpleNamespace(returncode=2, stdout="", stderr="unknown")
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")


def _collect(runner=None, **kwargs):
    runner = runner or FakeRunner()
    snapshot = talk_snapshot.collect_snapshot(run=runner, project_root=PROJECT_ROOT, today=lambda: date(2026, 10, 31),
                                              **kwargs)
    return snapshot, runner


class OllamaShowTests(unittest.TestCase):
    def test_model_section_is_parsed_into_typed_fields(self):
        parsed = talk_snapshot.parse_ollama_show(SHOW)
        self.assertEqual(parsed, {"architecture": "qwen3", "parameters": "8.2B", "context_length": 40960,
                                  "embedding_length": 4096, "quantization": "Q4_K_M"})

    def test_other_sections_and_garbage_are_ignored(self):
        self.assertEqual(talk_snapshot.parse_ollama_show(""), {})
        self.assertEqual(talk_snapshot.parse_ollama_show("  Parameters\n    quantization   X\n"), {})


class RedactionTests(unittest.TestCase):
    def test_sensitive_keys_are_dropped_recursively(self):
        value = {"model": {"id": "a", "path": FAKE_BLOB}, "runtime": {"command": ["x"], "name": "llama-bench"},
                 "items": [{"artifactPath": "/x", "digest": "abc", "keep": 1}], "hostname": "mac", "username": "u"}
        self.assertEqual(talk_snapshot.redact(value),
                         {"model": {"id": "a"}, "runtime": {"name": "llama-bench"}, "items": [{"keep": 1}]})

    def test_absolute_paths_and_blob_names_are_removed_from_text(self):
        for text in ("see /Users/tester/x/y", "tmp /private/var/folders/ab/cd", "/var/folders/z", "/Volumes/KINGSTON/p",
                     "blob sha256-" + "0f" * 32, "at /tmp/work/file"):
            with self.subTest(text=text):
                cleaned = talk_snapshot.redact({"note": text})["note"]
                self.assertEqual(talk_snapshot.find_forbidden(cleaned), None)
        self.assertEqual(talk_snapshot.redact({"note": "7 tokens/s and a/b relative"})["note"], "7 tokens/s and a/b relative")

    def test_the_home_user_name_is_removed(self):
        self.assertNotIn("tester", talk_snapshot.redact({"note": "ran by tester"}, extra_terms=("tester",))["note"])

    def test_find_forbidden_reports_the_leak_and_the_writer_refuses_it(self):
        self.assertEqual(talk_snapshot.find_forbidden("ok text"), None)
        for leak in ("/Users/x", "/private/tmp", "/Volumes/K", "sha256-ab", "/var/folders"):
            with self.subTest(leak=leak):
                self.assertIsNotNone(talk_snapshot.find_forbidden("a " + leak))
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "out.json"
            with self.assertRaises(ValueError):
                talk_snapshot.write_snapshot({"leak": "/Users/x/y"}, target)
            self.assertFalse(target.exists())


class FormulaParsingTests(unittest.TestCase):
    """Parsing is anchored on the real TypeScript sources; nothing is hardcoded in the generator."""

    @classmethod
    def setUpClass(cls):
        cls.formulas = talk_snapshot.parse_formulas(PROJECT_ROOT)

    def test_quantization_factors_default_quant_and_grade_bands(self):
        fit = self.formulas["fit"]
        self.assertEqual(fit["quantization_gb_per_billion"],
                         {"F16": 2.0, "Q2_K": 0.4, "Q3_K_M": 0.5, "Q4_K_M": 0.65, "Q5_K_M": 0.8, "Q6_K": 0.9, "Q8_0": 1.1})
        self.assertEqual(fit["default_quantization"], "Q4_K_M")
        self.assertEqual(fit["grade_bands"], [
            {"grade": "S", "max_ratio": 0.35}, {"grade": "A", "max_ratio": 0.5}, {"grade": "B", "max_ratio": 0.7},
            {"grade": "C", "max_ratio": 0.9}, {"grade": "D", "max_ratio": 1.15}, {"grade": "F", "min_ratio_exclusive": 1.15}])
        speed = fit["tokens_per_second"]
        self.assertEqual((speed["bandwidth_guess_apple_silicon"], speed["bandwidth_guess_other"]), (100, 40))
        self.assertEqual((speed["minimum"], speed["required_gb_floor"]), (4, 1))

    def test_score_weights_thresholds_and_grade_points(self):
        score = self.formulas["score"]
        self.assertEqual({item["dimension"]: item["weight"] for item in score["dimensions"]},
                         {"speed": 35, "memory": 25, "energy": 20, "thermal": 10, "swap": 10})
        speed = next(item for item in score["dimensions"] if item["dimension"] == "speed")
        self.assertEqual(speed["thresholds"], {"S": 60, "A": 40, "B": 25, "C": 12, "D": 5, "F": 0})
        self.assertEqual(speed["input"], "generationTokensPerSecond")
        swap = next(item for item in score["dimensions"] if item["dimension"] == "swap")
        self.assertEqual((swap["input"], swap["thresholds"]["S"]), ("4 - resources.peakSwapGb", 4))
        energy = next(item for item in score["dimensions"] if item["dimension"] == "energy")
        self.assertEqual(energy["thresholds"]["B"], 1.2)
        self.assertEqual(score["grade_points"], {"S": 100, "A": 85, "B": 70, "C": 55, "D": 40, "F": 20})

    def test_presets_match_the_benchmark_presets_file(self):
        self.assertEqual(self.formulas["presets"], {
            "quick": {"prompt_tokens": 512, "generation_tokens": 128, "repetitions": 3},
            "standard": {"prompt_tokens": 2048, "generation_tokens": 256, "repetitions": 5},
            "stress": {"prompt_tokens": 4096, "generation_tokens": 512, "repetitions": 10}})

    def test_sources_are_relative_and_unparseable_files_become_unavailable(self):
        self.assertEqual(self.formulas["sources"], {
            "fit": "src/compatibility/local.ts", "score": "src/benchmark/score.ts",
            "presets": "src/benchmark/presets.ts", "grade_points": "src/compatibility/grades.ts"})
        with tempfile.TemporaryDirectory() as directory:
            for relative in self.formulas["sources"].values():
                target = Path(directory) / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("// nothing parseable\n", encoding="utf-8")
            broken = talk_snapshot.parse_formulas(Path(directory))
        for key in ("fit", "score", "presets"):
            with self.subTest(section=key):
                self.assertEqual(broken[key]["status"], "unavailable")
                self.assertTrue(broken[key]["reason"])
        missing = talk_snapshot.parse_formulas(Path("/nonexistent-root-for-test"))
        self.assertEqual(missing["fit"]["status"], "unavailable")


class SnapshotContentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snapshot, cls.runner = _collect()

    def test_top_level_shape_and_dates(self):
        self.assertEqual(self.snapshot["schema"], "pudu.talk-snapshot/v1")
        self.assertEqual(self.snapshot["captured_on"], "2026-10-31")
        self.assertEqual(set(self.snapshot), {
            "schema", "captured_on", "method", "machine", "capture_conditions", "runtimes", "models", "benchmarks",
            "estimate_vs_measured", "recommendations", "task_plans", "agents_detected", "agent_lab", "formulas"})

    def test_method_lists_plain_commands_and_states_that_no_benchmark_ran(self):
        method = self.snapshot["method"]
        self.assertFalse(method["benchmark_run_during_capture"])
        self.assertIn("pudu-ai hardware --json --no-network", method["commands"])
        self.assertIn("ollama show <installed model tag>", method["commands"])
        text = json.dumps(method)
        self.assertIsNone(talk_snapshot.find_forbidden(text))
        self.assertNotIn("npx", text)
        self.assertNotIn("benchmark --", text)

    def test_machine_keeps_stable_facts_and_moves_volatile_memory_to_capture_conditions(self):
        machine = self.snapshot["machine"]
        self.assertEqual(machine["os"], "macos")
        self.assertEqual((machine["osVersion"], machine["arch"], machine["machineModel"]), ("26.3.1", "arm64", "Mac mini"))
        self.assertEqual(machine["cpu"]["name"], "Apple M4")
        self.assertEqual((machine["gpu"], machine["metal"], machine["memoryGb"], machine["unified"]),
                         ("Apple M4", True, 16.0, True))
        self.assertNotIn("availableBytes", json.dumps(machine))
        conditions = self.snapshot["capture_conditions"]
        self.assertEqual((conditions["memory_available_gb"], conditions["memory_pressure"], conditions["swap_used_gb"]),
                         (7.3, "Nominal", 3.06))
        self.assertIn("moment of capture", conditions["note"])

    def test_runtimes_report_detection_and_versions(self):
        runtimes = self.snapshot["runtimes"]
        self.assertEqual(runtimes["ollama"], {"detected": True, "version": "0.40.13"})
        self.assertEqual(runtimes["llama-bench"], {"detected": True, "version": None})
        self.assertEqual(runtimes["mlx"], {"detected": False, "version": None})
        self.assertEqual(sorted(runtimes), ["docker", "llama-bench", "llamacpp", "lmstudio", "mlx", "ollama"])

    def test_models_combine_inventory_ollama_show_estimate_and_measured_summary(self):
        models = {item["tag"]: item for item in self.snapshot["models"]}
        self.assertEqual(sorted(models), ["big:8b", "plain:4b", "tiny:1b"])
        big = models["big:8b"]
        self.assertEqual((big["size_bytes"], big["parameters"], big["quantization"], big["context_length"]),
                         (5200000000, "8.2B", "Q4_K_M", 40960))
        self.assertEqual(big["estimate"], {"grade": "S", "required_gb": 5.2, "est_tokens_per_second": 19.2,
                                           "source": "estimated"})
        self.assertEqual(big["catalog_params_billions"], 8)
        measured = big["measured"]
        self.assertEqual(measured["runs"], 2)
        self.assertEqual(measured["measured_on"], ["2026-09-07"])
        self.assertEqual(measured["tg_tps"], {"min": 17.78, "max": 19.93})
        self.assertEqual(measured["peak_memory_gb"], {"min": 13.77, "max": 14.34})
        self.assertEqual(measured["latest"], {"score": 53, "grades": {"speed": "C", "memory": "C", "swap": "D"}})
        plain = models["plain:4b"]
        self.assertIsNone(plain["estimate"])
        self.assertIsNone(plain["measured"])
        self.assertEqual(plain["ollama_show"]["status"], "unavailable")
        self.assertIsNone(plain["quantization"])

    def test_every_benchmark_run_is_listed_with_its_own_date_and_measured_origin(self):
        runs = self.snapshot["benchmarks"]
        self.assertEqual(len(runs), 3)
        first = runs[0]
        self.assertEqual(first, {
            "model": "big:8b", "preset": "quick", "prompt_tokens": 512, "gen_tokens": 128, "repetitions": 3,
            "pp_tps": 228.93, "tg_tps": 19.93, "peak_memory_gb": 14.34, "peak_swap_gb": 2.78, "peak_rss_gb": 4.94,
            "score": 53, "grades": {"speed": "C", "memory": "C", "swap": "D"}, "elapsed_seconds": 36.35,
            "measured_on": "2026-09-07", "origin": "measured"})
        self.assertEqual([item["model"] for item in runs], ["big:8b", "big:8b", "tiny:1b"])

    def test_estimate_vs_measured_only_covers_models_with_both(self):
        pairs = self.snapshot["estimate_vs_measured"]
        self.assertEqual([item["model"] for item in pairs], ["big:8b", "tiny:1b"])
        self.assertEqual(pairs[0], {
            "model": "big:8b", "estimated": {"grade": "S", "required_gb": 5.2, "tokens_per_second": 19.2},
            "measured": {"tg_tps": {"min": 17.78, "max": 19.93}, "peak_rss_gb": {"min": 4.94, "max": 4.94},
                         "peak_memory_gb": {"min": 13.77, "max": 14.34}, "peak_swap_gb": {"min": 2.78, "max": 2.91},
                         "grades": {"speed": "C", "memory": "C", "swap": "D"}}})

    def test_recommendations_plans_and_agents(self):
        self.assertEqual(self.snapshot["recommendations"][0], {
            "use_case": "Coding", "model_id": "phi-4-14b", "model_name": "Phi-4 14B", "params_billions": 14,
            "grade": "B", "est_tokens_per_second": 11, "source": "estimated"})
        plan = self.snapshot["task_plans"]
        self.assertEqual(plan["answers"], {"kinds": ["code"], "scope": "installed", "priority": "balanced"})
        self.assertEqual(plan["plans"][0]["model"], "big:8b")
        self.assertEqual(plan["plans"][0]["tasks"][0]["harness_id"], "H-CODE-REVIEW")
        self.assertEqual(self.snapshot["agents_detected"], ["OpenCode"])

    def test_agent_lab_summarizes_search_and_graph_without_absolute_paths(self):
        lab = self.snapshot["agent_lab"]
        self.assertEqual(lab["search"]["query"], "validate_user")
        self.assertEqual((lab["search"]["intent"], lab["search"]["engine"], lab["search"]["match_count"]),
                         ("TEXT", "rg", 3))
        self.assertEqual(lab["search"]["matches"], ["auth.py:1", "auth.py:7", "notes.txt:2"])
        graph = lab["graph"]
        self.assertEqual((graph["backend"], graph["node_count"], graph["edge_count"]), ("python-ast", 6, 5))
        self.assertEqual(graph["edge_kinds"], {"calls": 3, "definitions": 2})
        self.assertEqual(graph["calls_into_validate_user"], [
            {"from": "authenticate", "file": "auth.py", "line": 7}, {"from": "check", "file": "auth.py", "line": 12}])
        self.assertEqual(graph["token_estimate"], {"value": 80, "origin": "ESTIMATED"})
        self.assertEqual(graph["effort"], {"label": "LOW", "score": 3, "origin": "DERIVED"})
        self.assertFalse(lab["structural_available"])

    def test_graph_runs_on_a_temporary_copy_never_inside_the_repository(self):
        repo, had_files, cwd = self.runner.graph_copy_seen
        fixture = PROJECT_ROOT / "tests/fixtures/repos/python-small"
        self.assertTrue(had_files)
        self.assertNotEqual(Path(repo).resolve(), fixture.resolve())
        self.assertNotIn(str(PROJECT_ROOT), repo)
        self.assertEqual(Path(cwd).resolve(), PROJECT_ROOT.resolve())
        self.assertFalse(Path(repo).exists(), "temporary copy must be removed after the run")

    def test_formulas_come_from_the_real_sources(self):
        self.assertEqual(self.snapshot["formulas"]["fit"]["quantization_gb_per_billion"]["Q4_K_M"], 0.65)
        self.assertEqual(self.snapshot["formulas"]["presets"]["quick"]["repetitions"], 3)

    def test_output_contains_no_local_paths_blob_names_or_urls(self):
        text = json.dumps(self.snapshot)
        self.assertIsNone(talk_snapshot.find_forbidden(text))
        for needle in ("/Users", "/private", "/Volumes", "sha256-", "tester", "llama-bench\", \"-m", "http"):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, text)

    def test_identical_inputs_give_byte_identical_files(self):
        other, _ = _collect()
        with tempfile.TemporaryDirectory() as directory:
            first = talk_snapshot.write_snapshot(self.snapshot, Path(directory) / "a.json")
            second = talk_snapshot.write_snapshot(other, Path(directory) / "b.json")
            self.assertEqual(first.read_bytes(), second.read_bytes())
            raw = first.read_text(encoding="utf-8")
        self.assertTrue(raw.endswith("}\n"))
        self.assertEqual(raw, json.dumps(json.loads(raw), indent=2, sort_keys=True, ensure_ascii=False) + "\n")


class AllowlistTests(unittest.TestCase):
    def test_only_the_fixed_read_only_commands_are_ever_invoked(self):
        _, runner = _collect()
        seen = set()
        for argv in runner.calls:
            if argv[:4] == PUDU_PREFIX:
                key = " ".join(argv[4:])
                if key.startswith("repo graph "):
                    self.assertEqual(argv[4:6] + argv[6:7] + argv[8:], ("repo", "graph", "--repo", "--json"))
                    key = "repo graph"
                seen.add(key)
            else:
                seen.add(" ".join(argv))
        expected = EXPECTED_PUDU | {"repo graph", "ollama show big:8b", "ollama show plain:4b", "ollama show tiny:1b"}
        self.assertEqual(seen, expected)
        joined = " ".join(" ".join(argv[4:] if argv[:4] == PUDU_PREFIX else argv) for argv in runner.calls)
        for forbidden in ("benchmark", "setup", "launch", "install", "--link", "--yes", "task run", " compare"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, joined)

    def test_the_guard_rejects_anything_outside_the_allowlist(self):
        for argv in (PUDU_PREFIX + ("benchmark", "--json"), PUDU_PREFIX + ("setup",), PUDU_PREFIX + ("hardware", "--yes"),
                     PUDU_PREFIX + ("recommend", "--install", "--yes"), PUDU_PREFIX + ("task", "run"),
                     PUDU_PREFIX + ("launch", "opencode"), ("ollama", "run", "x"), ("ollama", "pull", "x"),
                     ("ollama", "show", "x; rm -rf"), ("rm", "-rf", "/"), PUDU_PREFIX + ("repo", "graph", "--yes")):
            with self.subTest(argv=argv), self.assertRaises(ValueError):
                talk_snapshot.check_allowed(argv)
        talk_snapshot.check_allowed(PUDU_PREFIX + ("hardware", "--json", "--no-network"))
        talk_snapshot.check_allowed(("ollama", "show", "qwen3:8b"))

    def test_collection_uses_a_timeout_on_every_command(self):
        timeouts = []

        class Spy(FakeRunner):
            def __call__(self, argv, **kwargs):
                timeouts.append(kwargs.get("timeout"))
                return super().__call__(argv, **kwargs)

        _collect(Spy())
        self.assertTrue(timeouts)
        self.assertEqual(set(timeouts), {talk_snapshot.COMMAND_TIMEOUT})


class FailureTests(unittest.TestCase):
    def test_a_failing_command_marks_only_its_sections_unavailable(self):
        snapshot, _ = _collect(FakeRunner(fail={"hardware --json": (1, "")}))
        self.assertEqual(snapshot["machine"]["status"], "unavailable")
        self.assertIn("exit code 1", snapshot["machine"]["reason"])
        self.assertEqual(snapshot["capture_conditions"]["status"], "unavailable")
        self.assertEqual(snapshot["runtimes"]["ollama"]["detected"], True)
        self.assertIsNone(talk_snapshot.find_forbidden(json.dumps(snapshot)))

    def test_timeouts_missing_binaries_and_bad_json_are_reported_without_leaking_details(self):
        runner = FakeRunner(fail={"history --json": subprocess.TimeoutExpired(["x"], 60),
                                  "recommend --json": FileNotFoundError("/Users/tester/npx"),
                                  "doctor --json": (0, "not json /Users/tester"),
                                  "tasks --for": (0, "[1, 2")})
        snapshot, _ = _collect(runner)
        self.assertEqual(snapshot["benchmarks"]["status"], "unavailable")
        self.assertIn("timed out", snapshot["benchmarks"]["reason"])
        self.assertEqual(snapshot["recommendations"]["status"], "unavailable")
        self.assertIn("not found", snapshot["recommendations"]["reason"])
        self.assertEqual(snapshot["runtimes"]["status"], "unavailable")
        self.assertEqual(snapshot["task_plans"]["status"], "unavailable")
        self.assertIn("invalid JSON", snapshot["task_plans"]["reason"])
        self.assertEqual(snapshot["agents_detected"]["status"], "unavailable")
        self.assertEqual(snapshot["estimate_vs_measured"]["status"], "unavailable")
        self.assertIsNone(talk_snapshot.find_forbidden(json.dumps(snapshot)))

    def test_models_failure_skips_ollama_show_and_agent_lab_failures_are_isolated(self):
        runner = FakeRunner(fail={"models --json": (1, ""), "repo search": (1, ""), "repo graph": (1, "")})
        snapshot, _ = _collect(runner)
        self.assertEqual(snapshot["models"]["status"], "unavailable")
        self.assertFalse([argv for argv in runner.calls if argv[:2] == ("ollama", "show")])
        self.assertEqual(snapshot["agent_lab"]["search"]["status"], "unavailable")
        self.assertEqual(snapshot["agent_lab"]["graph"]["status"], "unavailable")
        self.assertIsNone(snapshot["agent_lab"]["structural_available"])
        self.assertEqual(snapshot["machine"]["os"], "macos")

    def test_formula_source_problems_do_not_abort_the_capture(self):
        with patch.object(talk_snapshot, "parse_formulas", return_value={"fit": {"status": "unavailable", "reason": "x"}}):
            snapshot, _ = _collect()
        self.assertEqual(snapshot["formulas"]["fit"]["status"], "unavailable")


class CommandLineTests(unittest.TestCase):
    def test_default_output_is_the_evidence_directory(self):
        self.assertEqual(talk_snapshot.DEFAULT_OUTPUT, PROJECT_ROOT / "docs/demos/pycon-2026/evidence/pudu-ai-snapshot.json")
        self.assertEqual(talk_snapshot.SNAPSHOT_SCHEMA, "pudu.talk-snapshot/v1")

    def test_main_writes_the_collected_snapshot(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
                talk_snapshot, "collect_snapshot", return_value=copy.deepcopy({"schema": "x"})) as collect:
            target = Path(directory) / "nested" / "snap.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(talk_snapshot.main(["--output", str(target)]), 0)
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"schema": "x"})
            collect.assert_called_once()


if __name__ == "__main__":
    unittest.main()
