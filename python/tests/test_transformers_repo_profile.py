import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pudu_agent import transformers_repo_profile as profile_module
from pudu_agent.transformers_repo_profile import build_profile, profile_repository, write_profile

DECIDE = '''def {name}(a, b, items):
    if a and b or a:
        pass
    for i in items:
        while i:
            i -= 1
    try:
        pass
    except ValueError:
        pass
    x = 1 if a else 2
    ys = [y for y in items if y if y > 1]
    match a:
        case 1:
            pass
        case _:
            pass
    with open("f") as handle:
        pass

    def inner(z):
        if z:
            pass

    return x, ys
'''

FILES = {
    "src/transformers/__init__.py": (
        "from .utils import helper\n"
        "from transformers.generation import utils\n"
        "from transformers import configuration_utils\n"
    ),
    "src/transformers/configuration_utils.py": (
        DECIDE.format(name="decide") + "\n\nclass Config:\n    def get(self):\n        return 1\n"
    ),
    "src/transformers/utils/__init__.py": "",
    "src/transformers/utils/helpers.py": (
        "import transformers.models.foo.modeling_foo\n"
        "from ..configuration_utils import Config\n\n\n" + DECIDE.format(name="decide_again")
    ),
    "src/transformers/generation/utils.py": (
        "class GenerationMixin:\n    def generate(self, x):\n        return x if x else None\n"
    ),
    "src/transformers/models/foo/modeling_foo.py": (
        "from ...generation.utils import GenerationMixin\n"
        "from ..bar import modeling_bar\n"
        "import transformers.utils\n\n\n"
        "class FooModel(GenerationMixin):\n    def forward(self, x):\n        return x\n"
    ),
    "src/transformers/models/bar/modeling_bar.py": (
        "import transformers.utils\n"
        "from transformers.generation import utils as generation_utils\n\n\n"
        "class BarModel(PreTrainedModel, generation_utils.GenerationMixin):\n"
        "    def forward(self, x):\n        return x\n\n"
        "    def other(self):\n        pass\n"
    ),
    "src/transformers/models/bar/broken.py": "def broken(:\n",
    "tests/test_foo.py": (
        "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n"
    ),
    "tests/sub/test_bar.py": "x = 1\n",
}


def _line_count(relative):
    return FILES[relative].count("\n")


def _build_tree(root):
    for relative, content in FILES.items():
        path = Path(root) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


class RepositoryProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        _build_tree(self.root)
        self.profile = profile_repository(self.root)

    def test_schema_keys_and_unfilled_repository(self):
        self.assertEqual(self.profile["schema"], "pudu.transformers-repo-profile/v1")
        self.assertEqual(self.profile["repository"], {"name": None, "tag": None, "revision": None})
        self.assertEqual(set(self.profile), {"schema", "repository", "method", "totals", "subpackages",
                                             "import_edges", "complexity", "largest_models", "focus"})
        self.assertEqual(set(self.profile["method"]), {"parser", "complexity", "line_count"})
        self.assertEqual(self.profile["method"]["parser"], "python ast (stdlib)")

    def test_totals(self):
        src_lines = sum(_line_count(path) for path in FILES if path.startswith("src/"))
        self.assertEqual(self.profile["totals"], {
            "source_files": 8, "source_lines": src_lines, "test_files": 2, "test_lines": 7,
            "classes": 4, "functions": 9, "model_directories": 2, "parse_failures": 1,
        })

    def test_parse_failure_is_counted_and_its_lines_are_kept(self):
        totals = self.profile["totals"]
        self.assertEqual(totals["parse_failures"], 1)
        models = next(item for item in self.profile["largest_models"] if item["name"] == "bar")
        self.assertEqual(models["files"], 2)
        self.assertEqual(models["lines"], _line_count("src/transformers/models/bar/broken.py")
                         + _line_count("src/transformers/models/bar/modeling_bar.py"))

    def test_subpackages_group_loose_files_and_sort_by_lines_then_name(self):
        by_name = {item["name"]: item for item in self.profile["subpackages"]}
        self.assertEqual(set(by_name), {"(top-level)", "utils", "generation", "models"})
        self.assertEqual(by_name["(top-level)"]["files"], 2)
        self.assertEqual(by_name["(top-level)"]["functions"], 3)
        self.assertEqual(by_name["(top-level)"]["classes"], 1)
        self.assertEqual(by_name["(top-level)"]["mean_complexity"], 5.0)
        self.assertEqual(by_name["(top-level)"]["max_complexity"], 12)
        self.assertEqual(by_name["models"]["files"], 3)
        self.assertEqual(by_name["models"]["mean_complexity"], 1.0)
        self.assertEqual(by_name["utils"]["mean_complexity"], 7.0)
        self.assertEqual(by_name["generation"]["max_complexity"], 2)
        order = [(-item["lines"], item["name"]) for item in self.profile["subpackages"]]
        self.assertEqual(order, sorted(order))
        for item in self.profile["subpackages"]:
            self.assertEqual(set(item), {"name", "files", "lines", "classes", "functions",
                                         "mean_complexity", "max_complexity"})

    def test_import_edges_resolve_relative_and_absolute_without_self_edges(self):
        edges = [(edge["source"], edge["target"], edge["count"]) for edge in self.profile["import_edges"]]
        self.assertEqual(edges, [
            ("models", "generation", 2),
            ("models", "utils", 2),
            ("(top-level)", "generation", 1),
            ("(top-level)", "utils", 1),
            ("utils", "(top-level)", 1),
            ("utils", "models", 1),
        ])
        self.assertTrue(all(edge["source"] != edge["target"] for edge in self.profile["import_edges"]))

    def test_known_function_has_exact_complexity_and_nested_def_is_separate(self):
        hotspots = self.profile["complexity"]["hotspots"]
        decide = next(item for item in hotspots if item["qualname"] == "decide")
        self.assertEqual(decide, {"path": "src/transformers/configuration_utils.py", "qualname": "decide",
                                  "line": 1, "complexity": 12})
        inner = [item for item in hotspots if item["qualname"].endswith(".<locals>.inner")]
        self.assertEqual([(item["qualname"], item["complexity"]) for item in inner],
                         [("decide.<locals>.inner", 2), ("decide_again.<locals>.inner", 2)])

    def test_hotspots_sort_by_complexity_then_path_then_line(self):
        hotspots = self.profile["complexity"]["hotspots"]
        self.assertEqual(len(hotspots), 9)
        keys = [(-item["complexity"], item["path"], item["line"]) for item in hotspots]
        self.assertEqual(keys, sorted(keys))
        self.assertEqual([(item["path"], item["qualname"]) for item in hotspots[:5]], [
            ("src/transformers/configuration_utils.py", "decide"),
            ("src/transformers/utils/helpers.py", "decide_again"),
            ("src/transformers/configuration_utils.py", "decide.<locals>.inner"),
            ("src/transformers/generation/utils.py", "GenerationMixin.generate"),
            ("src/transformers/utils/helpers.py", "decide_again.<locals>.inner"),
        ])

    def test_histogram_buckets_cover_every_function(self):
        histogram = self.profile["complexity"]["histogram"]
        self.assertEqual([item["bucket"] for item in histogram], ["1-5", "6-10", "11-20", "21-50", "51+"])
        self.assertEqual([item["functions"] for item in histogram], [7, 0, 2, 0, 0])
        self.assertEqual(sum(item["functions"] for item in histogram), self.profile["totals"]["functions"])

    def test_hotspots_are_limited_to_ten(self):
        extra = "\n".join(f"def f{index}(a):\n    if a:\n        pass" for index in range(15))
        (self.root / "src/transformers/many.py").write_text(extra + "\n", encoding="utf-8")
        profile = profile_repository(self.root)
        self.assertEqual(len(profile["complexity"]["hotspots"]), 10)

    def test_largest_models_sort_by_lines_then_name(self):
        names = [item["name"] for item in self.profile["largest_models"]]
        self.assertEqual(sorted(names), ["bar", "foo"])
        order = [(-item["lines"], item["name"]) for item in self.profile["largest_models"]]
        self.assertEqual(order, sorted(order))

    def test_generation_focus_and_mixin_inheritors(self):
        focus = self.profile["focus"]
        self.assertEqual(focus["generation"], {
            "files": 1, "lines": 3, "classes": 1, "functions": 1,
            "largest_files": [{"path": "src/transformers/generation/utils.py", "lines": 3}],
        })
        self.assertEqual(focus["generation_mixin"]["defined_in"], "src/transformers/generation/utils.py")
        self.assertEqual(focus["generation_mixin"]["line"], 1)
        self.assertEqual(focus["generation_mixin"]["direct_subclasses_in_src"], 2)
        self.assertEqual(focus["generation_mixin"]["sample"], [
            {"path": "src/transformers/models/bar/modeling_bar.py", "class": "BarModel", "line": 5},
            {"path": "src/transformers/models/foo/modeling_foo.py", "class": "FooModel", "line": 6},
        ])

    def test_missing_mixin_definition_yields_null_location(self):
        (self.root / "src/transformers/generation/utils.py").write_text("x = 1\n", encoding="utf-8")
        focus = profile_repository(self.root)["focus"]["generation_mixin"]
        self.assertIsNone(focus["defined_in"])
        self.assertIsNone(focus["line"])

    def test_output_contains_no_absolute_paths_or_environment_details(self):
        text = json.dumps(self.profile, ensure_ascii=False)
        self.assertNotIn(str(self.root), text)
        self.assertNotIn(os.path.realpath(self.root), text)
        self.assertNotRegex(text, r'"/[A-Za-z]')
        self.assertNotRegex(text, r"\d{4}-\d{2}-\d{2}T")

    def test_output_is_byte_identical_across_runs(self):
        first = self.root.parent / (self.root.name + "-first.json")
        second = self.root.parent / (self.root.name + "-second.json")
        self.addCleanup(lambda: [path.unlink(missing_ok=True) for path in (first, second)])
        write_profile(profile_repository(self.root), first)
        write_profile(profile_repository(self.root), second)
        self.assertEqual(first.read_bytes(), second.read_bytes())

    def test_file_order_does_not_change_the_profile(self):
        with tempfile.TemporaryDirectory() as other:
            for relative in reversed(list(FILES)):
                path = Path(other) / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(FILES[relative], encoding="utf-8")
            self.assertEqual(profile_repository(other), self.profile)


