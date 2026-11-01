"""Deterministic-boundary tool-call loop for a local, loopback-only Ollama.

The model proposes tool calls; this code validates every call against an allowlisted registry, executes only
valid ones, and feeds each result (or validation error) back to the model. Model output is never evaluated:
it is parsed as JSON data and checked against a small JSON-schema subset. Events and results carry bounded,
scrubbed text, and the thinking text is never stored (only its character count). Standard library only.
"""

from dataclasses import dataclass
import copy
import json
import math
import re
import time
from typing import Any, Callable

from pudu_agent.gemma4_smoke import Transport, _number, scrub, tokens_per_second, validate_model
from pudu_agent.model_client import OllamaError, validate_endpoint

DEFAULT_NUM_CTX = 4096
REQUEST_TIMEOUT = 300.0
DEFAULT_MAX_STRING = 1000
MAX_TEXT_CHARS = 1000
MAX_EVENT_CHARS = 2000
MAX_TOOL_RESULT_CHARS = 8000
MAX_LIST_ITEMS = 50
MAX_ERROR_CHARS = 300
TOOL_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
KEEP_ALIVE_RE = re.compile(r"^-?\d+(?:ms|s|m|h)?$")
PROPERTY_TYPES = ("string", "integer", "number", "boolean")
PROPERTY_KEYS = {"type", "description", "enum", "minimum", "maximum", "maxLength"}
EMPTY_OBJECT = {"type": "object", "properties": {}, "required": []}


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


TYPE_CHECKS = {
    "string": lambda value: isinstance(value, str),
    "integer": _is_int,
    "number": _is_number,
    "boolean": lambda value: isinstance(value, bool),
}


def _check_parameters(parameters):
    """Validate the JSON-schema subset a Tool may declare, failing loudly instead of silently not enforcing."""
    if not isinstance(parameters, dict) or parameters.get("type") != "object":
        raise ValueError("parameters must be an object schema")
    properties = parameters.get("properties", {})
    required = parameters.get("required", [])
    if not isinstance(properties, dict):
        raise ValueError("parameters.properties must be an object")
    if not isinstance(required, list) or any(item not in properties for item in required):
        raise ValueError("parameters.required must list declared properties")
    for name, spec in properties.items():
        if not isinstance(name, str) or not isinstance(spec, dict):
            raise ValueError("each property must be an object schema")
        if set(spec) - PROPERTY_KEYS:
            raise ValueError(f"property {name!r} uses an unsupported schema keyword")
        kind = spec.get("type")
        if kind not in PROPERTY_TYPES:
            raise ValueError(f"property {name!r} must have a type of {', '.join(PROPERTY_TYPES)}")
        if ("minimum" in spec or "maximum" in spec) and kind not in ("integer", "number"):
            raise ValueError(f"property {name!r}: minimum/maximum apply to numbers only")
        if "maxLength" in spec and (kind != "string" or not _is_int(spec["maxLength"]) or spec["maxLength"] < 0):
            raise ValueError(f"property {name!r}: maxLength applies to strings and must be a non-negative integer")
        for bound in ("minimum", "maximum"):
            if bound in spec and not _is_number(spec[bound]):
                raise ValueError(f"property {name!r}: {bound} must be a number")
        if "enum" in spec:
            values = spec["enum"]
            if not isinstance(values, list) or not values or not all(TYPE_CHECKS[kind](item) for item in values):
                raise ValueError(f"property {name!r}: enum must be a non-empty list of {kind} values")


@dataclass(frozen=True)
class Tool:
    """One allowlisted tool: a name, a JSON-schema subset for its arguments, and a handler returning a dict."""

    name: str
    description: str
    parameters: dict | None
    handler: Callable[[dict], dict]

    def __post_init__(self):
        if not isinstance(self.name, str) or not TOOL_NAME_RE.match(self.name):
            raise ValueError("tool name must be a short identifier")
        if not isinstance(self.description, str) or not self.description.strip():
            raise ValueError("tool description must be non-empty text")
        if not callable(self.handler):
            raise ValueError("tool handler must be callable")
        parameters = copy.deepcopy(EMPTY_OBJECT) if self.parameters is None else copy.deepcopy(self.parameters)
        _check_parameters(parameters)
        parameters.setdefault("properties", {})
        parameters.setdefault("required", [])
        object.__setattr__(self, "parameters", parameters)

    def schema(self):
        """Render the Ollama/OpenAI function-tool schema."""
        return {"type": "function",
                "function": {"name": self.name, "description": self.description,
                             "parameters": copy.deepcopy(self.parameters)}}


@dataclass(frozen=True)
class Validation:
    """Outcome of validating one proposed call: normalized args, or a structured error."""

    args: dict | None = None
    error: dict | None = None

    @property
    def ok(self):
        return self.error is None


