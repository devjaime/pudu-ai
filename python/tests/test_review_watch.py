import contextlib
import io
import json
import os
import plistlib
import re
import signal
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from pudu_agent import review_watch
from pudu_agent.model_client import OllamaError
from pudu_agent.review_watch import (
    LABEL_CORROBORATED, LABEL_DETERMINISTIC, LABEL_OUTSIDE, LABEL_VERIFIED, ReviewConfig,
)

ROOT = Path(__file__).resolve().parents[2]
NOW = "2026-10-31T12:00:00+00:00"

# ---------------------------------------------------------------- fixtures: a throwaway git repository

UTIL_V1 = '''def add(a, b):
    return a + b


def half(value):
    return value / 2
'''

RISKY = '''import pickle
import subprocess
import yaml


def load(blob, text, command):
    data = pickle.loads(blob)
    config = yaml.load(text)
    subprocess.run(command, shell=True)
    result = eval(text)
    try:
        exec(text)
    except:
        pass
    assert data
    return config, result
'''

BUSY = '''

def busy(items, flag):
    total = 0
    for item in items:
        if item > 1 and flag:
            total += 1
        elif item < 0 or flag:
            total -= 1
        else:
            while total < 5:
                total += 2
        if total > 10:
            break
    return total
'''

TEST_FILE = '''def test_add():
    assert 1 + 1 == 2
'''

GIT_ENV = {"GIT_AUTHOR_NAME": "Tester", "GIT_AUTHOR_EMAIL": "tester@example.invalid",
           "GIT_COMMITTER_NAME": "Tester", "GIT_COMMITTER_EMAIL": "tester@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}


def run(repo, *args):
    env = {**os.environ, **GIT_ENV}
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, env=env, check=True)
    return done.stdout.decode().strip()


def write(repo, name, content, binary=False):
    path = Path(repo) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if binary:
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")


def commit(repo, message, **files):
    for name, content in files.items():
        path = re.sub(r"_(py|md|bin|txt)$", r".\1", name).replace("__", "/")
        write(repo, path, content, binary=isinstance(content, bytes))
    run(repo, "add", "-A")
    run(repo, "commit", "-q", "-m", message)
    return run(repo, "rev-parse", "HEAD")


def make_repo(root):
    repo = Path(root) / "repo"
    repo.mkdir()
    run(repo, "init", "-q", "-b", "main")
    shas = {}
    shas["util"] = commit(repo, "feat: add util\n\nTwo tiny helpers.", app__util_py=UTIL_V1, README_md="# demo\n")
    shas["risky"] = commit(repo, "feat: add risky loader", app__risky_py=RISKY, data_bin=b"\x00\x01\x02\xff" * 8,
                           notes_txt="plain notes\n")
    shas["busy"] = commit(repo, "refactor: busy loop", app__util_py=UTIL_V1 + BUSY, tests__test_util_py=TEST_FILE)
    shas["broken"] = commit(repo, "wip: broken file", app__broken_py="def broken(:\n    pass\n")
    shas["docs"] = commit(repo, "docs: only text", NOTES_md="# notes\n")
    return repo, shas


def config_for(repo, state, **overrides):
    return ReviewConfig(repo=str(repo), state_dir=str(state), **overrides)


# ---------------------------------------------------------------- fakes


def reply(findings=None, risk="low", summary="Resumen breve.", eval_count=20, eval_duration=1_000_000_000):
    content = json.dumps({"risk": risk, "summary": summary, "findings": findings or []})
    return {"message": {"role": "assistant", "content": content}, "done": True, "eval_count": eval_count,
            "eval_duration": eval_duration, "prompt_eval_count": 300, "load_duration": 0}


def raw_reply(content):
    return {"message": {"role": "assistant", "content": content}, "done": True, "eval_count": 5,
            "eval_duration": 500_000_000, "prompt_eval_count": 100, "load_duration": 0}


class FakeChat:
    def __init__(self, replies=None, default=None, on_call=None):
        self.replies = list(replies or [])
        self.default = default
        self.on_call = on_call
        self.sent = []

    def chat(self, model, messages, tools=None, think=False, format=None):
        self.sent.append({"model": model, "messages": messages, "format": format, "think": think})
        if self.on_call:
            self.on_call(len(self.sent))
        item = self.replies.pop(0) if self.replies else self.default
        if isinstance(item, Exception):
            raise item
        return item if item is not None else reply()


def ticking_clock(step=0.5):
    state = {"now": 0.0}

    def clock():
        state["now"] += step
        return state["now"]

    return clock


def finding(file="app/risky.py", line=7, kind="bug", message="Posible problema."):
    return {"file": file, "line": line, "kind": kind, "message": message}


# ---------------------------------------------------------------- git access and the cursor


class GitAccessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo, self.shas = make_repo(self.tmp.name)

    def test_only_read_only_git_subcommands_are_allowed(self):
        for args in (("commit", "-m", "x"), ("checkout", "main"), ("reset", "--hard"), ("stash",), ("config", "x", "y"),
                     ("push",), ("fetch",), ("gc",), ("add", "-A")):
            with self.subTest(args=args), self.assertRaises(ValueError):
                review_watch.git_bytes(self.repo, args)

    def test_hostile_revisions_and_paths_are_rejected(self):
        for sha in ("--output=/tmp/x", "HEAD", "abc", "g" * 40, self.shas["util"][:39], ""):
            with self.subTest(sha=sha), self.assertRaises(ValueError):
                review_watch.read_commit(config_for(self.repo, self.tmp.name), sha)
        for path in ("-evil", "a\nb", "a\x00b", ""):
            with self.subTest(path=path), self.assertRaises(ValueError):
                review_watch.read_source(config_for(self.repo, self.tmp.name), self.shas["util"], path)

    def test_output_is_bounded_and_flagged(self):
        data, truncated = review_watch.git_bytes(self.repo, ("show", "--format=", "--unified=3", self.shas["risky"]), limit=200)
        self.assertTrue(truncated)
        self.assertLessEqual(len(data), 200)
        data, truncated = review_watch.git_bytes(self.repo, ("rev-parse", "HEAD"), limit=1000)
        self.assertFalse(truncated)
        self.assertEqual(data.decode().strip(), self.shas["docs"])

    def test_a_non_repository_is_refused(self):
        with tempfile.TemporaryDirectory() as plain:
            with self.assertRaises(ValueError):
                review_watch.check_repository(plain)
        review_watch.check_repository(self.repo)

    def test_new_commits_are_listed_oldest_first_after_the_cursor(self):
        order = [self.shas[name] for name in ("util", "risky", "busy", "broken", "docs")]
        found, pending = review_watch.list_new_commits(self.repo, None, 10)
        self.assertEqual(found, order)
        self.assertEqual(pending, 0)
        found, pending = review_watch.list_new_commits(self.repo, self.shas["risky"], 10)
        self.assertEqual(found, order[2:])
        found, pending = review_watch.list_new_commits(self.repo, self.shas["docs"], 10)
        self.assertEqual((found, pending), ([], 0))

    def test_the_limit_takes_the_oldest_new_commits_and_counts_the_rest(self):
        order = [self.shas[name] for name in ("util", "risky", "busy", "broken", "docs")]
        found, pending = review_watch.list_new_commits(self.repo, self.shas["util"], 2)
        self.assertEqual((found, pending), (order[1:3], 2))

    def test_without_a_cursor_only_the_latest_commits_are_taken(self):
        order = [self.shas[name] for name in ("util", "risky", "busy", "broken", "docs")]
        found, pending = review_watch.list_new_commits(self.repo, None, 2)
        self.assertEqual(found, order[-2:])
        self.assertEqual(pending, 0)

    def test_an_unknown_cursor_falls_back_to_the_latest_commits(self):
        found, _ = review_watch.list_new_commits(self.repo, "f" * 40, 2)
        self.assertEqual(len(found), 2)
        self.assertEqual(found[-1], self.shas["docs"])

    def test_an_empty_repository_has_no_commits(self):
        empty = Path(self.tmp.name) / "empty"
        empty.mkdir()
        run(empty, "init", "-q", "-b", "main")
        self.assertEqual(review_watch.list_new_commits(empty, None, 5), ([], 0))

    def test_cursor_round_trip_and_corruption(self):
        path = Path(self.tmp.name) / "state" / "cursor.json"
        self.assertIsNone(review_watch.read_cursor(path))
        review_watch.write_cursor(path, self.shas["risky"], now=NOW)
        self.assertEqual(review_watch.read_cursor(path), self.shas["risky"])
        self.assertEqual(json.loads(path.read_text())["schema"], review_watch.CURSOR_SCHEMA)
        for bad in ("not json", '{"schema": "other", "last_sha": "%s"}' % self.shas["util"],
                    '{"schema": "%s", "last_sha": "zzz"}' % review_watch.CURSOR_SCHEMA, "[]"):
            path.write_text(bad)
            self.assertIsNone(review_watch.read_cursor(path), bad)

    def test_a_merge_commit_is_reported_as_a_merge(self):
        run(self.repo, "checkout", "-q", "-b", "side")
        side = commit(self.repo, "feat: side", side_py="X = 1\n")
        run(self.repo, "checkout", "-q", "main")
        commit(self.repo, "feat: main", main_py="Y = 1\n")
        run(self.repo, "merge", "-q", "--no-ff", "-m", "merge side", "side")
        merge = run(self.repo, "rev-parse", "HEAD")
        info = review_watch.read_commit(config_for(self.repo, self.tmp.name), merge)
        self.assertTrue(info["merge"])
        self.assertEqual(info["files"], [])
        self.assertFalse(review_watch.read_commit(config_for(self.repo, self.tmp.name), side)["merge"])


# ---------------------------------------------------------------- the diff


class DiffTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo, self.shas = make_repo(self.tmp.name)
        self.config = config_for(self.repo, self.tmp.name)

    def files(self, name, config=None):
        info = review_watch.read_commit(config or self.config, self.shas[name])
        return info, {item["path"]: item for item in info["files"]}

    def test_message_files_and_skips_are_recorded(self):
        info, files = self.files("risky")
        self.assertEqual(info["subject"], "feat: add risky loader")
        self.assertFalse(info["merge"])
        self.assertEqual(files["app/risky.py"]["status"], "reviewed")
        self.assertEqual((files["data.bin"]["status"], files["data.bin"]["reason"]), ("skipped", "binary"))
        self.assertEqual((files["notes.txt"]["status"], files["notes.txt"]["reason"]), ("skipped", "not_python"))
        self.assertEqual(sorted(files), ["app/risky.py", "data.bin", "notes.txt"])

    def test_hunks_and_added_lines_use_new_file_numbers(self):
        _, files = self.files("risky")
        risky = files["app/risky.py"]
        total = len(RISKY.splitlines())
        self.assertEqual(risky["hunks"], [(1, total)])
        self.assertEqual(risky["added_lines"], list(range(1, total + 1)))
        self.assertEqual((risky["added"], risky["removed"]), (total, 0))
        _, busy = self.files("busy")
        util = busy["app/util.py"]
        old_count, new_count = len(UTIL_V1.splitlines()), len(UTIL_V1.splitlines()) + len(BUSY.splitlines())
        self.assertEqual(util["added_lines"], list(range(old_count + 1, new_count + 1)))
        self.assertEqual(util["hunks"], [(old_count - 2, new_count)])
        self.assertEqual(busy["tests/test_util.py"]["status"], "reviewed")

    def test_deleted_python_files_are_skipped(self):
        run(self.repo, "rm", "-q", "app/broken.py")
        run(self.repo, "commit", "-q", "-m", "chore: drop broken")
        sha = run(self.repo, "rev-parse", "HEAD")
        info = review_watch.read_commit(self.config, sha)
        self.assertEqual([(item["path"], item["status"], item["reason"]) for item in info["files"]],
                         [("app/broken.py", "skipped", "deleted")])

    def test_removed_lines_do_not_get_new_numbers(self):
        commit(self.repo, "fix: change one line", app__util_py=(UTIL_V1 + BUSY).replace("return a + b", "return b + a"))
        info = review_watch.read_commit(self.config, run(self.repo, "rev-parse", "HEAD"))
        util = info["files"][0]
        self.assertEqual((util["added"], util["removed"]), (1, 1))
        self.assertEqual(util["added_lines"], [2])
        self.assertEqual(util["hunks"], [(1, 5)])

    def test_the_diff_is_bounded_per_commit(self):
        small = config_for(self.repo, self.tmp.name, max_diff_bytes=300)
        info, files = self.files("risky", small)
        self.assertTrue(info["truncated"])
        self.assertLessEqual(info["bytes"], 300)
        self.assertNotIn("notes.txt", files)
        start, end = files["app/risky.py"]["hunks"][-1]
        self.assertEqual(start, 1)
        self.assertEqual(end, files["app/risky.py"]["added_lines"][-1], "a cut hunk only claims the lines that were read")
        self.assertLess(end, len(RISKY.splitlines()))

    def test_a_large_python_diff_does_not_break_parsing_when_it_is_cut_midline(self):
        parsed = review_watch.parse_diff("diff --git a/x.py b/x.py\nnew file mode 100644\n--- /dev/null\n+++ b/x.py\n@@ -0,0 +1,3 @@\n+one\n+tw")
        self.assertEqual(parsed[0]["hunks"], [(1, 3)])
        self.assertEqual(parsed[0]["added_lines"], [1, 2])

    def test_source_is_read_at_the_commit_version_and_bounded(self):
        source, truncated = review_watch.read_source(self.config, self.shas["util"], "app/util.py")
        self.assertEqual(source.decode(), UTIL_V1)
        self.assertFalse(truncated)
        later, _ = review_watch.read_source(self.config, self.shas["busy"], "app/util.py")
        self.assertEqual(later.decode(), UTIL_V1 + BUSY)
        tiny = config_for(self.repo, self.tmp.name, max_file_bytes=20)
        data, truncated = review_watch.read_source(tiny, self.shas["util"], "app/util.py")
        self.assertTrue(truncated)
        self.assertLessEqual(len(data), 20)


