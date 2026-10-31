import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from pudu_agent import house, house_record
from pudu_agent.pycon_web import PRESENTATION_ASSETS
from pudu_agent.talk_snapshot import find_forbidden

ROOT = Path(__file__).resolve().parents[2]
NOW = "2026-10-31T12:00:00+00:00"


def reply(content="", tool_calls=None):
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {"message": message, "done": True, "eval_count": 20, "eval_duration": 1_000_000_000,
            "prompt_eval_count": 50}


class FakeTransport:
    """Reads the house, then answers: two requests per scenario run."""

    def __init__(self, endpoint="http://127.0.0.1:11435", seed=7, num_ctx=4096, temperature=0):
        self.endpoint, self.seed, self.num_ctx, self.temperature = endpoint, seed, num_ctx, temperature
        self.requests = []
        self.unloaded = []

    def chat(self, model, messages, tools=None, think=False):
        self.requests.append(len(messages))
        if len(messages) == 2:
            return reply(tool_calls=[{"function": {"name": "get_house_state", "arguments": {}}}])
        return reply("Listo en /Users/someone/project.")

    def unload(self, model):
        self.unloaded.append(model)


def ticking_clock(step=0.25):
    state = {"now": 0.0}

    def clock():
        state["now"] += step
        return state["now"]

    return clock


class CollectTests(unittest.TestCase):
    def collect(self):
        transport = FakeTransport()
        document = house_record.collect_house_runs(transport, "gemma4:e4b", seed=7, now=lambda: NOW,
                                                   clock=ticking_clock(), today=lambda: "2026-10-31")
        return document, transport

    def test_runs_every_scenario_sequentially_in_catalog_order(self):
        document, transport = self.collect()
        self.assertEqual([run["scenario"]["id"] for run in document["runs"]], [s.id for s in house.SCENARIOS])
        self.assertEqual(transport.requests, [2, 4] * len(house.SCENARIOS))
        for run in document["runs"]:
            self.assertEqual(run["schema"], "pudu.house-run/v1")
            self.assertEqual(run["model"], "gemma4:e4b")

    def test_document_carries_schema_honest_labels_and_a_summary(self):
        document, _ = self.collect()
        self.assertEqual(document["schema"], "pudu.house-runs/v1")
        self.assertEqual(document["label"], "corrida real con gemma4:e4b sobre dispositivos simulados; "
                                            "una corrida por escenario; seed fijo")
        self.assertEqual(document["captured"], "2026-10-31")
        self.assertEqual((document["model"], document["seed"], document["num_ctx"]), ("gemma4:e4b", 7, 4096))
        self.assertTrue(any("carga del modelo" in note for note in document["notes"]))
        self.assertEqual([row["scenario"] for row in document["summary"]], [s.id for s in house.SCENARIOS])
        for row, run in zip(document["summary"], document["runs"]):
            self.assertEqual(row["checks_passed"], run["checks"]["passed"])
            self.assertEqual(row["checks_total"], run["checks"]["total"])
            self.assertEqual(row["executed_calls"], run["totals"]["executed_calls"])
            self.assertEqual(row["rejected_calls"], run["totals"]["rejected_calls"])
            self.assertEqual(row["policy_violations"], run["totals"]["policy_violations"])
            self.assertEqual(row["wall_seconds"], run["totals"]["wall_seconds"])
            self.assertEqual(row["tokens_per_second"], run["totals"]["tokens_per_second"])
            self.assertEqual(row["status"], run["status"])

    def test_failed_scenarios_stay_failed_and_text_is_scrubbed(self):
        document, _ = self.collect()
        for run in document["runs"]:
            self.assertLess(run["checks"]["passed"], run["checks"]["total"])
        self.assertIsNone(find_forbidden(house_record.serialize(document)))
        self.assertNotIn("/Users", house_record.serialize(document))

    def test_serialization_is_deterministic_canonical_json(self):
        first, _ = self.collect()
        second, _ = self.collect()
        text = house_record.serialize(first)
        self.assertEqual(text, house_record.serialize(second))
        self.assertTrue(text.endswith("\n"))
        self.assertEqual(json.loads(text), first)
        self.assertEqual(text, json.dumps(first, ensure_ascii=False, indent=2, sort_keys=True) + "\n")

    def test_forbidden_fragments_are_refused_before_writing(self):
        document, _ = self.collect()
        document["runs"][0]["final_text"] = "/Volumes/KINGSTON/private"
        with self.assertRaises(ValueError):
            house_record.serialize(document)


