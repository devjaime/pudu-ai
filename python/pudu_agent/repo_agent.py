"""Model-driven repository search: a local model decides what to search, deterministic tools answer.

The model never sees the repository directly. It calls five read-only, bounded tools (text search, symbol lookup,
callers, importers and a confined line reader) through the validated tool loop in `pudu_agent.tool_loop`; code runs
every call and the final answer is graded elsewhere (`pudu_agent.repo_agent_eval`). Every result is bounded in
items, characters and bytes and reports paths relative to the repository root. The AST index is built once per
`RepoIndex` and cached in memory, because parsing a repository the size of Transformers takes seconds.
Standard library plus the existing ripgrep wrapper.
"""

from collections import defaultdict
from dataclasses import dataclass, field
import ast
import json
import os
from pathlib import Path
import time

from pudu_agent.search import run_rg
from pudu_agent.tool_loop import Tool, ToolRegistry, run_tool_loop

MAX_ITERATIONS = 8
MAX_LIST = 15
MAX_LINE_CHARS = 120
MAX_RESULT_CHARS = 2400
MAX_READ_LINES_SPAN = 60
MAX_READ_BYTES = 4 * 1024 * 1024
MAX_INDEX_FILE_BYTES = 1024 * 1024
MAX_INDEX_FILES = 20000
MAX_TOUCHED = 8
RG_FETCH_LIMIT = 5000
RG_TIMEOUT_S = 20
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".pudu-ai", "dist", "build", ".tox", ".mypy_cache"}
KINDS = ("class", "function", "method")

SYSTEM_PROMPT = (
    "Usted responde preguntas sobre un repositorio de código grande, y no puede ver los archivos directamente: "
    "solo puede usar las herramientas. Busque con las herramientas antes de responder; no adivine nombres de archivo ni números de línea. "
    "Cada ubicación que cite debe venir de un resultado de una herramienta. "
    "Responda en español, de forma breve. Cite cada ubicación con el formato archivo:línea, con la ruta y el número pegados por dos puntos "
    "y sin espacios, por ejemplo src/paquete/modulo.py:123; no escriba el archivo y la línea por separado. "
    "Use las rutas relativas tal como las devolvieron las herramientas. "
    "Si no encuentra la respuesta con las herramientas, dígalo en vez de inventar una ubicación."
)

TOOL_DESCRIPTIONS = {
    "search_text": "Busca texto literal (no una expresión regular) en los archivos del repositorio. Devuelve ruta relativa, número de línea y la línea.",
    "find_symbol": "Encuentra dónde se define una clase, función o método por su nombre. Devuelve ruta relativa, línea de inicio y de fin.",
    "who_calls": "Lista las llamadas a una función o método (por su último nombre): ruta relativa, línea y función que la contiene.",
    "who_imports": "Lista los archivos que importan un módulo, por ejemplo generation.utils. Devuelve ruta relativa y línea del import.",
    "read_lines": "Lee un rango de líneas de un archivo del repositorio (ruta relativa, como máximo 60 líneas después de start).",
}


# ---------------------------------------------------------------- the AST index


@dataclass
class IndexData:
    definitions: dict = field(default_factory=lambda: defaultdict(list))
    calls: dict = field(default_factory=lambda: defaultdict(list))
    imports: dict = field(default_factory=lambda: defaultdict(list))
    tops: set = field(default_factory=set)
    files: int = 0


def _default_roots(repo):
    return ("src",) if (repo / "src").is_dir() else (".",)


def _iter_python_files(root, source_root):
    found = []
    start = os.path.join(root, source_root) if source_root != "." else str(root)
    for current, dirs, names in os.walk(start):
        dirs[:] = sorted(name for name in dirs if name not in SKIP_DIRS and not name.startswith("."))
        for name in sorted(names):
            if not name.endswith(".py"):
                continue
            path = os.path.join(current, name)
            if os.path.islink(path):
                continue
            found.append(path)
            if len(found) >= MAX_INDEX_FILES:
                return found
    return found


def _module_parts(rel_to_source):
    parts = rel_to_source[:-3].split("/")
    is_package = parts[-1] == "__init__"
    if is_package:
        parts = parts[:-1]
    return parts, is_package


