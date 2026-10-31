import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pudu_agent import model_memory_probe as probe
from pudu_agent.model_client import OllamaError

GIB = 1024 ** 3
PS_HEADER = "  PID    RSS COMM\n"


def ps_output(*rows):
    return PS_HEADER + "".join(f"{pid:>5} {rss:>8} {comm}\n" for pid, rss, comm in rows)


RUNNER = "/opt/homebrew/Cellar/ollama/0.30.11/libexec/lib/ollama/llama-server"
SWAP_TEXT = "total = 8192.00M  used = 7089.81M  free = 1102.19M  (encrypted)"

MODELS = {
    "alpha:1b": {"parameter_size": "1B", "quantization": "Q4_K_M", "context": 32768, "capabilities": ["completion"]},
    "beta:8b": {"parameter_size": "8.2B", "quantization": "Q4_K_M", "context": 40960,
                "capabilities": ["completion", "thinking"]},
    "tiny:1b": {"parameter_size": "1B", "quantization": "Q8_0", "context": 2048, "capabilities": ["completion"]},
}
# RSS in KiB per (tag, num_ctx) for the fake runner.
RSS_KIB = {("alpha:1b", 4096): 1 * GIB // 1024, ("alpha:1b", 32768): 2 * GIB // 1024,
           ("beta:8b", 4096): 6 * GIB // 1024, ("beta:8b", 32768): 9 * GIB // 1024,
           ("tiny:1b", 2048): GIB // 2 // 1024}


class FakeOllama:
    """In-memory Ollama: records every call in order and reports a runner only while a model is loaded."""

    def __init__(self, tags=None, fail=(), stuck_polls=0, models=MODELS):
        self.calls = []
        self.models = models
        self.tags = list(models) if tags is None else tags
        self.fail = set(fail)
        self.loaded = {}
        self.stuck = {}
        self.stuck_polls = stuck_polls

    def __call__(self, path, payload=None):
        self.calls.append((path, payload))
        if path == "/api/version":
            return {"version": "0.30.11"}
        if path == "/api/tags":
            return {"models": [{"name": tag, "details": {}} for tag in self.tags]}
        if path == "/api/show":
            info = self.models[payload["model"]]
            return {"details": {"parameter_size": info["parameter_size"], "quantization_level": info["quantization"],
                                "family": "fam"},
                    "model_info": {"general.architecture": "fam", "fam.context_length": info["context"]},
                    "capabilities": info["capabilities"]}
        if path == "/api/ps":
            visible = dict(self.loaded)
            for tag, remaining in list(self.stuck.items()):
                if remaining > 0:
                    self.stuck[tag] = remaining - 1
                    visible[tag] = {"size": 100, "size_vram": 100, "context_length": 1}
            return {"models": [{"name": tag, "model": tag, **entry} for tag, entry in visible.items()]}
        if path == "/api/generate":
            tag = payload["model"]
            if payload.get("keep_alive") == 0:
                self.loaded.pop(tag, None)
                self.stuck[tag] = self.stuck_polls
                return {"done": True, "done_reason": "unload"}
            num_ctx = payload["options"]["num_ctx"]
            if (tag, num_ctx) in self.fail:
                raise OllamaError("Ollama request failed: HTTP Error 500: model runner has unexpectedly stopped")
            self.loaded[tag] = {"size": 1000, "size_vram": 1000, "context_length": num_ctx}
            return {"done": True, "load_duration": 2_340_000_000, "response": "ok"}
        raise AssertionError(f"unexpected call {path}")

    def run(self, argv):
        if argv[0] == "ps":
            rows = [(1, 1000, "/Applications/Ollama.app/Contents/Resources/ollama")]
            for tag, entry in self.loaded.items():
                rows.append((777, RSS_KIB[(tag, entry["context_length"])], RUNNER))
            return ps_output(*rows)
        if argv == ["sysctl", "-n", "hw.memsize"]:
            return str(16 * GIB) + "\n"
        if argv == ["sysctl", "-n", "vm.swapusage"]:
            return SWAP_TEXT + "\n"
        if argv == ["sysctl", "-n", "kern.memorystatus_vm_pressure_level"]:
            return "1\n"
        raise AssertionError(f"unexpected command {argv}")


def collect(ollama, contexts=(4096, 32768), **overrides):
    options = {"run": ollama.run, "today": lambda: "2026-10-31", "sleep": lambda _seconds: None,
               "clock": iter(range(0, 10_000, 3)).__next__, "user_name": "tester"}
    options.update(overrides)
    return probe.collect_memory(ollama, contexts, "Mac mini M4 16 GB", **options)


class EndpointAndModelTests(unittest.TestCase):
    def test_only_loopback_endpoints_are_accepted(self):
        probe.build_transport("http://127.0.0.1:11435")
        for url in ("http://example.com:11434", "https://127.0.0.1:11435", "http://10.0.0.5:11434"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                probe.build_transport(url)

    def test_cloud_tags_never_enter_the_model_list(self):
        ollama = FakeOllama(tags=["alpha:1b", "gpt-oss:120b-cloud", "kimi:cloud", "beta:8b"])
        document = collect(ollama)
        self.assertEqual([item["tag"] for item in document["models"]], ["alpha:1b", "beta:8b"])
        self.assertFalse([call for call in ollama.calls if "cloud" in json.dumps(call[1])])

    def test_a_cloud_listing_with_a_remote_host_is_excluded_too(self):
        tags = [{"name": "alpha:1b"}, {"name": "remote-thing:latest", "remote_host": "https://ollama.com"}]
        self.assertEqual(probe.local_tags({"models": tags}), ["alpha:1b"])

    def test_contexts_parse_into_unique_positive_integers(self):
        self.assertEqual(probe.parse_contexts("32768, 4096,4096"), (4096, 32768))
        for bad in ("", "abc", "0", "-5", "4096,x"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                probe.parse_contexts(bad)


class ContextCapTests(unittest.TestCase):
    def test_cap_context_never_exceeds_the_declared_window(self):
        self.assertEqual(probe.cap_context(4096, 131072), (4096, False))
        self.assertEqual(probe.cap_context(32768, 32768), (32768, False))
        self.assertEqual(probe.cap_context(32768, 2048), (2048, True))
        self.assertEqual(probe.cap_context(4096, None), (4096, False))

    def test_a_capped_value_is_recorded_on_the_run(self):
        document = collect(FakeOllama(tags=["tiny:1b"]))
        runs = document["models"][0]["runs"]
        self.assertEqual([run["requested_context"] for run in runs], [4096, 32768])
        self.assertEqual([run["num_ctx"] for run in runs], [2048, 2048])
        self.assertTrue(all(run["capped"] for run in runs))
        self.assertEqual(document["models"][0]["context_length"], 2048)

    def test_an_uncapped_value_is_marked_as_such(self):
        runs = collect(FakeOllama(tags=["beta:8b"]))["models"][0]["runs"]
        self.assertEqual([(run["num_ctx"], run["capped"]) for run in runs], [(4096, False), (32768, False)])


class ParsingTests(unittest.TestCase):
    def test_rss_is_read_from_the_llama_server_row_in_gib_with_two_decimals(self):
        text = ps_output((1, 17008, "/Applications/Ollama.app/Contents/MacOS/Ollama"), (7096, 931008, RUNNER),
                         (58946, 80112, "ollama"))
        self.assertEqual(probe.parse_runner_rss_gb(text), round(931008 / 1024 / 1024, 2))

    def test_rss_is_none_when_no_runner_is_present(self):
        self.assertIsNone(probe.parse_runner_rss_gb(ps_output((1, 17008, "ollama"))))
        self.assertIsNone(probe.parse_runner_rss_gb(""))
        self.assertIsNone(probe.parse_runner_rss_gb("garbage\nnot a row\n"))

    def test_malformed_rows_are_skipped_and_several_runners_are_summed(self):
        text = PS_HEADER + f"12 abc {RUNNER}\n13 1048576 {RUNNER}\n14 1048576 {RUNNER}\nshort\n"
        self.assertEqual(probe.parse_runner_rss_gb(text), 2.0)

    def test_swap_usage_is_parsed_into_gib(self):
        self.assertEqual(probe.parse_swap(SWAP_TEXT), (round(7089.81 / 1024, 2), 8.0))
        self.assertEqual(probe.parse_swap("nonsense"), (None, None))

    def test_the_processor_label_follows_the_gpu_share(self):
        self.assertEqual(probe.processor_label({"size": 1000, "size_vram": 1000}), "100% GPU")
        self.assertEqual(probe.processor_label({"size": 1000, "size_vram": 0}), "100% CPU")
        self.assertEqual(probe.processor_label({"size": 1000, "size_vram": 400}), "60%/40% CPU/GPU")
        self.assertEqual(probe.processor_label({"size": 1000, "size_vram": 2000}), "100% GPU")
        for entry in ({}, {"size": 0, "size_vram": 0}, {"size": "x", "size_vram": 1}, None):
            with self.subTest(entry=entry):
                self.assertIsNone(probe.processor_label(entry))

    def test_pressure_levels_have_names(self):
        self.assertEqual([probe.pressure_name(level) for level in (1, 2, 4, 9, None)],
                         ["normal", "warn", "critical", "unknown", "unknown"])


class SystemSnapshotTests(unittest.TestCase):
    def test_snapshot_reads_ram_swap_and_pressure_through_the_injected_runner(self):
        ollama = FakeOllama()
        snapshot = probe.system_snapshot(ollama.run)
        self.assertEqual(snapshot, {"total_ram_gb": 16.0, "swap_used_gb": 6.92, "swap_total_gb": 8.0,
                                    "pressure_level": 1, "pressure": "normal"})

    def test_a_failing_command_degrades_to_null_values_instead_of_raising(self):
        def broken(_argv):
            raise OSError("no sysctl here")

        snapshot = probe.system_snapshot(broken)
        self.assertEqual(snapshot, {"total_ram_gb": None, "swap_used_gb": None, "swap_total_gb": None,
                                    "pressure_level": None, "pressure": "unknown"})

    def test_run_command_uses_an_argument_list_without_a_shell(self):
        completed = type("Completed", (), {"stdout": "ok\n", "returncode": 0})()
        with patch("pudu_agent.model_memory_probe.subprocess.run", return_value=completed) as run:
            self.assertEqual(probe.run_command(["sysctl", "-n", "hw.memsize"]), "ok\n")
        args, kwargs = run.call_args
        self.assertEqual(args[0], ["sysctl", "-n", "hw.memsize"])
        self.assertNotIn("shell", kwargs)
        self.assertIn("timeout", kwargs)


class SequentialProbeTests(unittest.TestCase):
    def test_everything_loaded_is_unloaded_before_the_first_measurement(self):
        ollama = FakeOllama(tags=["alpha:1b"])
        ollama.loaded["beta:8b"] = {"size": 1, "size_vram": 1, "context_length": 4096}
        collect(ollama)
        first_load = next(index for index, (path, payload) in enumerate(ollama.calls)
                          if path == "/api/generate" and payload.get("keep_alive") != 0)
        unloads = [index for index, (path, payload) in enumerate(ollama.calls)
                   if path == "/api/generate" and payload.get("keep_alive") == 0 and payload["model"] == "beta:8b"]
        self.assertTrue(unloads and unloads[0] < first_load)

    def test_each_model_is_unloaded_and_confirmed_empty_before_the_next_probe(self):
        ollama = FakeOllama(stuck_polls=2)
        collect(ollama)
        loaded = set()
        for path, payload in ollama.calls:
            if path != "/api/generate":
                continue
            if payload.get("keep_alive") == 0:
                loaded.discard(payload["model"])
            else:
                self.assertFalse(loaded, f"{payload['model']} loaded while {loaded} was still loaded")
                loaded.add(payload["model"])
        self.assertFalse(loaded, "the last model is unloaded at the end")
        self.assertEqual(ollama.loaded, {})

    def test_the_wait_for_unload_polls_api_ps_until_it_is_empty(self):
        ollama = FakeOllama(tags=["alpha:1b"], stuck_polls=3)
        sleeps = []
        collect(ollama, contexts=(4096,), sleep=sleeps.append)
        self.assertGreaterEqual(len(sleeps), 3)

    def test_a_model_that_never_unloads_is_recorded_as_a_failure_not_a_crash(self):
        ollama = FakeOllama(tags=["alpha:1b"], stuck_polls=10_000)
        ollama.loaded["alpha:1b"] = {"size": 1, "size_vram": 1, "context_length": 4096}
        document = collect(ollama, contexts=(4096,), unload_timeout=3)
        run = document["models"][0]["runs"][0]
        self.assertEqual(run["status"], "failed")
        self.assertIn("unload", run["error"])

    def test_probes_run_in_sorted_model_then_context_order(self):
        ollama = FakeOllama(tags=["tiny:1b", "beta:8b", "alpha:1b"])
        document = collect(ollama)
        order = [(call[1]["model"], call[1]["options"]["num_ctx"]) for call in ollama.calls
                 if call[0] == "/api/generate" and call[1].get("keep_alive") != 0]
        self.assertEqual(order, [("alpha:1b", 4096), ("alpha:1b", 32768), ("beta:8b", 4096), ("beta:8b", 32768),
                                 ("tiny:1b", 2048), ("tiny:1b", 2048)])
        self.assertEqual([item["tag"] for item in document["models"]], ["alpha:1b", "beta:8b", "tiny:1b"])

    def test_the_load_request_is_tiny_streamless_and_disables_thinking_only_when_supported(self):
        ollama = FakeOllama(tags=["alpha:1b", "beta:8b"])
        collect(ollama, contexts=(4096,))
        loads = {call[1]["model"]: call[1] for call in ollama.calls
                 if call[0] == "/api/generate" and call[1].get("keep_alive") != 0}
        for payload in loads.values():
            self.assertIs(payload["stream"], False)
            self.assertEqual(payload["keep_alive"], "1m")
            self.assertEqual(payload["options"]["num_ctx"], 4096)
            self.assertLessEqual(payload["options"]["num_predict"], 16)
        self.assertNotIn("think", loads["alpha:1b"])
        self.assertIs(loads["beta:8b"]["think"], False)


class MeasurementTests(unittest.TestCase):
    def test_a_successful_run_carries_rss_processor_load_seconds_and_pressure(self):
        document = collect(FakeOllama(tags=["beta:8b"]))
        model = document["models"][0]
        self.assertEqual((model["tag"], model["parameter_size"], model["quantization"], model["context_length"]),
                         ("beta:8b", "8.2B", "Q4_K_M", 40960))
        run = model["runs"][0]
        self.assertEqual(run["status"], "ok")
        self.assertEqual(run["rss_gb"], 6.0)
        self.assertEqual(run["processor"], "100% GPU")
        self.assertEqual(run["load_seconds"], 2.3)
        self.assertEqual(run["pressure_level"], 1)
        self.assertEqual(model["runs"][1]["rss_gb"], 9.0)

    def test_the_document_header_records_schema_date_machine_and_system_state(self):
        document = collect(FakeOllama(tags=["alpha:1b"]))
        self.assertEqual(document["schema"], "pudu.model-memory/v1")
        self.assertEqual(document["captured"], "2026-10-31")
        self.assertEqual(document["machine"], "Mac mini M4 16 GB")
        self.assertEqual(document["ollama_version"], "0.30.11")
        self.assertEqual(document["contexts"], [4096, 32768])
        for moment in ("before", "after"):
            self.assertEqual(document["system"][moment]["total_ram_gb"], 16.0)
            self.assertEqual(document["system"][moment]["swap_total_gb"], 8.0)
        self.assertIn("RSS of the llama-server process measured with ps", document["labels"]["measurement"])
        self.assertIn("one load per configuration", document["labels"]["measurement"])
        self.assertIn("re-run on the presentation day", document["labels"]["measurement"])

    def test_the_system_snapshot_is_taken_before_the_first_load_and_after_the_last_unload(self):
        events = []
        ollama = FakeOllama(tags=["alpha:1b"])

        def run(argv):
            if argv == ["sysctl", "-n", "vm.swapusage"]:
                events.append(("swap", len(ollama.loaded)))
            return ollama.run(argv)

        collect(ollama, contexts=(4096,), run=run)
        self.assertEqual(events[0], ("swap", 0))
        self.assertEqual(events[-1], ("swap", 0))


class FailureTests(unittest.TestCase):
    def test_a_failed_probe_is_recorded_and_the_run_continues(self):
        ollama = FakeOllama(fail={("beta:8b", 32768)})
        document = collect(ollama)
        beta = next(item for item in document["models"] if item["tag"] == "beta:8b")
        self.assertEqual([run["status"] for run in beta["runs"]], ["ok", "failed"])
        failed = beta["runs"][1]
        self.assertIsNone(failed["rss_gb"])
        self.assertIsNone(failed["processor"])
        self.assertIn("500", failed["error"])
        tiny = next(item for item in document["models"] if item["tag"] == "tiny:1b")
        self.assertEqual(tiny["runs"][0]["status"], "ok")
        self.assertEqual(ollama.loaded, {})

    def test_a_missing_runner_row_is_a_failed_measurement_not_a_zero(self):
        ollama = FakeOllama(tags=["alpha:1b"])
        document = collect(ollama, contexts=(4096,), run=lambda argv: ps_output((1, 5, "ollama"))
                           if argv[0] == "ps" else ollama.run(argv))
        run = document["models"][0]["runs"][0]
        self.assertEqual(run["status"], "failed")
        self.assertIsNone(run["rss_gb"])
        self.assertIn("llama-server", run["error"])

    def test_a_model_whose_show_fails_is_recorded_without_aborting(self):
        ollama = FakeOllama(tags=["alpha:1b", "beta:8b"])
        original = ollama.__call__

        def flaky(path, payload=None):
            if path == "/api/show" and payload["model"] == "alpha:1b":
                raise OllamaError("Ollama request failed: boom")
            return original(path, payload)

        document = probe.collect_memory(flaky, (4096,), "m", run=ollama.run, today=lambda: "2026-10-31",
                                        sleep=lambda _s: None, clock=iter(range(0, 1000, 3)).__next__,
                                        user_name="tester")
        alpha, beta = document["models"]
        self.assertEqual(alpha["runs"][0]["status"], "failed")
        self.assertEqual(beta["runs"][0]["status"], "ok")


class RedactionAndSerializationTests(unittest.TestCase):
    def test_error_text_with_paths_blobs_and_user_names_is_redacted(self):
        ollama = FakeOllama(tags=["alpha:1b"], fail={("alpha:1b", 4096)})
        leak = ("Ollama request failed: /Users/tester/.ollama/models/blobs/sha256-" + "ab" * 32
                + " and /Volumes/KINGSTON/x by tester")

        def failing(path, payload=None):
            if path == "/api/generate" and payload.get("keep_alive") != 0:
                raise OllamaError(leak)
            return ollama(path, payload)

        document = probe.collect_memory(failing, (4096,), "m", run=ollama.run, today=lambda: "2026-10-31",
                                        sleep=lambda _s: None, clock=iter(range(0, 1000, 3)).__next__,
                                        user_name="tester")
        text = json.dumps(document)
        for forbidden in ("/Users/", "/Volumes/", "sha256-", "tester"):
            self.assertNotIn(forbidden, text)
        self.assertIn("[path]", text)

    def test_writing_refuses_a_document_that_still_holds_a_local_path(self):
        with tempfile.TemporaryDirectory() as directory, self.assertRaises(ValueError):
            probe.write_memory({"note": "/Users/someone/secret"}, Path(directory) / "out.json")

    def test_serialization_is_deterministic_sorted_indented_and_newline_terminated(self):
        document = collect(FakeOllama())
        with tempfile.TemporaryDirectory() as directory:
            first = probe.write_memory(document, Path(directory) / "a.json").read_bytes()
            second = probe.write_memory(json.loads(first), Path(directory) / "b.json").read_bytes()
        self.assertEqual(first, second)
        self.assertTrue(first.endswith(b"}\n"))
        self.assertEqual(first.decode(), json.dumps(json.loads(first), ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        self.assertEqual(collect(FakeOllama()), collect(FakeOllama()))

    def test_no_absolute_path_survives_in_the_serialized_document(self):
        text = json.dumps(collect(FakeOllama()))
        self.assertNotRegex(text, r"/(?:Users|Volumes|private|opt|var)/")


class CommandLineTests(unittest.TestCase):
    def test_main_rejects_non_loopback_urls_before_any_request(self):
        with self.assertRaises(SystemExit):
            probe.main(["--ollama-url", "http://example.com:11434", "--out", "/tmp/never.json"])

    def test_main_rejects_invalid_contexts(self):
        with self.assertRaises(SystemExit):
            probe.main(["--contexts", "abc"])

    def test_main_writes_the_collected_document(self):
        ollama = FakeOllama(tags=["alpha:1b"])
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "memory.json"
            with patch.object(probe, "build_transport", return_value=ollama), \
                    patch.object(probe, "run_command", ollama.run), \
                    patch.object(probe.time, "sleep", lambda _s: None):
                self.assertEqual(probe.main(["--contexts", "4096", "--out", str(target), "--machine", "Test box"]), 0)
            written = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(written["schema"], "pudu.model-memory/v1")
        self.assertEqual(written["machine"], "Test box")
        self.assertEqual(written["models"][0]["runs"][0]["rss_gb"], 1.0)


if __name__ == "__main__":
    unittest.main()
