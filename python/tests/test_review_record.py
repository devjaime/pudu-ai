import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from pudu_agent import review_record, review_watch
from pudu_agent.model_client import OllamaError
from pudu_agent.pycon_web import PRESENTATION_ASSETS
from pudu_agent.review_watch import LABEL_CORROBORATED, LABEL_DETERMINISTIC, LABEL_OUTSIDE, LABEL_VERIFIED
from pudu_agent.talk_snapshot import find_forbidden

from test_review_watch import (
    BUSY, NOW, RISKY, UTIL_V1, FakeChat, commit, finding, make_repo, reply, run, ticking_clock,
)

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/demos/pycon-2026/evidence/review-watch-run.json"
URL = "http://127.0.0.1:11435"


class FakeAdmin:
    """Ollama admin endpoints: version, show and a /api/ps that empties after an unload request."""

    def __init__(self, loaded=("gemma4:e4b",), stuck=False, no_show=False):
        self.loaded = list(loaded)
        self.stuck = stuck
        self.no_show = no_show
        self.calls = []

    def __call__(self, path, payload=None):
        self.calls.append((path, payload))
        if path == "/api/version":
            return {"version": "0.30.11"}
        if path == "/api/show":
            if self.no_show:
                raise OllamaError("Ollama request failed: HTTP Error 404")
            return {"details": {"parameter_size": "7.5B", "quantization_level": "Q4_K_M"}, "model_info": {}}
        if path == "/api/ps":
            return {"models": [{"name": name, "model": name} for name in self.loaded]}
        if path == "/api/generate":
            if not self.stuck:
                self.loaded = [name for name in self.loaded if name != payload["model"]]
            return {}
        raise AssertionError(path)


def no_sleep(_seconds):
    return None


class CollectTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo, self.shas = make_repo(self.tmp.name)
        self.range = [self.shas["util"], self.shas["risky"], self.shas["busy"], self.shas["broken"]]

    def collect(self, chat=None, admin=None, shas=None, **overrides):
        chat = chat or FakeChat([reply(), reply([finding("app/risky.py", 9, "security", "Ejecuta con shell."),
                                                 finding("app/risky.py", 900, "bug", "Línea inventada.")], risk="high")], default=reply())
        admin = admin or FakeAdmin()
        options = {"model": "gemma4:e4b", "seed": 7, "machine": "Mac mini M4 16 GB", "today": lambda: "2026-10-31",
                   "clock": ticking_clock(), "sleep": no_sleep, "user_name": "tester", "ollama_url": URL}
        options.update(overrides)
        document = review_record.collect_review_run(str(self.repo), shas if shas is not None else self.range, chat, admin, **options)
        return document, chat, admin

    def test_the_document_has_the_schema_labels_settings_and_the_prompt(self):
        document, _, _ = self.collect()
        self.assertEqual(document["schema"], "pudu.review-watch-run/v1")
        self.assertEqual(document["label"], "medido en este equipo; una corrida sobre commits de este mismo repositorio")
        self.assertEqual((document["captured"], document["machine"], document["ollama_version"]), ("2026-10-31", "Mac mini M4 16 GB", "0.30.11"))
        self.assertEqual(document["model"], {"tag": "gemma4:e4b", "parameter_size": "7.5B", "quantization": "Q4_K_M"})
        settings = document["settings"]
        self.assertEqual((settings["num_ctx"], settings["seed"], settings["temperature"]), (4096, 7, 0))
        self.assertEqual(settings["complexity_limit"], review_watch.DEFAULT_COMPLEXITY_LIMIT)
        self.assertEqual(settings["stages"], ["determinista", "modelo", "verificación contra el diff"])
        self.assertEqual(document["prompt"]["revisions"], 0)
        self.assertFalse(document["prompt"]["tuned"])
        self.assertEqual(document["prompt"]["system"], review_watch.SYSTEM_PROMPT)
        self.assertEqual(document["prompt"]["user_template"], review_watch.USER_TEMPLATE)
        self.assertEqual(document["range"]["commits"], self.range)

    def test_each_commit_keeps_the_deterministic_findings_and_the_labeled_model_findings(self):
        document, chat, _ = self.collect()
        self.assertEqual([item["sha"] for item in document["commits"]], self.range)
        risky = document["commits"][1]
        self.assertEqual(risky["subject"], "feat: add risky loader")
        self.assertEqual(risky["short"], self.shas["risky"][:7])
        self.assertEqual(sorted(item["kind"] for item in risky["deterministic"]["findings"]),
                         ["assert_validation", "bare_except", "eval_exec", "eval_exec", "pickle_load", "shell_true", "yaml_unsafe_load"])
        self.assertTrue(all(item["label"] == LABEL_DETERMINISTIC for item in risky["deterministic"]["findings"]))
        self.assertEqual(risky["model"]["risk"], "high")
        self.assertEqual([item["label"] for item in risky["model"]["findings"]], [LABEL_CORROBORATED, LABEL_OUTSIDE])
        self.assertEqual(risky["cross_check"], {"total": 2, "verified": 0, "outside_diff": 1, "corroborated": 1})
        self.assertEqual(risky["model"]["tokens"]["tokens_per_second"], 20.0)
        for item in document["commits"]:
            self.assertNotIn("reviewed_at", item)
            self.assertIn("wall_seconds", item["timing"])
        self.assertEqual(len(chat.sent), 4)

    def test_totals_count_findings_by_label_and_the_hallucinated_location_rate(self):
        document, _, _ = self.collect()
        totals = document["totals"]
        self.assertEqual(totals["commits"], 4)
        self.assertEqual(totals["model_findings"], 2)
        self.assertEqual(totals["findings_by_label"][LABEL_OUTSIDE], 1)
        self.assertEqual(totals["findings_by_label"][LABEL_CORROBORATED], 1)
        self.assertEqual(totals["findings_by_label"][LABEL_VERIFIED], 0)
        self.assertEqual(totals["findings_by_label"][LABEL_DETERMINISTIC], totals["deterministic_findings"])
        self.assertEqual(totals["hallucinated_location_rate"], 0.5)
        self.assertEqual(totals["model_valid"], 4)
        self.assertEqual(totals["risk"], {"low": 3, "medium": 0, "high": 1})
        walls = [item["timing"]["wall_seconds"] for item in document["commits"]]
        self.assertAlmostEqual(totals["wall_seconds_mean"], round(sum(walls) / 4, 3), places=3)
        self.assertEqual(totals["tokens_per_second"], 20.0)

    def test_the_projection_is_arithmetic_and_says_so(self):
        document, _, _ = self.collect()
        projection = document["projection"]
        self.assertEqual(projection["label"], "proyección aritmética, no medida 24 h")
        seconds = document["totals"]["wall_seconds_mean"]
        self.assertEqual(projection["seconds_per_commit"], seconds)
        self.assertEqual(projection["commits_per_hour"], round(3600 / seconds, 1))
        self.assertEqual(projection["commits_per_day"], round(86400 / seconds))
        self.assertIn("incluye la carga del modelo", projection["basis"])
        self.assertLessEqual(projection["seconds_per_commit_excluding_load"], seconds)

    def test_an_empty_run_has_no_projection(self):
        chat = FakeChat(default=reply())
        document, _, _ = self.collect(chat=chat, shas=[self.shas["docs"]])
        self.assertIsNone(document["totals"]["hallucinated_location_rate"])
        self.assertEqual(document["totals"]["model_valid"], 0)
        self.assertIsNone(document["projection"]["commits_per_hour"])

    def test_one_model_is_loaded_at_a_time_and_unloaded_at_the_end(self):
        document, _, admin = self.collect()
        generates = [payload for path, payload in admin.calls if path == "/api/generate"]
        self.assertEqual(generates, [{"model": "gemma4:e4b", "keep_alive": 0}])
        self.assertEqual(admin.loaded, [])
        self.assertEqual(admin.calls[-1][0], "/api/ps")

    def test_a_model_that_stays_loaded_aborts_the_run(self):
        with self.assertRaises(review_record.RecordError):
            self.collect(admin=FakeAdmin(stuck=True), unload_timeout=0.5)

    def test_the_model_is_unloaded_even_when_the_run_fails(self):
        admin = FakeAdmin(loaded=[])
        chat = FakeChat(default=OllamaError("Ollama request failed: refused"))
        with self.assertRaises(review_record.RecordError):
            self.collect(chat=chat, admin=admin)
        self.assertEqual(admin.calls[-1][0], "/api/ps")

    def test_missing_model_metadata_does_not_stop_the_run(self):
        document, _, _ = self.collect(admin=FakeAdmin(no_show=True))
        self.assertEqual(document["model"]["parameter_size"], None)

    def test_bad_inputs_are_rejected_before_any_request(self):
        chat, admin = FakeChat(default=reply()), FakeAdmin()
        for kwargs in ({"model": "gemma4:cloud"}, {"shas": []}, {"shas": ["HEAD"]}, {"shas": [self.range[0], self.range[0]]},
                       {"shas": ["f" * 40]}, {"seed": -1}):
            with self.subTest(kwargs=kwargs), self.assertRaises((ValueError, review_record.RecordError)):
                self.collect(chat=chat, admin=admin, **kwargs)
        self.assertEqual(chat.sent, [])
        self.assertEqual(admin.calls, [])

    def test_local_paths_and_user_names_are_scrubbed(self):
        leak = "Ver /Users/tester/proyecto/app.py de tester"
        chat = FakeChat([reply(), reply([finding("app/risky.py", 9, "docs", leak)], summary=leak)], default=reply())
        document, _, _ = self.collect(chat=chat)
        text = review_record.serialize(document)
        self.assertNotIn("/Users/tester", text)
        self.assertNotIn("tester", json.loads(text)["commits"][1]["model"]["summary"])
        self.assertIsNone(find_forbidden(text))

    def test_serialization_is_canonical_and_refuses_leaks(self):
        first, _, _ = self.collect()
        second, _, _ = self.collect()
        self.assertEqual(review_record.serialize(first), review_record.serialize(second))
        text = review_record.serialize(first)
        self.assertTrue(text.endswith("\n"))
        self.assertEqual(text, json.dumps(json.loads(text), ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        with self.assertRaises(ValueError):
            review_record.serialize({**first, "note": "/Users/someone/project"})

    def test_the_repository_is_not_modified(self):
        before = (run(self.repo, "status", "--porcelain=v1", "-uall"), run(self.repo, "rev-parse", "HEAD"))
        self.collect()
        self.assertEqual((run(self.repo, "status", "--porcelain=v1", "-uall"), run(self.repo, "rev-parse", "HEAD")), before)


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo, self.shas = make_repo(self.tmp.name)

    def main(self, args, **kwargs):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = review_record.main(args, **kwargs)
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def test_main_writes_the_evidence_and_prints_the_totals(self):
        chat, admin = FakeChat(default=reply([finding("app/risky.py", 9, "security")])), FakeAdmin()
        target = Path(self.tmp.name) / "out" / "run.json"
        shas = [self.shas["util"], self.shas["risky"]]
        code, out, err = self.main(["--repo", str(self.repo), "--out", str(target)], range_shas=shas,
                                   chat_factory=lambda url, seed: chat, admin_factory=lambda url: admin, sleep=no_sleep)
        self.assertEqual(code, 0, err)
        document = json.loads(target.read_text())
        self.assertEqual(document["schema"], review_record.RECORD_SCHEMA)
        self.assertEqual([item["sha"] for item in document["commits"]], shas)
        self.assertIn("commits 2", out)
        self.assertIn("proyección aritmética", out)
        self.assertEqual(admin.loaded, [])

    def test_unsafe_arguments_are_refused(self):
        for args in (["--ollama-url", "http://example.com:11435"], ["--model", "gemma4:cloud"], ["--repo", self.tmp.name]):
            with self.subTest(args=args):
                code, _, _ = self.main(args, range_shas=[self.shas["util"]], chat_factory=lambda url, seed: FakeChat(default=reply()),
                                       admin_factory=lambda url: FakeAdmin())
                self.assertEqual(code, 2)


class FixedRangeTests(unittest.TestCase):
    def test_the_fixed_range_is_six_to_eight_python_commits_of_this_repository(self):
        shas = review_record.FIXED_RANGE
        self.assertTrue(6 <= len(shas) <= 8)
        self.assertEqual(len(set(shas)), len(shas))
        config = review_watch.ReviewConfig(repo=str(ROOT), state_dir=tempfile.gettempdir())
        for sha in shas:
            self.assertRegex(sha, r"^[0-9a-f]{40}$")
            info = review_watch.read_commit(config, sha)
            self.assertFalse(info["merge"], sha)
            self.assertTrue(any(file["status"] == "reviewed" for file in info["files"]), f"{sha} touches Python")

    def test_the_range_covers_the_commits_that_added_the_named_modules(self):
        added = {}
        for name in ("tool_loop.py", "house.py", "json_task.py", "classify_eval.py"):
            added[name] = subprocess.run(["git", "-C", str(ROOT), "log", "--diff-filter=A", "--format=%H", "--", f"python/pudu_agent/{name}"],
                                         capture_output=True, text=True, check=True).stdout.split()[0]
        for name, sha in added.items():
            self.assertIn(sha, review_record.FIXED_RANGE, name)

    def test_the_range_is_ordered_oldest_first(self):
        order = subprocess.run(["git", "-C", str(ROOT), "rev-list", "--topo-order", "--reverse", "HEAD"], capture_output=True, text=True,
                               check=True).stdout.split()
        positions = [order.index(sha) for sha in review_record.FIXED_RANGE]
        self.assertEqual(positions, sorted(positions))


@unittest.skipUnless(EVIDENCE.exists(), "the recorded evidence has not been generated yet")
class CommittedEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.document = json.loads(EVIDENCE.read_text(encoding="utf-8"))

    def test_the_document_is_canonical_scrubbed_and_labeled(self):
        text = EVIDENCE.read_text(encoding="utf-8")
        self.assertEqual(text, review_record.serialize(self.document))
        self.assertIsNone(find_forbidden(text))
        self.assertEqual(self.document["schema"], review_record.RECORD_SCHEMA)
        self.assertEqual(self.document["label"], "medido en este equipo; una corrida sobre commits de este mismo repositorio")
        self.assertEqual(self.document["projection"]["label"], "proyección aritmética, no medida 24 h")
        self.assertEqual(self.document["range"]["commits"], list(review_record.FIXED_RANGE))
        self.assertEqual(self.document["prompt"]["revisions"], 0)

    def test_every_commit_of_the_range_was_reviewed_by_the_model(self):
        commits = self.document["commits"]
        self.assertEqual([item["sha"] for item in commits], list(review_record.FIXED_RANGE))
        for item in commits:
            self.assertEqual(item["status"], "reviewed", item["sha"])
            self.assertIn(item["model"]["status"], ("ok", "invalid"), item["sha"])

    def test_the_totals_are_the_sum_of_the_commits(self):
        commits, totals = self.document["commits"], self.document["totals"]
        labeled = [finding for item in commits for finding in item["model"]["findings"]]
        counts = {label: sum(1 for finding in labeled if finding["label"] == label) for label in (LABEL_VERIFIED, LABEL_OUTSIDE, LABEL_CORROBORATED)}
        self.assertEqual(totals["commits"], len(commits))
        self.assertEqual(totals["model_findings"], len(labeled))
        self.assertEqual(totals["deterministic_findings"], sum(len(item["deterministic"]["findings"]) for item in commits))
        for label, count in counts.items():
            self.assertEqual(totals["findings_by_label"][label], count, label)
        self.assertEqual(totals["findings_by_label"][LABEL_DETERMINISTIC], totals["deterministic_findings"])
        if labeled:
            self.assertEqual(totals["hallucinated_location_rate"], round(counts[LABEL_OUTSIDE] / len(labeled), 4))
        walls = [item["timing"]["wall_seconds"] for item in commits]
        self.assertAlmostEqual(totals["wall_seconds_mean"], sum(walls) / len(walls), places=2)

    def test_every_cross_check_label_follows_from_the_recorded_checks(self):
        for item in self.document["commits"]:
            for found in item["model"]["findings"]:
                checks = found["checks"]
                if not (checks["file_in_diff"] and checks["line_in_hunk"]):
                    self.assertEqual(found["label"], LABEL_OUTSIDE)
                elif checks["corroborated_by"]:
                    self.assertEqual((found["label"], found["kind"]), (LABEL_CORROBORATED, "security"))
                else:
                    self.assertEqual(found["label"], LABEL_VERIFIED)
            self.assertEqual(item["cross_check"], review_watch.tally(item["model"]["findings"]))

    def test_the_projection_follows_from_the_measured_mean(self):
        projection, totals = self.document["projection"], self.document["totals"]
        self.assertEqual(projection["seconds_per_commit"], totals["wall_seconds_mean"])
        self.assertEqual(projection["commits_per_hour"], round(3600 / totals["wall_seconds_mean"], 1))
        self.assertEqual(projection["commits_per_day"], round(86400 / totals["wall_seconds_mean"]))

    def test_the_evidence_is_served_by_the_presentation_assets(self):
        path, content_type, limit = PRESENTATION_ASSETS["review-watch-run.json"]
        self.assertEqual((path, content_type), ("docs/demos/pycon-2026/evidence/review-watch-run.json", "application/json"))
        self.assertLess(EVIDENCE.stat().st_size, limit)


if __name__ == "__main__":
    unittest.main()