class RepoIndex:
    """AST definitions, call sites and imports of a repository, parsed once and cached in memory."""

    def __init__(self, repo, source_roots=None):
        self.repo = Path(repo).resolve()
        self.source_roots = tuple(source_roots) if source_roots else _default_roots(self.repo)
        self._data = None
        self.builds = 0
        self.parse_errors = 0
        self.build_seconds = None

    def ensure(self):
        if self._data is None:
            started = time.perf_counter()
            self._data = self._build()
            self.build_seconds = round(time.perf_counter() - started, 3)
            self.builds += 1
        return self._data

    def _build(self):
        data = IndexData()
        for source_root in self.source_roots:
            base = self.repo if source_root == "." else self.repo / source_root
            for path in _iter_python_files(self.repo, source_root):
                try:
                    if os.path.getsize(path) > MAX_INDEX_FILE_BYTES:
                        continue
                    with open(path, encoding="utf8", errors="replace") as handle:
                        tree = ast.parse(handle.read())
                except (OSError, SyntaxError, ValueError, RecursionError):
                    self.parse_errors += 1
                    continue
                rel = os.path.relpath(path, self.repo).replace(os.sep, "/")
                module_rel = os.path.relpath(path, base).replace(os.sep, "/")
                data.files += 1
                self._scan(data, rel, module_rel, tree)
        return data

    @staticmethod
    def _scan(data, rel, module_rel, tree):
        package_parts, is_package = _module_parts(module_rel)
        package = package_parts if is_package else package_parts[:-1]
        if package_parts:
            data.tops.add(package_parts[0])
        stack = [(tree, ())]
        while stack:
            node, scope = stack.pop()
            child_scope = scope
            if isinstance(node, ast.ClassDef):
                qualname = ".".join([name for name, _ in scope] + [node.name])
                data.definitions[node.name].append((rel, node.lineno, node.end_lineno or node.lineno, "class", qualname))
                child_scope = scope + ((node.name, "class"),)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qualname = ".".join([name for name, _ in scope] + [node.name])
                kind = "method" if scope and scope[-1][1] == "class" else "function"
                data.definitions[node.name].append((rel, node.lineno, node.end_lineno or node.lineno, kind, qualname))
                child_scope = scope + ((node.name, "function"),)
            elif isinstance(node, ast.Call):
                func = node.func
                name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
                if name:
                    caller = ".".join(n for n, _ in scope) or "<module>"
                    data.calls[name].append((rel, node.lineno, caller))
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    data.imports[alias.name].append((rel, node.lineno))
            elif isinstance(node, ast.ImportFrom):
                RepoIndex._record_import_from(data, rel, package, node)
            for child in reversed(list(ast.iter_child_nodes(node))):
                stack.append((child, child_scope))

    @staticmethod
    def _record_import_from(data, rel, package, node):
        if node.level:
            keep = len(package) - (node.level - 1)
            if keep < 0:
                return
            base = package[:keep]
        else:
            base = []
        module = ".".join(base + (node.module.split(".") if node.module else []))
        if module:
            data.imports[module].append((rel, node.lineno))
        for alias in node.names:
            if alias.name != "*":
                data.imports[f"{module}.{alias.name}" if module else alias.name].append((rel, node.lineno))

    def top_package(self):
        """The single top-level package of the indexed sources (for example `transformers`), or None when ambiguous."""
        tops = self.ensure().tops
        return next(iter(tops)) if len(tops) == 1 else None


# ---------------------------------------------------------------- bounded results


def _clip(text, limit=MAX_LINE_CHARS):
    text = text.rstrip("\r\n")
    return text if len(text) <= limit else text[:limit] + "..."


def _fit(result, key):
    """Drop trailing items of `result[key]` until the JSON fits MAX_RESULT_CHARS, flagging the truncation."""
    items = result[key]
    while items and len(json.dumps(result, ensure_ascii=False)) > MAX_RESULT_CHARS:
        items.pop()
        result["truncated"] = True
    return result


def _listing(key, items, total):
    shown = items[:MAX_LIST]
    return _fit({key: shown, "total": total, "truncated": total > len(shown)}, key)


# ---------------------------------------------------------------- tools


def _relative(root, absolute):
    try:
        return Path(absolute).resolve().relative_to(root).as_posix()
    except (ValueError, OSError):
        return None


def _search_glob(raw):
    glob = raw.strip().replace("\\", "/")
    if glob.startswith("/") or ".." in glob.split("/"):
        raise ValueError("path_glob must be a relative glob without '..'")
    glob = glob.lstrip("./") if glob.startswith("./") else glob
    return glob if glob.startswith("**") else f"**/{glob}"


def _search_text(root, args):
    pattern = args["pattern"]
    if not pattern.strip():
        raise ValueError("pattern must not be empty")
    globs = [_search_glob(args["path_glob"])] if args.get("path_glob") else []
    limit = args.get("max_results", 10)
    matches, errors = run_rg(root, pattern, globs, RG_FETCH_LIMIT, RG_TIMEOUT_S)
    if errors:
        raise RuntimeError(errors[0].get("message", "search failed"))
    rows = []
    for match in matches:
        rel = _relative(root, match.get("file", ""))
        if rel is not None and isinstance(match.get("line"), int):
            rows.append({"path": rel, "line": match["line"], "text": _clip(match.get("text", "").strip())})
    rows.sort(key=lambda row: (row["path"], row["line"]))
    total = len(rows)
    shown = rows[:limit]
    result = {"matches": shown, "total": total, "truncated": total > len(shown)}
    if len(matches) >= RG_FETCH_LIMIT:
        result["capped"] = True
    return _fit(result, "matches")


