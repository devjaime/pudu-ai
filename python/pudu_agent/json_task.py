"""Structured-answer task helper for a loopback-only local Ollama.

Asks a local model for a JSON answer through `/api/chat` (the `format` field carries a JSON schema, or "json"), then
validates the answer in code: it must parse, be an object with exactly the schema's keys, use the declared types, stay
inside every enum and respect the string and array bounds. One level of arrays of flat objects is supported (for example a
list of findings); problems inside an item carry an indexed path such as `findings[2].kind`. The enum check is the point: a reply can be well-formed JSON and still
be outside the allowed values (the structural verifier in `pudu_agent.verifier` checks types only). The helper never
judges whether an allowed value is the *right* one; that needs gold labels (see `pudu_agent.classify_eval`).
Standard library only; model output is parsed as data and never evaluated.
"""

import json
import math
import time

from pudu_agent.gemma4_smoke import _number, scrub, tokens_per_second, validate_model
from pudu_agent.model_client import OllamaError
from pudu_agent.tool_loop import ChatTransport

NUM_CTX = 4096
DEFAULT_MAX_STRING = 1000
MAX_ITEMS = 50
MAX_RAW_CHARS = 400
MAX_ERROR_CHARS = 200
FORMAT_MODES = ("schema", "json")
PROPERTY_TYPES = ("string", "integer", "number", "boolean", "array")
PROPERTY_KEYS = {"type", "description", "enum", "minLength", "maxLength", "items", "minItems", "maxItems"}


class JsonTaskError(ValueError):
    """The task definition (schema, messages or model tag) is not usable."""


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


TYPE_CHECKS = {
    "string": lambda value: isinstance(value, str),
    "integer": _is_int,
    "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value),
    "boolean": lambda value: isinstance(value, bool),
    "array": lambda value: isinstance(value, list),
}


def _check_property(name, spec, nested):
    if not isinstance(name, str) or not isinstance(spec, dict):
        raise JsonTaskError("each property must be an object schema")
    if set(spec) - PROPERTY_KEYS:
        raise JsonTaskError(f"property {name!r} uses an unsupported schema keyword")
    kind = spec.get("type")
    if kind not in PROPERTY_TYPES:
        raise JsonTaskError(f"property {name!r} must have a type of {', '.join(PROPERTY_TYPES)}")
    for bound in ("minLength", "maxLength"):
        if bound in spec and (kind != "string" or not _is_int(spec[bound]) or spec[bound] < 0):
            raise JsonTaskError(f"property {name!r}: {bound} applies to strings and must be a non-negative integer")
    if spec.get("minLength", 0) > spec.get("maxLength", DEFAULT_MAX_STRING):
        raise JsonTaskError(f"property {name!r}: minLength must not exceed maxLength")
    for bound in ("minItems", "maxItems"):
        if bound in spec and (kind != "array" or not _is_int(spec[bound]) or spec[bound] < 0):
            raise JsonTaskError(f"property {name!r}: {bound} applies to arrays and must be a non-negative integer")
    if spec.get("minItems", 0) > spec.get("maxItems", MAX_ITEMS):
        raise JsonTaskError(f"property {name!r}: minItems must not exceed maxItems")
    if kind == "array":
        if nested:
            raise JsonTaskError(f"property {name!r}: arrays cannot be nested")
        if "enum" in spec:
            raise JsonTaskError(f"property {name!r}: enum does not apply to arrays")
        items = spec.get("items")
        if not isinstance(items, dict) or items.get("type") != "object":
            raise JsonTaskError(f"property {name!r}: items must be an object schema")
        check_schema(items, nested=True)
    elif "items" in spec:
        raise JsonTaskError(f"property {name!r}: items applies to arrays")
    if "enum" in spec:
        values = spec["enum"]
        if not isinstance(values, list) or not values or not all(TYPE_CHECKS[kind](item) for item in values):
            raise JsonTaskError(f"property {name!r}: enum must be a non-empty list of {kind} values")


def check_schema(schema, nested=False):
    """Validate the supported JSON-schema subset and return the property specs; raise ValueError otherwise."""
    if not isinstance(schema, dict) or schema.get("type") != "object":
        raise JsonTaskError("schema must be an object schema")
    properties, required = schema.get("properties", {}), schema.get("required", [])
    if not isinstance(properties, dict) or not properties:
        raise JsonTaskError("schema.properties must be a non-empty object")
    if not isinstance(required, list) or any(item not in properties for item in required):
        raise JsonTaskError("schema.required must list declared properties")
    for name, spec in properties.items():
        _check_property(name, spec, nested)
    return properties


def _problem(kind, message, field=None, **extra):
    problem = {"kind": kind, "message": message}
    if field is not None:
        problem["field"] = field
    problem.update(extra)
    return problem


