"""Unattended local code review of new git commits, for the PyCon talk chapter "Un revisor local 24/7".

Three stages run per commit, always in this order:

1. Deterministic rules (no model): `ast.parse` of each changed Python file at the commit version, then a small set of
   AST rules (eval/exec, subprocess with shell=True, pickle.load(s), yaml.load without a safe loader, bare except,
   assert used as validation outside tests, new functions over a branch-count threshold).
2. A local model (loopback Ollama, schema-validated JSON via `pudu_agent.json_task`) reviews the bounded diff and is
   told what the rules already found.
3. A cross-check in code, not in a model: is the cited file in the diff, is the cited line inside a changed hunk at the
   new version, and does a deterministic finding corroborate a security claim. A well-formed JSON answer can still
   point at code that is not there; that is what this stage catches.

The watcher only reads git objects (`rev-list`, `rev-parse`, `show`, `cat-file` through an allowlist) and never executes
repository code. Every commit becomes one JSON line in `records.jsonl`; `cursor.json` remembers the last reviewed commit
and `summary.json` is rewritten after every cycle. SIGINT and SIGTERM finish the current commit and stop. Standard
library only.

    PYTHONPATH=python python3 -m pudu_agent.review_watch --repo PATH --state-dir PATH [--once] [--interval 300] \\
        [--max-commits 10] [--model gemma4:e4b] [--ollama-url http://127.0.0.1:11435]
"""

import argparse
import ast
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import threading
import time

from pudu_agent.gemma4_smoke import DEFAULT_MODEL, DEFAULT_URL, scrub, validate_model
from pudu_agent.json_task import build_chat, run_json_task
from pudu_agent.model_client import OllamaError, validate_endpoint

COMMIT_SCHEMA = "pudu.review-commit/v1"
SUMMARY_SCHEMA = "pudu.review-summary/v1"
CURSOR_SCHEMA = "pudu.review-cursor/v1"
RECORDS_FILE = "records.jsonl"
CURSOR_FILE = "cursor.json"
SUMMARY_FILE = "summary.json"

LABEL_DETERMINISTIC = "determinista"
LABEL_VERIFIED = "verificado contra el diff"
LABEL_OUTSIDE = "fuera del diff"
LABEL_CORROBORATED = "corroborado por la regla determinista"

DEFAULT_SEED = 7
DEFAULT_INTERVAL = 300.0
DEFAULT_MAX_COMMITS = 10
MAX_MAX_COMMITS = 100
DEFAULT_COMPLEXITY_LIMIT = 10
DEFAULT_MAX_DIFF_BYTES = 300_000
DEFAULT_MAX_FILE_BYTES = 200_000
DEFAULT_PROMPT_DIFF_CHARS = 5500
MAX_LIST_BYTES = 1_000_000
GIT_TIMEOUT = 30.0
MAX_ROW_CHARS = 160
MAX_MESSAGE_CHARS = 500
MAX_RULES_IN_PROMPT = 10
CORROBORATION_WINDOW = 3
RATE_DIGITS = 4

READ_ONLY_GIT = frozenset({"rev-list", "rev-parse", "show", "cat-file"})
SHA_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
SHA_FIND_RE = re.compile(r"\b(?:[0-9a-f]{40})\b")
DIFF_HEADER_RE = re.compile(r"^diff --git a/(.+) b/(.+)$")
HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")

SUBPROCESS_CALLS = frozenset({"subprocess.run", "subprocess.call", "subprocess.check_call", "subprocess.check_output",
                              "subprocess.Popen"})
PICKLE_CALLS = frozenset({"pickle.load", "pickle.loads", "cPickle.load", "cPickle.loads", "_pickle.load", "_pickle.loads"})
EVAL_CALLS = frozenset({"eval", "exec", "builtins.eval", "builtins.exec"})
# Rules whose finding can corroborate a model claim of kind "security".
SECURITY_RULES = frozenset({"eval_exec", "shell_true", "pickle_load", "yaml_unsafe_load"})

FINDING_KINDS = ["bug", "security", "performance", "style", "test_gap", "docs"]
REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "risk": {"type": "string", "enum": ["low", "medium", "high"]},
        "summary": {"type": "string", "maxLength": 240},
        "findings": {
            "type": "array", "maxItems": 8,
            "items": {
                "type": "object",
                "properties": {
                    "file": {"type": "string", "minLength": 1, "maxLength": 200},
                    "line": {"type": "integer"},
                    "kind": {"type": "string", "enum": FINDING_KINDS},
                    "message": {"type": "string", "maxLength": 200},
                },
                "required": ["file", "line", "kind", "message"],
            },
        },
    },
    "required": ["risk", "summary", "findings"],
}