def _find_symbol(index, args):
    name = args["name"].strip()
    kind = args.get("kind")
    data = index.ensure()
    short = name.rsplit(".", 1)[-1]
    rows = []
    for path, line, end_line, found_kind, qualname in data.definitions.get(short, []):
        if kind and found_kind != kind:
            continue
        if "." in name and qualname != name and not qualname.endswith("." + name):
            continue
        rows.append({"path": path, "line": line, "end_line": end_line, "kind": found_kind, "qualname": qualname})
    rows.sort(key=lambda row: (row["path"], row["line"]))
    return _listing("definitions", rows, len(rows))


def _who_calls(index, args):
    symbol = args["symbol"].strip().rsplit(".", 1)[-1]
    rows = [{"path": path, "line": line, "caller": caller} for path, line, caller in index.ensure().calls.get(symbol, [])]
    rows.sort(key=lambda row: (row["path"], row["line"]))
    return _listing("calls", rows, len(rows))


def _who_imports(index, args):
    module = args["module"].strip().strip(".")
    data = index.ensure()
    top = index.top_package()
    wanted = {module}
    if top and not module.startswith(top + "."):
        wanted.add(f"{top}.{module}")
    seen, rows = set(), []
    for target in wanted:
        for path, line in data.imports.get(target, []):
            if (path, line) not in seen:
                seen.add((path, line))
                rows.append({"path": path, "line": line})
    rows.sort(key=lambda row: (row["path"], row["line"]))
    return _listing("importers", rows, len(rows))


def confine_path(root, raw):
    """Resolve `raw` (a repository-relative path) to a real file inside `root`, or raise ValueError."""
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
        raise ValueError("path must be a non-empty relative path")
    text = raw.replace("\\", "/")
    parts = text.split("/")
    if text.startswith("/") or (len(text) > 1 and text[1] == ":") or ".." in parts:
        raise ValueError("path must be relative to the repository and must not contain '..'")
    if ".git" in parts:
        raise ValueError("git metadata is not readable")
    try:
        resolved = (root / text).resolve(strict=True)
    except (OSError, RuntimeError):
        raise ValueError("file not found") from None
    try:
        resolved.relative_to(root)
    except ValueError:
        raise ValueError("path leaves the repository") from None
    if not resolved.is_file():
        raise ValueError("path is not a regular file")
    return resolved, "/".join(part for part in parts if part not in ("", "."))


def _read_lines(root, args):
    start, end = args["start"], args["end"]
    if end < start:
        raise ValueError("end must be greater than or equal to start")
    if end - start > MAX_READ_LINES_SPAN:
        raise ValueError(f"end must be at most start + {MAX_READ_LINES_SPAN}")
    resolved, shown_path = confine_path(root, args["path"])
    if resolved.stat().st_size > MAX_READ_BYTES:
        raise ValueError("file is too large to read")
    raw = resolved.read_bytes()
    if b"\x00" in raw[:4096]:
        raise ValueError("binary files are not readable")
    lines = raw.decode("utf8", errors="replace").splitlines()
    if start > len(lines):
        raise ValueError(f"start is past the end of the file ({len(lines)} lines)")
    last = min(end, len(lines))
    rows = [f"{number}: {_clip(lines[number - 1])}" for number in range(start, last + 1)]
    result = {"path": shown_path, "start": start, "end": last, "total_lines": len(lines), "lines": rows}
    _fit(result, "lines")
    result["end"] = start + len(result["lines"]) - 1
    return result


@dataclass
class CallLog:
    """Full (unbounded-by-the-loop) outcomes of executed calls, in order, to build the trace from."""

    entries: list = field(default_factory=list)


def _logged(log, name, handler):
    def run(args):
        try:
            result = handler(args)
        except Exception:
            if log is not None:
                log.entries.append({"name": name, "args": dict(args), "result": None})
            raise
        if log is not None:
            log.entries.append({"name": name, "args": dict(args), "result": result})
        return result
    return run


