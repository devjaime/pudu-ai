import os
import tempfile
import unittest
from pathlib import Path

from pudu_agent import repo_agent_eval as evaluation

from test_repo_agent import build_fixture

CACHE = '''\
class Cache:
    pass


@register
class DynCache(
    Cache,
):
    """Dynamic."""
'''

DUMMY = '''\
class DynCache(metaclass=Dummy):
    pass
'''

GEN_USER_A = '''\
from pkg.cache import DynCache


def make():
    return DynCache()
'''

GEN_USER_B = '''\
from pkg.cache import DynCache

value = DynCache
'''


def build_eval_fixture(root):
    build_fixture(root)
    extra = {
        "src/pkg/cache.py": CACHE,
        "src/pkg/dummy_objects.py": DUMMY,
        "src/pkg/gen/a_user.py": GEN_USER_A,
        "src/pkg/gen/b_user.py": GEN_USER_B,
        "src/pkg/gen/__init__.py": "from .utils import Mixin\n",
    }
    for rel, text in extra.items():
        path = Path(root) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf8")


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "repo"
        self.root.mkdir()
        build_eval_fixture(self.root)


class GroundTruthTests(Fixture):
    def test_a_method_definition_has_the_decorated_header_range(self):
        truth = evaluation.compute_truth(self.root, {"kind": "method", "class": "Mixin", "method": "generate"})
        self.assertEqual(truth["expected"], [{"file": "src/pkg/gen/utils.py", "ranges": [[5, 6]], "label": "Mixin.generate"}])

    def test_a_class_header_range_covers_decorators_and_a_multiline_signature(self):
        truth = evaluation.compute_truth(self.root, {"kind": "class", "class": "DynCache", "exclude_prefix": "dummy_"})
        self.assertEqual(truth["expected"], [{"file": "src/pkg/cache.py", "ranges": [[5, 8]], "label": "DynCache"}])

    def test_importers_resolve_relative_and_absolute_imports_to_statement_ranges(self):
        truth = evaluation.compute_truth(self.root, {"kind": "importers", "module": "pkg.gen.utils", "source_root": "src"})
        files = {item["file"]: item["ranges"] for item in truth["expected"]}
        self.assertEqual(files, {"src/pkg/gen/__init__.py": [[1, 1]], "src/pkg/models/a.py": [[1, 1]], "src/pkg/models/b.py": [[1, 1]]})
        self.assertEqual([item["file"] for item in truth["expected"]], sorted(files))

    def test_subclasses_are_direct_bases_in_a_directory_only(self):
        truth = evaluation.compute_truth(self.root, {"kind": "subclasses", "base": "Mixin", "directory": "src/pkg/models"})
        self.assertEqual([(item["file"], item["label"]) for item in truth["expected"]],
                         [("src/pkg/models/a.py", "ModelA"), ("src/pkg/models/b.py", "ModelB")])
        outside = evaluation.compute_truth(self.root, {"kind": "subclasses", "base": "Base", "directory": "src/pkg"})
        self.assertEqual([item["label"] for item in outside["expected"]], ["Other"])

    def test_definition_and_first_use_skip_dummy_files_and_imports(self):
        truth = evaluation.compute_truth(self.root, {"kind": "definition_and_first_use", "class": "DynCache",
                                                     "use_directory": "src/pkg/gen", "exclude_prefix": "dummy_"})
        self.assertEqual(truth["expected"], [
            {"file": "src/pkg/cache.py", "ranges": [[5, 8]], "label": "DynCache"},
            {"file": "src/pkg/gen/a_user.py", "ranges": [], "label": "primer uso"},
        ])

    def test_the_truth_names_how_it_was_computed(self):
        truth = evaluation.compute_truth(self.root, {"kind": "method", "class": "Mixin", "method": "generate"})
        self.assertIn("ast", truth["method"].lower())

    def test_a_missing_subject_is_an_error_not_an_empty_truth(self):
        with self.assertRaises(evaluation.TruthError):
            evaluation.compute_truth(self.root, {"kind": "class", "class": "Nope", "exclude_prefix": "dummy_"})
        with self.assertRaises(evaluation.TruthError):
            evaluation.compute_truth(self.root, {"kind": "importers", "module": "pkg.nothing", "source_root": "src"})
        with self.assertRaises(evaluation.TruthError):
            evaluation.compute_truth(self.root, {"kind": "unknown"})

    def test_the_four_transformers_questions_are_spanish_and_computed_by_code(self):
        self.assertEqual([item["id"] for item in evaluation.QUESTIONS], ["definicion", "importadores", "herencia", "cache"])
        for item in evaluation.QUESTIONS:
            self.assertTrue(item["text"].startswith("¿") and "?" in item["text"], item["id"])
            self.assertIn("kind", item["truth"])
        self.assertIn("GenerationMixin.generate", evaluation.QUESTIONS[0]["text"])
        self.assertIn("generation.utils", evaluation.QUESTIONS[1]["text"])
        self.assertIn("DynamicCache", evaluation.QUESTIONS[3]["text"])

    def test_build_ground_truth_attaches_the_truth_to_each_question(self):
        questions = [{"id": "q1", "text": "¿Dónde?", "truth": {"kind": "method", "class": "Mixin", "method": "generate"}}]
        built = evaluation.build_ground_truth(self.root, questions)
        self.assertEqual([item["id"] for item in built], ["q1"])
        self.assertEqual(built[0]["expected"][0]["file"], "src/pkg/gen/utils.py")
        self.assertEqual(built[0]["text"], "¿Dónde?")


