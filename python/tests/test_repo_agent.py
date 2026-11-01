import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from pudu_agent import repo_agent
from pudu_agent.tool_loop import ToolRegistry

CORE = '''\
class Base:
    """Root class."""

    def run(self):
        return helper()


def helper():
    return 1
'''

GEN_UTILS = '''\
from pkg.core import Base, helper


class Mixin:
    @staticmethod
    def generate(self, prompt):
        """Generate text."""
        text = helper()
        return text


class Other(Base):
    def generate(self):
        return 2
'''

MODEL_A = '''\
from ..gen.utils import Mixin


class ModelA(Mixin):
    def go(self):
        return self.generate("x")
'''

MODEL_B = '''\
from pkg.gen import utils


class ModelB(utils.Mixin):
    pass
'''

BROKEN = "def broken(:\n"


def build_fixture(root):
    files = {
        "src/pkg/__init__.py": "",
        "src/pkg/core.py": CORE,
        "src/pkg/gen/__init__.py": "",
        "src/pkg/gen/utils.py": GEN_UTILS,
        "src/pkg/models/__init__.py": "",
        "src/pkg/models/a.py": MODEL_A,
        "src/pkg/models/b.py": MODEL_B,
        "src/pkg/broken.py": BROKEN,
        "README.md": "helper docs\n",
    }
    for rel, text in files.items():
        path = Path(root) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf8")


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "repo"
        self.root.mkdir()
        build_fixture(self.root)
        self.outside = Path(self.tmp.name) / "outside"
        self.outside.mkdir()
        (self.outside / "secret.txt").write_text("top secret\n", encoding="utf8")
        self.registry = repo_agent.build_registry(self.root)

    def call(self, name, args):
        return self.registry.dispatch(name, args)


class RegistryTests(Fixture):
    def test_the_registry_exposes_five_read_only_tools(self):
        self.assertIsInstance(self.registry, ToolRegistry)
        self.assertEqual(self.registry.names, ["search_text", "find_symbol", "who_calls", "who_imports", "read_lines"])
        for schema in self.registry.schemas():
            self.assertTrue(schema["function"]["description"].strip())

    def test_arguments_are_bounded_by_the_schema(self):
        self.assertFalse(self.call("search_text", {"pattern": "x", "max_results": 21})["ok"])
        self.assertFalse(self.call("search_text", {"pattern": "x", "max_results": 0})["ok"])
        self.assertFalse(self.call("find_symbol", {"name": "x", "kind": "module"})["ok"])
        self.assertFalse(self.call("read_lines", {"path": "a.py", "start": 0, "end": 3})["ok"])
        self.assertFalse(self.call("who_calls", {"symbol": "x" * 500})["ok"])

    def test_tool_descriptions_are_listed_for_the_evidence(self):
        listing = repo_agent.describe_tools(self.registry)
        self.assertEqual([item["name"] for item in listing], self.registry.names)
        self.assertTrue(all(item["description"] and item["parameters"] for item in listing))


class SearchTextTests(Fixture):
    def test_paths_are_relative_and_results_sorted(self):
        outcome = self.call("search_text", {"pattern": "helper"})
        self.assertTrue(outcome["ok"])
        result = outcome["result"]
        files = [item["path"] for item in result["matches"]]
        self.assertEqual(files, sorted(files))
        self.assertTrue(all(not path.startswith("/") for path in files))
        self.assertIn("src/pkg/core.py", files)
        self.assertIn("README.md", files)
        self.assertNotIn(str(self.root), json.dumps(result))
        self.assertEqual(result["total"], len(result["matches"]))
        self.assertFalse(result["truncated"])

    def test_max_results_truncates_and_flags_it(self):
        result = self.call("search_text", {"pattern": "helper", "max_results": 2})["result"]
        self.assertEqual(len(result["matches"]), 2)
        self.assertTrue(result["truncated"])
        self.assertGreater(result["total"], 2)

    def test_the_glob_filters_by_relative_path(self):
        result = self.call("search_text", {"pattern": "generate", "path_glob": "src/pkg/gen/**"})["result"]
        self.assertTrue(result["matches"])
        self.assertTrue(all(item["path"].startswith("src/pkg/gen/") for item in result["matches"]))
        only_py = self.call("search_text", {"pattern": "helper", "path_glob": "*.md"})["result"]
        self.assertEqual([item["path"] for item in only_py["matches"]], ["README.md"])

    def test_a_glob_cannot_escape_the_repository(self):
        for bad in ("../outside/**", "/etc/**", "a/../../b"):
            outcome = self.call("search_text", {"pattern": "secret", "path_glob": bad})
            self.assertFalse(outcome["ok"], bad)

    def test_long_lines_are_clipped(self):
        (self.root / "long.txt").write_text("needle " + "x" * 2000 + "\n", encoding="utf8")
        result = self.call("search_text", {"pattern": "needle"})["result"]
        self.assertLessEqual(len(result["matches"][0]["text"]), repo_agent.MAX_LINE_CHARS + 3)

    def test_the_result_is_bounded_in_bytes(self):
        for index in range(60):
            (self.root / f"many{index}.txt").write_text("needle " + "y" * 150 + "\n", encoding="utf8")
        outcome = self.call("search_text", {"pattern": "needle", "max_results": 20})
        self.assertLessEqual(len(json.dumps(outcome["result"])), repo_agent.MAX_RESULT_CHARS)

    def test_an_unmatched_pattern_returns_an_empty_list(self):
        result = self.call("search_text", {"pattern": "zzzz-nothing"})["result"]
        self.assertEqual((result["matches"], result["total"]), ([], 0))