# One generic prompt; it is written once and not tuned to any commit or model output.
SYSTEM_PROMPT = "Usted es un revisor de código. Responda únicamente con un objeto JSON válido."
USER_TEMPLATE = (
    "Revise los cambios de Python de un commit.\n\n"
    "Mensaje del commit:\n{message}\n\n"
    "Hallazgos de las reglas deterministas (el código ya los comprobó; no los repita):\n{rules}\n\n"
    "Cambios (el número de la izquierda es la línea del archivo nuevo; «+» es una línea añadida y «-», una eliminada):\n"
    "{diff}\n{note}\n"
    "Responda con un objeto JSON con las claves risk (low, medium o high), summary (una frase de hasta 240 caracteres) "
    "y findings (como máximo 8). Cada hallazgo tiene file (la ruta tal como aparece arriba), line (un número de línea "
    "del archivo nuevo), kind (bug, security, performance, style, test_gap o docs) y message (hasta 200 caracteres). "
    "Si no encuentra problemas concretos, devuelva findings vacío; no invente archivos ni líneas."
)


class GitError(RuntimeError):
    """A read-only git command failed."""


class ModelUnavailable(RuntimeError):
    """The local model could not be reached; the commit is not recorded and will be retried."""


@dataclass(frozen=True)
class ReviewConfig:
    repo: str
    state_dir: str
    model: str = DEFAULT_MODEL
    ollama_url: str = DEFAULT_URL
    max_commits: int = DEFAULT_MAX_COMMITS
    interval: float = DEFAULT_INTERVAL
    seed: int = DEFAULT_SEED
    complexity_limit: int = DEFAULT_COMPLEXITY_LIMIT
    max_diff_bytes: int = DEFAULT_MAX_DIFF_BYTES
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES
    max_prompt_diff_chars: int = DEFAULT_PROMPT_DIFF_CHARS

    def __post_init__(self):
        validate_model(self.model)
        object.__setattr__(self, "ollama_url", validate_endpoint(self.ollama_url))
        for name, low, high in (("max_commits", 1, MAX_MAX_COMMITS), ("complexity_limit", 1, 1000),
                                ("max_diff_bytes", 100, 2_000_000), ("max_file_bytes", 10, 1_000_000),
                                ("max_prompt_diff_chars", 200, 20_000)):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
                raise ValueError(f"{name} must be an integer between {low} and {high}")
        if not isinstance(self.interval, (int, float)) or isinstance(self.interval, bool) or not 0 < self.interval <= 86_400:
            raise ValueError("interval must be a number of seconds between 0 and 86400")


def _utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- read-only git

def git_bytes(repo, args, limit=None, timeout=GIT_TIMEOUT):
    """Run one allowlisted read-only git command; return (stdout bytes, truncated).

    At most `limit` bytes are kept; a longer output stops the command and is flagged as truncated. A failing command
    raises GitError. Repository content is only ever read as data: no hooks, pagers, external diff or textconv run.
    """
    args = tuple(args)
    if not args or args[0] not in READ_ONLY_GIT or any(str(item).startswith("--output") for item in args):
        raise ValueError("only read-only git commands are allowed")
    command = ["git", "--no-pager", "-C", str(repo), "-c", "core.quotepath=false", *map(str, args)]
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "GIT_PAGER": "cat"}
    env.pop("GIT_EXTERNAL_DIFF", None)
    try:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, env=env)
    except OSError as exc:
        raise GitError(f"git could not start: {exc.strerror or exc}") from exc
    timer = threading.Timer(timeout, process.kill)
    timer.start()
    try:
        data = process.stdout.read() if limit is None else process.stdout.read(limit + 1)
        truncated = limit is not None and len(data) > limit
        if truncated:
            process.kill()
            data = data[:limit]
        process.stdout.close()
        code = process.wait()
    finally:
        timer.cancel()
        if process.poll() is None:
            process.kill()
            process.wait()
    if code != 0 and not truncated:
        raise GitError("git command failed")
    return data, truncated


def check_repository(repo):
    """Raise ValueError unless `repo` is an existing directory that git can read."""
    path = Path(repo)
    if not path.is_dir():
        raise ValueError("repo must be an existing directory")
    try:
        git_bytes(path, ("rev-parse", "--git-dir"), limit=4096)
    except GitError:
        raise ValueError("repo is not a git repository (or git cannot read it)") from None


def _check_sha(sha):
    if not isinstance(sha, str) or not SHA_RE.match(sha):
        raise ValueError("a commit must be a full lowercase hexadecimal id")
    return sha


def _resolve(repo, revision):
    try:
        data, _ = git_bytes(repo, ("rev-parse", "--verify", "--quiet", revision), limit=200)
    except GitError:
        return None
    text = data.decode("ascii", "replace").strip()
    return text if SHA_RE.match(text) else None


def list_new_commits(repo, cursor, limit):
    """Return (shas oldest first, pending count): the commits after `cursor`, at most `limit` of them.

    Without a usable cursor the latest `limit` commits are taken. With one, the oldest new commits go first and the
    rest stay pending for the next cycle.
    """
    if _resolve(repo, "HEAD") is None:
        return [], 0
    if isinstance(cursor, str) and SHA_RE.match(cursor) and _resolve(repo, f"{cursor}^{{commit}}"):
        data, _ = git_bytes(repo, ("rev-list", "--topo-order", "--reverse", f"{cursor}..HEAD"), limit=MAX_LIST_BYTES)
        found = SHA_FIND_RE.findall(data.decode("ascii", "replace"))
        return found[:limit], max(0, len(found) - limit)
    data, _ = git_bytes(repo, ("rev-list", "--topo-order", f"--max-count={limit}", "HEAD"), limit=MAX_LIST_BYTES)
    return list(reversed(SHA_FIND_RE.findall(data.decode("ascii", "replace")))), 0


