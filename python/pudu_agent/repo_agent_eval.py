"""Ground-truth questions and a deterministic citation grader for the model-driven repository search.

The ground truth is computed by code at generation time (ripgrep to find candidate files, the stdlib `ast` to read
them), never typed by hand, and by a path that does not use the model-facing tools in `pudu_agent.repo_agent`.
The grader extracts `file:line` citations from a model's final text and checks each one against the repository:
the path must exist inside the repository, the line must exist in the file, and the location must match an expected
item. A citation is correct, wrong (a real location that is not an expected one), hallucinated (a path or line that
does not exist) or file-only (a right file without a line where lines matter). Standard library only.
"""

import ast
from pathlib import Path
import re

from pudu_agent.search import run_rg

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".tox", ".mypy_cache"}
RG_LIMIT = 2000
RG_TIMEOUT_S = 20
CITATION_RE = re.compile(r"(?<![\w/.:-])((?:[\w.-]+/)*[\w.-]+\.py)(?:[`*_]{0,3}:(\d+)(?:\s*[-–]\s*(\d+))?)?")
VERDICTS = ("pass", "partial", "fail", "no_citations")

QUESTIONS = (
    {"id": "definicion", "text": "¿Dónde se define el método GenerationMixin.generate? Cite el archivo y la línea.",
     "truth": {"kind": "method", "class": "GenerationMixin", "method": "generate", "source_root": "src"}},
    {"id": "importadores",
     "text": "¿Qué archivos de src/transformers importan el módulo generation.utils? Cite cada archivo con la línea del import.",
     "truth": {"kind": "importers", "module": "transformers.generation.utils", "source_root": "src"}},
    {"id": "herencia",
     "text": "¿Qué clases de src/transformers/models/gemma3 heredan directamente de GenerationMixin? Cite cada clase con archivo:línea.",
     "truth": {"kind": "subclasses", "base": "GenerationMixin", "directory": "src/transformers/models/gemma3"}},
    {"id": "cache",
     "text": "¿Dónde se define la clase DynamicCache (excluya los archivos dummy_*) y en qué archivo de src/transformers/generation "
             "se usa por primera vez? Cite archivo:línea.",
     "truth": {"kind": "definition_and_first_use", "class": "DynamicCache", "use_directory": "src/transformers/generation",
               "exclude_prefix": "dummy_", "source_root": "src"}},
)


class TruthError(ValueError):
    """The ground truth cannot be computed (unknown kind, or the subject is not in the repository)."""


# ---------------------------------------------------------------- ground truth


def _python_files(root, directory):
    base = root / directory
    found = []
    for path in sorted(base.rglob("*.py")):
        relative = path.relative_to(root)
        if path.is_symlink() or any(part in SKIP_DIRS or part.startswith(".") for part in relative.parts[:-1]):
            continue
        found.append(path)
    return found


def _parse(path):
    try:
        return ast.parse(path.read_text(encoding="utf8", errors="replace"))
    except (OSError, SyntaxError, ValueError, RecursionError):
        return None


def _relative(root, path):
    return path.relative_to(root).as_posix()


def _header_range(node):
    """Line range of a def or class header: its decorators through the line before the first body statement."""
    start = min([decorator.lineno for decorator in node.decorator_list] + [node.lineno])
    return [start, max(node.lineno, node.body[0].lineno - 1)]


def _candidate_files(root, text, source_root):
    """Python files under `source_root` that contain `text`, found with ripgrep."""
    globs = [] if source_root in (".", "") else [f"**/{source_root.strip('/')}/**"]
    matches, errors = run_rg(root, text, globs, RG_LIMIT, RG_TIMEOUT_S)
    if errors:
        raise TruthError(f"ripgrep failed: {errors[0].get('message')}")
    prefix = (root / source_root).resolve()
    files = set()
    for match in matches:
        path = Path(match["file"]).resolve()
        if path.suffix == ".py" and prefix in path.parents:
            files.add(path)
    return sorted(files)


def _classes_named(root, name, source_root, exclude_prefix=None):
    found = []
    for path in _candidate_files(root, f"class {name}", source_root):
        if exclude_prefix and path.name.startswith(exclude_prefix):
            continue
        tree = _parse(path)
        for node in ast.walk(tree) if tree else ():
            if isinstance(node, ast.ClassDef) and node.name == name:
                found.append((path, node))
    found.sort(key=lambda item: (_relative(root, item[0]), item[1].lineno))
    return found