class SymbolTests(Fixture):
    def test_find_symbol_returns_definitions_with_lines_and_qualnames(self):
        result = self.call("find_symbol", {"name": "generate"})["result"]
        found = {(item["path"], item["qualname"]): item for item in result["definitions"]}
        item = found[("src/pkg/gen/utils.py", "Mixin.generate")]
        self.assertEqual((item["kind"], item["line"]), ("method", 6))
        self.assertGreaterEqual(item["end_line"], item["line"])
        self.assertIn(("src/pkg/gen/utils.py", "Other.generate"), found)

    def test_the_kind_filter_applies(self):
        classes = self.call("find_symbol", {"name": "Base", "kind": "class"})["result"]["definitions"]
        self.assertEqual([(item["path"], item["line"]) for item in classes], [("src/pkg/core.py", 1)])
        self.assertEqual(self.call("find_symbol", {"name": "Base", "kind": "function"})["result"]["definitions"], [])
        helper = self.call("find_symbol", {"name": "helper", "kind": "function"})["result"]["definitions"]
        self.assertEqual([item["qualname"] for item in helper], ["helper"])

    def test_a_dotted_name_matches_the_qualified_name(self):
        result = self.call("find_symbol", {"name": "Mixin.generate"})["result"]["definitions"]
        self.assertEqual([item["qualname"] for item in result], ["Mixin.generate"])

    def test_unknown_symbols_return_nothing(self):
        self.assertEqual(self.call("find_symbol", {"name": "Nope"})["result"]["definitions"], [])

    def test_who_calls_lists_call_sites_with_the_enclosing_function(self):
        result = self.call("who_calls", {"symbol": "helper"})["result"]
        sites = {(item["path"], item["line"], item["caller"]) for item in result["calls"]}
        self.assertIn(("src/pkg/core.py", 5, "Base.run"), sites)
        self.assertIn(("src/pkg/gen/utils.py", 8, "Mixin.generate"), sites)
        self.assertEqual(result["total"], len(result["calls"]))

    def test_who_calls_matches_attribute_calls_by_their_last_name(self):
        result = self.call("who_calls", {"symbol": "generate"})["result"]
        self.assertEqual([(item["path"], item["line"]) for item in result["calls"]], [("src/pkg/models/a.py", 6)])

    def test_who_imports_resolves_relative_and_absolute_imports(self):
        for module in ("gen.utils", "pkg.gen.utils"):
            result = self.call("who_imports", {"module": module})["result"]
            self.assertEqual([item["path"] for item in result["importers"]],
                             ["src/pkg/models/a.py", "src/pkg/models/b.py"], module)
        result = self.call("who_imports", {"module": "pkg.core"})["result"]
        self.assertEqual([(item["path"], item["line"]) for item in result["importers"]], [("src/pkg/gen/utils.py", 1)])

    def test_unparseable_files_are_skipped_not_fatal(self):
        index = repo_agent.RepoIndex(self.root)
        index.ensure()
        self.assertEqual(index.parse_errors, 1)

    def test_the_index_is_built_once_and_cached(self):
        index = repo_agent.RepoIndex(self.root)
        first = index.ensure()
        second = index.ensure()
        self.assertIs(first, second)
        self.assertEqual(index.builds, 1)

    def test_bounds_on_listing_tools(self):
        for index in range(40):
            (self.root / "src/pkg" / f"m{index}.py").write_text("from pkg.core import helper\nhelper()\n", encoding="utf8")
        registry = repo_agent.build_registry(self.root)
        result = registry.dispatch("who_imports", {"module": "pkg.core"})["result"]
        self.assertLessEqual(len(result["importers"]), repo_agent.MAX_LIST)
        self.assertTrue(result["truncated"])
        self.assertGreater(result["total"], repo_agent.MAX_LIST)
        calls = registry.dispatch("who_calls", {"symbol": "helper"})["result"]
        self.assertLessEqual(len(calls["calls"]), repo_agent.MAX_LIST)
        self.assertLessEqual(len(json.dumps(calls)), repo_agent.MAX_RESULT_CHARS)