def _error(kind, message, argument=None, **extra):
    error = {"kind": kind, "message": message}
    if argument is not None:
        error["argument"] = argument
    error.update(extra)
    return error


def _validate_value(name, spec, value):
    kind = spec["type"]
    if not TYPE_CHECKS[kind](value):
        return _error("wrong_type", f"argument {name!r} must be of type {kind}", name)
    if "enum" in spec and value not in spec["enum"]:
        return _error("enum_violation", f"argument {name!r} must be one of the allowed values", name,
                      allowed=list(spec["enum"]))
    if kind in ("integer", "number"):
        if ("minimum" in spec and value < spec["minimum"]) or ("maximum" in spec and value > spec["maximum"]):
            return _error("out_of_range", f"argument {name!r} is outside the allowed range", name,
                          minimum=spec.get("minimum"), maximum=spec.get("maximum"))
    if kind == "string" and len(value) > spec.get("maxLength", DEFAULT_MAX_STRING):
        return _error("too_long", f"argument {name!r} is too long", name,
                      max_length=spec.get("maxLength", DEFAULT_MAX_STRING))
    return None


class ToolRegistry:
    """Allowlist of tools, keyed by unique name; the only way a model-proposed call can reach a handler."""

    def __init__(self):
        self._tools = {}

    def register(self, tool):
        if not isinstance(tool, Tool):
            raise ValueError("register expects a Tool")
        if tool.name in self._tools:
            raise ValueError(f"tool {tool.name!r} is already registered")
        self._tools[tool.name] = tool
        return tool

    @property
    def names(self):
        return list(self._tools)

    def schemas(self):
        return [tool.schema() for tool in self._tools.values()]

    def validate(self, name, args):
        """Return Validation(args=normalized) or Validation(error=structured) without running anything."""
        tool = self._tools.get(name) if isinstance(name, str) else None
        if tool is None:
            return Validation(error=_error("unknown_tool", "unknown tool", available=sorted(self._tools)))
        if not isinstance(args, dict):
            return Validation(error=_error("wrong_type", "arguments must be a JSON object"))
        properties = tool.parameters["properties"]
        for key in args:
            if key not in properties:
                return Validation(error=_error("unexpected_argument", f"unexpected argument {key!r}", str(key)))
        for key in tool.parameters["required"]:
            if key not in args:
                return Validation(error=_error("missing_argument", f"missing required argument {key!r}", key))
        normalized = {}
        for key, spec in properties.items():
            if key not in args:
                continue
            problem = _validate_value(key, spec, args[key])
            if problem:
                return Validation(error=problem)
            normalized[key] = args[key]
        return Validation(args=normalized)

    def dispatch(self, name, args):
        """Validate then run a handler. Always returns a JSON-serializable {"ok": ...} outcome, never raises."""
        outcome = self.validate(name, args)
        if not outcome.ok:
            return {"ok": False, "error": outcome.error}
        try:
            result = self._tools[name].handler(dict(outcome.args))
            if not isinstance(result, dict):
                raise TypeError("tool handlers must return a dict")
            json.dumps(result)
        except Exception as exc:  # noqa: BLE001 - handler failures are tool errors, never loop failures
            message = scrub(f"{type(exc).__name__}: {exc}")[:MAX_ERROR_CHARS]
            return {"ok": False, "error": _error("handler_error", message)}
        return {"ok": True, "result": result}


def _optional_int(value, label, minimum, maximum):
    if value is not None and (not _is_int(value) or not minimum <= value <= maximum):
        raise ValueError(f"{label} must be an integer between {minimum} and {maximum}")
    return value


