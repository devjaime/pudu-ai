"""Bounded loopback-only HTTP orchestration for the PyCon Transformers demo."""

import argparse
import ast
from collections import deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import islice
import json
import math
import os
from pathlib import Path
import re
import stat
import threading
import uuid

from pudu_agent import house as house_sim
from pudu_agent.gemma4_smoke import validate_model
from pudu_agent.model_client import ModelInfo, OllamaClient, OllamaError, validate_endpoint
from pudu_agent.tool_loop import ChatTransport
from pudu_agent.transformers_ollama_demo import (
    DEFAULT_OLLAMA_URL,
    FIXTURE,
    FIXTURE_ROOT,
    PROJECT_ROOT,
    run_demo,
)


MAX_BODY_BYTES = 4096
MAX_EVENTS = 100
MAX_EVENT_TEXT = 240
MAX_RESULT_BYTES = 16 * 1024
MAX_ERROR_TEXT = 400
MAX_RUNS = 8
MAX_HOUSE_EVENTS = 400
MAX_HOUSE_TEXT = 1000
HOUSE_NUM_CTX = 4096
HOUSE_REQUEST_KEYS = {"model", "digest", "scenario", "prompt"}
HOUSE_ERROR = "House run failed."
RUN_ID_RE = re.compile(r"^[0-9a-f]{32}$")
MANIFEST_ID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
MAX_MANIFEST_BYTES = 64 * 1024
MAX_ASSET_BYTES = 64 * 1024 * 1024
MAX_UI_ASSET_BYTES = 256 * 1024
MAX_VENDOR_ASSET_BYTES = 2 * 1024 * 1024
MAX_JOURNEY_SOURCE_BYTES = 256 * 1024
MAX_JOURNEY_CODE_BYTES = 128 * 1024
CONTENT_SECURITY_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self'; "
    "connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
