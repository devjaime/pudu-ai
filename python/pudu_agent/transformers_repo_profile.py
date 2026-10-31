"""Deterministic structural profile of the pinned Transformers repository.

The profile is computed with the standard-library ``ast`` module only; it never
imports or executes repository code and records no absolute paths, timestamps
or timings, so two runs over the same tree are byte-identical.
"""

import argparse
import ast
import json
import os
from pathlib import Path
import subprocess
import tempfile

from pudu_agent.transformers_evidence import EXPECTED_COMMIT, EXPECTED_TAG, _git

PROFILE_SCHEMA = "pudu.transformers-repo-profile/v1"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = PROJECT_ROOT / "docs/demos/pycon-2026/evidence/repo-profile.json"
SOURCE_DIR = "src/transformers"
TESTS_DIR = "tests"
TOP_LEVEL = "(top-level)"
PACKAGE_NAME = "transformers"
MIXIN_NAME = "GenerationMixin"
HOTSPOT_LIMIT = 10
LARGEST_MODELS_LIMIT = 10
LARGEST_GENERATION_FILES = 8
MIXIN_SAMPLE_LIMIT = 8
HISTOGRAM_BUCKETS = (("1-5", 1, 5), ("6-10", 6, 10), ("11-20", 11, 20), ("21-50", 21, 50), ("51+", 51, None))
BRANCH_NODES = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.IfExp, ast.ExceptHandler, ast.match_case)
FUNCTION_NODES = (ast.FunctionDef, ast.AsyncFunctionDef)
METHOD = {
    "parser": "python ast (stdlib)",
    "complexity": "approximate McCabe: 1 + branch points per function",
    "line_count": "newline count",
}


def _python_files(root, directory):
    base = Path(root) / directory
    if not base.is_dir():
        return []
    files = [path for path in base.rglob("*.py") if path.is_file() and not path.is_symlink()]
    return sorted(files, key=lambda path: path.relative_to(root).as_posix())


def _parse_source(data):
    return ast.parse(data.decode("utf-8"))


def _function_complexity(function):
    """Approximate McCabe score: 1 plus branch points, excluding nested function bodies."""
    score = 1
    pending = list(function.body)
    while pending:
        node = pending.pop()
        if isinstance(node, FUNCTION_NODES):
            continue
        if isinstance(node, BRANCH_NODES):
            score += 1
        elif isinstance(node, ast.BoolOp):
            score += len(node.values) - 1
        elif isinstance(node, ast.comprehension):
            score += len(node.ifs)
        pending.extend(ast.iter_child_nodes(node))
    return score


def _scan_module(tree):
    classes = []
    functions = []
    pending = [(tree, ())]
    while pending:
        parent, scope = pending.pop()
        for node in ast.iter_child_nodes(parent):
            if isinstance(node, ast.ClassDef):
                classes.append({"name": node.name, "line": node.lineno, "bases": node.bases})
                pending.append((node, scope + (node.name,)))
            elif isinstance(node, FUNCTION_NODES):
                functions.append({"qualname": ".".join(scope + (node.name,)), "line": node.lineno,
                                  "complexity": _function_complexity(node)})
                pending.append((node, scope + (node.name, "<locals>")))
            else:
                pending.append((node, scope))
    return classes, functions


def _imports(tree):
    return [node for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))]


def _analyze_file(root, path):
    relative = path.relative_to(root).as_posix()
    try:
        data = path.read_bytes()
    except OSError:
        return {"path": relative, "lines": 0, "failed": True, "classes": [], "functions": [], "imports": []}
    record = {"path": relative, "lines": data.count(b"\n"), "failed": False,
              "classes": [], "functions": [], "imports": []}
    try:
        tree = _parse_source(data)
        record["classes"], record["functions"] = _scan_module(tree)
        record["imports"] = _imports(tree)
    except (UnicodeError, SyntaxError, ValueError, RecursionError, MemoryError):
        record["failed"] = True
    return record