FIXTURE = Path(os.environ.get("PUDU_TRANSFORMERS_FIXTURE") or "/Volumes/KINGSTON/pudu-pycon-2026/transformers")


@unittest.skipUnless((FIXTURE / "src/transformers/generation/utils.py").is_file(), "the Transformers fixture is not mounted")
class TransformersFixtureTruthTests(unittest.TestCase):
    """Pins the ground truth to the facts of the fixture revision (v5.20.2) when it is mounted."""

    @classmethod
    def setUpClass(cls):
        cls.truth = {item["id"]: item for item in evaluation.build_ground_truth(FIXTURE)}

    def test_generate_is_defined_in_generation_utils(self):
        expected = self.truth["definicion"]["expected"]
        self.assertEqual([item["file"] for item in expected], ["src/transformers/generation/utils.py"])
        self.assertTrue(expected[0]["ranges"][0][0] <= 2569 <= expected[0]["ranges"][0][1])

    def test_generation_utils_has_nine_importers(self):
        self.assertEqual(len(self.truth["importadores"]["expected"]), 9)

    def test_gemma3_has_two_generation_mixin_classes(self):
        self.assertEqual([item["label"] for item in self.truth["herencia"]["expected"]], ["Gemma3ForCausalLM", "Gemma3ForConditionalGeneration"])

    def test_dynamic_cache_is_defined_in_cache_utils_and_first_used_in_generation_utils(self):
        expected = self.truth["cache"]["expected"]
        self.assertEqual([item["file"] for item in expected], ["src/transformers/cache_utils.py", "src/transformers/generation/utils.py"])
        self.assertTrue(expected[0]["ranges"][0][0] <= 1770 <= expected[0]["ranges"][0][1])


