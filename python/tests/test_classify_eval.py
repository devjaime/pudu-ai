import copy
import json
import os
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from pudu_agent import classify_eval as ce
from pudu_agent.model_client import OllamaError
from pudu_agent.model_memory_probe import ProbeError

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/demos/pycon-2026/evidence"
FIXTURE = Path(os.environ.get("PUDU_TRANSFORMERS_FIXTURE", "/Volumes/KINGSTON/pudu-pycon-2026/transformers"))
LABELS = ["a", "b", "c"]

DATASET = {
    "schema": "pudu.classify-dataset/v1",
    "label": "conjunto etiquetado a mano para esta charla; no es un benchmark público",
    "labels": ["bugfix", "feature", "docs"],
    "label_definitions": {"bugfix": "corrige un error", "feature": "agrega una capacidad", "docs": "solo documentación"},
    "items": [
        {"id": "c01", "text": "Corrige el desbordamiento en el parser", "gold": "bugfix"},
        {"id": "c02", "text": "Agrega soporte para un nuevo formato", "gold": "feature"},
        {"id": "c03", "text": "Documenta la opción de caché", "gold": "docs", "ambiguous": True, "rationale": "también toca código"},
        {"id": "c04", "text": "Arregla un error de redondeo", "gold": "bugfix"},
    ],
}
ANSWERS = {  # what the fake model says per model and item text
    "big:1b": {"Corrige el desbordamiento en el parser": "bugfix", "Agrega soporte para un nuevo formato": "feature",
               "Documenta la opción de caché": "docs", "Arregla un error de redondeo": "bugfix"},
    "tiny:1b": {"Corrige el desbordamiento en el parser": "bugfix", "Agrega soporte para un nuevo formato": "docs",
                "Documenta la opción de caché": "feature", "Arregla un error de redondeo": "bugfix"},
}


class FakeState:
    """Shared in-memory Ollama state, event log and virtual clock for the sequential-load assertions."""

    def __init__(self):
        self.loaded = set()
        self.events = []
        self.now = 100.0
        self.factory_calls = []
        self.violations = []


class FakeAdmin:
    def __init__(self, state, stuck=False, tags=("big:1b", "tiny:1b")):
        self.state, self.stuck, self.tags = state, stuck, tags

    def __call__(self, path, payload=None):
        if path == "/api/version":
            return {"version": "0.30.11"}
        if path == "/api/show":
            return {"details": {"parameter_size": "1B", "quantization_level": "Q4_K_M", "family": "fam"},
                    "model_info": {"general.architecture": "fam", "fam.context_length": 4096}, "capabilities": ["completion"]}
        if path == "/api/ps":
            return {"models": [{"name": tag, "model": tag} for tag in sorted(self.state.loaded)]}
        if path == "/api/generate" and payload.get("keep_alive") == 0:
            self.state.events.append(("unload", payload["model"]))
            if not self.stuck:
                self.state.loaded.discard(payload["model"])
            return {"done": True}
        raise AssertionError(f"unexpected admin call {path}")


class FakeChat:
    def __init__(self, state, seed, temperature, answers=ANSWERS, fail=()):
        self.state, self.seed, self.temperature, self.answers, self.fail = state, seed, temperature, answers, set(fail)

    def chat(self, model, messages, tools=None, think=False, format=None):
        state = self.state
        if state.loaded - {model}:
            state.violations.append((model, sorted(state.loaded)))
        state.loaded.add(model)
        state.events.append(("chat", model, self.seed, self.temperature))
        state.now += 0.5
        if model in self.fail:
            raise OllamaError("Ollama request failed: HTTP Error 500")
        text = messages[-1]["content"]
        item_text = next(item for item in self.answers[model] if item in text)
        return {"message": {"role": "assistant", "content": json.dumps({"label": self.answers[model][item_text]})},
                "done": True, "eval_count": 10, "eval_duration": 500_000_000, "prompt_eval_count": 50,
                "load_duration": 0}


def run_collect(state=None, models=("big:1b", "tiny:1b"), repeats=2, fail=(), stuck=False, answers=ANSWERS, **kwargs):
    state = state or FakeState()

    def factory(seed, temperature):
        state.factory_calls.append((seed, temperature))
        return FakeChat(state, seed, temperature, answers, fail)

    document = ce.collect_eval(
        DATASET, list(models), factory, FakeAdmin(state, stuck=stuck), repeats=repeats, seed=7, temperature=0.7,
        machine="Test machine", today=lambda: "2026-10-31", clock=lambda: state.now, sleep=lambda seconds: None,
        unload_timeout=1.0, **kwargs)
    return state, document