def read_source(config, sha, path):
    """Return (bytes, truncated) of a file at a commit, bounded by `max_file_bytes`."""
    _check_sha(sha)
    if not isinstance(path, str) or not path or path.startswith("-") or "\n" in path or "\x00" in path:
        raise ValueError("path is not usable")
    return git_bytes(config.repo, ("show", f"{sha}:{path}"), limit=config.max_file_bytes)


# ---------------------------------------------------------------- the diff

def _new_file(path):
    return {"path": path, "status": "reviewed", "reason": None, "added": 0, "removed": 0, "hunks": [], "added_lines": [],
            "rows": [], "binary": False, "deleted": False}


def _finish_file(file):
    if file["binary"]:
        file["status"], file["reason"] = "skipped", "binary"
    elif file["deleted"]:
        file["status"], file["reason"] = "skipped", "deleted"
    elif not file["path"].endswith(".py"):
        file["status"], file["reason"] = "skipped", "not_python"
    elif not file["hunks"] and not file["rows"]:
        file["status"], file["reason"] = "skipped", "no_hunks"
    return file


def parse_diff(text):
    """Parse `git show --unified=N` output into per-file records with new-version hunk ranges and added line numbers."""
    files, current, hunk_rows = [], None, None
    old_left = new_left = 0
    new_no = 0
    for line in text.split("\n"):
        in_hunk = current is not None and hunk_rows is not None and (old_left > 0 or new_left > 0)
        if in_hunk:
            sign = line[:1]
            if sign == "\\":
                continue
            if sign == "+":
                current["added"] += 1
                current["added_lines"].append(new_no)
                hunk_rows.append(("+", new_no, line[1:]))
                new_no += 1
                new_left -= 1
            elif sign == "-":
                current["removed"] += 1
                hunk_rows.append(("-", None, line[1:]))
                old_left -= 1
            else:
                hunk_rows.append((" ", new_no, line[1:]))
                new_no += 1
                new_left -= 1
                old_left -= 1
            continue
        if line.startswith("diff --git "):
            if current is not None:
                files.append(_finish_file(current))
            match = DIFF_HEADER_RE.match(line)
            current = _new_file(match.group(2) if match else "[unnamed]")
            if not match:
                current["binary"] = True
            hunk_rows = None
        elif current is None:
            continue
        elif line.startswith("Binary files ") or line.startswith("GIT binary patch"):
            current["binary"] = True
        elif line.startswith("deleted file mode"):
            current["deleted"] = True
        elif line.startswith("+++ /dev/null"):
            current["deleted"] = True
        elif line.startswith("@@"):
            match = HUNK_RE.match(line)
            if not match:
                continue
            old_left = int(match.group(2)) if match.group(2) is not None else 1
            new_left = int(match.group(4)) if match.group(4) is not None else 1
            start = int(match.group(3))
            new_no = start
            hunk_rows = []
            current["rows"].append(hunk_rows)
            if new_left > 0:
                current["hunks"].append((start, start + new_left - 1))
    if current is not None:
        files.append(_finish_file(current))
    for file in files:
        # A hunk cut by the byte bound still covers the lines that were read.
        file["rows"] = [rows for rows in file["rows"] if rows]
    return files


def _trim_truncated_hunks(files):
    """When the diff was cut, shrink the last hunk of the last file to the lines actually read."""
    if not files:
        return
    last = files[-1]
    if not last["hunks"] or not last["rows"]:
        return
    numbered = [number for rows in last["rows"][-1:] for _, number, _ in rows if number is not None]
    if numbered:
        start, end = last["hunks"][-1]
        last["hunks"][-1] = (start, min(end, max(numbered)))


def read_commit(config, sha):
    """Return {sha, subject, body, merge, files, truncated, bytes} for one commit, reading git objects only."""
    _check_sha(sha)
    meta, _ = git_bytes(config.repo, ("show", "-s", "--format=%P%x00%B", sha), limit=20_000)
    parents_text, _, message = meta.decode("utf-8", "replace").partition("\x00")
    message = message.strip()
    subject, _, body = message.partition("\n")
    info = {"sha": sha, "subject": subject.strip(), "body": body.strip(), "merge": len(parents_text.split()) > 1,
            "files": [], "truncated": False, "bytes": 0}
    if info["merge"]:
        return info
    raw, truncated = git_bytes(config.repo, ("show", "--format=", "--unified=3", "--no-color", "--no-ext-diff", "--no-textconv",
                                             "--no-renames", sha), limit=config.max_diff_bytes)
    files = parse_diff(raw.decode("utf-8", "replace"))
    if truncated:
        _trim_truncated_hunks(files)
    info.update({"files": files, "truncated": truncated, "bytes": len(raw)})
    return info


