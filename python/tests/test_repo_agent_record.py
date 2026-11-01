import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from pudu_agent import repo_agent, repo_agent_record
from pudu_agent.model_client import OllamaError
from pudu_agent.pycon_web import PRESENTATION_ASSETS
from pudu_agent.talk_snapshot import find_forbidden

from test_repo_agent_eval import build_eval_fixture
from test_review_record import FakeAdmin, no_sleep

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/demos/pycon-2026/evidence/repo-agent-run.json"
URL = "http://127.0.0.1:11435"
FIXTURE = {"name": "example/pkg", "tag": "v0.1", "revision": "abc123"}

QUESTIONS = (
    {"id": "definicion", "text": "¿Dónde se define Mixin.generate?",
     "truth": {"kind": "method", "class": "Mixin", "method": "generate", "source_root": "src"}},
    {"id": "importadores", "text": "¿Quién importa pkg.gen.utils?",
     "truth": {"kind": "importers", "module": "pkg.gen.utils", "source_root": "src"}},
)


def tool_reply(name, arguments, prompt=100, evals=10):
    return {"message": {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]},
            "eval_count": evals, "eval_duration": 500_000_000, "prompt_eval_count": prompt}


def final_reply(text, prompt=150, evals=20):
    return {"message": {"role": "assistant", "content": text}, "eval_count": evals, "eval_duration": 1_000_000_000,
            "prompt_eval_count": prompt}


class ScriptedChat:
    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    def chat(self, model, messages, tools=None, think=False, format=None):
        self.requests.append({"model": model, "messages": [dict(item) for item in messages]})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def good_script(prompt=100):
    return [
        tool_reply("find_symbol", {"name": "Mixin.generate"}, prompt),
        final_reply("Se define en src/pkg/gen/utils.py:6.", prompt + 50),
        tool_reply("who_imports", {"module": "pkg.gen.utils"}, prompt),
        final_reply("Importan src/pkg/gen/__init__.py:1 y src/pkg/models/a.py:1 y src/pkg/nope.py:3.", prompt + 50),
    ]


def ticking_clock(step=0.5):
    state = {"now": 0.0}

    def clock():
        state["now"] += step
        return state["now"]
    return clock