class ChatTransport:
    """Loopback-only multi-turn /api/chat client. `post(path, payload)` is injectable for tests."""

    def __init__(self, endpoint, *, timeout=REQUEST_TIMEOUT, num_ctx=DEFAULT_NUM_CTX, seed=None, temperature=None,
                 keep_alive=None, post=None):
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
            raise ValueError("timeout must be positive")
        self.endpoint = validate_endpoint(endpoint)
        self.timeout = timeout
        self.num_ctx = _optional_int(num_ctx, "num_ctx", 1, 2**20)
        if self.num_ctx is None:
            raise ValueError("num_ctx is required")
        self.seed = _optional_int(seed, "seed", 0, 2**31 - 1)
        if temperature is not None and (not _is_number(temperature) or not 0 <= temperature <= 2):
            raise ValueError("temperature must be a number between 0 and 2")
        self.temperature = temperature
        if keep_alive is not None and not (_is_int(keep_alive) and keep_alive >= -1) and not (
                isinstance(keep_alive, str) and KEEP_ALIVE_RE.match(keep_alive)):
            raise ValueError("keep_alive must be an integer or a duration such as '5m'")
        self.keep_alive = keep_alive
        self._post = post or Transport(self.endpoint, timeout)

    def _options(self):
        options = {"num_ctx": self.num_ctx}
        if self.seed is not None:
            options["seed"] = self.seed
        if self.temperature is not None:
            options["temperature"] = self.temperature
        return options

    def chat(self, model, messages, tools=None, think=False, format=None):
        """Send one non-streaming chat turn and return Ollama's reply object.

        `format` is optional structured-output control: the string "json" or a JSON schema object.
        """
        validate_model(model)
        if not isinstance(messages, list) or not messages:
            raise ValueError("messages must be a non-empty list")
        payload = {"model": model, "messages": messages, "stream": False, "think": bool(think),
                   "options": self._options()}
        if tools:
            payload["tools"] = tools
        if format is not None:
            payload["format"] = format
        if self.keep_alive is not None:
            payload["keep_alive"] = self.keep_alive
        return self._post("/api/chat", payload)

    def unload(self, model):
        """Ask Ollama to unload the model immediately (keep_alive 0)."""
        validate_model(model)
        return self._post("/api/chat", {"model": model, "messages": [], "stream": False, "keep_alive": 0})


@dataclass
class LoopResult:
    status: str
    final_text: str
    calls: list
    totals: dict
    events: list
    error: str | None = None

    def to_dict(self):
        return {"status": self.status, "final_text": self.final_text, "calls": self.calls, "totals": self.totals,
                "events": self.events, "error": self.error}


def _bound_text(text):
    text = scrub(text if isinstance(text, str) else "")
    return text if len(text) <= MAX_TEXT_CHARS else text[:MAX_TEXT_CHARS] + "..."


def _bound_value(value):
    """Scrub and size-limit a JSON value for events and results."""
    def walk(item):
        if isinstance(item, str):
            return _bound_text(item)
        if isinstance(item, dict):
            return {str(key): walk(child) for key, child in item.items()}
        if isinstance(item, (list, tuple)):
            return [walk(child) for child in list(item)[:MAX_LIST_ITEMS]]
        return item

    bounded = walk(value)
    dumped = json.dumps(bounded, ensure_ascii=False)
    if len(dumped) > MAX_EVENT_CHARS:
        return {"truncated": True, "preview": dumped[:MAX_EVENT_CHARS]}
    return bounded


def _parse_call(raw):
    """Return (name, arguments, error) for one tool call entry; arguments may be JSON text."""
    function = raw.get("function") if isinstance(raw, dict) else None
    name = function.get("name") if isinstance(function, dict) else None
    if not isinstance(name, str) or not name:
        return None, {}, _error("malformed_call", "tool call has no function name")
    arguments = function.get("arguments")
    if arguments is None:
        return name, {}, None
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError:
            return name, {}, _error("wrong_type", "arguments must be a JSON object")
    return name, arguments, None


def _call_key(name, arguments):
    return name, json.dumps(arguments, sort_keys=True, default=str)


def _model_content(outcome):
    """Serialize a tool outcome for the model, replacing oversized results by a structured error."""
    content = json.dumps(outcome, ensure_ascii=False)
    if len(content) > MAX_TOOL_RESULT_CHARS:
        outcome = {"ok": False, "error": _error("result_too_large", "tool result exceeded the size limit")}
        content = json.dumps(outcome)
    return outcome, content