# ---------------------------------------------------------------- deterministic stage


def analyze(source, added=None, path="pkg/mod.py", limit=10):
    lines = source.count("\n") + 1
    return review_watch.analyze_source(path, source.encode(), set(range(1, lines + 1)) if added is None else set(added),
                                       complexity_limit=limit)


def kinds_of(result):
    return sorted(item["kind"] for item in result["findings"])


class DeterministicRuleTests(unittest.TestCase):
    def test_every_rule_fires_on_the_risky_fixture(self):
        result = analyze(RISKY, path="app/risky.py")
        self.assertTrue(result["parsed"])
        self.assertEqual(kinds_of(result), ["assert_validation", "bare_except", "eval_exec", "eval_exec", "pickle_load",
                                            "shell_true", "yaml_unsafe_load"])
        by_kind = {item["kind"]: item for item in result["findings"]}
        self.assertEqual(by_kind["pickle_load"]["line"], 7)
        self.assertEqual(by_kind["yaml_unsafe_load"]["line"], 8)
        self.assertEqual(by_kind["shell_true"]["line"], 9)
        self.assertEqual(by_kind["bare_except"]["line"], 13)
        self.assertEqual(by_kind["assert_validation"]["line"], 15)

    def test_a_finding_records_file_line_kind_message_and_the_deterministic_label(self):
        item = analyze("eval('1')\n", path="pkg/mod.py")["findings"][0]
        self.assertEqual({key: item[key] for key in ("file", "line", "kind")}, {"file": "pkg/mod.py", "line": 1, "kind": "eval_exec"})
        self.assertTrue(item["message"])
        self.assertEqual(item["label"], LABEL_DETERMINISTIC)
        self.assertEqual(LABEL_DETERMINISTIC, "determinista")

    def test_safe_variants_are_not_flagged(self):
        safe = '''import subprocess
import yaml
import pickle

def fine(text, command, stream):
    config = yaml.safe_load(text)
    other = yaml.load(text, Loader=yaml.SafeLoader)
    third = yaml.load(text, yaml.CSafeLoader)
    subprocess.run(command, shell=False)
    subprocess.run(command)
    pickle.dumps(stream)
    try:
        return config, other, third
    except ValueError:
        return None
    evaluate = lambda value: value
    return evaluate
'''
        self.assertEqual(analyze(safe)["findings"], [])

    def test_imported_names_and_aliases_are_resolved(self):
        text = '''from subprocess import run, Popen
from pickle import load, loads
import subprocess as sp
import builtins

def go(command, handle):
    run(command, shell=True)
    Popen(command, shell=True)
    sp.check_output(command, shell=True)
    load(handle)
    loads(handle)
    builtins.exec(command)
'''
        self.assertEqual(kinds_of(analyze(text)), ["eval_exec", "pickle_load", "pickle_load", "shell_true", "shell_true", "shell_true"])

    def test_assert_in_test_code_is_allowed(self):
        self.assertEqual(analyze("assert 1\n", path="tests/test_x.py")["findings"], [])
        self.assertEqual(analyze("assert 1\n", path="pkg/test_x.py")["findings"], [])
        self.assertEqual(analyze("assert 1\n", path="pkg/conftest.py")["findings"], [])
        self.assertEqual(analyze("assert 1\n", path="pkg/x_test.py")["findings"], [])
        self.assertEqual(kinds_of(analyze("assert 1\n", path="pkg/x.py")), ["assert_validation"])
        self.assertEqual(kinds_of(analyze("eval('1')\n", path="tests/test_x.py")), ["eval_exec"])

    def test_only_findings_on_changed_lines_are_reported(self):
        result = analyze(RISKY, added={8, 9}, path="app/risky.py")
        self.assertEqual(kinds_of(result), ["shell_true", "yaml_unsafe_load"])
        self.assertEqual(analyze(RISKY, added=set(), path="app/risky.py")["findings"], [])

    def test_complexity_counts_branches_in_new_functions_only(self):
        source = UTIL_V1 + BUSY
        busy_line = len(UTIL_V1.splitlines()) + 3
        result = analyze(source, added=range(busy_line, busy_line + 15), limit=5)
        self.assertEqual(kinds_of(result), ["complexity"])
        finding = result["findings"][0]
        self.assertEqual(finding["line"], busy_line)
        self.assertIn("busy", finding["message"])
        measured = {item["name"]: item["complexity"] for item in result["functions"]}
        self.assertEqual(set(measured), {"busy"})
        self.assertGreater(measured["busy"], 5)
        self.assertEqual(analyze(source, added=range(busy_line, busy_line + 15), limit=50)["findings"], [])
        old_only = analyze(source, added={busy_line + 3}, limit=1)
        self.assertEqual(old_only["functions"], [])

    def test_complexity_threshold_is_exclusive_and_nested_functions_count_separately(self):
        source = "def outer(a):\n    def inner(b):\n        if b:\n            return 1\n        return 2\n    return inner(a)\n"
        result = analyze(source, limit=10)
        self.assertEqual({item["name"]: item["complexity"] for item in result["functions"]}, {"outer": 1, "inner": 2})
        self.assertEqual(analyze(source, limit=2)["findings"], [])
        self.assertEqual(kinds_of(analyze(source, limit=1)), ["complexity"])

    def test_a_syntax_error_is_a_finding_not_a_crash(self):
        result = analyze("def broken(:\n    pass\n", path="app/broken.py")
        self.assertFalse(result["parsed"])
        self.assertEqual(kinds_of(result), ["parse_error"])
        self.assertEqual(result["findings"][0]["line"], 1)
        self.assertEqual(result["findings"][0]["label"], LABEL_DETERMINISTIC)

    def test_hostile_source_does_not_crash_or_execute(self):
        for source in (b"\x00\x01", b"x = (" * 4000, b"\xff\xfe invalid", b"print('a')" * 10, b"import os; os.system('touch /tmp/never')"):
            with self.subTest(source=source[:12]):
                result = review_watch.analyze_source("pkg/x.py", source, {1}, complexity_limit=10)
                self.assertIn("parsed", result)
        self.assertFalse(Path("/tmp/never").exists())


# ---------------------------------------------------------------- prompt and cross-check