class ReadLinesTests(Fixture):
    def test_reads_a_numbered_range(self):
        result = self.call("read_lines", {"path": "src/pkg/core.py", "start": 4, "end": 6})["result"]
        self.assertEqual(result["path"], "src/pkg/core.py")
        self.assertEqual((result["start"], result["end"]), (4, 6))
        self.assertEqual(result["lines"][0], "4:     def run(self):")
        self.assertEqual(len(result["lines"]), 3)

    def test_the_range_may_not_exceed_sixty_lines_past_the_start(self):
        (self.root / "big.txt").write_text("\n".join(f"line {n}" for n in range(1, 200)) + "\n", encoding="utf8")
        self.assertTrue(self.call("read_lines", {"path": "big.txt", "start": 10, "end": 70})["ok"])
        outcome = self.call("read_lines", {"path": "big.txt", "start": 10, "end": 71})
        self.assertFalse(outcome["ok"])
        self.assertFalse(self.call("read_lines", {"path": "big.txt", "start": 10, "end": 9})["ok"])

    def test_a_range_past_the_end_of_the_file_is_clamped(self):
        result = self.call("read_lines", {"path": "src/pkg/core.py", "start": 8, "end": 40})["result"]
        self.assertEqual(result["end"], 9)
        self.assertEqual(result["total_lines"], 9)

    def test_a_start_past_the_end_is_an_error(self):
        self.assertFalse(self.call("read_lines", {"path": "src/pkg/core.py", "start": 99, "end": 100})["ok"])

    def test_dotdot_is_rejected(self):
        for bad in ("../outside/secret.txt", "src/../../outside/secret.txt", "src/pkg/../../../outside/secret.txt"):
            outcome = self.call("read_lines", {"path": bad, "start": 1, "end": 2})
            self.assertFalse(outcome["ok"], bad)
            self.assertNotIn("top secret", json.dumps(outcome))

    def test_absolute_paths_are_rejected_even_inside_the_repository(self):
        inside = str(self.root / "src/pkg/core.py")
        for bad in (str(self.outside / "secret.txt"), "/etc/passwd", inside):
            outcome = self.call("read_lines", {"path": bad, "start": 1, "end": 2})
            self.assertFalse(outcome["ok"], bad)

    def test_a_symlink_to_a_file_outside_is_rejected(self):
        os.symlink(self.outside / "secret.txt", self.root / "link.txt")
        outcome = self.call("read_lines", {"path": "link.txt", "start": 1, "end": 2})
        self.assertFalse(outcome["ok"])
        self.assertNotIn("top secret", json.dumps(outcome))

    def test_a_symlinked_directory_outside_is_rejected(self):
        os.symlink(self.outside, self.root / "linkdir")
        outcome = self.call("read_lines", {"path": "linkdir/secret.txt", "start": 1, "end": 2})
        self.assertFalse(outcome["ok"])
        self.assertNotIn("top secret", json.dumps(outcome))

    def test_a_symlink_that_stays_inside_the_repository_is_allowed(self):
        os.symlink(self.root / "src/pkg/core.py", self.root / "alias.py")
        outcome = self.call("read_lines", {"path": "alias.py", "start": 1, "end": 1})
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["result"]["lines"], ["1: class Base:"])

    def test_git_metadata_directories_directories_and_missing_files_are_rejected(self):
        (self.root / ".git").mkdir()
        (self.root / ".git/config").write_text("[core]\n", encoding="utf8")
        for bad in (".git/config", "src", "nope.py", "", "src/pkg/./../core.py"):
            self.assertFalse(self.call("read_lines", {"path": bad, "start": 1, "end": 2})["ok"], bad)

    def test_a_null_byte_in_the_path_is_rejected(self):
        self.assertFalse(self.call("read_lines", {"path": "src/pkg/core.py\x00.txt", "start": 1, "end": 2})["ok"])

    def test_binary_files_are_rejected(self):
        (self.root / "blob.bin").write_bytes(b"\x00\x01\x02binary")
        self.assertFalse(self.call("read_lines", {"path": "blob.bin", "start": 1, "end": 2})["ok"])

    def test_output_is_bounded_per_line_and_in_total(self):
        (self.root / "wide.txt").write_text(("x" * 5000 + "\n") * 80, encoding="utf8")
        outcome = self.call("read_lines", {"path": "wide.txt", "start": 1, "end": 61})
        self.assertTrue(outcome["ok"])
        result = outcome["result"]
        self.assertTrue(all(len(line) <= repo_agent.MAX_LINE_CHARS + 12 for line in result["lines"]))
        self.assertLessEqual(len(json.dumps(result)), repo_agent.MAX_RESULT_CHARS)