def run_tool_loop(transport, model, registry, messages, max_iterations=6, think=False, on_event=None,
                  max_executed_calls=12, max_repeats=2, clock=time.monotonic):
    """Run the model/tool loop until a final answer, a guard trips, or the transport fails.

    Statuses: completed, max_iterations, repetition (same call more than `max_repeats` times in a row),
    call_cap (more than `max_executed_calls` executed calls), error. `messages` is copied, never mutated.
    """
    for label, value in (("max_iterations", max_iterations), ("max_executed_calls", max_executed_calls),
                         ("max_repeats", max_repeats)):
        if not _is_int(value) or value < 1:
            raise ValueError(f"{label} must be a positive integer")
    if not isinstance(messages, list) or not messages:
        raise ValueError("messages must be a non-empty list")
    history = copy.deepcopy(messages)
    tools = registry.schemas()
    events, calls = [], []
    totals = {"iterations": 0, "wall_seconds": 0.0, "eval_count": 0, "eval_duration": 0, "prompt_eval_count": 0,
              "tokens_per_second": None, "thinking_chars": 0, "proposed_calls": 0, "executed_calls": 0,
              "rejected_calls": 0}
    started = clock()

    def emit(kind, **fields):
        event = {"type": kind, "elapsed": round(clock() - started, 3), **fields}
        events.append(event)
        if on_event is not None:
            try:
                on_event(event)
            except Exception:  # noqa: BLE001 - a broken observer must not break the loop
                pass

    status, final_text, error = "max_iterations", "", None
    last_key, streak = None, 0
    for iteration in range(1, max_iterations + 1):
        totals["iterations"] = iteration
        emit("model_request", iteration=iteration, message_count=len(history), tool_count=len(tools),
             think=bool(think))
        request_started = clock()
        try:
            response = transport.chat(model, history, tools, think)
        except OllamaError as exc:
            status, error = "error", _bound_text(str(exc))
            emit("error", iteration=iteration, message=error)
            break
        wall = round(clock() - request_started, 3)
        message = response.get("message") if isinstance(response, dict) else None
        if not isinstance(message, dict):
            status, error = "error", "Ollama reply has no message"
            emit("error", iteration=iteration, message=error)
            break
        content = message.get("content") if isinstance(message.get("content"), str) else ""
        thinking = message.get("thinking") if isinstance(message.get("thinking"), str) else ""
        raw_calls = message.get("tool_calls") if isinstance(message.get("tool_calls"), list) else []
        eval_count, eval_duration = _number(response.get("eval_count")), _number(response.get("eval_duration"))
        prompt_eval_count = _number(response.get("prompt_eval_count"))
        totals["eval_count"] += eval_count or 0
        totals["eval_duration"] += eval_duration or 0
        totals["prompt_eval_count"] += prompt_eval_count or 0
        totals["thinking_chars"] += len(thinking)
        emit("model_reply", iteration=iteration, text=_bound_text(content), tool_call_count=len(raw_calls),
             thinking_chars=len(thinking), wall_seconds=wall, eval_count=eval_count, eval_duration=eval_duration,
             prompt_eval_count=prompt_eval_count, tokens_per_second=tokens_per_second(response))
        final_text = _bound_text(content)
        if not raw_calls:
            status = "completed"
            break

        parsed = [_parse_call(raw) for raw in raw_calls]
        assistant = {"role": "assistant", "content": content}
        well_formed = [{"function": {"name": name, "arguments": arguments if isinstance(arguments, dict) else {}}}
                       for name, arguments, problem in parsed if name is not None]
        if well_formed:
            assistant["tool_calls"] = well_formed
        history.append(assistant)

        stop = None
        for index, (name, arguments, problem) in enumerate(parsed):
            totals["proposed_calls"] += 1
            record = {"index": len(calls) + 1, "iteration": iteration, "name": _bound_text(name or ""),
                      "arguments": _bound_value(arguments), "validated": False, "state": "rejected"}
            calls.append(record)
            emit("tool_call_proposed", iteration=iteration, call_index=record["index"], name=record["name"],
                 arguments=record["arguments"])
            key = _call_key(name, arguments)
            streak = streak + 1 if key == last_key else 1
            last_key = key
            start = clock()
            if problem is None and streak > max_repeats:
                problem, stop = _error("repetition", f"the same call was proposed more than {max_repeats} times "
                                       "in a row"), "repetition"
            if problem is None:
                validation = registry.validate(name, arguments)
                problem = validation.error
                record["validated"] = validation.ok
            if problem is None and totals["executed_calls"] >= max_executed_calls:
                problem, stop = _error("call_cap", "the executed call limit was reached"), "call_cap"
            if problem is not None:
                content_for_model = json.dumps({"ok": False, "error": problem}, ensure_ascii=False)
                record["state"], record["error"] = "rejected", _bound_value(problem)
                totals["rejected_calls"] += 1
                emit("tool_call_rejected", iteration=iteration, call_index=record["index"], name=record["name"],
                     reason=problem["kind"], message=_bound_text(problem["message"]),
                     arguments=record["arguments"])
            else:
                outcome, content_for_model = _model_content(registry.dispatch(name, arguments))
                record["state"] = "executed"
                record["result"] = _bound_value(outcome)
                record["wall_seconds"] = round(clock() - start, 3)
                totals["executed_calls"] += 1
                emit("tool_call_executed", iteration=iteration, call_index=record["index"], name=record["name"],
                     arguments=record["arguments"], ok=bool(outcome.get("ok")), result=record["result"],
                     wall_seconds=record["wall_seconds"])
            history.append({"role": "tool", "tool_name": name if name is not None else "unknown",
                            "content": content_for_model})
            if stop:
                break
        if stop:
            status = stop
            break
    totals["wall_seconds"] = round(clock() - started, 3)
    totals["tokens_per_second"] = tokens_per_second(
        {"eval_count": totals["eval_count"], "eval_duration": totals["eval_duration"]})
    emit("final", status=status, text=final_text, totals=dict(totals))
    return LoopResult(status=status, final_text=final_text, calls=calls, totals=totals, events=events, error=error)