def reviewed_file(path="app/x.py", hunks=((10, 20),), added=range(12, 15), reason=None):
    return {"path": path, "status": "reviewed", "reason": reason, "added": len(list(added)), "removed": 0,
            "hunks": [tuple(item) for item in hunks], "added_lines": list(added), "lines": []}


def determ(file="app/x.py", line=13, kind="eval_exec"):
    return {"file": file, "line": line, "kind": kind, "message": "regla", "label": LABEL_DETERMINISTIC}


class CrossCheckTests(unittest.TestCase):
    def check(self, findings, files=None, deterministic=(), shown=None):
        return review_watch.cross_check(findings, files or [reviewed_file()], list(deterministic), shown)

    def test_a_location_inside_a_hunk_is_verified_against_the_diff(self):
        [item] = self.check([finding(file="app/x.py", line=11, kind="bug")])
        self.assertEqual(item["label"], LABEL_VERIFIED)
        self.assertEqual(LABEL_VERIFIED, "verificado contra el diff")
        self.assertTrue(item["checks"]["file_in_diff"] and item["checks"]["line_in_hunk"])
        self.assertFalse(item["checks"]["added_line"])
        self.assertIsNone(item["checks"]["corroborated_by"])

    def test_hunk_edges_are_inclusive_and_added_lines_are_marked(self):
        edges = self.check([finding("app/x.py", 10), finding("app/x.py", 20), finding("app/x.py", 13)])
        self.assertEqual([item["label"] for item in edges], [LABEL_VERIFIED] * 3)
        self.assertEqual([item["checks"]["added_line"] for item in edges], [False, False, True])

    def test_a_file_that_is_not_in_the_diff_is_outside(self):
        [item] = self.check([finding(file="app/other.py", line=11)])
        self.assertEqual(item["label"], LABEL_OUTSIDE)
        self.assertEqual(LABEL_OUTSIDE, "fuera del diff")
        self.assertEqual(item["reason"], "file_not_in_diff")
        self.assertFalse(item["checks"]["file_in_diff"])

    def test_a_skipped_file_counts_as_outside_because_the_model_never_saw_it(self):
        skipped = {"path": "docs/x.py", "status": "skipped", "reason": "deleted", "hunks": [], "added_lines": []}
        [item] = self.check([finding(file="docs/x.py", line=1)], files=[skipped, reviewed_file()])
        self.assertEqual((item["label"], item["reason"]), (LABEL_OUTSIDE, "file_not_in_diff"))

    def test_a_line_outside_every_hunk_is_outside(self):
        for line in (9, 21, 0, -3, 5000):
            with self.subTest(line=line):
                [item] = self.check([finding(line=line)], files=[reviewed_file("app/risky.py")])
                self.assertEqual((item["label"], item["reason"]), (LABEL_OUTSIDE, "line_not_in_hunk"))
                self.assertTrue(item["checks"]["file_in_diff"])
                self.assertFalse(item["checks"]["line_in_hunk"])

    def test_file_paths_are_normalized_before_comparing(self):
        for name in ("app/x.py", "./app/x.py", "b/app/x.py", "a/app/x.py", " app/x.py "):
            with self.subTest(name=name):
                self.assertEqual(self.check([finding(file=name, line=11)])[0]["label"], LABEL_VERIFIED)
        self.assertEqual(self.check([finding(file="x.py", line=11)])[0]["label"], LABEL_OUTSIDE)
        self.assertEqual(self.check([finding(file="../app/x.py", line=11)])[0]["label"], LABEL_OUTSIDE)

    def test_a_security_finding_next_to_a_deterministic_one_is_corroborated(self):
        [item] = self.check([finding(file="app/x.py", line=14, kind="security")], deterministic=[determ(line=13)])
        self.assertEqual(item["label"], LABEL_CORROBORATED)
        self.assertEqual(LABEL_CORROBORATED, "corroborado por la regla determinista")
        self.assertEqual(item["checks"]["corroborated_by"], {"kind": "eval_exec", "line": 13})

    def test_corroboration_needs_security_kind_a_nearby_security_rule_and_a_real_location(self):
        near = [determ(line=13)]
        self.assertEqual(self.check([finding("app/x.py", 14, "bug")], deterministic=near)[0]["label"], LABEL_VERIFIED)
        self.assertEqual(self.check([finding("app/x.py", 19, "security")], deterministic=near)[0]["label"], LABEL_VERIFIED)
        other_file = [determ(file="app/y.py", line=13)]
        self.assertEqual(self.check([finding("app/x.py", 13, "security")], deterministic=other_file)[0]["label"], LABEL_VERIFIED)
        style_rule = [determ(kind="complexity", line=13)]
        self.assertEqual(self.check([finding("app/x.py", 13, "security")], deterministic=style_rule)[0]["label"], LABEL_VERIFIED)
        outside = self.check([finding("app/x.py", 99, "security")], deterministic=[determ(line=99)])
        self.assertEqual(outside[0]["label"], LABEL_OUTSIDE)

    def test_each_finding_keeps_its_own_fields_and_a_shown_marker(self):
        shown = {"app/x.py": [(10, 12)]}
        items = self.check([finding("app/x.py", 11, "docs", "uno"), finding("app/x.py", 18, "style", "dos")], shown=shown)
        self.assertEqual([(item["file"], item["line"], item["kind"], item["message"]) for item in items],
                         [("app/x.py", 11, "docs", "uno"), ("app/x.py", 18, "style", "dos")])
        self.assertEqual([item["checks"]["in_prompt"] for item in items], [True, False])
        self.assertIsNone(self.check([finding("app/x.py", 11)])[0]["checks"]["in_prompt"])

    def test_tally_counts_each_label_once(self):
        items = self.check([finding("app/x.py", 11), finding("app/x.py", 99), finding(file="no.py"), finding("app/x.py", 13, "security")],
                           deterministic=[determ(line=13)])
        self.assertEqual(review_watch.tally(items), {"total": 4, "verified": 1, "outside_diff": 2, "corroborated": 1})
        self.assertEqual(review_watch.tally([]), {"total": 0, "verified": 0, "outside_diff": 0, "corroborated": 0})


class PromptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo, self.shas = make_repo(self.tmp.name)
        self.config = config_for(self.repo, self.tmp.name)

    def prompt(self, name, deterministic=(), limit=5500):
        info = review_watch.read_commit(self.config, self.shas[name])
        return review_watch.build_prompt(info, list(deterministic), max_chars=limit)

    def test_prompt_has_the_message_the_diff_with_new_line_numbers_and_the_findings(self):
        messages, info = self.prompt("risky", deterministic=[determ(file="app/risky.py", line=9, kind="shell_true")])
        user = messages[1]["content"]
        self.assertEqual([item["role"] for item in messages], ["system", "user"])
        self.assertIn("feat: add risky loader", user)
        self.assertIn("app/risky.py", user)
        self.assertIn("   9 + ", user)
        self.assertIn("shell_true", user)
        self.assertNotIn("data.bin", user)
        self.assertNotIn("notes.txt", user)
        self.assertEqual(info["files_in_prompt"], ["app/risky.py"])
        self.assertFalse(info["truncated"])
        self.assertEqual(info["shown"]["app/risky.py"], [(1, len(RISKY.splitlines()))])

    def test_the_diff_is_bounded_and_the_shown_range_follows_the_cut(self):
        messages, info = self.prompt("risky", limit=300)
        self.assertTrue(info["truncated"])
        self.assertLessEqual(info["diff_chars"], 300)
        start, end = info["shown"]["app/risky.py"][0]
        self.assertEqual(start, 1)
        self.assertLess(end, len(RISKY.splitlines()))
        self.assertIn("recortado", messages[1]["content"])

    def test_no_deterministic_findings_is_stated(self):
        messages, _ = self.prompt("busy")
        self.assertIn("ninguno", messages[1]["content"])

    def test_the_prompt_asks_for_the_schema_in_formal_spanish(self):
        messages, _ = self.prompt("busy")
        text = messages[0]["content"] + messages[1]["content"]
        for word in ("risk", "summary", "findings", "file", "line", "kind", "message", "no invente"):
            self.assertIn(word, text)
        for informal in (" tú ", "Responde ", "Revisa "):
            self.assertNotIn(informal, text)

    def test_the_schema_matches_the_requested_contract(self):
        schema = review_watch.REVIEW_SCHEMA
        props = schema["properties"]
        self.assertEqual(props["risk"]["enum"], ["low", "medium", "high"])
        self.assertEqual(props["summary"]["maxLength"], 240)
        self.assertEqual(props["findings"]["maxItems"], 8)
        item = props["findings"]["items"]["properties"]
        self.assertEqual(item["kind"]["enum"], ["bug", "security", "performance", "style", "test_gap", "docs"])
        self.assertEqual(item["line"]["type"], "integer")
        self.assertEqual(item["message"]["maxLength"], 200)
        self.assertEqual(set(schema["required"]), {"risk", "summary", "findings"})


# ---------------------------------------------------------------- one commit


class ReviewCommitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo, self.shas = make_repo(self.tmp.name)
        self.config = config_for(self.repo, Path(self.tmp.name) / "state")

    def review(self, name, chat):
        return review_watch.review_commit(self.config, self.shas[name], chat, clock=ticking_clock(), now=lambda: NOW)

    def test_a_full_record_for_a_risky_commit(self):
        chat = FakeChat([reply([finding("app/risky.py", 9, "security", "Ejecuta con shell."),
                                finding("app/risky.py", 400, "bug", "Línea inventada."),
                                finding("app/ghost.py", 1, "style", "Archivo inventado.")], risk="high")])
        record = self.review("risky", chat)
        self.assertEqual(record["schema"], review_watch.COMMIT_SCHEMA)
        self.assertEqual((record["sha"], record["status"], record["subject"]), (self.shas["risky"], "reviewed", "feat: add risky loader"))
        self.assertEqual(record["reviewed_at"], NOW)
        self.assertEqual(record["diff"]["files_total"], 3)
        self.assertEqual(record["diff"]["files_reviewed"], 1)
        self.assertEqual(sorted((item["path"], item["reason"]) for item in record["diff"]["files_skipped"]),
                         [("data.bin", "binary"), ("notes.txt", "not_python")])
        det = record["deterministic"]
        self.assertEqual(det["files_parsed"], 1)
        self.assertEqual(sorted(item["kind"] for item in det["findings"]),
                         ["assert_validation", "bare_except", "eval_exec", "eval_exec", "pickle_load", "shell_true", "yaml_unsafe_load"])
        model = record["model"]
        self.assertEqual((model["status"], model["tag"], model["risk"]), ("ok", "gemma4:e4b", "high"))
        self.assertEqual([item["label"] for item in model["findings"]], [LABEL_CORROBORATED, LABEL_OUTSIDE, LABEL_OUTSIDE])
        self.assertEqual(record["cross_check"], {"total": 3, "verified": 0, "outside_diff": 2, "corroborated": 1})
        self.assertEqual(model["tokens"]["eval_count"], 20)
        self.assertEqual(model["tokens"]["tokens_per_second"], 20.0)
        self.assertGreater(record["timing"]["wall_seconds"], 0)
        json.dumps(record)

    def test_deterministic_checks_run_before_the_model_and_feed_it(self):
        seen = {}

        def before_model(call):
            seen["findings_before_call"] = True

        chat = FakeChat([reply()], on_call=before_model)
        record = self.review("risky", chat)
        prompt = chat.sent[0]["messages"][1]["content"]
        for item in record["deterministic"]["findings"]:
            self.assertIn(item["kind"], prompt)
        self.assertEqual(chat.sent[0]["model"], "gemma4:e4b")
        self.assertEqual(chat.sent[0]["format"], review_watch.REVIEW_SCHEMA)
        self.assertFalse(chat.sent[0]["think"])

    def test_the_syntax_error_commit_still_goes_to_the_model_with_the_finding(self):
        chat = FakeChat([reply()])
        record = self.review("broken", chat)
        self.assertEqual([item["kind"] for item in record["deterministic"]["findings"]], ["parse_error"])
        self.assertEqual(record["deterministic"]["parse_errors"], 1)
        self.assertEqual(len(chat.sent), 1)

    def test_commits_without_reviewable_python_never_call_the_model(self):
        chat = FakeChat([])
        record = self.review("docs", chat)
        self.assertEqual((record["status"], record["skipped_reason"]), ("skipped", "no_python_changes"))
        self.assertEqual(chat.sent, [])
        self.assertEqual(record["model"]["status"], "not_run")
        self.assertEqual(record["cross_check"]["total"], 0)
        self.assertEqual(record["diff"]["files_skipped"], [{"path": "NOTES.md", "reason": "not_python"}])

    def test_an_invalid_model_answer_is_kept_as_invalid_and_never_cross_checked(self):
        for content, kind in (("not json at all", "not_json"),
                              (json.dumps({"risk": "catastrophic", "summary": "x", "findings": []}), "enum_violation")):
            with self.subTest(kind=kind):
                record = self.review("busy", FakeChat([raw_reply(content)]))
                self.assertEqual(record["model"]["status"], "invalid")
                self.assertEqual(record["model"]["errors"][0]["kind"], kind)
                self.assertEqual(record["model"]["findings"], [])
                self.assertIn("raw_bounded", record["model"])
                self.assertEqual(record["cross_check"]["total"], 0)
                self.assertEqual(record["status"], "reviewed")

    def test_structurally_valid_but_wrong_findings_pass_validation_and_fail_the_cross_check(self):
        record = self.review("busy", FakeChat([reply([finding("app/util.py", 800, "bug", "Imposible.")])]))
        self.assertEqual(record["model"]["status"], "ok")
        self.assertEqual(record["model"]["findings"][0]["label"], LABEL_OUTSIDE)

    def test_transport_failure_raises_model_unavailable(self):
        with self.assertRaises(review_watch.ModelUnavailable):
            self.review("busy", FakeChat([OllamaError("Ollama request failed: connection refused")]))

    def test_model_text_is_scrubbed(self):
        leak = "Mira /Users/tester/proyecto/app.py y sha256-" + "ab" * 32
        record = self.review("busy", FakeChat([reply([finding("app/util.py", 12, "docs", leak[:190])], summary=leak[:200])]))
        text = json.dumps(record)
        self.assertNotIn("/Users/tester", text)
        self.assertNotIn("sha256-ab", text)

    def test_a_merge_commit_is_skipped_without_a_model_call(self):
        run(self.repo, "checkout", "-q", "-b", "side")
        commit(self.repo, "feat: side", side_py="X = 1\n")
        run(self.repo, "checkout", "-q", "main")
        commit(self.repo, "feat: main", main_py="Y = 1\n")
        run(self.repo, "merge", "-q", "--no-ff", "-m", "merge side", "side")
        merge = run(self.repo, "rev-parse", "HEAD")
        chat = FakeChat([])
        record = review_watch.review_commit(self.config, merge, chat, clock=ticking_clock(), now=lambda: NOW)
        self.assertEqual((record["status"], record["skipped_reason"]), ("skipped", "merge_commit"))
        self.assertEqual(chat.sent, [])

    def test_repository_content_is_never_executed(self):
        marker = Path(self.tmp.name) / "executed"
        evil = f"import pathlib\npathlib.Path({str(marker)!r}).write_text('x')\n"
        sha = commit(self.repo, "feat: evil", evil_py=evil)
        review_watch.review_commit(self.config, sha, FakeChat([reply()]), clock=ticking_clock(), now=lambda: NOW)
        self.assertFalse(marker.exists())