def _item(root, path, node_range, label):
    return {"file": _relative(root, path), "ranges": [node_range] if node_range else [], "label": label}


def _method_truth(root, spec):
    expected = []
    for path, cls in _classes_named(root, spec["class"], spec.get("source_root", ".")):
        for node in cls.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == spec["method"]:
                expected.append(_item(root, path, _header_range(node), f"{spec['class']}.{spec['method']}"))
    if not expected:
        raise TruthError(f"method {spec['class']}.{spec['method']} was not found")
    return {"method": "ripgrep finds the class; the ast gives the method header range (decorators through the signature)",
            "expected": expected}


def _class_truth(root, spec):
    found = _classes_named(root, spec["class"], spec.get("source_root", "."), spec.get("exclude_prefix"))
    if not found:
        raise TruthError(f"class {spec['class']} was not found")
    return {"method": "ripgrep finds candidate files; the ast confirms the class and gives its header range",
            "expected": [_item(root, path, _header_range(node), spec["class"]) for path, node in found]}


def _package_of(rel_to_source):
    """Dotted package parts of a module path relative to its source root (a package's __init__ is its own package)."""
    return list(rel_to_source.with_suffix("").parts[:-1])


def _imported_modules(package, node):
    """Absolute dotted names a single import statement refers to, including `from pkg import module` forms."""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if node.level:
        keep = len(package) - (node.level - 1)
        if keep < 0:
            return []
        base = package[:keep]
    else:
        base = []
    module = ".".join(base + (node.module.split(".") if node.module else []))
    names = [module] if module else []
    names += [f"{module}.{alias.name}" if module else alias.name for alias in node.names if alias.name != "*"]
    return names


def _importers_truth(root, spec):
    source_root = spec.get("source_root", ".")
    base = root / source_root
    target = spec["module"]
    expected = []
    for path in _python_files(root, source_root):
        tree = _parse(path)
        package = _package_of(path.relative_to(base))
        ranges = []
        for node in ast.walk(tree) if tree else ():
            if isinstance(node, (ast.Import, ast.ImportFrom)) and target in _imported_modules(package, node):
                ranges.append([node.lineno, node.end_lineno or node.lineno])
        if ranges:
            expected.append({"file": _relative(root, path), "ranges": sorted(ranges), "label": "importa " + target})
    if not expected:
        raise TruthError(f"no file imports {target}")
    return {"method": "the ast of every Python file; relative imports are resolved against the package of the importing file",
            "expected": expected}


def _base_name(base):
    return base.id if isinstance(base, ast.Name) else base.attr if isinstance(base, ast.Attribute) else None


def _subclasses_truth(root, spec):
    expected = []
    for path in _candidate_files(root, spec["base"], spec["directory"]):
        tree = _parse(path)
        for node in ast.walk(tree) if tree else ():
            if isinstance(node, ast.ClassDef) and any(_base_name(base) == spec["base"] for base in node.bases):
                expected.append(_item(root, path, _header_range(node), node.name))
    expected.sort(key=lambda item: (item["file"], item["ranges"][0][0]))
    if not expected:
        raise TruthError(f"no class in {spec['directory']} inherits from {spec['base']}")
    return {"method": "ripgrep finds candidate files; the ast keeps classes whose direct bases include the name", "expected": expected}


def _first_use(root, name, directory):
    for path in _python_files(root, directory):
        tree = _parse(path)
        for node in ast.walk(tree) if tree else ():
            if (isinstance(node, ast.Name) and node.id == name) or (isinstance(node, ast.Attribute) and node.attr == name):
                return path
    return None


def _definition_and_first_use_truth(root, spec):
    definition = _class_truth(root, spec)["expected"]
    used = _first_use(root, spec["class"], spec["use_directory"])
    if used is None:
        raise TruthError(f"{spec['class']} is not used in {spec['use_directory']}")
    return {"method": "ripgrep and the ast give the class header; the first file in path order whose ast references the name outside imports is the first use",
            "expected": definition + [_item(root, used, None, "primer uso")]}


TRUTH_KINDS = {
    "method": _method_truth,
    "class": _class_truth,
    "importers": _importers_truth,
    "subclasses": _subclasses_truth,
    "definition_and_first_use": _definition_and_first_use_truth,
}


def compute_truth(repo, spec):
    """Expected locations for one question spec: `{"method": how it was computed, "expected": [{file, ranges, label}]}`."""
    root = Path(repo).resolve()
    builder = TRUTH_KINDS.get(spec.get("kind") if isinstance(spec, dict) else None)
    if builder is None:
        raise TruthError("unknown ground-truth kind")
    truth = builder(root, spec)
    return {"kind": spec["kind"], **truth}