def _subpackage_of(relative):
    parts = relative[len(SOURCE_DIR) + 1:].split("/")
    return parts[0] if len(parts) > 1 else TOP_LEVEL


def _package_parts(relative):
    return relative[len(SOURCE_DIR) + 1:].split("/")[:-1]


def _import_targets(node, package, known):
    """Return the subpackages a single import statement points at."""
    if isinstance(node, ast.Import):
        names = [alias.name.split(".") for alias in node.names]
        return {_target(parts[1:], known) for parts in names if parts[0] == PACKAGE_NAME}
    module = node.module.split(".") if node.module else []
    if node.level:
        if node.level - 1 > len(package):
            return set()
        parts = package[:len(package) - (node.level - 1)] + module
    elif module[:1] == [PACKAGE_NAME]:
        parts = module[1:]
    else:
        return set()
    if parts:
        return {_target(parts, known)}
    return {_target([alias.name], known) for alias in node.names}


def _target(parts, known):
    return parts[0] if parts and parts[0] in known else TOP_LEVEL


def _mean(values):
    return round(sum(values) / len(values), 2) if values else 0.0


def _base_name(base):
    if isinstance(base, ast.Name):
        return base.id
    if isinstance(base, ast.Attribute):
        return base.attr
    return ""


def _bucket_histogram(scores):
    histogram = []
    for label, low, high in HISTOGRAM_BUCKETS:
        count = sum(1 for score in scores if score >= low and (high is None or score <= high))
        histogram.append({"bucket": label, "functions": count})
    return histogram


def _subpackage_rows(records):
    groups = {}
    for record in records:
        groups.setdefault(_subpackage_of(record["path"]), []).append(record)
    rows = []
    for name, items in groups.items():
        scores = [function["complexity"] for item in items for function in item["functions"]]
        rows.append({
            "name": name,
            "files": len(items),
            "lines": sum(item["lines"] for item in items),
            "classes": sum(len(item["classes"]) for item in items),
            "functions": len(scores),
            "mean_complexity": _mean(scores),
            "max_complexity": max(scores, default=0),
        })
    return sorted(rows, key=lambda row: (-row["lines"], row["name"]))


def _import_edges(records, known):
    counts = {}
    for record in records:
        source = _subpackage_of(record["path"])
        package = _package_parts(record["path"])
        for node in record["imports"]:
            for target in _import_targets(node, package, known):
                if target != source:
                    counts[(source, target)] = counts.get((source, target), 0) + 1
    edges = [{"source": source, "target": target, "count": count} for (source, target), count in counts.items()]
    return sorted(edges, key=lambda edge: (-edge["count"], edge["source"], edge["target"]))


def _model_rows(records):
    prefix = f"{SOURCE_DIR}/models/"
    groups = {}
    for record in records:
        if record["path"].startswith(prefix) and record["path"].count("/") > prefix.count("/"):
            groups.setdefault(record["path"][len(prefix):].split("/")[0], []).append(record)
    return [{"name": name, "files": len(items), "lines": sum(item["lines"] for item in items)}
            for name, items in groups.items()]


def _generation_focus(records):
    prefix = f"{SOURCE_DIR}/generation/"
    items = [record for record in records if record["path"].startswith(prefix)]
    largest = sorted(items, key=lambda item: (-item["lines"], item["path"]))[:LARGEST_GENERATION_FILES]
    return {
        "files": len(items),
        "lines": sum(item["lines"] for item in items),
        "classes": sum(len(item["classes"]) for item in items),
        "functions": sum(len(item["functions"]) for item in items),
        "largest_files": [{"path": item["path"], "lines": item["lines"]} for item in largest],
    }