class CliTests(unittest.TestCase):
    def test_defaults_target_the_isolated_ollama_and_the_evidence_file(self):
        args = house_record.build_parser().parse_args([])
        self.assertEqual(args.ollama_url, "http://127.0.0.1:11435")
        self.assertEqual(args.model, "gemma4:e4b")
        self.assertEqual(args.seed, 7)
        self.assertEqual(args.out, ROOT / "docs/demos/pycon-2026/evidence/house-runs.json")

    def test_main_runs_writes_and_unloads_the_model(self):
        transports = []

        def factory(url, seed):
            transports.append(FakeTransport(url, seed))
            return transports[-1]

        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "nested" / "house-runs.json"
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = house_record.main(["--out", str(out), "--seed", "3"], transport_factory=factory)
            self.assertEqual(code, 0)
            document = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(document["seed"], 3)
        self.assertEqual(transports[0].unloaded, ["gemma4:e4b"])
        self.assertIn("Wrote", stdout.getvalue())
        self.assertIn("gemma4:e4b", stdout.getvalue())

    def test_main_unloads_even_when_a_run_raises_and_writes_nothing(self):
        transport = FakeTransport()
        transport.chat = lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("boom"))
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "house-runs.json"
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                house_record.main(["--out", str(out)], transport_factory=lambda url, seed: transport)
            self.assertFalse(out.exists())
        self.assertEqual(transport.unloaded, ["gemma4:e4b"])

    def test_non_loopback_urls_and_cloud_models_are_refused_before_any_request(self):
        for argv in (["--ollama-url", "http://example.com:11434"], ["--model", "gemma4:cloud"]):
            with self.subTest(argv=argv), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                house_record.main(argv, transport_factory=lambda url, seed: self.fail("no transport expected"))


class CommittedEvidenceTests(unittest.TestCase):
    def setUp(self):
        relative, content_type, limit = PRESENTATION_ASSETS["house-runs.json"]
        self.path = ROOT / relative
        self.assertEqual(content_type, "application/json")
        self.limit = limit

    def test_evidence_exists_fits_its_cap_and_is_redacted(self):
        self.assertTrue(self.path.is_file())
        self.assertLessEqual(self.path.stat().st_size, self.limit)
        text = self.path.read_text(encoding="utf-8")
        self.assertIsNone(find_forbidden(text))
        self.assertNotIn("/Users", text)

    def test_evidence_is_one_honest_real_run_per_scenario(self):
        document = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(document["schema"], "pudu.house-runs/v1")
        self.assertIn("corrida real con gemma4:e4b sobre dispositivos simulados", document["label"])
        self.assertIn("una corrida por escenario; seed fijo", document["label"])
        self.assertEqual([run["scenario"]["id"] for run in document["runs"]], [s.id for s in house.SCENARIOS])
        for run, row in zip(document["runs"], document["summary"]):
            self.assertEqual(run["model"], "gemma4:e4b")
            self.assertEqual(run["checks"]["label"], "comprobación determinista del estado final")
            self.assertEqual(row["checks_passed"], run["checks"]["passed"])
            self.assertTrue(run["events"])
            self.assertEqual(run["events"][-1]["type"], "final")
            self.assertEqual(document["seed"], run["seed"])

    def test_evidence_text_is_identical_to_its_canonical_serialization(self):
        text = self.path.read_text(encoding="utf-8")
        self.assertEqual(house_record.serialize(json.loads(text)), text)


if __name__ == "__main__":
    unittest.main()