def build_ground_truth(repo, questions=QUESTIONS):
    """Questions with their computed expected locations, in order."""
    return [{"id": item["id"], "text": item["text"], **compute_truth(repo, item["truth"])} for item in questions]


# ---------------------------------------------------------------- the grader


def extract_citations(text):
    """Distinct `path.py[:line[-end]]` citations in `text`, in order of appearance."""
    if not isinstance(text, str):
        return []
    found, seen = [], set()
    for match in CITATION_RE.finditer(text):
        path, line, end = match.group(1), match.group(2), match.group(3)
        line = int(line) if line else None
        end = int(end) if end else None
        key = (path, line, end if end is not None else line)
        if key in seen:
            continue
        seen.add(key)
        found.append({"raw": match.group(0), "path": path, "line": line, "end_line": end})
    return found


def _line_count(cache, path):
    if path not in cache:
        try:
            cache[path] = len(path.read_text(encoding="utf8", errors="replace").splitlines())
        except OSError:
            cache[path] = 0
    return cache[path]


def _existing_file(root, raw):
    parts = raw.replace("\\", "/").split("/")
    if raw.startswith("/") or ".." in parts:
        return None
    try:
        resolved = (root / raw).resolve(strict=True)
        resolved.relative_to(root)
    except (OSError, ValueError, RuntimeError):
        return None
    return resolved if resolved.is_file() else None


def _overlaps(ranges, first, last):
    return any(first <= end and last >= start for start, end in ranges)


def _grade_citation(root, expected, cache, citation):
    graded = dict(citation)
    path = _existing_file(root, citation["path"])
    if path is None:
        return {**graded, "verdict": "hallucinated", "reason": "path does not exist", "matched": None}
    line = citation["line"]
    last = citation["end_line"] if citation["end_line"] is not None else line
    if line is not None and (line < 1 or last < line or last > _line_count(cache, path)):
        return {**graded, "verdict": "hallucinated", "reason": "line out of range", "matched": None}
    candidates = [(index, item) for index, item in enumerate(expected) if item["file"] == citation["path"]]
    if not candidates:
        return {**graded, "verdict": "wrong", "reason": "not an expected location", "matched": None}
    for index, item in candidates:
        if not item["ranges"]:
            return {**graded, "verdict": "correct", "reason": "expected file", "matched": index}
        if line is None:
            return {**graded, "verdict": "file_only", "reason": "file without a line", "matched": None}
        if _overlaps(item["ranges"], line, last):
            return {**graded, "verdict": "correct", "reason": "expected location", "matched": index}
    return {**graded, "verdict": "wrong", "reason": "line outside the expected range", "matched": None}


def grade_answer(repo, truth, text):
    """Grade the citations in `text` against `truth["expected"]`: counts, recall, precision and a verdict."""
    root = Path(repo).resolve()
    expected = truth["expected"]
    cache = {}
    citations = [_grade_citation(root, expected, cache, citation) for citation in extract_citations(text)]
    counts = {"citations": len(citations), "correct": 0, "wrong": 0, "hallucinated": 0, "file_only": 0}
    for citation in citations:
        counts[citation["verdict"]] += 1
    covered = len({citation["matched"] for citation in citations if citation["verdict"] == "correct"})
    recall = covered / len(expected) if expected else 0.0
    precision = counts["correct"] / counts["citations"] if counts["citations"] else None
    if not citations:
        verdict = "no_citations"
    elif covered == len(expected) and counts["wrong"] == 0 and counts["hallucinated"] == 0:
        verdict = "pass"
    elif covered > 0:
        verdict = "partial"
    else:
        verdict = "fail"
    return {"citations": citations, "counts": counts, "expected": len(expected), "covered": covered,
            "recall": recall, "precision": precision, "verdict": verdict}


def summarize_grades(grades):
    """Add the per-question counts and compute the hallucinated-citation rate over all citations."""
    totals = {key: sum(grade["counts"][key] for grade in grades) for key in ("citations", "correct", "wrong", "hallucinated", "file_only")}
    totals["hallucinated_rate"] = totals["hallucinated"] / totals["citations"] if totals["citations"] else None
    totals["verdicts"] = {verdict: sum(1 for grade in grades if grade["verdict"] == verdict) for verdict in VERDICTS}
    return totals