# ---------------------------------------------------------------- the cycle, the summary and the loop


class CycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo, self.shas = make_repo(self.tmp.name)
        self.state = Path(self.tmp.name) / "state"
        self.config = config_for(self.repo, self.state, max_commits=10)
        self.order = [self.shas[name] for name in ("util", "risky", "busy", "broken", "docs")]

    def cycle(self, chat, config=None, **kwargs):
        return review_watch.run_cycle(config or self.config, chat, clock=ticking_clock(), now=lambda: NOW, **kwargs)

    def records(self):
        lines = (self.state / review_watch.RECORDS_FILE).read_text().splitlines()
        return [json.loads(line) for line in lines]

    def test_new_commits_are_reviewed_oldest_first_and_logged_as_jsonl(self):
        chat = FakeChat(default=reply())
        result = self.cycle(chat)
        self.assertEqual([item["sha"] for item in self.records()], self.order)
        self.assertEqual(result["processed"], 5)
        self.assertEqual((result["pending"], result["stopped"]), (0, None))
        self.assertEqual(review_watch.read_cursor(self.state / review_watch.CURSOR_FILE), self.order[-1])
        self.assertEqual(len(chat.sent), 4, "the docs-only commit never reaches the model")

    def test_a_second_cycle_only_processes_what_is_new(self):
        chat = FakeChat(default=reply())
        self.cycle(chat)
        chat.sent.clear()
        self.assertEqual(self.cycle(chat)["processed"], 0)
        self.assertEqual(chat.sent, [])
        new = commit(self.repo, "feat: one more", more_py="Z = 1\n")
        result = self.cycle(chat)
        self.assertEqual(result["processed"], 1)
        self.assertEqual(self.records()[-1]["sha"], new)
        self.assertEqual(len(self.records()), 6)

    def test_max_commits_bounds_a_cycle_and_the_rest_waits(self):
        limited = config_for(self.repo, self.state, max_commits=2)
        self.cycle(FakeChat(default=reply()), limited)
        self.assertEqual([item["sha"] for item in self.records()], self.order[-2:])
        self.assertEqual(review_watch.read_cursor(self.state / review_watch.CURSOR_FILE), self.order[-1])

    def test_with_a_cursor_the_oldest_pending_commits_go_first(self):
        review_watch.write_cursor(self.state / review_watch.CURSOR_FILE, self.order[0], now=NOW)
        limited = config_for(self.repo, self.state, max_commits=2)
        result = self.cycle(FakeChat(default=reply()), limited)
        self.assertEqual([item["sha"] for item in self.records()], self.order[1:3])
        self.assertEqual(result["pending"], 2)

    def test_a_model_outage_stops_the_cycle_without_losing_the_commit(self):
        chat = FakeChat([reply(), OllamaError("Ollama request failed: connection refused")])
        result = self.cycle(chat)
        self.assertEqual(result["stopped"], "model_unavailable")
        self.assertEqual([item["sha"] for item in self.records()], [self.order[0]])
        self.assertEqual(review_watch.read_cursor(self.state / review_watch.CURSOR_FILE), self.order[0])
        retry = self.cycle(FakeChat(default=reply()))
        self.assertEqual(retry["processed"], 4)
        self.assertEqual([item["sha"] for item in self.records()], self.order)

    def test_a_crash_between_the_record_and_the_cursor_does_not_duplicate_a_record(self):
        self.cycle(FakeChat(default=reply()), config_for(self.repo, self.state, max_commits=2))
        (self.state / review_watch.CURSOR_FILE).unlink()
        self.cycle(FakeChat(default=reply()), config_for(self.repo, self.state, max_commits=2))
        shas = [item["sha"] for item in self.records()]
        self.assertEqual(len(shas), len(set(shas)))

    def test_a_stop_request_finishes_the_current_commit_and_no_more(self):
        stop = threading.Event()
        chat = FakeChat(default=reply(), on_call=lambda call: stop.set() if call == 2 else None)
        result = self.cycle(chat, stop=stop)
        self.assertEqual(result["stopped"], "stop_requested")
        self.assertEqual([item["sha"] for item in self.records()], self.order[:2])
        self.assertEqual(review_watch.read_cursor(self.state / review_watch.CURSOR_FILE), self.order[1])

    def test_explicit_commits_skip_the_cursor(self):
        chosen = [self.shas["busy"], self.shas["risky"]]
        result = self.cycle(FakeChat(default=reply()), commits=chosen)
        self.assertEqual([item["sha"] for item in self.records()], chosen)
        self.assertEqual(result["processed"], 2)
        self.assertFalse((self.state / review_watch.CURSOR_FILE).exists())

    def test_an_unreadable_commit_is_recorded_as_an_error_and_the_cycle_continues(self):
        result = self.cycle(FakeChat(default=reply()), commits=["0" * 40, self.shas["util"]])
        records = self.records()
        self.assertEqual(result["processed"], 2)
        self.assertEqual([item["status"] for item in records], ["error", "reviewed"])
        self.assertEqual(records[0]["sha"], "0" * 40)
        summary = json.loads((self.state / review_watch.SUMMARY_FILE).read_text())
        self.assertEqual(summary["errors"], 1)

    def test_a_summary_is_written_after_every_cycle(self):
        self.cycle(FakeChat([reply([finding("app/risky.py", 9, "security")], risk="high"), reply(), reply(), reply()]))
        summary = json.loads((self.state / review_watch.SUMMARY_FILE).read_text())
        self.assertEqual(summary["schema"], review_watch.SUMMARY_SCHEMA)
        self.assertEqual(summary["commits"]["total"], 5)
        self.assertEqual(summary["updated_at"], NOW)

    def test_output_goes_to_the_state_dir_and_the_repository_is_untouched(self):
        before = run(self.repo, "status", "--porcelain=v1", "-uall")
        head = run(self.repo, "rev-parse", "HEAD")
        files_before = sorted(str(path.relative_to(self.repo)) for path in self.repo.rglob("*") if ".git" not in path.parts)
        self.cycle(FakeChat(default=reply()))
        self.assertEqual(run(self.repo, "status", "--porcelain=v1", "-uall"), before)
        self.assertEqual(run(self.repo, "rev-parse", "HEAD"), head)
        self.assertEqual(sorted(str(path.relative_to(self.repo)) for path in self.repo.rglob("*") if ".git" not in path.parts), files_before)
        self.assertEqual(sorted(path.name for path in self.state.iterdir()),
                         sorted([review_watch.CURSOR_FILE, review_watch.RECORDS_FILE, review_watch.SUMMARY_FILE]))