# ---------------------------------------------------------------- stage 1: deterministic rules

def is_test_path(path):
    parts = path.split("/")
    name = parts[-1]
    return "tests" in parts[:-1] or "test" in parts[:-1] or name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py"


def _dotted(node):
    names = []
    while isinstance(node, ast.Attribute):
        names.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        names.append(node.id)
        return ".".join(reversed(names))
    return None


def _aliases(tree):
    """Map local names to what they import, so `import subprocess as sp` and `from pickle import loads` resolve."""
    mapping = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                mapping[item.asname or item.name.split(".")[0]] = item.name if item.asname else item.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for item in node.names:
                mapping[item.asname or item.name] = f"{node.module}.{item.name}"
    return mapping


def _canonical(node, aliases):
    dotted = _dotted(node)
    if dotted is None:
        return None
    head, _, rest = dotted.partition(".")
    if head in aliases:
        return aliases[head] + (f".{rest}" if rest else "")
    return dotted


def _shell_true(call):
    return any(keyword.arg == "shell" and isinstance(keyword.value, ast.Constant) and keyword.value.value is True
               for keyword in call.keywords)


def _safe_yaml_loader(call, aliases):
    loader = next((keyword.value for keyword in call.keywords if keyword.arg == "Loader"), None)
    if loader is None and len(call.args) >= 2:
        loader = call.args[1]
    name = _canonical(loader, aliases) if loader is not None else None
    return bool(name) and name.endswith("SafeLoader")


def _call_finding(call, aliases):
    """Return (kind, message) when a call matches a rule, otherwise None."""
    name = _canonical(call.func, aliases)
    if name in EVAL_CALLS:
        return "eval_exec", f"Llamada a {name.split('.')[-1]}(): ejecuta texto como código."
    if name in SUBPROCESS_CALLS and _shell_true(call):
        return "shell_true", "subprocess con shell=True: la línea de comandos pasa por el intérprete de la shell."
    if name in PICKLE_CALLS:
        return "pickle_load", "pickle.load(s) deserializa datos que pueden ejecutar código al cargarse."
    if name == "yaml.unsafe_load" or (name == "yaml.load" and not _safe_yaml_loader(call, aliases)):
        return "yaml_unsafe_load", "yaml.load sin un cargador seguro (SafeLoader) puede construir objetos arbitrarios."
    return None


def _complexity(function):
    """1 plus the branch points of one function body; nested functions are counted on their own."""
    count = 1
    stack = list(ast.iter_child_nodes(function))
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.match_case)):
            count += 1
        elif isinstance(node, ast.BoolOp):
            count += len(node.values) - 1
        elif isinstance(node, ast.comprehension):
            count += 1 + len(node.ifs)
        stack.extend(ast.iter_child_nodes(node))
    return count


def _finding(path, line, kind, message):
    return {"file": path, "line": line, "kind": kind, "message": message, "label": LABEL_DETERMINISTIC}


def analyze_source(path, source, added_lines, *, complexity_limit=DEFAULT_COMPLEXITY_LIMIT):
    """Run the deterministic rules on one file at one commit version.

    Only findings on lines the commit added are reported (a rule that fires on code the commit did not touch is not this
    commit's problem). A file that does not parse is reported as a `parse_error` finding. Nothing is executed.
    """
    added = set(added_lines)
    result = {"path": path, "parsed": False, "findings": [], "functions": []}
    try:
        tree = ast.parse(source, filename=path)
    except (SyntaxError, ValueError, RecursionError, MemoryError, OverflowError) as exc:
        line = getattr(exc, "lineno", None)
        result["findings"].append(_finding(path, line if isinstance(line, int) and line > 0 else 1, "parse_error",
                                           f"El archivo no se puede analizar con ast.parse: {str(getattr(exc, 'msg', None) or exc)[:120]}."))
        return result
    result["parsed"] = True
    aliases = _aliases(tree)
    test_code = is_test_path(path)
    stack = [tree]
    while stack:
        node = stack.pop()
        stack.extend(ast.iter_child_nodes(node))
        line = getattr(node, "lineno", None)
        if line is None or line not in added:
            continue
        if isinstance(node, ast.Call):
            hit = _call_finding(node, aliases)
            if hit:
                result["findings"].append(_finding(path, line, *hit))
        elif isinstance(node, ast.ExceptHandler) and node.type is None:
            result["findings"].append(_finding(path, line, "bare_except", "except sin tipo: oculta errores y captura incluso KeyboardInterrupt."))
        elif isinstance(node, ast.Assert) and not test_code:
            result["findings"].append(_finding(path, line, "assert_validation", "assert fuera de las pruebas: python -O lo elimina, no sirve para validar."))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            value = _complexity(node)
            result["functions"].append({"name": node.name, "line": line, "complexity": value})
            if value > complexity_limit:
                result["findings"].append(_finding(path, line, "complexity",
                                                   f"La función {node.name} tiene complejidad {value}, por encima del umbral {complexity_limit}."))
    result["findings"].sort(key=lambda item: (item["line"], item["kind"]))
    result["functions"].sort(key=lambda item: item["line"])
    return result