class MetricsTests(unittest.TestCase):
    PREDICTIONS = [
        {"id": "i1", "gold": "a", "greedy": ["a", "a"], "same_seed": ["a", "a"], "different_seed": ["a", "b"]},
        {"id": "i2", "gold": "a", "greedy": ["a", "a"], "same_seed": ["a", "a"], "different_seed": ["a", "a"]},
        {"id": "i3", "gold": "a", "greedy": ["b", "b"], "same_seed": ["b", "a"], "different_seed": ["b", "b"]},
        {"id": "i4", "gold": "b", "greedy": ["b", "b"], "same_seed": ["b", "b"], "different_seed": ["b", "c"]},
        {"id": "i5", "gold": "b", "greedy": ["c", "c"], "same_seed": ["c", "c"], "different_seed": ["c", "c"]},
        {"id": "i6", "gold": "c", "greedy": ["c", "c"], "same_seed": ["c", "c"], "different_seed": ["c", "c"]},
        {"id": "i7", "gold": "c", "greedy": [None, None], "same_seed": [None, None], "different_seed": [None, None]},
    ]

    def summary(self):
        return ce.summarize_predictions(LABELS, copy.deepcopy(self.PREDICTIONS), {"i3", "i5"})

    def test_validity_and_accuracy_use_the_first_greedy_run(self):
        summary = self.summary()
        self.assertEqual(summary["valid"], {"count": 6, "total": 7, "rate": round(6 / 7, 4)})
        self.assertEqual(summary["accuracy"], {"valid": round(4 / 6, 4), "all": round(4 / 7, 4), "unambiguous": 0.8})
        self.assertEqual(summary["correct"], 4)

    def test_confusion_matrix_rows_are_gold_and_columns_predicted(self):
        confusion = self.summary()["confusion"]
        self.assertEqual(confusion["labels"], LABELS)
        self.assertEqual(confusion["matrix"], [[2, 1, 0], [0, 1, 1], [0, 0, 1]])
        self.assertEqual(confusion["invalid"], [0, 0, 1])
        self.assertEqual(sum(map(sum, confusion["matrix"])) + sum(confusion["invalid"]), 7)

    def test_precision_and_recall_per_class(self):
        by_label = {row["label"]: row for row in self.summary()["per_class"]}
        self.assertEqual(by_label["a"], {"label": "a", "support": 3, "predicted": 2, "precision": 1.0, "recall": round(2 / 3, 4)})
        self.assertEqual(by_label["b"], {"label": "b", "support": 2, "predicted": 2, "precision": 0.5, "recall": 0.5})
        self.assertEqual(by_label["c"], {"label": "c", "support": 2, "predicted": 2, "precision": 0.5, "recall": 0.5})

    def test_a_class_nobody_predicted_has_no_precision_and_a_class_without_gold_has_no_recall(self):
        summary = ce.summarize_predictions(
            ["a", "b", "c"], [{"id": "x", "gold": "a", "greedy": ["b"], "same_seed": ["b"], "different_seed": ["b"]}], set())
        by_label = {row["label"]: row for row in summary["per_class"]}
        self.assertIsNone(by_label["a"]["precision"])
        self.assertEqual(by_label["a"]["recall"], 0.0)
        self.assertIsNone(by_label["c"]["precision"])
        self.assertIsNone(by_label["c"]["recall"])

    def test_repeatability_counts_items_with_one_identical_valid_label(self):
        repeatability = self.summary()["repeatability"]
        self.assertEqual(repeatability["greedy"], {"identical": 6, "total": 7, "share": round(6 / 7, 4)})
        self.assertEqual(repeatability["same_seed"], {"identical": 5, "total": 7, "share": round(5 / 7, 4)})
        self.assertEqual(repeatability["different_seed"], {"identical": 4, "total": 7, "share": round(4 / 7, 4)})

    def test_accuracy_by_condition_is_the_mean_over_every_call(self):
        by_condition = self.summary()["accuracy_by_condition"]
        self.assertEqual(by_condition, {"greedy": round(4 / 7, 4), "same_seed": round(9 / 14, 4),
                                        "different_seed": round(6 / 14, 4)})

    def test_empty_inputs_do_not_divide_by_zero(self):
        summary = ce.summarize_predictions(LABELS, [], set())
        self.assertEqual(summary["valid"], {"count": 0, "total": 0, "rate": None})
        self.assertEqual(summary["accuracy"], {"valid": None, "all": None, "unambiguous": None})
        self.assertEqual(summary["repeatability"]["greedy"], {"identical": 0, "total": 0, "share": None})

    def test_percentiles_use_the_nearest_rank_rule(self):
        self.assertEqual(ce.percentile(list(range(1, 11)), 50), 5)
        self.assertEqual(ce.percentile(list(range(1, 11)), 95), 10)
        self.assertEqual(ce.percentile([3, 1, 2], 50), 2)
        self.assertEqual(ce.percentile([3, 1, 2], 95), 3)
        self.assertEqual(ce.percentile([4.2], 50), 4.2)
        self.assertIsNone(ce.percentile([], 50))

    def test_latency_stats(self):
        self.assertEqual(ce.latency_stats([0.5, 1.5, 1.0, 2.0]), {"p50": 1.0, "p95": 2.0, "mean": 1.25, "count": 4})
        self.assertEqual(ce.latency_stats([]), {"p50": None, "p95": None, "mean": None, "count": 0})

    def test_throughput_is_total_tokens_over_total_generation_time(self):
        self.assertEqual(ce.throughput([(10, 500_000_000), (20, 1_500_000_000)]), {"tokens_per_second": 15.0, "eval_tokens": 30})
        self.assertEqual(ce.throughput([(None, None), (10, 0)]), {"tokens_per_second": None, "eval_tokens": 0})