class SummaryTests(unittest.TestCase):
    def record(self, status="reviewed", findings=(), risk="low", wall=2.0, eval_count=20, eval_duration=1_000_000_000,
               det=0, model_status="ok", skipped=None):
        labeled = [{"label": label, "kind": "bug"} for label in findings]
        tokens = {"eval_count": eval_count, "eval_duration": eval_duration, "prompt_eval_count": 10, "tokens_per_second": 20.0}
        return {"status": status, "skipped_reason": skipped, "deterministic": {"findings": [{}] * det},
                "model": {"status": model_status, "risk": risk if model_status == "ok" else None, "findings": labeled, "tokens": tokens},
                "cross_check": review_watch.tally(labeled), "timing": {"wall_seconds": wall}}

    def test_totals_rates_and_throughput(self):
        records = [self.record(findings=[LABEL_VERIFIED, LABEL_OUTSIDE], risk="high", det=2),
                   self.record(findings=[LABEL_CORROBORATED, LABEL_OUTSIDE, LABEL_OUTSIDE], wall=4.0, eval_count=40),
                   self.record(status="skipped", skipped="no_python_changes", model_status="not_run", wall=0.1),
                   self.record(model_status="invalid", wall=3.0)]
        summary = review_watch.summarize(records, now=NOW)
        self.assertEqual(summary["commits"], {"total": 4, "reviewed": 3, "skipped": 1})
        self.assertEqual(summary["deterministic"]["findings"], 2)
        self.assertEqual(summary["model"], {"calls": 3, "valid": 2, "invalid": 1})
        self.assertEqual(summary["findings_by_label"], {LABEL_DETERMINISTIC: 2, LABEL_VERIFIED: 1, LABEL_OUTSIDE: 3, LABEL_CORROBORATED: 1})
        self.assertEqual(summary["cross_check"], {"total": 5, "verified": 1, "outside_diff": 3, "corroborated": 1,
                                                  "outside_diff_rate": 0.6})
        self.assertEqual(summary["risk"], {"low": 1, "medium": 0, "high": 1})
        self.assertEqual(summary["timing"]["wall_seconds_total"], 9.1)
        self.assertEqual(summary["timing"]["wall_seconds_mean"], 2.275)
        self.assertEqual(summary["timing"]["tokens_per_second"], 26.7)
        self.assertEqual(summary["updated_at"], NOW)

    def test_an_empty_summary_has_no_rates(self):
        summary = review_watch.summarize([], now=NOW)
        self.assertEqual(summary["commits"], {"total": 0, "reviewed": 0, "skipped": 0})
        self.assertIsNone(summary["cross_check"]["outside_diff_rate"])
        self.assertIsNone(summary["timing"]["wall_seconds_mean"])
        self.assertIsNone(summary["timing"]["tokens_per_second"])

    def test_reading_records_ignores_blank_and_corrupt_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "r.jsonl"
            path.write_text('{"sha": "a"}\n\nnot json\n[1]\n{"sha": "b"}\n')
            self.assertEqual([item["sha"] for item in review_watch.read_records(path)], ["a", "b"])
            self.assertEqual(review_watch.read_records(Path(tmp) / "missing.jsonl"), [])


class LoopTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo, self.shas = make_repo(self.tmp.name)
        self.state = Path(self.tmp.name) / "state"

    def test_once_runs_a_single_cycle(self):
        config = config_for(self.repo, self.state, interval=0.01)
        waits = []
        stop = threading.Event()
        stop.wait = lambda timeout=None: waits.append(timeout) or False
        results = review_watch.run_loop(config, FakeChat(default=reply()), stop=stop, once=True, clock=ticking_clock(), now=lambda: NOW)
        self.assertEqual(len(results), 1)
        self.assertEqual(waits, [])

    def test_the_loop_waits_the_interval_between_cycles_until_stopped(self):
        config = config_for(self.repo, self.state, interval=42)
        waits = []

        class Stop:
            def __init__(self):
                self.flag = False

            def is_set(self):
                return self.flag

            def wait(self, timeout=None):
                waits.append(timeout)
                self.flag = len(waits) >= 3
                return self.flag

        results = review_watch.run_loop(config, FakeChat(default=reply()), stop=Stop(), once=False, clock=ticking_clock(), now=lambda: NOW)
        self.assertEqual(waits, [42, 42, 42])
        self.assertEqual([item["processed"] for item in results], [5, 0, 0])

    def test_a_backlog_is_drained_without_waiting_the_interval(self):
        config = config_for(self.repo, self.state, interval=42, max_commits=2)
        review_watch.write_cursor(self.state / review_watch.CURSOR_FILE, self.shas["util"], now=NOW)
        waits = []

        class Stop:
            flag = False

            def is_set(self):
                return self.flag

            def wait(self, timeout=None):
                waits.append(timeout)
                self.flag = True
                return True

        results = review_watch.run_loop(config, FakeChat(default=reply()), stop=Stop(), once=False, clock=ticking_clock(), now=lambda: NOW)
        self.assertEqual([item["processed"] for item in results], [2, 2])
        self.assertEqual(waits, [42])

    def test_stop_requested_during_a_cycle_ends_the_loop_without_waiting(self):
        config = config_for(self.repo, self.state, interval=42)
        stop = threading.Event()
        chat = FakeChat(default=reply(), on_call=lambda call: stop.set())
        results = review_watch.run_loop(config, chat, stop=stop, once=False, clock=ticking_clock(), now=lambda: NOW)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["stopped"], "stop_requested")
        self.assertEqual(results[0]["processed"], 1)

    def test_a_model_outage_in_the_loop_waits_and_retries(self):
        config = config_for(self.repo, self.state, interval=5)
        waits = []
        flag = {"stop": False}

        class Stop:
            def is_set(self):
                return flag["stop"]

            def wait(self, timeout=None):
                waits.append(timeout)
                flag["stop"] = len(waits) >= 2
                return flag["stop"]

        chat = FakeChat([OllamaError("Ollama request failed: refused")], default=reply())
        results = review_watch.run_loop(config, chat, stop=Stop(), once=False, clock=ticking_clock(), now=lambda: NOW)
        self.assertEqual(results[0]["stopped"], "model_unavailable")
        self.assertEqual(results[1]["processed"], 5)