def _mixin_focus(records):
    defined_in = None
    line = None
    subclasses = []
    for record in records:
        for item in record["classes"]:
            if item["name"] == MIXIN_NAME and defined_in is None:
                defined_in, line = record["path"], item["line"]
            if any(_base_name(base).endswith(MIXIN_NAME) for base in item["bases"]):
                subclasses.append({"path": record["path"], "class": item["name"], "line": item["line"]})
    subclasses.sort(key=lambda item: (item["path"], item["line"]))
    return {"defined_in": defined_in, "line": line, "direct_subclasses_in_src": len(subclasses),
            "sample": subclasses[:MIXIN_SAMPLE_LIMIT]}


def profile_repository(root):
    """Profile a directory tree; repository identity fields are left for build_profile."""
    root = Path(root)
    sources = [_analyze_file(root, path) for path in _python_files(root, SOURCE_DIR)]
    tests = [_analyze_file(root, path) for path in _python_files(root, TESTS_DIR)]
    known = {_subpackage_of(record["path"]) for record in sources} - {TOP_LEVEL}
    scored = [(record["path"], function) for record in sources for function in record["functions"]]
    hotspots = sorted(scored, key=lambda pair: (-pair[1]["complexity"], pair[0], pair[1]["line"]))[:HOTSPOT_LIMIT]
    models = sorted(_model_rows(sources), key=lambda row: (-row["lines"], row["name"]))
    return {
        "schema": PROFILE_SCHEMA,
        "repository": {"name": None, "tag": None, "revision": None},
        "method": dict(METHOD),
        "totals": {
            "source_files": len(sources),
            "source_lines": sum(record["lines"] for record in sources),
            "test_files": len(tests),
            "test_lines": sum(record["lines"] for record in tests),
            "classes": sum(len(record["classes"]) for record in sources),
            "functions": len(scored),
            "model_directories": len(models),
            "parse_failures": sum(1 for record in sources + tests if record["failed"]),
        },
        "subpackages": _subpackage_rows(sources),
        "import_edges": _import_edges(sources, known),
        "complexity": {
            "histogram": _bucket_histogram([function["complexity"] for _, function in scored]),
            "hotspots": [{"path": path, "qualname": function["qualname"], "line": function["line"],
                          "complexity": function["complexity"]} for path, function in hotspots],
        },
        "largest_models": models[:LARGEST_MODELS_LIMIT],
        "focus": {"generation": _generation_focus(sources), "generation_mixin": _mixin_focus(sources)},
    }


def _verify_fixture(root):
    try:
        repository_root = Path(_git(root, "rev-parse", "--show-toplevel")).resolve()
    except (OSError, subprocess.CalledProcessError):
        raise ValueError(f"{root} is not a Git checkout; the pinned Transformers repository is required") from None
    if repository_root != root:
        raise ValueError(f"Expected repository root {repository_root}, got {root}; subdirectories are not accepted")
    revision = _git(root, "rev-parse", "HEAD")
    if revision != EXPECTED_COMMIT:
        raise ValueError(f"Expected Transformers commit {EXPECTED_COMMIT}, got {revision}")
    try:
        tag = _git(root, "describe", "--tags", "--exact-match", "HEAD")
    except subprocess.CalledProcessError:
        raise ValueError(f"Expected Transformers tag {EXPECTED_TAG}, found no exact tag at HEAD") from None
    if tag != EXPECTED_TAG:
        raise ValueError(f"Expected Transformers tag {EXPECTED_TAG}, got {tag}")
    return tag, revision


def build_profile(root):
    """Verify the pinned fixture identity, then profile it."""
    root = Path(root).resolve()
    tag, revision = _verify_fixture(root)
    profile = profile_repository(root)
    profile["repository"] = {"name": "huggingface/transformers", "tag": tag, "revision": revision}
    return profile


def write_profile(profile, path):
    """Write canonical JSON atomically (temporary file in the same directory, then replace)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(profile, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description="Generate the deterministic Transformers repository profile.")
    parser.add_argument("repository", type=Path, help="Pinned Transformers checkout root")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Profile JSON path (default: %(default)s)")
    args = parser.parse_args(argv)
    try:
        profile = build_profile(args.repository)
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Wrote {write_profile(profile, args.output)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