class Collect(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        self.repo.mkdir()
        build_eval_fixture(self.repo)

    def collect(self, scripts=None, admin=None, **overrides):
        scripts = list(scripts if scripts is not None else [good_script()])
        built = []

        def factory(num_ctx):
            chat = ScriptedChat(scripts.pop(0))
            chat.num_ctx = num_ctx
            built.append(chat)
            return chat

        admin = admin or FakeAdmin()
        options = {"questions": QUESTIONS, "model": "gemma4:e4b", "seed": 7, "machine": "Mac mini M4 16 GB", "today": lambda: "2026-11-01",
                   "clock": ticking_clock(), "sleep": no_sleep, "user_name": "tester", "ollama_url": URL, "fixture": FIXTURE}
        options.update(overrides)
        document = repo_agent_record.collect_repo_run(str(self.repo), factory, admin, **options)
        return document, built, admin


class DocumentTests(Collect):
    def test_header_labels_settings_prompt_and_tools(self):
        document, _, _ = self.collect()
        self.assertEqual(document["schema"], "pudu.repo-agent-run/v1")
        self.assertEqual(document["label"], "medido en este equipo; fixture transformers v5.20.2; una corrida por pregunta; seed fijo")
        self.assertEqual((document["captured"], document["machine"], document["ollama_version"]), ("2026-11-01", "Mac mini M4 16 GB", "0.30.11"))
        self.assertEqual(document["model"], {"tag": "gemma4:e4b", "parameter_size": "7.5B", "quantization": "Q4_K_M"})
        self.assertEqual(document["fixture"], FIXTURE)
        settings = document["settings"]
        self.assertEqual((settings["num_ctx"], settings["seed"], settings["temperature"], settings["think"]), (4096, 7, 0, False))
        self.assertEqual(settings["max_iterations"], 8)
        self.assertFalse(settings["context_truncated"])
        self.assertEqual(document["prompt"]["system"], repo_agent.SYSTEM_PROMPT)
        self.assertFalse(document["prompt"]["tuned_per_question"])
        self.assertEqual([tool["name"] for tool in document["tools"]], ["search_text", "find_symbol", "who_calls", "who_imports", "read_lines"])
        self.assertEqual(document["index"]["files"], 11)
        self.assertEqual(document["index"]["parse_errors"], 1)
        self.assertIsNotNone(document["index"]["build_seconds"])
        self.assertTrue(document["notes"])

    def test_each_question_keeps_trace_answer_grade_timing_and_tokens(self):
        document, built, _ = self.collect()
        first, second = document["questions"]
        self.assertEqual((first["id"], first["text"]), ("definicion", "¿Dónde se define Mixin.generate?"))
        self.assertEqual(first["status"], "completed")
        self.assertEqual(first["answer"], "Se define en src/pkg/gen/utils.py:6.")
        self.assertEqual([step["name"] for step in first["trace"]], ["find_symbol"])
        self.assertEqual(first["trace"][0]["touched"], ["src/pkg/gen/utils.py"])
        self.assertEqual(first["trace"][0]["arguments"], {"name": "Mixin.generate"})
        self.assertEqual(first["tool_calls"], {"executed": 1, "rejected": 0})
        self.assertEqual(first["grade"]["verdict"], "pass")
        self.assertEqual(first["truth"]["expected"][0]["file"], "src/pkg/gen/utils.py")
        self.assertEqual(first["tokens"]["eval_count"], 30)
        self.assertEqual(first["tokens"]["prompt_eval_count"], 250)
        self.assertEqual(first["tokens"]["tokens_per_second"], 20.0)
        self.assertGreater(first["timing"]["wall_seconds"], 0)
        self.assertEqual(first["context_used_max"], 170)
        self.assertEqual([item["iteration"] for item in first["iterations"]], [1, 2])
        self.assertEqual(second["grade"]["counts"], {"citations": 3, "correct": 2, "wrong": 0, "hallucinated": 1, "file_only": 0})
        self.assertEqual(second["grade"]["verdict"], "partial")
        self.assertEqual(len(built[0].requests), 4)
        self.assertEqual(built[0].requests[0]["messages"][0]["content"], repo_agent.SYSTEM_PROMPT)

    def test_the_questions_run_sequentially_with_independent_histories(self):
        _, built, _ = self.collect()
        users = [[m["content"] for m in request["messages"] if m["role"] == "user"] for request in built[0].requests]
        self.assertEqual(users[0], ["¿Dónde se define Mixin.generate?"])
        self.assertEqual(users[2], ["¿Quién importa pkg.gen.utils?"])

    def test_totals_add_calls_and_count_hallucinated_citations(self):
        document, _, _ = self.collect()
        totals = document["totals"]
        self.assertEqual(totals["questions"], 2)
        self.assertEqual(totals["verdicts"], {"pass": 1, "partial": 1, "fail": 0, "no_citations": 0})
        self.assertEqual((totals["tool_calls_executed"], totals["tool_calls_rejected"]), (2, 0))
        self.assertEqual((totals["citations"], totals["correct"], totals["wrong"], totals["hallucinated"]), (4, 3, 0, 1))
        self.assertEqual(totals["hallucinated_rate"], 0.25)
        walls = [item["timing"]["wall_seconds"] for item in document["questions"]]
        self.assertAlmostEqual(totals["wall_seconds_total"], round(sum(walls), 3), places=3)
        self.assertAlmostEqual(totals["wall_seconds_mean"], round(sum(walls) / 2, 3), places=3)
        self.assertEqual(totals["tokens_per_second"], 20.0)

    def test_a_transport_failure_is_recorded_not_hidden(self):
        script = [OllamaError("Ollama request failed: HTTP Error 500"), tool_reply("find_symbol", {"name": "Mixin.generate"}),
                  final_reply("src/pkg/gen/utils.py:6")]
        document, _, _ = self.collect(scripts=[script])
        first, second = document["questions"]
        self.assertEqual(first["status"], "error")
        self.assertEqual(first["grade"]["verdict"], "no_citations")
        self.assertIn("HTTP Error 500", first["error"])
        self.assertEqual(second["status"], "completed")
        self.assertEqual(document["totals"]["verdicts"]["no_citations"], 1)

    def test_an_invalid_tool_call_is_traced_as_rejected(self):
        script = [tool_reply("search_text", {"pattern": "x", "max_results": 99}), final_reply("No encontré nada."),
                  tool_reply("who_imports", {"module": "pkg.gen.utils"}), final_reply("src/pkg/models/a.py:1")]
        document, _, _ = self.collect(scripts=[script])
        first = document["questions"][0]
        self.assertEqual(first["trace"][0]["state"], "rejected")
        self.assertEqual(first["tool_calls"], {"executed": 0, "rejected": 1})
        self.assertEqual(document["totals"]["tool_calls_rejected"], 1)

    def test_paths_and_user_names_are_scrubbed(self):
        script = [tool_reply("find_symbol", {"name": "Mixin.generate"}), final_reply("Mire /Users/tester/x.py y src/pkg/gen/utils.py:6"),
                  tool_reply("who_imports", {"module": "pkg.gen.utils"}), final_reply("src/pkg/models/a.py:1")]
        document, _, _ = self.collect(scripts=[script])
        text = repo_agent_record.serialize(document)
        self.assertIsNone(find_forbidden(text))
        self.assertNotIn("/Users/tester", text)
        self.assertIn("src/pkg/gen/utils.py:6", document["questions"][0]["answer"])

    def test_the_document_is_deterministic(self):
        first, _, _ = self.collect()
        second, _, _ = self.collect()
        self.assertEqual(repo_agent_record.serialize(first), repo_agent_record.serialize(second))
        self.assertEqual(json.loads(repo_agent_record.serialize(first)), first)


class ContextTests(Collect):
    def test_a_truncated_run_is_repeated_with_the_larger_context_and_both_attempts_are_recorded(self):
        document, built, _ = self.collect(scripts=[good_script(prompt=4080), good_script(prompt=300)])
        self.assertEqual([chat.num_ctx for chat in built], [4096, 8192])
        self.assertEqual(document["settings"]["num_ctx"], 8192)
        self.assertFalse(document["settings"]["context_truncated"])
        self.assertEqual(document["context_attempts"], [
            {"num_ctx": 4096, "truncated": True, "context_used_max": 4150, "verdicts": {"pass": 1, "partial": 1, "fail": 0, "no_citations": 0}},
            {"num_ctx": 8192, "truncated": False, "context_used_max": 370, "verdicts": {"pass": 1, "partial": 1, "fail": 0, "no_citations": 0}},
        ])
        self.assertEqual(document["questions"][0]["context_used_max"], 370)

    def test_an_untruncated_run_does_not_raise_the_context(self):
        document, built, _ = self.collect()
        self.assertEqual([chat.num_ctx for chat in built], [4096])
        self.assertEqual(len(document["context_attempts"]), 1)
        self.assertFalse(document["context_attempts"][0]["truncated"])

    def test_if_the_largest_context_is_still_truncated_it_is_recorded_as_such(self):
        document, built, _ = self.collect(scripts=[good_script(prompt=4080), good_script(prompt=8180)])
        self.assertEqual(len(built), 2)
        self.assertTrue(document["settings"]["context_truncated"])
        self.assertTrue(document["context_attempts"][-1]["truncated"])


class LifecycleTests(Collect):
    def test_the_model_is_unloaded_before_and_after_and_a_stuck_unload_records_nothing(self):
        _, _, admin = self.collect()
        self.assertEqual(admin.loaded, [])
        with self.assertRaises(repo_agent_record.RecordError):
            self.collect(admin=FakeAdmin(stuck=True))

    def test_inputs_are_validated_before_any_request(self):
        for bad in ({"seed": -1}, {"seed": True}, {"model": "gemma4:e4b; rm"}):
            admin = FakeAdmin()
            with self.assertRaises(ValueError):
                self.collect(admin=admin, **bad)
            self.assertEqual(admin.calls, [])

    def test_a_missing_ground_truth_refuses_to_record(self):
        bad = ({"id": "x", "text": "¿?", "truth": {"kind": "class", "class": "Nope", "exclude_prefix": "dummy_", "source_root": "src"}},)
        with self.assertRaises(repo_agent_record.RecordError):
            self.collect(questions=bad)


class SerializeTests(unittest.TestCase):
    def test_serialize_is_canonical_and_refuses_leaked_fragments(self):
        text = repo_agent_record.serialize({"b": 1, "a": "é"})
        self.assertEqual(text, '{\n  "a": "é",\n  "b": 1\n}\n')
        with self.assertRaises(ValueError):
            repo_agent_record.serialize({"a": "/Users/x"})


class MainTests(Collect):
    def run_main(self, argv, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = repo_agent_record.main(argv, questions=QUESTIONS, fixture=FIXTURE, chat_factory=lambda url, seed, num_ctx: ScriptedChat(good_script()),
                                          admin_factory=lambda url: FakeAdmin(), sleep=no_sleep, clock=ticking_clock(), **kwargs)
        return code, out.getvalue()

    def test_main_writes_the_evidence_file_and_prints_a_summary(self):
        target = Path(self.tmp.name) / "out" / "run.json"
        code, output = self.run_main(["--repo", str(self.repo), "--out", str(target)])
        self.assertEqual(code, 0)
        document = json.loads(target.read_text(encoding="utf8"))
        self.assertEqual(document["schema"], "pudu.repo-agent-run/v1")
        self.assertIn("definicion", output)
        self.assertIn("citas alucinadas", output)

    def test_main_rejects_non_loopback_endpoints(self):
        with self.assertRaises(SystemExit):
            self.run_main(["--repo", str(self.repo), "--ollama-url", "http://example.com:11434", "--out", str(Path(self.tmp.name) / "x.json")])


class EvidenceFileTests(unittest.TestCase):
    """The committed recording stays internally consistent with the grader and the allowlist."""

    @classmethod
    def setUpClass(cls):
        cls.exists = EVIDENCE.is_file()
        cls.document = json.loads(EVIDENCE.read_text(encoding="utf8")) if cls.exists else None

    def test_the_recording_is_served_through_the_allowlist(self):
        path, content_type, limit = PRESENTATION_ASSETS["repo-agent-run.json"]
        self.assertEqual((path, content_type), ("docs/demos/pycon-2026/evidence/repo-agent-run.json", "application/json"))
        self.assertLessEqual(EVIDENCE.stat().st_size, limit)

    def test_the_recording_is_canonical_scrubbed_and_labeled(self):
        text = EVIDENCE.read_text(encoding="utf8")
        self.assertEqual(text, repo_agent_record.serialize(self.document))
        self.assertEqual(self.document["schema"], "pudu.repo-agent-run/v1")
        self.assertEqual(self.document["label"], repo_agent_record.LABEL)
        self.assertEqual(self.document["model"]["tag"], "gemma4:e4b")
        self.assertEqual(self.document["fixture"]["tag"], "v5.20.2")

    def test_the_totals_add_up_from_the_questions(self):
        document = self.document
        questions = document["questions"]
        self.assertEqual([item["id"] for item in questions], ["definicion", "importadores", "herencia", "cache"])
        totals = document["totals"]
        for key in ("citations", "correct", "wrong", "hallucinated"):
            self.assertEqual(totals[key], sum(item["grade"]["counts"][key] for item in questions), key)
        self.assertEqual(totals["tool_calls_executed"], sum(item["tool_calls"]["executed"] for item in questions))
        self.assertEqual(totals["questions"], 4)
        if totals["citations"]:
            self.assertEqual(totals["hallucinated_rate"], totals["hallucinated"] / totals["citations"])

    def test_every_graded_citation_is_reproducible_from_the_answer(self):
        from pudu_agent import repo_agent_eval
        for item in self.document["questions"]:
            self.assertEqual([c["path"] for c in item["grade"]["citations"]],
                             [c["path"] for c in repo_agent_eval.extract_citations(item["answer"])], item["id"])


if __name__ == "__main__":
    unittest.main()
