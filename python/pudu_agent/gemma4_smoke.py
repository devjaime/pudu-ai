"""Reproducible Gemma 4 smoke evidence for the PyCon talk chapters.

Runs four fixed probes (text, vision, tools, thinking) against a loopback-only Ollama and writes one redacted,
deterministic JSON document. It is a single smoke run, not a benchmark. The thinking text is never stored,
only its character count. Standard library only.
"""

import argparse
import base64
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import struct
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request

from pudu_agent.model_client import MAX_RESPONSE_BYTES, OllamaError, _is_cloud_tag, urlopen, validate_endpoint
from pudu_agent.talk_snapshot import BLOB_RE, PATH_RE, find_forbidden
from pudu_agent.transformers_repo_profile import write_profile as write_canonical_json

SMOKE_SCHEMA = "pudu.gemma4-smoke/v1"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_DIR = PROJECT_ROOT / "docs/demos/pycon-2026/evidence"
DEFAULT_OUTPUT = EVIDENCE_DIR / "gemma4-e4b-smoke.json"
DEFAULT_IMAGE = EVIDENCE_DIR / "gemma4-vision-input.png"
DEFAULT_URL = "http://127.0.0.1:11435"
DEFAULT_MODEL = "gemma4:e4b"
DEFAULT_MACHINE = "Mac mini M4 16 GB"
REQUEST_TIMEOUT = 600.0
MAX_ANSWER_CHARS = 1200
MAX_IMAGE_BYTES = 1024 * 1024
TAG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
LABELS = {
    "measurement": "Numbers come from a single smoke run on one machine, not a llama-bench benchmark.",
    "audio": "Audio is declared by capabilities but not exercised in this run.",
}
SEARCH_CODE_TOOL = {
    "type": "function",
    "function": {
        "name": "search_code",
        "description": "Search a repository for a regular expression and return matching file locations.",
        "parameters": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Regular expression to search for."},
                "path": {"type": "string", "description": "Repository-relative directory to search in."},
            },
            "required": ["pattern", "path"],
        },
    },
}
# Fixed probe order and content: the prompts are part of the evidence.
PROBES = (
    ("text", "En dos frases: qué es un AST en Python?", False, False, False),
    ("vision", "Describe en 3 viñetas qué muestra esta captura de pantalla.", False, True, False),
    ("tools", "Encuentra dónde se define la función generate en src/transformers/generation.", False, False, True),
    ("thinking", "Un PR cambia la firma de GenerationMixin.generate. Nombra 2 riesgos, una línea cada uno.",
     True, False, False),
)


def validate_model(tag):
    """Accept only a plain local model tag; cloud tags are never allowed."""
    if not isinstance(tag, str) or not TAG_RE.match(tag) or _is_cloud_tag(tag):
        raise ValueError("model must be a plain local Ollama tag (cloud tags are not supported)")
    return tag