class WriteProfileTests(unittest.TestCase):
    def test_write_is_canonical_atomic_and_leaves_no_temporary_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "nested" / "profile.json"
            write_profile({"b": 1, "a": "ñ"}, target)
            raw = target.read_text(encoding="utf-8")
            self.assertEqual(raw, json.dumps({"b": 1, "a": "ñ"}, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
            self.assertEqual([path.name for path in target.parent.iterdir()], ["profile.json"])

    def test_failed_write_keeps_previous_content_and_cleans_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "profile.json"
            target.write_text("previous", encoding="utf-8")
            with patch.object(profile_module.os, "replace", side_effect=OSError("boom")):
                with self.assertRaises(OSError):
                    write_profile({"a": 1}, target)
            self.assertEqual(target.read_text(encoding="utf-8"), "previous")
            self.assertEqual([path.name for path in Path(tmp).iterdir()], ["profile.json"])


class BuildProfileTests(unittest.TestCase):
    def test_non_git_directory_is_rejected_before_parsing(self):
        with tempfile.TemporaryDirectory() as tmp:
            _build_tree(tmp)
            with patch.object(profile_module, "_parse_source", side_effect=AssertionError("parser called")):
                with self.assertRaisesRegex(ValueError, "Git"):
                    build_profile(tmp)

    def test_wrong_commit_is_rejected_before_parsing(self):
        with tempfile.TemporaryDirectory() as tmp:
            _build_tree(tmp)
            env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                   "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
            for command in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "fixture"], ["tag", "v5.20.2"]):
                subprocess.run(["git", "-C", tmp, *command], check=True, capture_output=True, env=env)
            with patch.object(profile_module, "_parse_source", side_effect=AssertionError("parser called")):
                with self.assertRaisesRegex(ValueError, "commit"):
                    build_profile(tmp)

    def test_valid_identity_fills_repository_and_profiles_the_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            _build_tree(tmp)
            with patch.object(profile_module, "_verify_fixture", return_value=("v5.20.2", "a" * 40)):
                profile = build_profile(tmp)
            self.assertEqual(profile["repository"],
                             {"name": "huggingface/transformers", "tag": "v5.20.2", "revision": "a" * 40})
            self.assertEqual(profile["totals"]["source_files"], 8)


class CliTests(unittest.TestCase):
    def test_main_writes_to_requested_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "out.json"
            with patch.object(profile_module, "build_profile", return_value={"schema": "x"}) as build, \
                 redirect_stdout(io.StringIO()):
                self.assertEqual(profile_module.main([tmp, "--output", str(output)]), 0)
            build.assert_called_once_with(Path(tmp))
            self.assertEqual(json.loads(output.read_text(encoding="utf-8")), {"schema": "x"})

    def test_default_output_is_the_committed_snapshot_under_the_project_root(self):
        expected = profile_module.PROJECT_ROOT / "docs/demos/pycon-2026/evidence/repo-profile.json"
        self.assertEqual(profile_module.DEFAULT_OUTPUT, expected)
        self.assertTrue(re.fullmatch(r"repo-profile\.json", expected.name))

    def test_main_reports_fixture_errors_through_the_parser(self):
        errors = io.StringIO()
        with patch.object(profile_module, "build_profile", side_effect=ValueError("bad fixture")):
            with self.assertRaises(SystemExit) as raised, redirect_stderr(errors):
                profile_module.main(["somewhere", "--output", "unused.json"])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("bad fixture", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
