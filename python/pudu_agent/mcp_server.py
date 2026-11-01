from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, BinaryIO

from pudu_agent import repo_agent
from pudu_agent.graph import build_graph
from pudu_agent.search import handle_search

PROTOCOL = "2024-11-05"

# When set, every repo_agent tool is confined to this directory and the model cannot choose another one.
ENV_REPO = "PUDU_MCP_REPO"

# MCP name -> repo_agent tool name. They run through the same ToolRegistry as the model-driven search (UC-006), so the
# schema validation, the result bounds and the read_lines confinement are shared, not copied.
REPO_TOOLS = {
    "pudu_find_symbol": ("find_symbol", "Find where a class, function or method is defined (AST). Returns repository-relative path, start and end line. Bounded to 15 items."),
    "pudu_who_imports": ("who_imports", "List the files that import a module, for example generation.utils (AST, resolves relative imports). Returns path and line. Bounded to 15 items."),
    "pudu_who_calls": ("who_calls", "List the call sites of a function or method by its last name (AST). Returns path, line and the enclosing function. Bounded to 15 items."),
    "pudu_read_lines": ("read_lines", "Read a line range (at most start + 60) of a text file inside the repository. Rejects '..', absolute paths, .git and symlinks that leave the repository."),
}

_CACHE: dict[str, Any] = {}


def reset_cache() -> None:
    _CACHE.clear()


def _read(stream: BinaryIO | None = None) -> dict[str, Any] | None:
    stream = stream or sys.stdin.buffer
    headers: dict[str, str] = {}
    while True:
        line = stream.readline()
        if not line:
            return None
        if line in (b"\r\n", b"\n"):
            break
        decoded = line.decode("utf-8", errors="replace")
        if ":" not in decoded:
            continue
        key, value = decoded.split(":", 1)
        headers[key.strip().lower()] = value.strip()
    length = int(headers.get("content-length") or "0")
    if length <= 0:
        return None
    body = stream.read(length)
    return json.loads(body.decode("utf-8"))


def _write(payload: dict[str, Any], stream: BinaryIO | None = None) -> None:
    stream = stream or sys.stdout.buffer
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    stream.write(f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii"))
    stream.write(raw)
    stream.flush()


def _result(req_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _error(req_id: Any, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": message}}


def _locked_root() -> str | None:
    return os.environ.get(ENV_REPO) or None


def _repo_tool_schema(tool_name: str) -> dict[str, Any]:
    for item in repo_agent.build_registry(Path(".")).schemas():
        if item["function"]["name"] == tool_name:
            schema = json.loads(json.dumps(item["function"]["parameters"]))
            break
    else:
        raise KeyError(tool_name)
    if not _locked_root():
        schema["properties"] = {"repo": {"type": "string", "description": "Repository root directory."}, **schema["properties"]}
    return schema


def _repo_registry(args: dict[str, Any]) -> Any:
    locked = _locked_root()
    raw = locked if locked else str(args.get("repo") or ".")
    root = Path(raw).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("repository root is not a directory")
    key = str(root)
    if key not in _CACHE:
        _CACHE[key] = repo_agent.build_registry(root)
    return _CACHE[key]


def _call_repo_tool(name: str, args: dict[str, Any]) -> tuple[str, bool]:
    """Run one repo_agent tool. Returns (json text, is_error); errors are tool results the model can read."""
    inner = REPO_TOOLS[name][0]
    arguments = {key: value for key, value in args.items() if key != "repo"} if _locked_root() else dict(args)
    try:
        registry = _repo_registry(arguments)
    except ValueError as exc:
        return json.dumps({"kind": "bad_repository", "message": str(exc)}), True
    arguments.pop("repo", None)
    outcome = registry.dispatch(inner, arguments)
    if outcome["ok"]:
        return json.dumps(outcome["result"], ensure_ascii=False), False
    return json.dumps(outcome["error"], ensure_ascii=False), True


def _tools() -> list[dict[str, Any]]:
    repo_tools = [
        {"name": name, "description": description, "inputSchema": _repo_tool_schema(inner)}
        for name, (inner, description) in REPO_TOOLS.items()
    ]
    return [
        {
            "name": "pudu_repo_search",
            "description": "Deterministic repo search via rg/ast-grep/graph. No LLM. Never invents hits.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "repo": {"type": "string"},
                    "query": {"type": "string"},
                    "intent": {"type": "string"},
                    "limit": {"type": "integer"},
                },
            },
        },
        {
            "name": "pudu_repo_graph",
            "description": "Build a Python AST implementation graph. Edges are EXTRACTED or RESOLVED.",
            "inputSchema": {
                "type": "object",
                "properties": {"repo": {"type": "string"}},
            },
        },
        *repo_tools,
    ]


def _call(name: str, args: dict[str, Any]) -> str:
    repo = _locked_root() or args.get("repo") or "."
    if name == "pudu_repo_search":
        result = handle_search(
            {
                "op": "search",
                "repo": repo,
                "query": args.get("query"),
                "intent": args.get("intent"),
                "limit": args.get("limit") or 50,
            }
        )
        return json.dumps(result, ensure_ascii=False)
    if name == "pudu_repo_graph":
        graph = build_graph(Path(str(repo)).expanduser().resolve(), persist=True)
        slim = {
            "ok": graph.get("ok"),
            "repo": graph.get("repo"),
            "backend": graph.get("backend"),
            "metrics": graph.get("metrics"),
            "effort": graph.get("effort"),
            "writtenTo": graph.get("writtenTo"),
            "nodeCount": len(graph.get("nodes") or []),
            "edgeCount": len(graph.get("edges") or []),
        }
        return json.dumps(slim, ensure_ascii=False)
    raise ValueError(f"unknown tool: {name}")


def serve(stdin: BinaryIO | None = None, stdout: BinaryIO | None = None) -> int:
    """Answer framed JSON-RPC requests from `stdin` until it closes; `stdout` receives the framed responses."""

    def send(payload: dict[str, Any]) -> None:
        _write(payload, stdout)

    while True:
        req = _read(stdin)
        if req is None:
            return 0
        method = req.get("method")
        req_id = req.get("id")
        if method == "initialize":
            send(
                _result(
                    req_id,
                    {
                        "protocolVersion": PROTOCOL,
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "pudu-ai", "version": "0.2.23"},
                    },
                )
            )
            continue
        if method == "notifications/initialized" or method == "initialized":
            continue
        if method == "tools/list":
            send(_result(req_id, {"tools": _tools()}))
            continue
        if method == "tools/call":
            params = req.get("params") or {}
            name = params.get("name")
            arguments = params.get("arguments") or {}
            arguments = arguments if isinstance(arguments, dict) else {}
            try:
                if name in REPO_TOOLS:
                    text, is_error = _call_repo_tool(str(name), arguments)
                    send(_result(req_id, {"content": [{"type": "text", "text": text}], **({"isError": True} if is_error else {})}))
                else:
                    send(_result(req_id, {"content": [{"type": "text", "text": _call(str(name), arguments)}]}))
            except Exception as exc:
                send(_error(req_id, str(exc)))
            continue
        if req_id is not None:
            send(_error(req_id, f"unknown method: {method}"))


def main() -> int:
    return serve()