# ---------------------------------------------------------------- the prompt

def _rules_text(findings):
    if not findings:
        return "ninguno"
    shown = findings[:MAX_RULES_IN_PROMPT]
    lines = [f"- {item['kind']} en {item['file']}:{item['line']}: {item['message']}" for item in shown]
    if len(findings) > len(shown):
        lines.append(f"- (y {len(findings) - len(shown)} más)")
    return "\n".join(lines)


def build_prompt(info, deterministic, *, max_chars=DEFAULT_PROMPT_DIFF_CHARS):
    """Return (messages, details): the bounded chat prompt and what part of the diff the model was shown.

    `details` has `shown` (path -> new-file line ranges rendered), `files_in_prompt`, `diff_chars` and `truncated`.
    """
    used, truncated = 0, False
    out, shown, in_prompt = [], {}, []
    for file in info["files"]:
        if file["status"] != "reviewed" or truncated:
            continue
        header = f"### {file['path']}\n"
        if used + len(header) > max_chars:
            truncated = True
            break
        out.append(header)
        used += len(header)
        for index, rows in enumerate(file["rows"]):
            numbers = [number for _, number, _ in rows if number is not None]
            title = f"@@ líneas {numbers[0]}-{numbers[-1]}\n" if numbers else "@@ solo eliminaciones\n"
            if used + len(title) > max_chars:
                truncated = True
                break
            out.append(title)
            used += len(title)
            first = last = None
            for sign, number, text in rows:
                row = f"{number:>4} {sign} {text[:MAX_ROW_CHARS]}\n" if number is not None else f"     {sign} {text[:MAX_ROW_CHARS]}\n"
                if used + len(row) > max_chars:
                    truncated = True
                    break
                out.append(row)
                used += len(row)
                if number is not None:
                    first = number if first is None else first
                    last = number
            if first is not None:
                shown.setdefault(file["path"], []).append((first, last))
                if file["path"] not in in_prompt:
                    in_prompt.append(file["path"])
            if truncated:
                break
    message = info["subject"] + (f"\n{info['body']}" if info["body"] else "")
    note = ("[diff recortado: el resto de los cambios no se incluye]\n" if truncated or info.get("truncated") else "")
    user = USER_TEMPLATE.format(message=message[:MAX_MESSAGE_CHARS], rules=_rules_text(deterministic),
                                diff="".join(out).rstrip("\n"), note=note)
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]
    return messages, {"shown": shown, "files_in_prompt": in_prompt, "diff_chars": used, "truncated": truncated}


# ---------------------------------------------------------------- stage 3: cross-check in code

def _path_candidates(name):
    name = str(name).strip()
    candidates = [name]
    stripped = name[2:] if name.startswith("./") else name
    candidates.append(stripped)
    if stripped[:2] in ("a/", "b/"):
        candidates.append(stripped[2:])
    return candidates


def _is_line(value):
    return isinstance(value, int) and not isinstance(value, bool)


def cross_check(findings, files, deterministic, shown=None):
    """Label each model finding by checking it against the diff and the deterministic findings.

    "fuera del diff": the file is not among the reviewed files of the commit, or the line is outside every changed hunk
    at the new version. "corroborado por la regla determinista": a security claim in the diff with a security rule
    firing in the same file within a few lines. Otherwise "verificado contra el diff": the location exists. That label
    says nothing about whether the claim is true.
    """
    by_path = {file["path"]: file for file in files if file["status"] == "reviewed"}
    checked = []
    for item in findings:
        file = next((by_path[name] for name in _path_candidates(item["file"]) if name in by_path), None)
        line = item["line"]
        in_hunk = bool(file) and _is_line(line) and any(start <= line <= end for start, end in file["hunks"])
        checks = {"file_in_diff": file is not None, "line_in_hunk": in_hunk,
                  "added_line": bool(file) and _is_line(line) and line in set(file["added_lines"]),
                  "in_prompt": None, "corroborated_by": None}
        if shown is not None:
            ranges = shown.get(file["path"], []) if file else []
            checks["in_prompt"] = in_hunk and any(start <= line <= end for start, end in ranges)
        reason, label = None, LABEL_VERIFIED
        if file is None:
            label, reason = LABEL_OUTSIDE, "file_not_in_diff"
        elif not in_hunk:
            label, reason = LABEL_OUTSIDE, "line_not_in_hunk"
        elif item["kind"] == "security":
            near = [rule for rule in deterministic
                    if rule["kind"] in SECURITY_RULES and rule["file"] == file["path"] and abs(rule["line"] - line) <= CORROBORATION_WINDOW]
            if near:
                best = min(near, key=lambda rule: (abs(rule["line"] - line), rule["line"]))
                checks["corroborated_by"] = {"kind": best["kind"], "line": best["line"]}
                label = LABEL_CORROBORATED
        checked.append({"file": item["file"], "line": line, "kind": item["kind"], "message": item["message"], "label": label,
                        "reason": reason, "checks": checks})
    return checked