class DatasetFileTests(unittest.TestCase):
    def setUp(self):
        self.dataset = ce.load_dataset(EVIDENCE / "classify-dataset.json")

    def test_dataset_is_labeled_honestly_and_complete(self):
        self.assertEqual(self.dataset["schema"], "pudu.classify-dataset/v1")
        self.assertEqual(self.dataset["label"], "conjunto etiquetado a mano para esta charla; no es un benchmark público")
        self.assertEqual(self.dataset["labels"], ["bugfix", "feature", "docs", "refactor", "tests", "performance"])
        self.assertEqual(set(self.dataset["label_definitions"]), set(self.dataset["labels"]))
        self.assertEqual(len(self.dataset["items"]), 24)

    def test_every_class_has_four_items_and_ids_are_unique(self):
        counts = Counter(item["gold"] for item in self.dataset["items"])
        self.assertEqual(counts, {label: 4 for label in self.dataset["labels"]})
        self.assertEqual(len({item["id"] for item in self.dataset["items"]}), 24)

    def test_ambiguous_items_carry_a_one_line_rationale(self):
        ambiguous = [item for item in self.dataset["items"] if item.get("ambiguous")]
        self.assertTrue(3 <= len(ambiguous) <= 5)
        for item in ambiguous:
            self.assertTrue(item["rationale"].strip() and "\n" not in item["rationale"], item["id"])
        for item in self.dataset["items"]:
            if not item.get("ambiguous"):
                self.assertNotIn("rationale", item)

    def test_items_are_short_spanish_titles_and_do_not_name_their_label(self):
        for item in self.dataset["items"]:
            self.assertTrue(20 <= len(item["text"]) <= 140, item["id"])
            self.assertNotIn(item["gold"], item["text"].lower().split(), item["id"])

    @unittest.skipUnless((FIXTURE / "src/transformers").is_dir(), "pinned Transformers fixture not available")
    def test_every_module_exists_in_the_pinned_fixture(self):
        for item in self.dataset["items"]:
            self.assertTrue((FIXTURE / item["module"]).exists(), item["module"])

    def test_loader_rejects_bad_datasets(self):
        for mutate in (lambda d: d.update(schema="other"), lambda d: d["items"][0].update(gold="nope"),
                       lambda d: d["items"].append(dict(d["items"][0])), lambda d: d["items"].clear(),
                       lambda d: d["items"][0].update(ambiguous=True), lambda d: d.update(labels=["a", "a"]),
                       lambda d: d["label_definitions"].pop("docs")):
            broken = copy.deepcopy(DATASET)
            mutate(broken)
            with self.subTest(), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "d.json"
                path.write_text(json.dumps(broken), encoding="utf-8")
                with self.assertRaises(ValueError):
                    ce.load_dataset(path)