class QuestionRunTests(Fixture):
    def test_run_repo_question_drives_the_loop_with_a_spanish_prompt(self):
        sent = []

        class Transport:
            def __init__(self):
                self.replies = [
                    {"message": {"role": "assistant", "content": "", "tool_calls": [
                        {"function": {"name": "find_symbol", "arguments": {"name": "Base", "kind": "class"}}}]},
                     "eval_count": 5, "eval_duration": 1_000_000_000, "prompt_eval_count": 100},
                    {"message": {"role": "assistant", "content": "Base está en src/pkg/core.py:1."},
                     "eval_count": 8, "eval_duration": 1_000_000_000, "prompt_eval_count": 200},
                ]

            def chat(self, model, messages, tools=None, think=False, format=None):
                sent.append({"model": model, "messages": messages, "tools": tools})
                return self.replies.pop(0)

        events = []
        result = repo_agent.run_repo_question(Transport(), "gemma4:e4b", self.root, "¿Dónde se define Base?", events.append)
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.final_text, "Base está en src/pkg/core.py:1.")
        self.assertEqual([call["name"] for call in result.calls], ["find_symbol"])
        self.assertEqual(result.calls[0]["state"], "executed")
        self.assertTrue(events)
        system = sent[0]["messages"][0]
        self.assertEqual(system["role"], "system")
        self.assertIn("archivo:línea", system["content"])
        self.assertIn("herramientas", system["content"])
        self.assertEqual(sent[0]["messages"][1], {"role": "user", "content": "¿Dónde se define Base?"})
        self.assertEqual(len(sent[0]["tools"]), 5)

    def test_the_iteration_cap_defaults_to_eight(self):
        self.assertEqual(repo_agent.MAX_ITERATIONS, 8)

    def test_trace_entries_summarize_calls_and_touched_paths(self):
        search = self.call("search_text", {"pattern": "helper"})
        entry = repo_agent.trace_entry({"index": 1, "name": "search_text", "arguments": {"pattern": "helper"}, "state": "executed",
                                         "result": search, "wall_seconds": 0.01})
        self.assertEqual(entry["name"], "search_text")
        self.assertIn("src/pkg/core.py", entry["touched"])
        self.assertTrue(entry["summary"])
        read = self.call("read_lines", {"path": "src/pkg/core.py", "start": 1, "end": 3})
        entry = repo_agent.trace_entry({"index": 2, "name": "read_lines", "arguments": {"path": "src/pkg/core.py", "start": 1, "end": 3},
                                         "state": "executed", "result": read, "wall_seconds": 0.0})
        self.assertEqual(entry["touched"], ["src/pkg/core.py"])
        rejected = repo_agent.trace_entry({"index": 3, "name": "nope", "arguments": {}, "state": "rejected",
                                            "error": {"kind": "unknown_tool", "message": "unknown tool"}})
        self.assertEqual((rejected["state"], rejected["touched"]), ("rejected", []))
        self.assertIn("unknown_tool", rejected["summary"])


@unittest.skipUnless(shutil.which("rg"), "ripgrep is required")
class RipgrepPresenceTests(unittest.TestCase):
    def test_rg_is_available_for_the_fixture_tests(self):
        self.assertTrue(shutil.which("rg"))


if __name__ == "__main__":
    unittest.main()