def _check_array(name, spec, value):
    if len(value) < spec.get("minItems", 0):
        return [_problem("too_few_items", f"field {name!r} has fewer than {spec['minItems']} items", name)]
    if len(value) > spec.get("maxItems", MAX_ITEMS):
        return [_problem("too_many_items", f"field {name!r} has more than {spec.get('maxItems', MAX_ITEMS)} items", name)]
    properties = spec["items"]["properties"]
    errors = []
    for index, item in enumerate(value):
        path = f"{name}[{index}]"
        if not isinstance(item, dict):
            errors.append(_problem("wrong_type", f"field {path!r} must be an object", path))
        else:
            errors += _check_object(item, properties, f"{path}.")
    return errors


def _check_field(name, spec, value):
    kind = spec["type"]
    if not TYPE_CHECKS[kind](value):
        return [_problem("wrong_type", f"field {name!r} must be of type {kind}", name)]
    if kind == "array":
        return _check_array(name, spec, value)
    if "enum" in spec and value not in spec["enum"]:
        return [_problem("enum_violation", f"field {name!r} is not one of the allowed values", name,
                         allowed=list(spec["enum"]))]
    if kind == "string":
        if len(value) < spec.get("minLength", 0):
            return [_problem("too_short", f"field {name!r} is shorter than {spec['minLength']}", name)]
        if len(value) > spec.get("maxLength", DEFAULT_MAX_STRING):
            return [_problem("too_long", f"field {name!r} is longer than {spec.get('maxLength', DEFAULT_MAX_STRING)}", name)]
    return []


def _check_object(parsed, properties, prefix=""):
    errors = [_problem("missing_key", f"missing key {name!r}", f"{prefix}{name}") for name in properties if name not in parsed]
    errors += [_problem("unexpected_key", f"unexpected key {name!r}", f"{prefix}{name}") for name in parsed if name not in properties]
    for name, spec in properties.items():
        if name in parsed:
            errors += _check_field(f"{prefix}{name}", spec, parsed[name])
    return errors


def validate_answer(text, schema):
    """Return (value, errors): the parsed object when every check passes, otherwise None and the list of problems."""
    properties = check_schema(schema)
    try:
        parsed = json.loads(text)
    except (TypeError, json.JSONDecodeError, RecursionError):
        return None, [_problem("not_json", "the answer does not parse as JSON")]
    if not isinstance(parsed, dict):
        return None, [_problem("not_object", "the answer is not a JSON object")]
    errors = _check_object(parsed, properties)
    return (parsed if not errors else None), errors


def _bounded(text):
    text = scrub(text if isinstance(text, str) else "")
    return text if len(text) <= MAX_RAW_CHARS else text[:MAX_RAW_CHARS] + "..."


def _seconds(nanoseconds):
    value = _number(nanoseconds)
    return round(value / 1e9, 3) if value is not None and value >= 0 else None


def _count(value):
    number = _number(value)
    return number if number is not None and number >= 0 else None


def _failure(kind, message, wall):
    return {"valid": False, "value": None, "errors": [_problem(kind, scrub(message)[:MAX_ERROR_CHARS])], "raw_bounded": "",
            "timing": {"wall_seconds": round(wall, 3), "load_seconds": None},
            "tokens": {"eval_count": None, "prompt_eval_count": None, "eval_duration": None, "tokens_per_second": None}}


def run_json_task(chat, model, messages, schema, *, format_mode="schema", think=False, clock=time.monotonic):
    """Ask `model` for a schema-shaped JSON answer and validate it.

    Returns {valid, value, errors, raw_bounded, timing, tokens}. A transport failure is returned as an invalid result with
    a `transport_error`; a bad task definition (model tag, messages, schema, format_mode) raises before any request.
    """
    validate_model(model)
    if format_mode not in FORMAT_MODES:
        raise JsonTaskError(f"format_mode must be one of {', '.join(FORMAT_MODES)}")
    if not isinstance(messages, list) or not messages:
        raise JsonTaskError("messages must be a non-empty list")
    check_schema(schema)
    started = clock()
    try:
        response = chat.chat(model, messages, think=think, format=schema if format_mode == "schema" else "json")
    except OllamaError as exc:
        return _failure("transport_error", str(exc), clock() - started)
    wall = clock() - started
    message = response.get("message") if isinstance(response, dict) else None
    if not isinstance(message, dict):
        return _failure("transport_error", "Ollama reply has no message", wall)
    content = message.get("content") if isinstance(message.get("content"), str) else ""
    value, errors = validate_answer(content, schema)
    return {
        "valid": not errors, "value": value, "errors": errors, "raw_bounded": _bounded(content),
        "timing": {"wall_seconds": round(wall, 3), "load_seconds": _seconds(response.get("load_duration"))},
        "tokens": {"eval_count": _count(response.get("eval_count")), "prompt_eval_count": _count(response.get("prompt_eval_count")),
                   "eval_duration": _count(response.get("eval_duration")), "tokens_per_second": tokens_per_second(response)},
    }


def build_chat(endpoint, *, seed, temperature, post=None):
    """A loopback-only chat transport with the fixed 4096-token context, a seed and a temperature."""
    return ChatTransport(endpoint, num_ctx=NUM_CTX, seed=seed, temperature=temperature, post=post)