def tally(checked):
    """Count cross-checked findings by label."""
    counts = {"total": len(checked), "verified": 0, "outside_diff": 0, "corroborated": 0}
    for item in checked:
        counts[{LABEL_VERIFIED: "verified", LABEL_OUTSIDE: "outside_diff", LABEL_CORROBORATED: "corroborated"}[item["label"]]] += 1
    return counts


# ---------------------------------------------------------------- one commit

def _scrubbed_findings(value):
    return [{"file": scrub(item["file"]), "line": item["line"], "kind": item["kind"], "message": scrub(item["message"])}
            for item in value["findings"]]


def _empty_model(config):
    return {"status": "not_run", "tag": config.model, "risk": None, "summary": None, "findings": [], "errors": [],
            "timing": {"wall_seconds": None, "load_seconds": None},
            "tokens": {"eval_count": None, "prompt_eval_count": None, "eval_duration": None, "tokens_per_second": None}}


def _diff_block(info, details=None):
    files = info["files"]
    return {"files_total": len(files), "files_reviewed": sum(1 for file in files if file["status"] == "reviewed"),
            "files_skipped": [{"path": file["path"], "reason": file["reason"]} for file in files if file["status"] == "skipped"],
            "added_lines": sum(file["added"] for file in files), "removed_lines": sum(file["removed"] for file in files),
            "bytes": info["bytes"], "truncated": info["truncated"],
            "prompt": {"diff_chars": details["diff_chars"] if details else 0, "truncated": details["truncated"] if details else False,
                       "files_in_prompt": details["files_in_prompt"] if details else []}}


def _deterministic_stage(config, info):
    block = {"files_parsed": 0, "parse_errors": 0, "functions_checked": 0, "max_complexity": None,
             "complexity_limit": config.complexity_limit, "files_unread": [], "findings": []}
    for file in info["files"]:
        if file["status"] != "reviewed":
            continue
        try:
            source, truncated = read_source(config, info["sha"], file["path"])
        except (GitError, ValueError):
            block["files_unread"].append({"path": file["path"], "reason": "unreadable"})
            continue
        if truncated:
            block["files_unread"].append({"path": file["path"], "reason": "too_large"})
            continue
        result = analyze_source(file["path"], source, file["added_lines"], complexity_limit=config.complexity_limit)
        block["files_parsed" if result["parsed"] else "parse_errors"] += 1
        block["functions_checked"] += len(result["functions"])
        for function in result["functions"]:
            if block["max_complexity"] is None or function["complexity"] > block["max_complexity"]:
                block["max_complexity"] = function["complexity"]
        block["findings"] += result["findings"]
    block["findings"].sort(key=lambda item: (item["file"], item["line"], item["kind"]))
    return block


def review_commit(config, sha, chat, *, clock=time.monotonic, now=_utc_now):
    """Review one commit: deterministic rules, then the local model, then the cross-check. Returns the commit record.

    Raises ModelUnavailable when the model cannot be reached, so the caller can retry the commit later.
    """
    started = clock()
    info = read_commit(config, sha)
    record = {"schema": COMMIT_SCHEMA, "sha": sha, "subject": scrub(info["subject"]), "status": "reviewed", "skipped_reason": None,
              "reviewed_at": now(), "diff": _diff_block(info), "model": _empty_model(config),
              "deterministic": {"files_parsed": 0, "parse_errors": 0, "functions_checked": 0, "max_complexity": None,
                                "complexity_limit": config.complexity_limit, "files_unread": [], "findings": []},
              "cross_check": tally([])}
    if info["merge"] or not any(file["status"] == "reviewed" for file in info["files"]):
        record["status"] = "skipped"
        record["skipped_reason"] = "merge_commit" if info["merge"] else "no_python_changes"
        record["timing"] = {"wall_seconds": round(clock() - started, 3)}
        return record
    record["deterministic"] = _deterministic_stage(config, info)
    messages, details = build_prompt(info, record["deterministic"]["findings"], max_chars=config.max_prompt_diff_chars)
    record["diff"] = _diff_block(info, details)
    result = run_json_task(chat, config.model, messages, REVIEW_SCHEMA, clock=clock)
    model = record["model"]
    model["timing"], model["tokens"] = result["timing"], result["tokens"]
    if not result["valid"] and result["errors"] and result["errors"][0]["kind"] == "transport_error":
        raise ModelUnavailable(result["errors"][0]["message"])
    if result["valid"]:
        value = result["value"]
        model.update({"status": "ok", "risk": value["risk"], "summary": scrub(value["summary"])})
        model["findings"] = cross_check(_scrubbed_findings(value), info["files"], record["deterministic"]["findings"], details["shown"])
        record["cross_check"] = tally(model["findings"])
    else:
        model.update({"status": "invalid", "errors": result["errors"][:5], "raw_bounded": result["raw_bounded"]})
    record["timing"] = {"wall_seconds": round(clock() - started, 3)}
    return record