MAX_PROJECTED_NODES = 128
MAX_PROJECTED_TEXT = 4096
SENSITIVE_KEY_RE = re.compile(
    r"(?i)(?:api[_-]?key|private[_-]?key|access[_-]?key|secret|token|password|credential|authorization)"
)
SENSITIVE_PAIR_RE = re.compile(
    r"(?i)\b([\w.-]*(?:api[_-]?key|private[_-]?key|access[_-]?key|secret|token|password|credential|authorization)[\w.-]*)(\s*[:=]\s*)(?:bearer\s+)?(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
POSIX_PATH_RE = re.compile(r"(?<![\w.])/(?:[^/\s<>,;:'\"]+/)*[^/\s<>,;:'\"]*")
WINDOWS_PATH_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9])(?:[A-Z]:[\\/](?:[^\\/\s<>\"']+[\\/])*[^\\/\s<>\"']*|"
    r"\\\\[^\\/\s]+[\\/][^\\/\s]+(?:[\\/][^\\/\s<>\"']*)*)"
)
PRESENTATION_ASSETS = {
    "report.json": ("docs/demos/pycon-2026/evidence/report.json", "application/json", 512 * 1024),
    "report.md": ("docs/demos/pycon-2026/evidence/report.md", "text/markdown; charset=utf-8", 512 * 1024),
    "runbook.es.md": ("docs/demos/pycon-2026/DEMO_RUNBOOK.es.md", "text/markdown; charset=utf-8", 512 * 1024),
    "captions.es.vtt": ("docs/demos/pycon-2026/transformers-demo.captions.es.vtt", "text/vtt; charset=utf-8", 256 * 1024),
    "video.mp4": ("docs/demos/pycon-2026/pycon-2026-transformers-demo.mp4", "video/mp4", MAX_ASSET_BYTES),
    "repo-profile.json": ("docs/demos/pycon-2026/evidence/repo-profile.json", "application/json", 512 * 1024),
    "pudu-ai-snapshot.json": ("docs/demos/pycon-2026/evidence/pudu-ai-snapshot.json", "application/json", 512 * 1024),
    "gemma4-e4b-smoke.json": ("docs/demos/pycon-2026/evidence/gemma4-e4b-smoke.json", "application/json", 256 * 1024),
    "model-memory.json": ("docs/demos/pycon-2026/evidence/model-memory.json", "application/json", 256 * 1024),
    "gemma4-vision-input.png": ("docs/demos/pycon-2026/evidence/gemma4-vision-input.png", "image/png", 1024 * 1024),
    "house-runs.json": ("docs/demos/pycon-2026/evidence/house-runs.json", "application/json", 512 * 1024),
    "classify-dataset.json": ("docs/demos/pycon-2026/evidence/classify-dataset.json", "application/json", 256 * 1024),
    "classify-eval.json": ("docs/demos/pycon-2026/evidence/classify-eval.json", "application/json", 256 * 1024),
    "review-watch-run.json": ("docs/demos/pycon-2026/evidence/review-watch-run.json", "application/json", 256 * 1024),
    "repo-agent-run.json": ("docs/demos/pycon-2026/evidence/repo-agent-run.json", "application/json", 256 * 1024),
}
PRESENTATION_UI_ASSETS = {
    "/": ("docs/demos/pycon-2026/web/index.html", "text/html; charset=utf-8", MAX_UI_ASSET_BYTES),
    "/web/styles.css": ("docs/demos/pycon-2026/web/styles.css", "text/css; charset=utf-8", MAX_UI_ASSET_BYTES),
    "/web/app.js": ("docs/demos/pycon-2026/web/app.js", "text/javascript; charset=utf-8", MAX_UI_ASSET_BYTES),
    "/web/run-state.mjs": ("docs/demos/pycon-2026/web/run-state.mjs", "text/javascript; charset=utf-8",
                           MAX_UI_ASSET_BYTES),
    "/web/journey.js": ("docs/demos/pycon-2026/web/journey.js", "text/javascript; charset=utf-8",
                        MAX_UI_ASSET_BYTES),
    "/web/journey.css": ("docs/demos/pycon-2026/web/journey.css", "text/css; charset=utf-8", MAX_UI_ASSET_BYTES),
    "/web/journey-model.mjs": ("docs/demos/pycon-2026/web/journey-model.mjs", "text/javascript; charset=utf-8",
                               MAX_UI_ASSET_BYTES),
    "/web/house-model.mjs": ("docs/demos/pycon-2026/web/house-model.mjs", "text/javascript; charset=utf-8",
                             MAX_UI_ASSET_BYTES),
    "/web/house.js": ("docs/demos/pycon-2026/web/house.js", "text/javascript; charset=utf-8", MAX_UI_ASSET_BYTES),
    "/web/review-model.mjs": ("docs/demos/pycon-2026/web/review-model.mjs", "text/javascript; charset=utf-8",
                              MAX_UI_ASSET_BYTES),
    "/web/search-model.mjs": ("docs/demos/pycon-2026/web/search-model.mjs", "text/javascript; charset=utf-8",
                              MAX_UI_ASSET_BYTES),
    "/web/vendor/three.module.js": ("docs/demos/pycon-2026/web/vendor/three.module.js",
                                    "text/javascript; charset=utf-8", MAX_VENDOR_ASSET_BYTES),
    "/web/vendor/three.core.js": ("docs/demos/pycon-2026/web/vendor/three.core.js",
                                  "text/javascript; charset=utf-8", MAX_VENDOR_ASSET_BYTES),
}
# Fixed code excerpts shown next to the journey chapters. Each entry names a module-level function in a
# fixed module; "start"/"end" are optional anchors matched (as substrings) against the source of the
# function's statements, docstring excluded. The range runs from the first statement containing "start"
# (default: the first statement) through the first statement at or after it containing "end" (default:
# the last statement). With neither anchor the whole function is returned, decorators included.
# "nested": True also finds the function inside a class or another function (first match in the module).
# TypeScript entries ("language": "typescript") have no function: "start" and "end" are required line
# substrings; the range runs from the first line containing "start" through the first line at or after it
# containing "end" (skipping "end_skip" earlier matches), both inclusive.
JOURNEY_CODE_SPEC = (
    {"id": "fixture-identity", "title": "Identidad exacta del repositorio",
     "language": "python", "path": "python/pudu_agent/transformers_evidence.py", "function": "collect_evidence",
     "start": None, "end": "EXPECTED_TAG"},
    {"id": "python-files", "title": "Archivos Python en orden determinista",
     "language": "python", "path": "python/pudu_agent/transformers_evidence.py", "function": "_python_files",
     "start": None, "end": None},
    {"id": "ast-parse", "title": "Lectura con AST, sin ejecutar código",
     "language": "python", "path": "python/pudu_agent/transformers_evidence.py", "function": "_parse",
     "start": None, "end": None},
    {"id": "targeted-scan", "title": "Búsqueda dirigida de GenerationMixin y GenerationConfig",
     "language": "python", "path": "python/pudu_agent/transformers_evidence.py", "function": "collect_evidence",
     "start": "paths = {", "end": "GenerationConfig"},
    {"id": "inheritance-scan", "title": "Herencia de GenerationMixin en los modelos",
     "language": "python", "path": "python/pudu_agent/transformers_evidence.py", "function": "collect_evidence",
     "start": "src/transformers/models", "end": "src/transformers/models"},
    {"id": "context-measurement", "title": "Medición del contexto en bytes",
     "language": "python", "path": "python/pudu_agent/transformers_report.py", "function": "_context_measurement",
     "start": None, "end": None},
    {"id": "report-stages", "title": "Etapas del informe",
     "language": "python", "path": "python/pudu_agent/transformers_report.py", "function": "build_report",
     "start": None, "end": None},
    {"id": "repo-profile-complexity", "title": "Complejidad aproximada por función",
     "language": "python", "path": "python/pudu_agent/transformers_repo_profile.py", "function": "_function_complexity",
     "start": None, "end": None},
    {"id": "ollama-fixture-guard", "title": "Guarda de identidad antes del modelo local",
     "language": "python", "path": "python/pudu_agent/transformers_ollama_demo.py", "function": "_validate_fixture",
     "start": None, "end": None},
    {"id": "fit-formula", "title": "Fórmula de ajuste: memoria requerida, nota y velocidad estimada",
     "language": "typescript", "path": "src/compatibility/local.ts",
     "start": "export function estimateModelRamGb", "end": "const estimatedTokensPerSecond"},
    {"id": "llama-bench-invocation", "title": "Cómo se invoca llama-bench",
     "language": "typescript", "path": "src/benchmark/engine.ts",
     "start": 'const bench = await commandExists("llama-bench")', "end": "const subprocess = spawnTracked(bench, args"},
    {"id": "bench-presets", "title": "Perfiles de medición: quick, standard y stress",
     "language": "typescript", "path": "src/benchmark/presets.ts",
     "start": "export const PRESETS", "end": "stress:"},
    {"id": "score-weights", "title": "Pesos y umbrales de la puntuación",
     "language": "typescript", "path": "src/benchmark/score.ts",
     "start": "const dimensions: DimensionScore[] = [", "end": "weight: 10,", "end_skip": 1},
    {"id": "measured-origin", "title": "El origen «medido» es parte del esquema",
     "language": "typescript", "path": "src/storage/benchmarks.ts",
     "start": "score: z", "end": 'origin: z.enum(["measured"])'},
    {"id": "intent-router", "title": "Enrutador de intención de la búsqueda",
     "language": "python", "path": "python/pudu_agent/protocol.py", "function": "classify_intent",
     "start": None, "end": None},
    {"id": "rg-search", "title": "Búsqueda de texto con ripgrep en JSON",
     "language": "python", "path": "python/pudu_agent/search.py", "function": "run_rg",
     "start": None, "end": "subprocess.run"},
    {"id": "code-graph", "title": "El visitante AST que crea las aristas de llamadas",
     "language": "python", "path": "python/pudu_agent/graph.py", "function": "visit_Call", "nested": True,
     "start": None, "end": None},
    {"id": "gemma-probe-payload", "title": "Qué se envía al modelo local: imagen, tools y thinking",
     "language": "python", "path": "python/pudu_agent/gemma4_smoke.py", "function": "_payload",
     "start": None, "end": None},
    {"id": "gemma-tokens-per-second", "title": "Velocidad de generación a partir de los contadores de Ollama",
     "language": "python", "path": "python/pudu_agent/gemma4_smoke.py", "function": "tokens_per_second",
     "start": None, "end": None},
    {"id": "redaction-scrub", "title": "La redacción que se aplicaría en la frontera: rutas, blobs y usuarios",
     "language": "python", "path": "python/pudu_agent/gemma4_smoke.py", "function": "scrub",
     "start": None, "end": None},
    {"id": "cloud-tag-guard", "title": "Hoy el cliente rechaza las etiquetas de nube",
     "language": "python", "path": "python/pudu_agent/model_client.py", "function": "select_model", "nested": True,
     "start": None, "end": None},
    {"id": "house-policy-lock", "title": "Política: la puerta principal no se abre con la alarma ausente",
     "language": "python", "path": "python/pudu_agent/house.py", "function": "set_lock", "nested": True,
     "start": None, "end": None},
    {"id": "tool-call-validation", "title": "El registro valida cada llamada antes de ejecutarla",
     "language": "python", "path": "python/pudu_agent/tool_loop.py", "function": "validate", "nested": True,
     "start": None, "end": None},
    {"id": "json-enum-validation", "title": "Un JSON válido puede estar fuera del enum: el código lo comprueba",
     "language": "python", "path": "python/pudu_agent/json_task.py", "function": "_check_field",
     "start": None, "end": None},
    {"id": "classify-accuracy-confusion", "title": "Exactitud y matriz de confusión: un inválido cuenta como error",
     "language": "python", "path": "python/pudu_agent/classify_eval.py", "function": "summarize_predictions",
     "start": "first = [", "end": "per_class = []"},
    {"id": "review-ast-rules", "title": "Las reglas deterministas: el AST decide antes que el modelo",
     "language": "python", "path": "python/pudu_agent/review_watch.py", "function": "_call_finding",
     "start": None, "end": None},
    {"id": "review-cross-check", "title": "La verificación contra el diff la hace el código, no otro modelo",
     "language": "python", "path": "python/pudu_agent/review_watch.py", "function": "cross_check",
     "start": None, "end": None},
    {"id": "repo-read-lines", "title": "read_lines: la herramienta no puede salir del repositorio",
     "language": "python", "path": "python/pudu_agent/repo_agent.py", "function": "confine_path",
     "start": None, "end": None},
    {"id": "repo-citation-grader", "title": "El calificador comprueba cada cita: existe, y coincide o no",
     "language": "python", "path": "python/pudu_agent/repo_agent_eval.py", "function": "_grade_citation",
     "start": None, "end": None},
)


def _bounded_text(value, limit):
    text = "".join(character for character in str(value)[:8192] if character >= " " and character != "\x7f")
    text = SENSITIVE_PAIR_RE.sub(r"\1\2[REDACTED]", text)
    text = re.sub(r"(?i)\bBearer\s+[^\s,;]+", "Bearer [REDACTED]", text)
    text = POSIX_PATH_RE.sub("[local path]", text)
    text = WINDOWS_PATH_RE.sub("[local path]", text)
    text = re.sub(r"(?i)file://[^\s]+|https?://[^\s]+", "[URL]", text)
    return text[:limit]


def _safe_relative_reference(value):
    if not isinstance(value, str) or not value or len(value.encode("utf-8")) > 240:
        return False
    if value.startswith(("/", "\\")) or "\\" in value or re.match(r"(?i)^[a-z]:", value):
        return False
    if value.endswith("/") or any(part in {"", ".", ".."} for part in value.split("/")):
        return False
    return not any(ord(character) < 32 for character in value) and not re.match(r"(?i)^https?://", value)


def _project_untrusted(value):
    state = {"nodes": MAX_PROJECTED_NODES, "text": MAX_PROJECTED_TEXT}

    def project(item, depth=0):
        if state["nodes"] <= 0 or depth > 8:
            return "[TRUNCATED]"
        state["nodes"] -= 1
        if isinstance(item, str):
            safe = _bounded_text(item, min(2048, state["text"]))
            encoded = safe.encode("utf-8")
            if len(encoded) > state["text"]:
                safe = encoded[:state["text"]].decode("utf-8", "ignore")
                encoded = safe.encode("utf-8")
            state["text"] -= len(encoded)
            return safe
        if isinstance(item, dict):
            output = {}
            for key, child in islice(item.items(), 48):
                if not isinstance(key, str):
                    continue
                safe_key = _bounded_text(key, 64)
                if not safe_key or safe_key in output:
                    continue
                if safe_key == "evidence_refs" and isinstance(child, list):
                    output[safe_key] = [project(ref, depth + 1) for ref in child[:8] if _safe_relative_reference(ref)]
                elif SENSITIVE_KEY_RE.search(safe_key):
                    output[safe_key] = "[REDACTED]"
                else:
                    output[safe_key] = project(child, depth + 1)
            return output
        if isinstance(item, (list, tuple)):
            return [project(child, depth + 1) for child in item[:48]]
        if item is None or isinstance(item, (bool, int)):
            return item
        if isinstance(item, float) and math.isfinite(item):
            return item
        return None

    projected = project(value)
    encoded = json.dumps(projected, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_RESULT_BYTES:
        return {"error": "result exceeded projection limit"}
    return projected


def _read_confined_file(root, relative_path, max_bytes):
    if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY"):
        raise OSError("platform cannot safely enforce file confinement")
    parts = Path(relative_path).parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise ValueError("invalid fixed relative path")
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    root_fd = os.open(root, directory_flags)
    current_fd = root_fd
    try:
        for component in parts[:-1]:
            child_fd = os.open(component, directory_flags, dir_fd=current_fd)
            if current_fd != root_fd:
                os.close(current_fd)
            current_fd = child_fd
        file_fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=current_fd)
        try:
            info = os.fstat(file_fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > max_bytes:
                raise ValueError("file is not regular or exceeds its size limit")
            content = os.read(file_fd, max_bytes + 1)
            if len(content) > max_bytes:
                raise ValueError("file exceeds its size limit")
            return content
        finally:
            os.close(file_fd)
    finally:
        if current_fd != root_fd:
            os.close(current_fd)
        os.close(root_fd)


def _statement_text(lines, statement):
    return "\n".join(lines[statement.lineno - 1:statement.end_lineno])


def _resolve_text_anchors(spec, source):
    """Locate a TypeScript excerpt by line-substring anchors; the source is only read as text."""
    if not spec.get("start") or not spec.get("end"):
        raise ValueError(f"start and end anchors are required for snippet {spec['id']!r}")
    lines = source.split("\n")
    begin = next((index for index, line in enumerate(lines) if spec["start"] in line), None)
    if begin is None:
        raise ValueError(f"start anchor {spec['start']!r} not found for snippet {spec['id']!r}")
    ends = [index for index in range(begin, len(lines)) if spec["end"] in lines[index]]
    if len(ends) <= spec.get("end_skip", 0):
        raise ValueError(f"end anchor {spec['end']!r} not found for snippet {spec['id']!r}")
    first, last = begin + 1, ends[spec.get("end_skip", 0)] + 1
    return {"start_line": first, "end_line": last, "code": "\n".join(lines[first - 1:last])}


def _resolve_snippet(spec, source):
    """Locate one spec'd code excerpt in module source; never imports or executes the module."""
    if spec.get("language") == "typescript":
        return _resolve_text_anchors(spec, source)
    tree = ast.parse(source)
    function = next((node for node in (ast.walk(tree) if spec.get("nested") else tree.body)
                     if isinstance(node, ast.FunctionDef) and node.name == spec["function"]), None)
    if function is None:
        raise ValueError(f"function {spec['function']!r} not found for snippet {spec['id']!r}")
    lines = source.split("\n")
    if spec["start"] is None and spec["end"] is None:
        first = min([node.lineno for node in function.decorator_list] + [function.lineno])
        last = function.end_lineno
    else:
        body = function.body
        if isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
                and isinstance(body[0].value.value, str):
            body = body[1:]
        begin = next((index for index, node in enumerate(body)
                      if spec["start"] is None or spec["start"] in _statement_text(lines, node)), None)
        if begin is None:
            raise ValueError(f"start anchor {spec['start']!r} not found for snippet {spec['id']!r}")
        end = len(body) - 1 if spec["end"] is None else next(
            (index for index in range(begin, len(body)) if spec["end"] in _statement_text(lines, body[index])), None)
        if end is None:
            raise ValueError(f"end anchor {spec['end']!r} not found for snippet {spec['id']!r}")
        first, last = body[begin].lineno, body[end].end_lineno
    return {"start_line": first, "end_line": last, "code": "\n".join(lines[first - 1:last])}


def _journey_code_payload(root):
    sources = {}
    snippets = []
    for spec in JOURNEY_CODE_SPEC:
        if spec["path"] not in sources:
            sources[spec["path"]] = _read_confined_file(root, spec["path"], MAX_JOURNEY_SOURCE_BYTES).decode("utf-8")
        resolved = _resolve_snippet(spec, sources[spec["path"]])
        snippets.append({"id": spec["id"], "title": spec["title"], "path": spec["path"],
                         "language": spec["language"], "start_line": resolved["start_line"], "end_line": resolved["end_line"],
                         "code": resolved["code"]})
    payload = {"schema": "pudu.journey-code/v1", "snippets": snippets}
    if len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > MAX_JOURNEY_CODE_BYTES:
        raise ValueError("journey code payload exceeds its size limit")
    return payload


def _manifest_payload(root, manifest_id):
    if not MANIFEST_ID_RE.fullmatch(manifest_id):
        return None
    try:
        if str(uuid.UUID(manifest_id)) != manifest_id:
            return None
    except ValueError:
        return None
    try:
        raw = _read_confined_file(root, f".pudu-ai/pycon-demo/{manifest_id}.json", MAX_MANIFEST_BYTES)
        parsed = json.loads(raw.decode("utf-8"))
    except FileNotFoundError:
        return None
    if not isinstance(parsed, dict):
        raise ValueError("manifest must be a JSON object")
    return _project_untrusted(parsed)


def _model_records(models):
    records = []
    for model in models:
        if isinstance(model, ModelInfo) and model.tag and model.digest:
            records.append({"tag": _bounded_text(model.tag, 128), "digest": _bounded_text(model.digest, 160)})
    return sorted(records, key=lambda record: record["tag"])


class DemoService:
    """Coordinates one analysis run; all external behavior is injectable for tests."""

    def __init__(self, *, client_factory=OllamaClient, runner=run_demo, endpoint=DEFAULT_OLLAMA_URL,
                 fixture_exists=lambda: FIXTURE_ROOT.is_dir(), project_root=PROJECT_ROOT):
        self.endpoint = validate_endpoint(endpoint)
        self.client_factory = client_factory
        self.runner = runner
        self.fixture_exists = fixture_exists
        self.project_root = Path(project_root)
        self.lock = threading.RLock()
        self.runs = {}
        self.active_run = None

    def models(self):
        client = self.client_factory(self.endpoint, timeout=10)
        return _model_records(client.list_model_details())

    def preflight(self):
        try:
            models = self.models()
            available = bool(self.fixture_exists())
            return {"ready": available and bool(models), "fixture_available": available,
                    "fixture": dict(FIXTURE), "ollama_endpoint": self.endpoint,
                    "models_available": bool(models)}
        except Exception as error:
            return {"ready": False, "fixture_available": bool(self.fixture_exists()),
                    "fixture": dict(FIXTURE), "ollama_endpoint": self.endpoint,
                    "models_available": False, "error": "Preflight unavailable."}

    def start(self, tag, digest):
        if not isinstance(tag, str) or not isinstance(digest, str) or not tag or not digest:
            raise ValueError("an exact installed model tag and digest are required")
        with self.lock:
            if self.active_run is not None:
                raise RuntimeError("another analysis run is active")
            available = self.models()
            if {"tag": tag, "digest": digest} not in available:
                raise ValueError("selected model identity is not currently installed")
            run_id = uuid.uuid4().hex
            record = {"run_id": run_id, "status": "queued", "events": deque(maxlen=MAX_EVENTS),
                      "result": None, "error": None, "manifest_id": None,
                      "created_at": datetime.now(timezone.utc).isoformat()}
            self.runs[run_id] = record
            while len(self.runs) > MAX_RUNS:
                oldest = next(iter(self.runs))
                if oldest == self.active_run:
                    break
                del self.runs[oldest]
            self.active_run = run_id
            self._event(record, "queued", "Run accepted")
        thread = threading.Thread(target=self._execute, args=(record, tag, digest), daemon=True)
        thread.start()
        return {"run_id": run_id, "status": "queued"}

    def _event(self, record, stage, message):
        record["events"].append({"stage": _bounded_text(stage, 48), "message": _bounded_text(message, MAX_EVENT_TEXT),
                                 "timestamp": datetime.now(timezone.utc).isoformat()})

    def _execute(self, record, tag, digest):
        with self.lock:
            record["status"] = "running"
            self._event(record, "running", "Analysis started")

        def progress(stage, message):
            with self.lock:
                self._event(record, stage, message)

        try:
            from types import SimpleNamespace
            args = SimpleNamespace(repository=FIXTURE_ROOT, ollama_url=self.endpoint,
                                   ollama_timeout_seconds=120, model=tag, interactive=False)
            response, manifest_path = self.runner(args, progress_callback=progress, expected_model_digest=digest)
            safe_response = _project_untrusted(response)
            manifest_name = Path(manifest_path).name
            manifest_id = manifest_name[:-5] if manifest_name.endswith(".json") else ""
            if not MANIFEST_ID_RE.fullmatch(manifest_id):
                manifest_id = None
            with self.lock:
                record["result"] = safe_response
                record["manifest_id"] = manifest_id
                record["status"] = "completed"
                self._event(record, "completed", "Analysis completed; factual correctness is unverified")
        except Exception:
            message = "Analysis failed."
            with self.lock:
                record["status"] = "failed"
                record["error"] = message
                self._event(record, "failed", message)
        finally:
            with self.lock:
                if self.active_run == record["run_id"]:
                    self.active_run = None

    def get_run(self, run_id):
        if not RUN_ID_RE.fullmatch(run_id):
            return None
        with self.lock:
            record = self.runs.get(run_id)
            if record is None:
                return None
            return {key: record[key] for key in ("run_id", "status", "result", "error", "manifest_id", "created_at")}

    def get_events(self, run_id):
        if not RUN_ID_RE.fullmatch(run_id):
            return None
        with self.lock:
            record = self.runs.get(run_id)
            return None if record is None else list(record["events"])


def _scrub_tree(value, limit=MAX_HOUSE_TEXT):
    """Bound and scrub every string in a JSON-like tree (paths, URLs, secrets); keys and numbers are kept."""
    if isinstance(value, str):
        return _bounded_text(value, limit)
    if isinstance(value, dict):
        return {str(key): _scrub_tree(child, limit) for key, child in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub_tree(child, limit) for child in value]
    return value


def _house_transport(endpoint):
    return ChatTransport(endpoint, num_ctx=HOUSE_NUM_CTX, seed=house_sim.DEFAULT_SEED, temperature=0, keep_alive="5m",
                         timeout=300)


class HouseService:
    """Coordinates one simulated-house run at a time; all external behavior is injectable for tests."""

    def __init__(self, *, client_factory=OllamaClient, transport_factory=_house_transport,
                 runner=house_sim.run_house_scenario, endpoint=DEFAULT_OLLAMA_URL):
        self.endpoint = validate_endpoint(endpoint)
        self.client_factory = client_factory
        self.transport_factory = transport_factory
        self.runner = runner
        self.lock = threading.RLock()
        self.runs = {}
        self.active_run = None

    def models(self):
        return _model_records(self.client_factory(self.endpoint, timeout=10).list_model_details())

    @staticmethod
    def _validated_request(tag, digest, scenario, prompt):
        validate_model(tag)
        if digest is not None and (not isinstance(digest, str) or not digest):
            raise ValueError("digest must be a non-empty string when provided")
        if (scenario is None) == (prompt is None):
            raise ValueError("provide exactly one of scenario or prompt")
        if scenario is not None:
            if not isinstance(scenario, str) or scenario not in house_sim.SCENARIO_BY_ID:
                raise ValueError("unknown scenario")
            return None
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > house_sim.MAX_PROMPT_CHARS:
            raise ValueError(f"prompt must be non-empty text of at most {house_sim.MAX_PROMPT_CHARS} characters")
        return prompt

    def start(self, tag, digest, scenario, prompt):
        prompt = self._validated_request(tag, digest, scenario, prompt)
        with self.lock:
            if self.active_run is not None:
                raise RuntimeError("another house run is active")
            try:
                models = self.models()
            except OllamaError as error:
                raise ConnectionError("model inventory is unavailable") from error
            installed = next((item for item in models if item["tag"] == tag), None)
            if installed is None or (digest is not None and installed["digest"] != digest):
                raise ValueError("selected model identity is not currently installed")
            run_id = uuid.uuid4().hex
            if scenario is not None:
                chosen = house_sim.SCENARIO_BY_ID[scenario]
                state = house_sim.scenario_state(chosen)
                info = {"id": chosen.id, "title": chosen.title, "description": chosen.description,
                        "prompt": chosen.prompt, "custom": False}
            else:
                state = house_sim.HouseState()
                info = {"id": "custom", "title": "Pedido libre", "description": "Pedido libre sin comprobaciones.",
                        "prompt": _bounded_text(prompt, house_sim.MAX_PROMPT_CHARS), "custom": True}
            record = {"run_id": run_id, "status": "queued", "scenario": info, "model": tag,
                      "events": deque(maxlen=MAX_HOUSE_EVENTS), "last_seq": 0, "house": state,
                      "state_before": state.snapshot(), "result": None, "error": None,
                      "created_at": datetime.now(timezone.utc).isoformat()}
            self.runs[run_id] = record
            while len(self.runs) > MAX_RUNS:
                oldest = next(iter(self.runs))
                if oldest == self.active_run:
                    break
                del self.runs[oldest]
            self.active_run = run_id
        thread = threading.Thread(target=self._execute, args=(record, tag, scenario, prompt), daemon=True)
        thread.start()
        return {"run_id": run_id, "status": "queued"}

    def _execute(self, record, tag, scenario, prompt):
        with self.lock:
            record["status"] = "running"

        def observe(event):
            safe = _scrub_tree(event)
            with self.lock:
                record["events"].append(safe)
                record["last_seq"] = max(record["last_seq"], safe.get("seq", 0))

        status, error, result = "failed", HOUSE_ERROR, None
        try:
            outcome = self.runner(self.transport_factory(self.endpoint), tag, scenario_id=scenario,
                                  custom_prompt=prompt, on_event=observe, state=record["house"])
            result = _scrub_tree({key: outcome.get(key) for key in ("status", "final_text", "checks", "totals")})
            if outcome.get("status") == "error":
                error = "Model request failed."
            else:
                status, error = "completed", None
        except Exception:
            result = None
        with self.lock:
            record["result"], record["error"], record["status"] = result, error, status
            if self.active_run == record["run_id"]:
                self.active_run = None

    def get_run(self, run_id, after=0):
        if not isinstance(run_id, str) or not RUN_ID_RE.fullmatch(run_id):
            return None
        with self.lock:
            record = self.runs.get(run_id)
            if record is None:
                return None
            result = record["result"] or {}
            return {"run_id": run_id, "status": record["status"], "created_at": record["created_at"],
                    "scenario": record["scenario"], "model": record["model"],
                    "label": house_sim.LABEL, "state_before": record["state_before"],
                    "state": record["house"].snapshot(), "event_count": record["last_seq"],
                    "events": [event for event in record["events"] if event.get("seq", 0) > after],
                    "loop_status": result.get("status"), "final_text": result.get("final_text"),
                    "checks": result.get("checks"), "totals": result.get("totals"), "error": record["error"]}


def create_server(service=None, host="127.0.0.1", port=0, house=None):
    if host != "127.0.0.1":
        raise ValueError("web server must bind the literal IPv4 loopback address 127.0.0.1")
    service = service or DemoService()
    house_service = house or HouseService(endpoint=getattr(service, "endpoint", DEFAULT_OLLAMA_URL))

    class Handler(BaseHTTPRequestHandler):
        server_version = "PuduPyCon/1"
        sys_version = ""

        def log_message(self, format, *args):
            return

        def _json(self, status, value):
            raw = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            self._bytes(status, raw, "application/json; charset=utf-8")

        def end_headers(self):
            self.send_header("Content-Security-Policy", CONTENT_SECURITY_POLICY)
            self.send_header("Referrer-Policy", "no-referrer")
            super().end_headers()

        def _bytes(self, status, raw, content_type):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(raw)

        def _same_origin_mutation(self):
            expected_host = f"127.0.0.1:{self.server.server_port}"
            if self.headers.get("Host", "").lower() != expected_host:
                self._json(403, {"error": "invalid host"})
                return False
            origin = self.headers.get("Origin")
            if origin and origin.lower() != "http://" + expected_host:
                self._json(403, {"error": "invalid origin"})
                return False
            return True

        def _body(self):
            raw_length = self.headers.get("Content-Length")
            if raw_length is None or not raw_length.isdecimal():
                raise ValueError("content length is required")
            length = int(raw_length)
            if length > MAX_BODY_BYTES:
                raise OverflowError("request body exceeds size limit")
            raw = self.rfile.read(length)
            value = json.loads(raw.decode("utf-8"))
            if not isinstance(value, dict):
                raise ValueError("request must be a JSON object")
            return value

        def do_GET(self):
            if self.path in PRESENTATION_UI_ASSETS:
                relative_path, content_type, max_bytes = PRESENTATION_UI_ASSETS[self.path]
                try:
                    raw = _read_confined_file(service.project_root, relative_path, max_bytes)
                except (OSError, ValueError):
                    raw = None
                if raw is None:
                    self._json(404, {"error": "presentation interface asset not found"})
                else:
                    self._bytes(200, raw, content_type)
                return
            if self.path == "/api/journey/code":
                try:
                    self._json(200, _journey_code_payload(service.project_root))
                except (OSError, ValueError, UnicodeError, SyntaxError):
                    self._json(503, {"error": "journey code is unavailable"})
                return
            if self.path == "/api/preflight":
                self._json(200, service.preflight())
                return
            if self.path == "/api/models":
                try:
                    self._json(200, {"models": service.models()})
                except Exception:
                    self._json(503, {"error": "installed model inventory is unavailable"})
                return
            manifest_match = re.fullmatch(r"/api/manifests/([0-9a-f-]{36})", self.path)
            if manifest_match:
                try:
                    manifest = _manifest_payload(service.project_root, manifest_match.group(1))
                except (OSError, ValueError, UnicodeError, json.JSONDecodeError):
                    manifest = None
                if manifest is None:
                    self._json(404, {"error": "manifest not found"})
                else:
                    self._json(200, manifest)
                return
            asset_name = self.path.removeprefix("/api/presentation/")
            if self.path.startswith("/api/presentation/") and asset_name in PRESENTATION_ASSETS:
                relative_path, content_type, max_bytes = PRESENTATION_ASSETS[asset_name]
                try:
                    raw = _read_confined_file(service.project_root, relative_path, max_bytes)
                except (OSError, ValueError):
                    raw = None
                if raw is None:
                    self._json(404, {"error": "presentation asset not found"})
                else:
                    self._bytes(200, raw, content_type)
                return
            if self.path == "/api/house":
                self._json(200, house_sim.catalog())
                return
            house_match = re.fullmatch(r"/api/house/runs/([0-9a-f]{32})(?:\?after=(\d{1,6}))?", self.path)
            if house_match:
                value = house_service.get_run(house_match.group(1), int(house_match.group(2) or 0))
                if value is None:
                    self._json(404, {"error": "run not found"})
                else:
                    self._json(200, value)
                return
            match = re.fullmatch(r"/api/runs/([0-9a-f]{32})(/events)?", self.path)
            if match:
                value = service.get_events(match.group(1)) if match.group(2) else service.get_run(match.group(1))
                if value is None:
                    self._json(404, {"error": "run not found"})
                else:
                    self._json(200, {"events": value} if match.group(2) else value)
                return
            self._json(404, {"error": "not found"})

        def do_POST(self):
            if self.path not in ("/api/runs", "/api/house/runs"):
                self._json(404, {"error": "not found"})
                return
            if not self._same_origin_mutation():
                return
            try:
                value = self._body()
                if self.path == "/api/house/runs":
                    if "model" not in value or not set(value) <= HOUSE_REQUEST_KEYS:
                        raise ValueError("request must contain model and one of scenario or prompt")
                    self._json(202, house_service.start(value["model"], value.get("digest"), value.get("scenario"),
                                                        value.get("prompt")))
                    return
                if set(value) != {"model", "digest"}:
                    raise ValueError("request must contain only model and digest")
                self._json(202, service.start(value["model"], value["digest"]))
            except OverflowError as error:
                self._json(413, {"error": str(error)})
            except json.JSONDecodeError:
                self._json(400, {"error": "request body must be valid JSON"})
            except (UnicodeError, ValueError) as error:
                self._json(400, {"error": _bounded_text(error, MAX_ERROR_TEXT)})
            except RuntimeError as error:
                self._json(409, {"error": _bounded_text(error, MAX_ERROR_TEXT)})
            except Exception:
                self._json(503, {"error": "model inventory is unavailable"})

    class LoopbackServer(ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = False

    return LoopbackServer((host, port), Handler)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Serve the local PyCon Transformers demo API on loopback.")
    parser.add_argument("--host", default="127.0.0.1", help="literal loopback bind address (default: %(default)s)")
    parser.add_argument("--port", type=int, default=8765, help="local HTTP port (default: %(default)s)")
    parser.add_argument("--ollama-url", default=DEFAULT_OLLAMA_URL,
                        help="literal loopback Ollama endpoint (default: %(default)s)")
    args = parser.parse_args(argv)
    endpoint = validate_endpoint(args.ollama_url)
    service = DemoService(endpoint=endpoint)
    server = create_server(service=service, host=args.host, port=args.port)
    try:
        print(f"PyCon demo API listening at http://127.0.0.1:{server.server_port}")
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