class CitationTests(unittest.TestCase):
    def test_extracts_path_line_pairs_from_prose_and_markdown(self):
        text = ("Se define en `src/pkg/gen/utils.py:6` y también en **src/pkg/core.py:10-12**. "
                "Ver (src/pkg/models/a.py:3), y src/pkg/models/b.py, línea 4.")
        found = [(item["path"], item["line"], item["end_line"]) for item in evaluation.extract_citations(text)]
        self.assertEqual(found, [("src/pkg/gen/utils.py", 6, None), ("src/pkg/core.py", 10, 12),
                                 ("src/pkg/models/a.py", 3, None), ("src/pkg/models/b.py", None, None)])

    def test_duplicates_and_non_python_text_are_ignored(self):
        text = "src/a.py:3 src/a.py:3 versión 1.2.3 y http://x.org/a.py:9 README.md:2"
        found = [(item["path"], item["line"]) for item in evaluation.extract_citations(text)]
        self.assertEqual(found, [("src/a.py", 3)])

    def test_no_citations_in_plain_text(self):
        self.assertEqual(evaluation.extract_citations("No lo encontré."), [])
        self.assertEqual(evaluation.extract_citations(""), [])
        self.assertEqual(evaluation.extract_citations(None), [])

    def test_markdown_around_the_path_before_the_colon_is_accepted(self):
        text = "* `src/pkg/core.py`:5\n* **src/pkg/gen/utils.py**:6-8"
        found = [(item["path"], item["line"], item["end_line"]) for item in evaluation.extract_citations(text)]
        self.assertEqual(found, [("src/pkg/core.py", 5, None), ("src/pkg/gen/utils.py", 6, 8)])

    def test_a_path_and_a_line_written_apart_stay_a_bare_path(self):
        found = evaluation.extract_citations("en `src/pkg/core.py`, línea 5")
        self.assertEqual([(item["path"], item["line"]) for item in found], [("src/pkg/core.py", None)])

    def test_a_trailing_punctuation_is_not_part_of_the_line(self):
        found = evaluation.extract_citations("Está en src/pkg/core.py:5.")
        self.assertEqual((found[0]["path"], found[0]["line"]), ("src/pkg/core.py", 5))