# ---------------------------------------------------------------- command line


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo, self.shas = make_repo(self.tmp.name)
        self.state = Path(self.tmp.name) / "state"

    def main(self, args, chat=None):
        chat = chat or FakeChat(default=reply())
        built = {}

        def factory(url, seed):
            built["url"], built["seed"] = url, seed
            return chat

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = review_watch.main(args, chat_factory=factory, install_signals=False)
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue(), built, chat

    def test_once_reviews_new_commits_and_prints_one_line_per_commit(self):
        code, out, err, built, chat = self.main(["--repo", str(self.repo), "--state-dir", str(self.state), "--once", "--max-commits", "3"])
        self.assertEqual(code, 0, err)
        self.assertEqual(built, {"url": "http://127.0.0.1:11435", "seed": 7})
        self.assertEqual(len([line for line in out.splitlines() if "reviewed" in line or "skipped" in line]), 3)
        self.assertIn(self.shas["docs"][:7], out)
        self.assertEqual(chat.sent[0]["model"], "gemma4:e4b")

    def test_options_are_passed_through(self):
        code, _, err, built, chat = self.main(["--repo", str(self.repo), "--state-dir", str(self.state), "--once", "--max-commits", "2",
                                               "--model", "gemma3:1b", "--ollama-url", "http://127.0.0.1:11999"])
        self.assertEqual(code, 0, err)
        self.assertEqual(built["url"], "http://127.0.0.1:11999")
        self.assertEqual(chat.sent[0]["model"], "gemma3:1b")

    def test_unsafe_arguments_are_refused_before_any_work(self):
        base = ["--repo", str(self.repo), "--state-dir", str(self.state), "--once"]
        plain = tempfile.mkdtemp(dir=self.tmp.name)
        for args in (["--repo", plain, "--state-dir", str(self.state), "--once"],
                     base + ["--ollama-url", "http://example.com:11435"],
                     base + ["--ollama-url", "https://127.0.0.1:11435"],
                     base + ["--model", "gemma4:cloud"],
                     base + ["--max-commits", "0"],
                     base + ["--max-commits", "1000"],
                     base + ["--interval", "0"],
                     base + ["--interval", "abc"],
                     ["--state-dir", str(self.state), "--once"],
                     ["--repo", str(self.repo), "--once"]):
            with self.subTest(args=args):
                code, _, _, _, chat = self.main(args)
                self.assertEqual(code, 2)
                self.assertEqual(chat.sent, [])
        self.assertFalse(self.state.exists())

    def test_the_state_dir_may_not_live_inside_the_repository(self):
        code, _, err, _, chat = self.main(["--repo", str(self.repo), "--state-dir", str(self.repo / "state"), "--once"])
        self.assertEqual(code, 2)
        self.assertIn("state-dir", err)
        self.assertEqual(chat.sent, [])

    def test_once_exits_with_one_when_the_model_is_unavailable(self):
        code, out, _, _, _ = self.main(["--repo", str(self.repo), "--state-dir", str(self.state), "--once"],
                                       chat=FakeChat(default=OllamaError("Ollama request failed: refused")))
        self.assertEqual(code, 1)
        self.assertIn("model_unavailable", out)

    def test_sigterm_stops_the_loop_gracefully_after_the_current_commit(self):
        def terminate(call):
            if call == 1:
                os.kill(os.getpid(), signal.SIGTERM)

        previous = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
        chat = FakeChat(default=reply(), on_call=terminate)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = review_watch.main(["--repo", str(self.repo), "--state-dir", str(self.state), "--interval", "30"],
                                     chat_factory=lambda url, seed: chat)
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual(len(review_watch.read_records(self.state / review_watch.RECORDS_FILE)), 1)
        self.assertIn("stop", out.getvalue().lower())
        for sig, handler in previous.items():
            self.assertEqual(signal.getsignal(sig), handler, "handlers are restored")


# ---------------------------------------------------------------- documented launchd example (not installed)


class LaunchdDocsTests(unittest.TestCase):
    FOLDER = ROOT / "docs/demos/pycon-2026/review-watch"

    def test_the_plist_example_is_valid_and_loopback_only(self):
        path = self.FOLDER / "com.pudu.review-watch.plist.example"
        data = plistlib.loads(path.read_bytes())
        self.assertEqual(data["Label"], "com.pudu.review-watch")
        arguments = data["ProgramArguments"]
        self.assertIn("pudu_agent.review_watch", arguments)
        self.assertEqual(arguments[arguments.index("--ollama-url") + 1], "http://127.0.0.1:11435")
        for option in ("--repo", "--state-dir", "--interval"):
            self.assertIn(option, arguments)
        self.assertNotIn("--once", arguments)
        self.assertTrue(data["RunAtLoad"])
        self.assertTrue(data["KeepAlive"])
        self.assertEqual(data["EnvironmentVariables"]["PYTHONPATH"], "/ABSOLUTE/PATH/TO/pudu-ai/python")
        self.assertIn("StandardOutPath", data)
        text = path.read_text()
        self.assertNotIn("/Users/", text)

    def test_the_readme_explains_manual_install_and_the_safety_notes(self):
        text = (self.FOLDER / "README.md").read_text()
        for needle in ("launchctl bootstrap", "launchctl bootout", "not installed", "read-only", "loopback", "bounded",
                       "--once", "SIGTERM", "cursor.json", "records.jsonl"):
            self.assertIn(needle.lower(), text.lower())


if __name__ == "__main__":
    unittest.main()