class Transport:
    """Loopback-only JSON transport: GET without a payload, POST with one. No proxies, no redirects."""

    def __init__(self, endpoint, timeout=REQUEST_TIMEOUT):
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self.endpoint = validate_endpoint(endpoint)
        self.timeout = timeout

    def __call__(self, path, payload=None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = Request(self.endpoint + path, data=data, headers={"Content-Type": "application/json"},
                          method="POST" if data is not None else "GET")
        try:
            with urlopen(request, timeout=self.timeout) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise OllamaError("Ollama response exceeded the size limit")
            parsed = json.loads(raw.decode("utf-8"))
        except OllamaError:
            raise
        except (HTTPError, URLError, OSError, TimeoutError, UnicodeError, json.JSONDecodeError) as exc:
            raise OllamaError(f"Ollama request failed: {exc}") from exc
        if not isinstance(parsed, dict):
            raise OllamaError("Ollama response must be a JSON object")
        return parsed


def build_transport(endpoint, timeout=REQUEST_TIMEOUT):
    return Transport(endpoint, timeout)


def utc_today():
    return datetime.now(timezone.utc).date().isoformat()


def png_dimensions(raw):
    """Return (width, height) from the PNG IHDR chunk, rejecting anything that is not a PNG."""
    if raw[:8] != PNG_SIGNATURE or raw[12:16] != b"IHDR" or len(raw) < 24:
        raise ValueError("vision input must be a PNG image")
    return struct.unpack(">II", raw[16:24])


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def tokens_per_second(reply):
    """Generation rate from Ollama counters (eval_count / eval_duration in nanoseconds), or None."""
    count, duration = _number(reply.get("eval_count")), _number(reply.get("eval_duration"))
    if not count or not duration or count < 0 or duration <= 0:
        return None
    return round(count / (duration / 1e9), 1)


def _seconds(nanoseconds):
    value = _number(nanoseconds)
    return round(value / 1e9, 1) if value is not None and value >= 0 else None


def scrub(value, extra_terms=()):
    """Scrub local paths, blob digests and user names from every string; keys are kept as they are."""
    if isinstance(value, dict):
        return {key: scrub(child, extra_terms) for key, child in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrub(child, extra_terms) for child in value]
    if isinstance(value, str):
        text = BLOB_RE.sub("[blob]", PATH_RE.sub("[path]", value))
        for term in extra_terms:
            if len(term) >= 3:
                text = re.sub(rf"\b{re.escape(term)}\b", "[user]", text)
        return text
    return value


def _payload(model, prompt, think, image_b64, with_tools):
    message = {"role": "user", "content": prompt}
    if image_b64 is not None:
        message["images"] = [image_b64]
    payload = {"model": model, "messages": [message], "stream": False, "think": think}
    if with_tools:
        payload["tools"] = [SEARCH_CODE_TOOL]
    return payload


def _tool_calls(message):
    calls = []
    for call in message.get("tool_calls") or []:
        function = call.get("function") if isinstance(call, dict) else None
        if isinstance(function, dict):
            calls.append({"name": function.get("name"), "arguments": function.get("arguments") or {}})
    return calls


def _probe(transport, clock, model, spec, image_b64):
    name, prompt, think, uses_image, uses_tools = spec
    payload = _payload(model, prompt, think, image_b64 if uses_image else None, uses_tools)
    started = clock()
    reply = transport("/api/chat", payload)
    wall = clock() - started
    message = reply.get("message") if isinstance(reply.get("message"), dict) else {}
    answer = message.get("content") if isinstance(message.get("content"), str) else ""
    thinking = message.get("thinking") if isinstance(message.get("thinking"), str) else ""
    record = {
        "prompt": prompt,
        "think": think,
        "answer": answer[:MAX_ANSWER_CHARS],
        "answer_truncated": len(answer) > MAX_ANSWER_CHARS,
        "eval_count": _number(reply.get("eval_count")),
        "tokens_per_second": tokens_per_second(reply),
        "load_seconds": _seconds(reply.get("load_duration")),
        "wall_seconds": round(wall, 1),
        "thinking_chars": len(thinking),
    }
    if uses_tools:
        record["tool_calls"] = _tool_calls(message)
    return name, record


def _context_length(model_info):
    architecture = model_info.get("general.architecture")
    keys = [f"{architecture}.context_length"] if isinstance(architecture, str) else []
    keys += sorted(key for key in model_info if key.endswith(".context_length"))
    return next((model_info[key] for key in keys if _number(model_info.get(key)) is not None), None)


def _model_metadata(tag, show):
    details = show.get("details") if isinstance(show.get("details"), dict) else {}
    info = show.get("model_info") if isinstance(show.get("model_info"), dict) else {}
    capabilities = show.get("capabilities") if isinstance(show.get("capabilities"), list) else []
    return {
        "tag": tag,
        "architecture": info.get("general.architecture") or details.get("family"),
        "parameter_size": details.get("parameter_size"),
        "quantization": details.get("quantization_level"),
        "context_length": _context_length(info),
        "capabilities": [item for item in capabilities if isinstance(item, str)],
    }


def collect_smoke(transport, model, image_bytes, image_name, machine=DEFAULT_MACHINE, today=utc_today,
                  clock=time.monotonic, user_name=None):
    """Run the four probes through transport and return the redacted smoke document."""
    validate_model(model)
    width, height = png_dimensions(image_bytes)
    image_b64 = base64.b64encode(image_bytes).decode("ascii")
    version = transport("/api/version").get("version")
    metadata = _model_metadata(model, transport("/api/show", {"model": model}))
    probes = dict(_probe(transport, clock, model, spec, image_b64) for spec in PROBES)
    smoke = {
        "schema": SMOKE_SCHEMA,
        "captured": today(),
        "machine": machine,
        "ollama_version": version,
        "model": metadata,
        "image": {"file": image_name, "bytes": len(image_bytes), "width": width, "height": height},
        "probes": probes,
        "labels": dict(LABELS),
    }
    return scrub(smoke, (user_name if user_name is not None else Path.home().name,))


def write_smoke(smoke, path):
    """Write canonical JSON atomically, refusing any content that still holds a local path or blob name."""
    leak = find_forbidden(json.dumps(smoke, ensure_ascii=False))
    if leak:
        raise ValueError(f"smoke evidence still contains a forbidden fragment: {leak}")
    return write_canonical_json(smoke, path)


def build_parser():
    parser = argparse.ArgumentParser(description="Capture reproducible Gemma 4 smoke evidence from a loopback Ollama.")
    parser.add_argument("--ollama-url", default=DEFAULT_URL, help="Loopback Ollama URL (default: %(default)s)")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Local model tag (default: %(default)s)")
    parser.add_argument("--image", type=Path, default=DEFAULT_IMAGE, help="PNG for the vision probe (default: %(default)s)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT, help="Output JSON path (default: %(default)s)")
    parser.add_argument("--machine", default=DEFAULT_MACHINE, help="Machine label (default: %(default)s)")
    return parser


def parse_args(argv=None):
    return build_parser().parse_args(argv)


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        transport = build_transport(args.ollama_url)
        validate_model(args.model)
        with args.image.open("rb") as stream:
            image_bytes = stream.read(MAX_IMAGE_BYTES + 1)
        if len(image_bytes) > MAX_IMAGE_BYTES:
            raise ValueError("vision image exceeds the size limit")
        smoke = collect_smoke(transport, args.model, image_bytes, args.image.name, machine=args.machine)
        print(f"Wrote {write_smoke(smoke, args.out)}")
    except (OSError, ValueError, OllamaError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