class GradeTests(Fixture):
    def truth(self):
        return evaluation.compute_truth(self.root, {"kind": "importers", "module": "pkg.gen.utils", "source_root": "src"})

    def test_all_correct_is_a_pass_with_full_recall_and_precision(self):
        answer = "src/pkg/gen/__init__.py:1, src/pkg/models/a.py:1 y src/pkg/models/b.py:1"
        grade = evaluation.grade_answer(self.root, self.truth(), answer)
        self.assertEqual(grade["verdict"], "pass")
        self.assertEqual(grade["counts"], {"citations": 3, "correct": 3, "wrong": 0, "hallucinated": 0, "file_only": 0})
        self.assertEqual((grade["recall"], grade["precision"]), (1.0, 1.0))
        self.assertEqual((grade["expected"], grade["covered"]), (3, 3))
        self.assertTrue(all(item["verdict"] == "correct" for item in grade["citations"]))

    def test_a_real_file_and_line_that_is_not_expected_is_wrong(self):
        answer = "src/pkg/models/a.py:1 y src/pkg/core.py:5"
        grade = evaluation.grade_answer(self.root, self.truth(), answer)
        self.assertEqual(grade["counts"]["correct"], 1)
        self.assertEqual(grade["counts"]["wrong"], 1)
        self.assertEqual(grade["verdict"], "partial")
        self.assertAlmostEqual(grade["recall"], 1 / 3)
        self.assertEqual(grade["precision"], 0.5)

    def test_the_right_file_on_a_line_outside_the_expected_range_is_wrong(self):
        grade = evaluation.grade_answer(self.root, self.truth(), "src/pkg/models/a.py:5")
        self.assertEqual(grade["counts"]["wrong"], 1)
        self.assertEqual(grade["citations"][0]["reason"], "line outside the expected range")

    def test_nonexistent_paths_and_lines_are_hallucinated(self):
        answer = "src/pkg/nope.py:3, src/pkg/core.py:9999, src/pkg/core.py:0 y ../etc/x.py:1"
        grade = evaluation.grade_answer(self.root, self.truth(), answer)
        self.assertEqual(grade["counts"]["hallucinated"], 4)
        self.assertEqual(grade["counts"]["correct"], 0)
        reasons = [item["reason"] for item in grade["citations"]]
        self.assertEqual(reasons[:3], ["path does not exist", "line out of range", "line out of range"])
        self.assertEqual(grade["verdict"], "fail")
        self.assertEqual(grade["recall"], 0.0)

    def test_a_path_that_escapes_the_repository_is_hallucinated_not_read(self):
        outside = Path(self.tmp.name) / "outside.py"
        outside.write_text("x = 1\n", encoding="utf8")
        grade = evaluation.grade_answer(self.root, self.truth(), "../outside.py:1")
        self.assertEqual(grade["counts"]["hallucinated"], 1)

    def test_a_bare_path_without_a_line_is_file_only_when_ranges_exist(self):
        grade = evaluation.grade_answer(self.root, self.truth(), "src/pkg/models/a.py")
        self.assertEqual(grade["counts"], {"citations": 1, "correct": 0, "wrong": 0, "hallucinated": 0, "file_only": 1})
        self.assertEqual(grade["covered"], 0)

    def test_a_bare_path_matches_a_file_level_expectation(self):
        truth = evaluation.compute_truth(self.root, {"kind": "definition_and_first_use", "class": "DynCache",
                                                     "use_directory": "src/pkg/gen", "exclude_prefix": "dummy_"})
        grade = evaluation.grade_answer(self.root, truth, "Definida en src/pkg/cache.py:5 y usada en src/pkg/gen/a_user.py:5.")
        self.assertEqual(grade["verdict"], "pass")
        self.assertEqual(grade["counts"]["correct"], 2)
        grade = evaluation.grade_answer(self.root, truth, "src/pkg/cache.py:5 y src/pkg/gen/b_user.py:3")
        self.assertEqual((grade["counts"]["correct"], grade["counts"]["wrong"]), (1, 1))
        self.assertEqual(grade["verdict"], "partial")

    def test_the_dummy_definition_counts_as_wrong(self):
        truth = evaluation.compute_truth(self.root, {"kind": "class", "class": "DynCache", "exclude_prefix": "dummy_"})
        grade = evaluation.grade_answer(self.root, truth, "src/pkg/dummy_objects.py:1")
        self.assertEqual(grade["counts"]["wrong"], 1)
        self.assertEqual(grade["verdict"], "fail")

    def test_a_range_citation_overlapping_the_expected_range_is_correct(self):
        truth = evaluation.compute_truth(self.root, {"kind": "method", "class": "Mixin", "method": "generate"})
        self.assertEqual(evaluation.grade_answer(self.root, truth, "src/pkg/gen/utils.py:4-6")["verdict"], "pass")
        self.assertEqual(evaluation.grade_answer(self.root, truth, "src/pkg/gen/utils.py:7-9")["counts"]["wrong"], 1)

    def test_no_citations_is_its_own_verdict(self):
        grade = evaluation.grade_answer(self.root, self.truth(), "No lo sé.")
        self.assertEqual(grade["verdict"], "no_citations")
        self.assertEqual((grade["precision"], grade["recall"]), (None, 0.0))

    def test_extra_correct_citations_of_the_same_item_do_not_raise_recall(self):
        answer = "src/pkg/models/a.py:1 src/pkg/models/a.py:1-1"
        grade = evaluation.grade_answer(self.root, self.truth(), answer)
        self.assertEqual(grade["covered"], 1)
        self.assertEqual(grade["counts"]["correct"], 1)

    def test_a_symlink_inside_the_path_cannot_read_outside(self):
        outside = Path(self.tmp.name) / "secret.py"
        outside.write_text("a = 1\nb = 2\n", encoding="utf8")
        os.symlink(outside, self.root / "link.py")
        grade = evaluation.grade_answer(self.root, self.truth(), "link.py:1")
        self.assertEqual(grade["counts"]["hallucinated"], 1)


class SummaryTests(unittest.TestCase):
    def test_totals_add_counts_and_compute_the_hallucinated_rate(self):
        grades = [
            {"counts": {"citations": 3, "correct": 2, "wrong": 1, "hallucinated": 0, "file_only": 0}, "verdict": "partial"},
            {"counts": {"citations": 2, "correct": 0, "wrong": 0, "hallucinated": 2, "file_only": 0}, "verdict": "fail"},
            {"counts": {"citations": 1, "correct": 1, "wrong": 0, "hallucinated": 0, "file_only": 0}, "verdict": "pass"},
        ]
        totals = evaluation.summarize_grades(grades)
        self.assertEqual((totals["citations"], totals["correct"], totals["wrong"], totals["hallucinated"]), (6, 3, 1, 2))
        self.assertAlmostEqual(totals["hallucinated_rate"], 2 / 6)
        self.assertEqual(totals["verdicts"], {"pass": 1, "partial": 1, "fail": 1, "no_citations": 0})

    def test_no_citations_means_no_rate(self):
        self.assertIsNone(evaluation.summarize_grades([])["hallucinated_rate"])


if __name__ == "__main__":
    unittest.main()