# ---------------------------------------------------------------- state: cursor, records, summary

def _atomic_write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except OSError:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def read_cursor(path):
    """The last reviewed commit id, or None when the cursor is missing or unusable."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(data, dict) and data.get("schema") == CURSOR_SCHEMA and isinstance(data.get("last_sha"), str) and SHA_RE.match(data["last_sha"]):
        return data["last_sha"]
    return None


def write_cursor(path, sha, now=_utc_now):
    _atomic_write(path, json.dumps({"schema": CURSOR_SCHEMA, "last_sha": _check_sha(sha), "updated_at": now}, sort_keys=True) + "\n")


def read_records(path):
    """Every well-formed record in a JSONL file; blank and corrupt lines are ignored."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    records = []
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            records.append(item)
    return records


def append_record(path, record):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(path, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def _rate(numerator, denominator):
    return round(numerator / denominator, RATE_DIGITS) if denominator else None


def summarize(records, now=_utc_now):
    """Totals over commit records: counts, findings by label, hallucinated-location rate, risk, timing and throughput."""
    statuses = [record.get("status") for record in records]
    model_runs = [record for record in records if record.get("model", {}).get("status") in ("ok", "invalid")]
    valid = [record for record in model_runs if record["model"]["status"] == "ok"]
    deterministic = sum(len(record.get("deterministic", {}).get("findings", [])) for record in records)
    checks = {"total": 0, "verified": 0, "outside_diff": 0, "corroborated": 0}
    for record in records:
        for key in checks:
            checks[key] += record.get("cross_check", {}).get(key, 0)
    risk = {"low": 0, "medium": 0, "high": 0}
    for record in valid:
        if record["model"].get("risk") in risk:
            risk[record["model"]["risk"]] += 1
    walls = [record.get("timing", {}).get("wall_seconds") or 0 for record in records]
    model_walls = [record.get("timing", {}).get("wall_seconds") or 0 for record in model_runs]
    tokens = [record["model"].get("tokens", {}) for record in model_runs]
    eval_count = sum(item.get("eval_count") or 0 for item in tokens)
    eval_seconds = sum((item.get("eval_duration") or 0) for item in tokens) / 1e9
    return {
        "schema": SUMMARY_SCHEMA,
        "commits": {"total": len(records), "reviewed": statuses.count("reviewed"), "skipped": statuses.count("skipped")},
        "errors": statuses.count("error"),
        "deterministic": {"findings": deterministic},
        "model": {"calls": len(model_runs), "valid": len(valid), "invalid": len(model_runs) - len(valid)},
        "findings_by_label": {LABEL_DETERMINISTIC: deterministic, LABEL_VERIFIED: checks["verified"],
                              LABEL_OUTSIDE: checks["outside_diff"], LABEL_CORROBORATED: checks["corroborated"]},
        "cross_check": {**checks, "outside_diff_rate": _rate(checks["outside_diff"], checks["total"])},
        "risk": risk,
        "timing": {"wall_seconds_total": round(sum(walls), 3),
                   "wall_seconds_mean": round(sum(walls) / len(walls), 3) if walls else None,
                   "wall_seconds_mean_model_commits": round(sum(model_walls) / len(model_walls), 3) if model_walls else None,
                   "tokens_per_second": round(eval_count / eval_seconds, 1) if eval_seconds > 0 else None},
        "updated_at": now if isinstance(now, str) else now(),
    }


def _error_record(sha, message, now):
    return {"schema": COMMIT_SCHEMA, "sha": sha, "status": "error", "error": scrub(message)[:200], "reviewed_at": now(),
            "cross_check": tally([]), "timing": {"wall_seconds": 0}}


# ---------------------------------------------------------------- the cycle and the loop

def _describe(record):
    model = record.get("model", {})
    check = record.get("cross_check", {})
    return (f"{record['sha'][:7]} {record['status']} risk={model.get('risk') or '-'} "
            f"determinista={len(record.get('deterministic', {}).get('findings', []))} modelo={len(model.get('findings', []))} "
            f"verificado={check.get('verified', 0)} fuera={check.get('outside_diff', 0)} corroborado={check.get('corroborated', 0)} "
            f"{record.get('timing', {}).get('wall_seconds', 0)}s" + (f" ({record['skipped_reason']})" if record.get("skipped_reason") else ""))


def run_cycle(config, chat, *, stop=None, commits=None, clock=time.monotonic, now=_utc_now, log=None):
    """Review the new commits once (oldest first), append one record each and advance the cursor.

    `commits` is an explicit list of ids to review instead of reading the cursor (the cursor is then left alone).
    Returns {processed, pending, stopped, head}; `stopped` is None, "stop_requested" or "model_unavailable".
    """
    state = Path(config.state_dir)
    records_path, cursor_path = state / RECORDS_FILE, state / CURSOR_FILE
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    explicit = commits is not None
    if explicit:
        shas, pending = [_check_sha(sha) for sha in commits], 0
    else:
        shas, pending = list_new_commits(config.repo, read_cursor(cursor_path), config.max_commits)
    seen = {record.get("sha") for record in read_records(records_path)}
    processed, stopped = 0, None
    for index, sha in enumerate(shas):
        remaining = len(shas) - index
        if stop is not None and stop.is_set():
            stopped, pending = "stop_requested", pending + remaining
            break
        if sha in seen:
            if not explicit:
                write_cursor(cursor_path, sha, now=now())
            continue
        try:
            record = review_commit(config, sha, chat, clock=clock, now=now)
        except ModelUnavailable as exc:
            stopped, pending = "model_unavailable", pending + remaining
            if log:
                log(f"{sha[:7]} model unavailable: {scrub(str(exc))[:120]}")
            break
        except (GitError, ValueError) as exc:
            record = _error_record(sha, str(exc), now)
        append_record(records_path, record)
        seen.add(sha)
        if not explicit:
            write_cursor(cursor_path, sha, now=now())
        processed += 1
        if log:
            log(_describe(record) if record["status"] != "error" else f"{sha[:7]} error {record['error']}")
        if stop is not None and stop.is_set() and remaining > 1:
            stopped, pending = "stop_requested", pending + remaining - 1
            break
    _atomic_write(state / SUMMARY_FILE, json.dumps(summarize(read_records(records_path), now=now()), ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    return {"processed": processed, "pending": pending, "stopped": stopped, "head": _resolve(config.repo, "HEAD")}


def run_loop(config, chat, *, stop=None, once=False, clock=time.monotonic, now=_utc_now, log=None):
    """Run cycles until stopped (or once). Waits `interval` seconds between cycles unless a backlog is waiting."""
    stop = stop if stop is not None else threading.Event()
    results = []
    while not stop.is_set():
        result = run_cycle(config, chat, stop=stop, clock=clock, now=now, log=log)
        results.append(result)
        if log:
            log(f"cycle: processed={result['processed']} pending={result['pending']} stopped={result['stopped'] or 'none'}")
        if once or stop.is_set() or result["stopped"] == "stop_requested":
            break
        if result["pending"] > 0 and result["stopped"] is None:
            continue
        if stop.wait(config.interval):
            break
    return results


# ---------------------------------------------------------------- command line

def _bounded_int(low, high):
    def parse(text):
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError("must be an integer") from None
        if not low <= value <= high:
            raise argparse.ArgumentTypeError(f"must be between {low} and {high}")
        return value
    return parse


def _interval(text):
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a number of seconds") from None
    if not 1 <= value <= 86_400:
        raise argparse.ArgumentTypeError("must be between 1 and 86400 seconds")
    return value


def build_parser():
    parser = argparse.ArgumentParser(description="Review new git commits with deterministic rules and a local model, unattended.")
    parser.add_argument("--repo", required=True, help="Path of the git repository to watch (read-only)")
    parser.add_argument("--state-dir", required=True, help="Directory for cursor.json, records.jsonl and summary.json (outside the repository)")
    parser.add_argument("--once", action="store_true", help="Run one cycle and exit")
    parser.add_argument("--interval", type=_interval, default=DEFAULT_INTERVAL, help="Seconds between cycles (default: %(default)s)")
    parser.add_argument("--max-commits", type=_bounded_int(1, MAX_MAX_COMMITS), default=DEFAULT_MAX_COMMITS,
                        help="Commits reviewed per cycle (default: %(default)s)")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Local model tag (default: %(default)s)")
    parser.add_argument("--ollama-url", default=DEFAULT_URL, help="Loopback Ollama URL (default: %(default)s)")
    return parser


def _default_chat_factory(url, seed):
    return build_chat(url, seed=seed, temperature=0)


def _install_signals(stop):
    def handler(signum, frame):
        if stop.is_set():
            raise KeyboardInterrupt
        stop.set()

    previous = {}
    try:
        for number in (signal.SIGINT, signal.SIGTERM):
            previous[number] = signal.signal(number, handler)
    except ValueError:  # not the main thread
        pass
    return previous


def main(argv=None, *, chat_factory=_default_chat_factory, install_signals=True):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        check_repository(args.repo)
        config = ReviewConfig(repo=args.repo, state_dir=args.state_dir, model=args.model, ollama_url=args.ollama_url,
                              max_commits=args.max_commits, interval=args.interval)
        if Path(args.state_dir).resolve().is_relative_to(Path(args.repo).resolve()):
            raise ValueError("state-dir must be outside the repository")
        chat = chat_factory(config.ollama_url, config.seed)
    except (ValueError, OSError, OllamaError) as exc:
        parser.error(str(exc))
    stop = threading.Event()
    previous = _install_signals(stop) if install_signals else {}
    try:
        results = run_loop(config, chat, stop=stop, once=args.once, log=lambda line: print(line, flush=True))
    except KeyboardInterrupt:
        print("stop: interrupted", flush=True)
        return 0
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
    if stop.is_set():
        print("stop: signal received, finished the current commit", flush=True)
    return 1 if args.once and results and results[-1]["stopped"] == "model_unavailable" else 0


if __name__ == "__main__":
    raise SystemExit(main())