def build_registry(repo, index=None, log=None):
    """A ToolRegistry of the five read-only repository tools over `repo`."""
    root = Path(repo).resolve()
    if not root.is_dir():
        raise ValueError("repo must be a directory")
    index = index or RepoIndex(root)
    registry = ToolRegistry()
    text = lambda description, **extra: {"type": "string", "description": description, **extra}  # noqa: E731
    number = lambda description, **extra: {"type": "integer", "description": description, **extra}  # noqa: E731
    specs = (
        ("search_text", {"type": "object", "properties": {
            "pattern": text("Texto literal a buscar.", maxLength=200),
            "path_glob": text("Filtro opcional de rutas, por ejemplo src/paquete/**.", maxLength=200),
            "max_results": number("Máximo de coincidencias (1 a 20).", minimum=1, maximum=20)},
            "required": ["pattern"]}, lambda args: _search_text(root, args)),
        ("find_symbol", {"type": "object", "properties": {
            "name": text("Nombre de la clase, función o método (puede ser Clase.metodo).", maxLength=200),
            "kind": text("Filtro opcional por tipo.", enum=list(KINDS))},
            "required": ["name"]}, lambda args: _find_symbol(index, args)),
        ("who_calls", {"type": "object", "properties": {
            "symbol": text("Nombre de la función o método llamado.", maxLength=200)},
            "required": ["symbol"]}, lambda args: _who_calls(index, args)),
        ("who_imports", {"type": "object", "properties": {
            "module": text("Módulo importado, por ejemplo generation.utils.", maxLength=200)},
            "required": ["module"]}, lambda args: _who_imports(index, args)),
        ("read_lines", {"type": "object", "properties": {
            "path": text("Ruta relativa al repositorio.", maxLength=300),
            "start": number("Primera línea (desde 1).", minimum=1, maximum=1000000),
            "end": number("Última línea (como máximo start + 60).", minimum=1, maximum=1000000)},
            "required": ["path", "start", "end"]}, lambda args: _read_lines(root, args)),
    )
    for name, parameters, handler in specs:
        registry.register(Tool(name, TOOL_DESCRIPTIONS[name], parameters, _logged(log, name, handler)))
    return registry


def describe_tools(registry):
    """Name, description and parameter schema of every tool, as shown on the page and kept in the evidence."""
    return [{"name": schema["function"]["name"], "description": schema["function"]["description"],
             "parameters": schema["function"]["parameters"]} for schema in registry.schemas()]


# ---------------------------------------------------------------- trace entries

LIST_KEYS = {"search_text": "matches", "find_symbol": "definitions", "who_calls": "calls", "who_imports": "importers"}


def _touched(name, outcome):
    result = outcome.get("result") if outcome.get("ok") else None
    if not isinstance(result, dict):
        return []
    if name == "read_lines":
        paths = [result.get("path")]
    else:
        paths = [item.get("path") for item in result.get(LIST_KEYS.get(name, ""), []) if isinstance(item, dict)]
    seen = []
    for path in paths:
        if isinstance(path, str) and path not in seen:
            seen.append(path)
    return seen[:MAX_TOUCHED]


def _summary(name, outcome):
    if not outcome.get("ok"):
        return f"error: {(outcome.get('error') or {}).get('kind', 'desconocido')}"
    result = outcome["result"]
    if name == "read_lines":
        return f"{len(result['lines'])} líneas de {result['path']}"
    shown = len(result.get(LIST_KEYS.get(name, ""), []))
    return f"{result.get('total', shown)} resultados, {shown} mostrados" + (" (recortado)" if result.get("truncated") else "")


def trace_entry(call, outcome=None):
    """One bounded trace row for a loop call record: arguments, a Spanish summary and the repository paths it touched."""
    state = call.get("state", "rejected")
    outcome = outcome if isinstance(outcome, dict) else call.get("result")
    entry = {"index": call.get("index"), "iteration": call.get("iteration"), "name": call.get("name", ""),
             "arguments": call.get("arguments") or {}, "state": state, "wall_seconds": call.get("wall_seconds")}
    if state == "executed" and isinstance(outcome, dict):
        entry.update(ok=bool(outcome.get("ok")), summary=_summary(entry["name"], outcome), touched=_touched(entry["name"], outcome))
    else:
        kind = (call.get("error") or {}).get("kind", "rechazada")
        entry.update(ok=False, summary=f"rechazada: {kind}", touched=[])
    return entry


def trace_from_loop(loop_result, log):
    """Pair each executed loop call with its full outcome from the call log (same order) and build the trace rows."""
    logged = iter(log.entries)
    rows = []
    for call in loop_result.calls:
        full = None
        if call.get("state") == "executed":
            entry = next(logged, None)
            if entry is not None and entry["result"] is not None:
                full = {"ok": True, "result": entry["result"]}
        rows.append(trace_entry(call, full))
    return rows


# ---------------------------------------------------------------- the question run


def run_repo_question(transport, model, repo, question, on_event=None, *, registry=None, max_iterations=MAX_ITERATIONS, clock=time.monotonic):
    """Ask `model` one question about `repo`; it may call the repository tools. Returns the tool loop's LoopResult."""
    if not isinstance(question, str) or not question.strip():
        raise ValueError("question must be non-empty text")
    registry = registry or build_registry(repo)
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": question}]
    return run_tool_loop(transport, model, registry, messages, max_iterations=max_iterations, on_event=on_event,
                         clock=clock)