class PromptTests(unittest.TestCase):
    def test_one_generic_prompt_lists_every_label_with_its_definition_and_the_item_text(self):
        messages = ce.build_messages(DATASET, DATASET["items"][0])
        self.assertEqual([m["role"] for m in messages], ["system", "user"])
        text = messages[1]["content"]
        for label, definition in DATASET["label_definitions"].items():
            self.assertIn(label, text)
            self.assertIn(definition, text)
        self.assertIn(DATASET["items"][0]["text"], text)

    def test_the_prompt_never_leaks_gold_labels_or_other_items(self):
        messages = ce.build_messages(DATASET, DATASET["items"][0])
        joined = " ".join(m["content"] for m in messages)
        for other in DATASET["items"][1:]:
            self.assertNotIn(other["text"], joined)
        self.assertNotIn("gold", joined)
        self.assertNotIn("ambiguous", joined)

    def test_the_prompt_is_the_same_for_every_model(self):
        self.assertEqual(ce.build_messages(DATASET, DATASET["items"][1]), ce.build_messages(DATASET, DATASET["items"][1]))
        self.assertEqual(ce.TASK_SCHEMA["properties"]["label"]["type"], "string")
        self.assertEqual(ce.task_schema(DATASET)["properties"]["label"]["enum"], DATASET["labels"])
        self.assertEqual(ce.task_schema(DATASET)["required"], ["label"])


class CollectTests(unittest.TestCase):
    def test_models_run_strictly_one_at_a_time_and_each_is_unloaded_first(self):
        state, document = run_collect()
        self.assertEqual(state.violations, [])
        self.assertEqual(state.loaded, set())
        events = state.events
        chat_models = [event[1] for event in events if event[0] == "chat"]
        first_tiny = chat_models.index("tiny:1b")
        self.assertEqual(set(chat_models[:first_tiny]), {"big:1b"})
        self.assertEqual(set(chat_models[first_tiny:]), {"tiny:1b"})
        positions = [i for i, event in enumerate(events) if event == ("chat", "tiny:1b", 7, 0)]
        self.assertTrue(any(event == ("unload", "big:1b") for event in events[:positions[0]]))
        self.assertEqual(events[-1], ("unload", "tiny:1b"))
        self.assertEqual([m["tag"] for m in document["models"]], ["big:1b", "tiny:1b"])

    def test_a_model_that_is_still_loaded_before_the_next_one_aborts_the_run(self):
        with self.assertRaises(ce.EvalError):
            run_collect(stuck=True)

    def test_call_counts_seeds_and_temperatures_per_condition(self):
        state, document = run_collect(models=("big:1b",), repeats=2)
        chats = [event for event in state.events if event[0] == "chat"]
        self.assertEqual(len(chats), 1 + 3 * 4 * 2)
        self.assertEqual(chats[0][2:], (7, 0))  # warm-up uses the greedy settings
        measured = Counter(event[2:] for event in chats[1:])
        # greedy: 4 items x 2 repeats; same seed: 8 calls with seed 7; different seeds: seed 7 then seed 8, 4 calls each
        self.assertEqual(measured, {(7, 0): 8, (7, 0.7): 12, (8, 0.7): 4})
        self.assertEqual(document["models"][0]["calls"], 24)

    def test_document_headline_fields(self):
        _, document = run_collect(repeats=2)
        self.assertEqual(document["schema"], "pudu.classify-eval/v1")
        self.assertEqual(document["label"], "medido en este equipo; conjunto pequeño etiquetado a mano; 4 ítems × 2 repeticiones")
        self.assertEqual(document["captured"], "2026-10-31")
        self.assertEqual(document["machine"], "Test machine")
        self.assertEqual(document["ollama_version"], "0.30.11")
        self.assertEqual(document["dataset"], {"file": "classify-dataset.json", "schema": "pudu.classify-dataset/v1", "items": 4,
                                               "ambiguous": 1, "labels": ["bugfix", "feature", "docs"]})
        settings = document["settings"]
        self.assertEqual((settings["num_ctx"], settings["seed"], settings["repeats"], settings["temperature_sampling"]),
                         (4096, 7, 2, 0.7))
        self.assertEqual(settings["format"], "schema")
        self.assertEqual([c["id"] for c in settings["conditions"]], ["greedy", "same_seed", "different_seed"])
        self.assertEqual(document["prompt"]["version"], ce.PROMPT_VERSION)
        self.assertEqual(document["prompt"]["system"], ce.SYSTEM_PROMPT)

    def test_per_model_metrics_follow_the_fake_answers(self):
        _, document = run_collect(repeats=2)
        big, tiny = document["models"]
        self.assertEqual(big["valid"], {"count": 4, "total": 4, "rate": 1.0})
        self.assertEqual(big["accuracy"], {"valid": 1.0, "all": 1.0, "unambiguous": 1.0})
        self.assertEqual(tiny["accuracy"], {"valid": 0.5, "all": 0.5, "unambiguous": round(2 / 3, 4)})
        self.assertEqual(tiny["confusion"]["labels"], ["bugfix", "feature", "docs"])
        self.assertEqual(tiny["confusion"]["matrix"], [[2, 0, 0], [0, 0, 1], [0, 1, 0]])
        self.assertEqual(big["repeatability"]["different_seed"]["share"], 1.0)
        self.assertEqual(big["latency"], {"p50": 0.5, "p95": 0.5, "mean": 0.5, "count": 24})
        self.assertEqual(big["throughput"], {"tokens_per_second": 20.0, "eval_tokens": 240})
        self.assertEqual(big["wall_seconds_total"], 12.5)
        self.assertEqual(big["warmup_seconds"], 0.5)
        self.assertEqual(big["parameter_size"], "1B")

    def test_predictions_are_per_item_with_gold_and_bounded_raw(self):
        _, document = run_collect(repeats=2)
        first = document["models"][1]["predictions"][1]
        self.assertEqual(first["id"], "c02")
        self.assertEqual(first["gold"], "feature")
        self.assertEqual(first["greedy"], ["docs", "docs"])
        self.assertEqual(len(first["same_seed"]), 2)
        self.assertEqual(len(first["different_seed"]), 2)
        self.assertEqual(first["raw"], '{"label": "docs"}')
        self.assertEqual(first["ambiguous"], False)

    def test_transport_failures_are_recorded_as_invalid_and_the_run_continues(self):
        state, document = run_collect(fail=("tiny:1b",), repeats=1)
        big, tiny = document["models"]
        self.assertEqual(big["valid"]["rate"], 1.0)
        self.assertEqual(tiny["valid"], {"count": 0, "total": 4, "rate": 0.0})
        self.assertEqual(tiny["accuracy"]["valid"], None)
        self.assertEqual(tiny["accuracy"]["all"], 0.0)
        self.assertEqual(tiny["predictions"][0]["greedy"], [None])
        self.assertEqual(state.loaded, set())

    def test_invalid_arguments_are_rejected_before_any_request(self):
        for kwargs in ({"models": ("gemma4:cloud",)}, {"models": ("big:1b", "big:1b")}, {"models": ()}, {"repeats": 0},
                       {"repeats": 11}, {"models": ("bad tag",)}):
            with self.subTest(kwargs=kwargs):
                state = FakeState()
                with self.assertRaises(ValueError):
                    run_collect(state=state, **kwargs)
                self.assertEqual(state.events, [])

    def test_json_mode_is_recorded(self):
        _, document = run_collect(format_mode="json", repeats=1)
        self.assertEqual(document["settings"]["format"], "json")


class SerializationTests(unittest.TestCase):
    def test_serialization_is_deterministic_and_canonical(self):
        _, first = run_collect(repeats=1)
        _, second = run_collect(repeats=1)
        text = ce.serialize(first)
        self.assertEqual(text, ce.serialize(second))
        self.assertTrue(text.endswith("\n"))
        self.assertEqual(json.loads(text), first)
        self.assertEqual(text, json.dumps(first, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        self.assertIn("ítems", text)

    def test_serialization_refuses_local_paths_and_blobs(self):
        _, document = run_collect(repeats=1)
        document["models"][0]["predictions"][0]["raw"] = "/Users/someone/project"
        with self.assertRaises(ValueError):
            ce.serialize(document)

    def test_write_eval_writes_canonical_json(self):
        _, document = run_collect(repeats=1)
        with tempfile.TemporaryDirectory() as folder:
            path = ce.write_eval(document, Path(folder) / "out" / "eval.json")
            self.assertEqual(path.read_text(encoding="utf-8"), ce.serialize(document))

    def test_raw_text_in_the_document_is_scrubbed(self):
        state = FakeState()
        answers = {"big:1b": {item["text"]: "bugfix" for item in DATASET["items"]}}

        class Leaky(FakeChat):
            def chat(self, model, messages, tools=None, think=False, format=None):
                reply = super().chat(model, messages, tools, think, format)
                reply["message"]["content"] = '{"label": "bugfix"} /Users/tester/app sha256-' + "ab" * 32
                return reply

        document = ce.collect_eval(
            DATASET, ["big:1b"], lambda seed, temperature: Leaky(state, seed, temperature, answers), FakeAdmin(state),
            repeats=1, seed=7, temperature=0.7, today=lambda: "2026-10-31", clock=lambda: state.now,
            sleep=lambda seconds: None, unload_timeout=1.0, user_name="tester")
        raw = document["models"][0]["predictions"][0]["raw"]
        self.assertNotIn("/Users", raw)
        self.assertNotIn("sha256-ab", raw)
        ce.serialize(document)


class CliTests(unittest.TestCase):
    def test_defaults(self):
        args = ce.build_parser().parse_args([])
        self.assertEqual(args.models, "gemma4:e4b,gemma3:1b")
        self.assertEqual((args.repeats, args.seed), (3, 7))
        self.assertEqual(args.out, EVIDENCE / "classify-eval.json")
        self.assertEqual(args.dataset, EVIDENCE / "classify-dataset.json")
        self.assertEqual(ce.parse_models(args.models), ["gemma4:e4b", "gemma3:1b"])

    def test_parse_models_rejects_cloud_duplicates_and_empty_lists(self):
        for text in ("gemma4:cloud", "a:1b,a:1b", "", ",", "bad tag"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                ce.parse_models(text)

    def test_main_writes_the_evidence_and_unloads_at_the_end(self):
        state = FakeState()
        with tempfile.TemporaryDirectory() as folder:
            dataset_path = Path(folder) / "dataset.json"
            dataset_path.write_text(json.dumps(DATASET), encoding="utf-8")
            out = Path(folder) / "eval.json"
            code = ce.main(
                ["--models", "big:1b,tiny:1b", "--repeats", "1", "--dataset", str(dataset_path), "--out", str(out)],
                chat_factory=lambda url: (lambda seed, temperature: FakeChat(state, seed, temperature)),
                admin_factory=lambda url: FakeAdmin(state), sleep=lambda seconds: None, clock=lambda: state.now)
            self.assertEqual(code, 0)
            document = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual([m["tag"] for m in document["models"]], ["big:1b", "tiny:1b"])
        self.assertEqual(state.loaded, set())

    def test_main_rejects_non_loopback_urls(self):
        with self.assertRaises(SystemExit):
            ce.main(["--ollama-url", "http://example.com:11435"])


class CommittedEvidenceTests(unittest.TestCase):
    """The committed evidence must be internally consistent: every metric is recomputable from the predictions."""

    @classmethod
    def setUpClass(cls):
        cls.document = json.loads((EVIDENCE / "classify-eval.json").read_text(encoding="utf-8"))
        cls.dataset = ce.load_dataset(EVIDENCE / "classify-dataset.json")

    def test_schema_label_and_models(self):
        document = self.document
        self.assertEqual(document["schema"], "pudu.classify-eval/v1")
        repeats = document["settings"]["repeats"]
        self.assertEqual(document["label"], f"medido en este equipo; conjunto pequeño etiquetado a mano; 24 ítems × {repeats} repeticiones")
        self.assertEqual([m["tag"] for m in document["models"]], ["gemma4:e4b", "gemma3:1b"])
        self.assertEqual(document["settings"]["seed"], 7)
        self.assertEqual(document["settings"]["num_ctx"], 4096)
        self.assertEqual(document["dataset"]["items"], 24)

    def test_metrics_are_recomputable_from_the_predictions(self):
        ambiguous = {item["id"] for item in self.dataset["items"] if item.get("ambiguous")}
        gold = {item["id"]: item["gold"] for item in self.dataset["items"]}
        for model in self.document["models"]:
            with self.subTest(model=model["tag"]):
                self.assertEqual([p["id"] for p in model["predictions"]], [item["id"] for item in self.dataset["items"]])
                for prediction in model["predictions"]:
                    self.assertEqual(prediction["gold"], gold[prediction["id"]])
                recomputed = ce.summarize_predictions(self.dataset["labels"], model["predictions"], ambiguous)
                for key in ("valid", "accuracy", "per_class", "confusion", "repeatability", "accuracy_by_condition"):
                    self.assertEqual(model[key], recomputed[key], key)
                self.assertEqual(model["calls"], 3 * 24 * self.document["settings"]["repeats"])

    def test_evidence_is_scrubbed_and_ends_with_the_models_unloaded(self):
        text = (EVIDENCE / "classify-eval.json").read_text(encoding="utf-8")
        for fragment in ("/Users", "/Volumes", "/private", "sha256-"):
            self.assertNotIn(fragment, text)
        self.assertEqual(text, ce.serialize(self.document))


if __name__ == "__main__":
    unittest.main()
