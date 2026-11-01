import copy
import json
import os
import unittest
from unittest.mock import patch

from pudu_agent import tool_loop
from pudu_agent.model_client import OllamaError
from pudu_agent.tool_loop import ChatTransport, LoopResult, Tool, ToolRegistry, run_tool_loop

LEAK = "/Users/tester/project/secret.txt sha256-" + "ab" * 32
THINKING = "SECRET-CHAIN-OF-THOUGHT " * 10


def add_tool(handler=None):
    return Tool(
        name="add",
        description="Add two integers.",
        parameters={
            "type": "object",
            "properties": {
                "a": {"type": "integer", "description": "First addend.", "minimum": -100, "maximum": 100},
                "b": {"type": "integer", "description": "Second addend.", "minimum": -100, "maximum": 100},
            },
            "required": ["a", "b"],
        },
        handler=handler or (lambda args: {"sum": args["a"] + args["b"]}),
    )


def mode_tool():
    return Tool(
        name="set_mode",
        description="Set a mode.",
        parameters={
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["eco", "boost"]},
                "label": {"type": "string", "maxLength": 5},
                "level": {"type": "number", "minimum": 0, "maximum": 1},
                "on": {"type": "boolean"},
            },
            "required": ["mode"],
        },
        handler=lambda args: dict(args),
    )


def registry(*tools):
    result = ToolRegistry()
    for tool in tools or (add_tool(),):
        result.register(tool)
    return result


def call(name, **arguments):
    return {"function": {"name": name, "arguments": arguments}}


def reply(content="", tool_calls=None, thinking="", eval_count=20, eval_duration=1_000_000_000, prompt_eval_count=50):
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    if thinking:
        message["thinking"] = thinking
    return {"model": "gemma4:e4b", "message": message, "done": True, "eval_count": eval_count,
            "eval_duration": eval_duration, "prompt_eval_count": prompt_eval_count}


class ScriptedTransport:
    """Answers chat requests from a fixed script and records deep copies of what it was sent."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    def chat(self, model, messages, tools=None, think=False):
        self.requests.append({"model": model, "messages": copy.deepcopy(messages), "tools": tools, "think": think})
        if not self.replies:
            raise AssertionError("script exhausted")
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def ticking_clock(step=0.5):
    state = {"now": 0.0}

    def clock():
        state["now"] += step
        return state["now"]

    return clock


def run(replies, reg=None, messages=None, **kwargs):
    transport = ScriptedTransport(replies)
    kwargs.setdefault("clock", ticking_clock())
    messages = messages if messages is not None else [{"role": "user", "content": "What is 2 + 3?"}]
    return run_tool_loop(transport, "gemma4:e4b", reg or registry(), messages, **kwargs), transport


class ToolSchemaTests(unittest.TestCase):
    def test_renders_function_tool_schema(self):
        self.assertEqual(add_tool().schema(), {
            "type": "function",
            "function": {
                "name": "add",
                "description": "Add two integers.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "a": {"type": "integer", "description": "First addend.", "minimum": -100, "maximum": 100},
                        "b": {"type": "integer", "description": "Second addend.", "minimum": -100, "maximum": 100},
                    },
                    "required": ["a", "b"],
                },
            },
        })

    def test_no_argument_tool_renders_empty_object(self):
        tool = Tool(name="get_time_of_day", description="Stub.", parameters=None, handler=lambda args: {})
        self.assertEqual(tool.schema()["function"]["parameters"],
                         {"type": "object", "properties": {}, "required": []})

    def test_registry_renders_all_schemas_in_registration_order(self):
        names = [item["function"]["name"] for item in registry(add_tool(), mode_tool()).schemas()]
        self.assertEqual(names, ["add", "set_mode"])

    def test_rejects_malformed_tool_definitions(self):
        handler = lambda args: {}
        bad = [
            dict(name="bad name", description="x", parameters=None),
            dict(name="t", description="", parameters=None),
            dict(name="t", description="x", parameters={"type": "array"}),
            dict(name="t", description="x", parameters={"type": "object", "properties": {"a": {"type": "object"}}}),
            dict(name="t", description="x", parameters={"type": "object", "properties": {"a": {"type": "string"}},
                                                        "required": ["missing"]}),
            dict(name="t", description="x", parameters={"type": "object", "properties": {"a": {"type": "string",
                                                                                           "pattern": ".*"}}}),
            dict(name="t", description="x", parameters={"type": "object", "properties": {"a": {"type": "string",
                                                                                           "minimum": 1}}}),
            dict(name="t", description="x", parameters={"type": "object", "properties": {"a": {"type": "integer",
                                                                                           "enum": ["x"]}}}),
        ]
        for fields in bad:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                Tool(handler=handler, **fields)

    def test_rejects_non_callable_handler(self):
        with self.assertRaises(ValueError):
            Tool(name="t", description="x", parameters=None, handler="nope")

    def test_registry_rejects_duplicate_names(self):
        reg = registry(add_tool())
        with self.assertRaises(ValueError):
            reg.register(add_tool())


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.reg = registry(add_tool(), mode_tool())

    def kind(self, name, args):
        outcome = self.reg.validate(name, args)
        self.assertFalse(outcome.ok, outcome)
        self.assertIsNone(outcome.args)
        return outcome.error["kind"]

    def test_valid_call_returns_normalized_args(self):
        outcome = self.reg.validate("add", {"b": 2, "a": 1})
        self.assertTrue(outcome.ok)
        self.assertIsNone(outcome.error)
        self.assertEqual(list(outcome.args), ["a", "b"])
        self.assertEqual(outcome.args, {"a": 1, "b": 2})

    def test_optional_arguments_are_accepted(self):
        outcome = self.reg.validate("set_mode", {"mode": "eco", "label": "abc", "level": 1, "on": True})
        self.assertTrue(outcome.ok)
        self.assertEqual(outcome.args, {"mode": "eco", "label": "abc", "level": 1, "on": True})

    def test_unknown_tool_lists_available_names(self):
        outcome = self.reg.validate("rm_rf", {})
        self.assertEqual(outcome.error["kind"], "unknown_tool")
        self.assertEqual(outcome.error["available"], ["add", "set_mode"])

    def test_missing_required_argument(self):
        outcome = self.reg.validate("add", {"a": 1})
        self.assertEqual(outcome.error["kind"], "missing_argument")
        self.assertEqual(outcome.error["argument"], "b")

    def test_unexpected_argument(self):
        outcome = self.reg.validate("add", {"a": 1, "b": 2, "c": 3})
        self.assertEqual(outcome.error["kind"], "unexpected_argument")
        self.assertEqual(outcome.error["argument"], "c")

    def test_wrong_type_without_coercion(self):
        for args in ({"a": "1", "b": 2}, {"a": 1.5, "b": 2}, {"a": True, "b": 2}, {"a": None, "b": 2}):
            with self.subTest(args=args):
                self.assertEqual(self.kind("add", args), "wrong_type")
        self.assertEqual(self.kind("set_mode", {"mode": "eco", "on": 1}), "wrong_type")
        self.assertEqual(self.kind("set_mode", {"mode": "eco", "level": True}), "wrong_type")
        self.assertEqual(self.kind("set_mode", {"mode": "eco", "level": float("nan")}), "wrong_type")
        self.assertEqual(self.kind("set_mode", {"mode": 3}), "wrong_type")

    def test_arguments_must_be_an_object(self):
        self.assertEqual(self.kind("add", [1, 2]), "wrong_type")
        self.assertEqual(self.kind("add", "a=1"), "wrong_type")

    def test_enum_violation(self):
        outcome = self.reg.validate("set_mode", {"mode": "turbo"})
        self.assertEqual(outcome.error["kind"], "enum_violation")
        self.assertEqual(outcome.error["allowed"], ["eco", "boost"])

    def test_out_of_range(self):
        self.assertEqual(self.kind("add", {"a": 101, "b": 0}), "out_of_range")
        self.assertEqual(self.kind("add", {"a": 0, "b": -101}), "out_of_range")
        self.assertEqual(self.kind("set_mode", {"mode": "eco", "level": 1.5}), "out_of_range")
        self.assertTrue(self.reg.validate("add", {"a": 100, "b": -100}).ok)

    def test_string_too_long(self):
        self.assertEqual(self.kind("set_mode", {"mode": "eco", "label": "abcdef"}), "too_long")

    def test_unbounded_strings_get_a_default_cap(self):
        tool = Tool(name="say", description="x",
                    parameters={"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
                    handler=lambda args: {})
        reg = registry(tool)
        self.assertTrue(reg.validate("say", {"text": "x" * tool_loop.DEFAULT_MAX_STRING}).ok)
        self.assertEqual(reg.validate("say", {"text": "x" * (tool_loop.DEFAULT_MAX_STRING + 1)}).error["kind"],
                         "too_long")


class DispatchTests(unittest.TestCase):
    def test_success_is_json_serializable(self):
        outcome = registry().dispatch("add", {"a": 2, "b": 3})
        self.assertEqual(outcome, {"ok": True, "result": {"sum": 5}})
        json.dumps(outcome)

    def test_handler_exception_becomes_tool_error(self):
        def boom(args):
            raise RuntimeError("valve stuck at " + LEAK)

        outcome = registry(add_tool(boom)).dispatch("add", {"a": 1, "b": 2})
        self.assertFalse(outcome["ok"])
        self.assertEqual(outcome["error"]["kind"], "handler_error")
        self.assertIn("RuntimeError", outcome["error"]["message"])
        self.assertNotIn("/Users/tester", outcome["error"]["message"])
        self.assertNotIn("sha256-", outcome["error"]["message"])

    def test_non_serializable_result_becomes_tool_error(self):
        outcome = registry(add_tool(lambda args: {"bad": object()})).dispatch("add", {"a": 1, "b": 2})
        self.assertEqual(outcome["error"]["kind"], "handler_error")

    def test_non_dict_result_becomes_tool_error(self):
        outcome = registry(add_tool(lambda args: 5)).dispatch("add", {"a": 1, "b": 2})
        self.assertEqual(outcome["error"]["kind"], "handler_error")

    def test_dispatch_revalidates_arguments(self):
        outcome = registry().dispatch("add", {"a": "x", "b": 1})
        self.assertFalse(outcome["ok"])
        self.assertEqual(outcome["error"]["kind"], "wrong_type")
        self.assertEqual(registry().dispatch("nope", {})["error"]["kind"], "unknown_tool")

    def test_handler_receives_a_copy(self):
        seen = {}

        def capture(args):
            seen.update(args)
            args["a"] = 99
            return {}

        original = {"a": 1, "b": 2}
        registry(add_tool(capture)).dispatch("add", original)
        self.assertEqual(original, {"a": 1, "b": 2})
        self.assertEqual(seen, {"a": 1, "b": 2})


class LoopFlowTests(unittest.TestCase):
    def test_tool_call_then_final_answer(self):
        result, transport = run([
            reply(tool_calls=[call("add", a=2, b=3)]),
            reply("The sum is 5."),
        ])
        self.assertIsInstance(result, LoopResult)
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.final_text, "The sum is 5.")
        self.assertEqual(len(result.calls), 1)
        record = result.calls[0]
        self.assertEqual((record["name"], record["arguments"], record["state"]), ("add", {"a": 2, "b": 3}, "executed"))
        self.assertTrue(record["validated"])
        self.assertEqual(record["result"], {"ok": True, "result": {"sum": 5}})
        self.assertEqual(result.totals["iterations"], 2)
        self.assertEqual(result.totals["executed_calls"], 1)
        second = transport.requests[1]["messages"]
        self.assertEqual([m["role"] for m in second], ["user", "assistant", "tool"])
        self.assertEqual(second[1]["tool_calls"], [call("add", a=2, b=3)])
        self.assertEqual(second[2]["tool_name"], "add")
        self.assertEqual(json.loads(second[2]["content"]), {"ok": True, "result": {"sum": 5}})

    def test_every_request_carries_tool_schemas_and_think_flag(self):
        _, transport = run([reply("hi")], think=True)
        self.assertEqual(transport.requests[0]["tools"], registry().schemas())
        self.assertTrue(transport.requests[0]["think"])
        self.assertEqual(transport.requests[0]["model"], "gemma4:e4b")

    def test_caller_messages_are_not_mutated(self):
        messages = [{"role": "user", "content": "go"}]
        run([reply(tool_calls=[call("add", a=1, b=1)]), reply("2")], messages=messages)
        self.assertEqual(messages, [{"role": "user", "content": "go"}])

    def test_invalid_call_is_fed_back_then_corrected(self):
        result, transport = run([
            reply(tool_calls=[call("add", a="two", b=3)]),
            reply(tool_calls=[call("add", a=2, b=3)]),
            reply("5"),
        ])
        self.assertEqual(result.status, "completed")
        states = [(c["state"], c["validated"]) for c in result.calls]
        self.assertEqual(states, [("rejected", False), ("executed", True)])
        self.assertEqual(result.calls[0]["error"]["kind"], "wrong_type")
        fed_back = json.loads(transport.requests[1]["messages"][-1]["content"])
        self.assertFalse(fed_back["ok"])
        self.assertEqual(fed_back["error"]["kind"], "wrong_type")
        self.assertEqual(transport.requests[1]["messages"][-1]["tool_name"], "add")
        self.assertEqual(result.totals["rejected_calls"], 1)
        self.assertEqual(result.totals["executed_calls"], 1)

    def test_unknown_tool_is_fed_back(self):
        result, transport = run([reply(tool_calls=[call("nope")]), reply("sorry")])
        self.assertEqual(result.calls[0]["error"]["kind"], "unknown_tool")
        self.assertEqual(result.status, "completed")
        self.assertEqual(transport.requests[1]["messages"][-1]["tool_name"], "nope")

    def test_json_string_arguments_are_parsed(self):
        string_call = {"function": {"name": "add", "arguments": '{"a": 1, "b": 2}'}}
        result, _ = run([reply(tool_calls=[string_call]), reply("3")])
        self.assertEqual(result.calls[0]["state"], "executed")
        broken = {"function": {"name": "add", "arguments": "{not json"}}
        result, _ = run([reply(tool_calls=[broken]), reply("x")])
        self.assertEqual(result.calls[0]["error"]["kind"], "wrong_type")

    def test_malformed_tool_call_entries_are_rejected_not_fatal(self):
        result, _ = run([reply(tool_calls=["junk", {"function": {}}]), reply("ok")])
        self.assertEqual(result.status, "completed")
        self.assertEqual([c["state"] for c in result.calls], ["rejected", "rejected"])

    def test_multiple_calls_in_one_reply_run_in_order(self):
        result, transport = run([
            reply(tool_calls=[call("add", a=1, b=1), call("add", a=2, b=2)]),
            reply("done"),
        ])
        self.assertEqual([c["result"]["result"]["sum"] for c in result.calls], [2, 4])
        self.assertEqual([m["role"] for m in transport.requests[1]["messages"]],
                         ["user", "assistant", "tool", "tool"])

    def test_oversized_tool_result_is_replaced_for_the_model(self):
        big = registry(add_tool(lambda args: {"blob": "x" * 50_000}))
        result, transport = run([reply(tool_calls=[call("add", a=1, b=1)]), reply("ok")], reg=big)
        content = transport.requests[1]["messages"][-1]["content"]
        self.assertLessEqual(len(content), tool_loop.MAX_TOOL_RESULT_CHARS)
        self.assertEqual(json.loads(content)["error"]["kind"], "result_too_large")
        self.assertEqual(result.calls[0]["state"], "executed")

    def test_handler_error_is_reported_to_the_model(self):
        def boom(args):
            raise ValueError("nope")

        result, transport = run([reply(tool_calls=[call("add", a=1, b=1)]), reply("failed")], reg=registry(add_tool(boom)))
        self.assertEqual(result.status, "completed")
        self.assertFalse(result.calls[0]["result"]["ok"])
        self.assertEqual(json.loads(transport.requests[1]["messages"][-1]["content"])["error"]["kind"],
                         "handler_error")

    def test_transport_error_ends_loop_without_raising(self):
        result, _ = run([OllamaError("Ollama request failed: refused " + LEAK)])
        self.assertEqual(result.status, "error")
        self.assertNotIn("/Users/tester", result.error)
        self.assertEqual([e["type"] for e in result.events], ["model_request", "error", "final"])

    def test_malformed_reply_ends_loop_with_error(self):
        result, _ = run([{"done": True}])
        self.assertEqual(result.status, "error")


class LoopGuardTests(unittest.TestCase):
    def test_max_iterations(self):
        replies = [reply(tool_calls=[call("add", a=n, b=0)]) for n in range(3)]
        result, transport = run(replies, max_iterations=3)
        self.assertEqual(result.status, "max_iterations")
        self.assertEqual(len(transport.requests), 3)
        self.assertEqual(result.totals["iterations"], 3)
        self.assertEqual(len(result.calls), 3)
        self.assertEqual(result.events[-1]["type"], "final")
        self.assertEqual(result.events[-1]["status"], "max_iterations")

    def test_repetition_guard_stops_identical_calls(self):
        replies = [reply(tool_calls=[call("add", a=1, b=1)]) for _ in range(6)]
        result, transport = run(replies, max_repeats=2)
        self.assertEqual(result.status, "repetition")
        self.assertEqual([c["state"] for c in result.calls], ["executed", "executed", "rejected"])
        self.assertEqual(result.calls[2]["error"]["kind"], "repetition")
        self.assertEqual(len(transport.requests), 3)

    def test_repetition_guard_resets_when_calls_differ(self):
        replies = [reply(tool_calls=[call("add", a=1, b=1)]), reply(tool_calls=[call("add", a=1, b=1)]),
                   reply(tool_calls=[call("add", a=2, b=2)]), reply(tool_calls=[call("add", a=1, b=1)]),
                   reply(tool_calls=[call("add", a=1, b=1)]), reply("done")]
        result, _ = run(replies, max_repeats=2, max_iterations=10)
        self.assertEqual(result.status, "completed")

    def test_repetition_counts_invalid_calls_too(self):
        replies = [reply(tool_calls=[call("add", a="x", b=1)]) for _ in range(5)]
        result, _ = run(replies, max_repeats=2)
        self.assertEqual(result.status, "repetition")

    def test_executed_call_cap(self):
        replies = [reply(tool_calls=[call("add", a=n, b=0)]) for n in range(10)]
        result, transport = run(replies, max_executed_calls=2, max_iterations=10)
        self.assertEqual(result.status, "call_cap")
        self.assertEqual(result.totals["executed_calls"], 2)
        self.assertEqual(result.calls[-1]["state"], "rejected")
        self.assertEqual(result.calls[-1]["error"]["kind"], "call_cap")
        self.assertEqual(len(transport.requests), 3)

    def test_rejected_calls_do_not_consume_the_executed_cap(self):
        replies = [reply(tool_calls=[call("add", a="x", b=n)]) for n in range(3)]
        replies += [reply(tool_calls=[call("add", a=1, b=1)]), reply("ok")]
        result, _ = run(replies, max_executed_calls=1, max_iterations=10, max_repeats=5)
        self.assertEqual(result.status, "completed")

    def test_invalid_guard_arguments_are_rejected(self):
        for kwargs in ({"max_iterations": 0}, {"max_executed_calls": 0}, {"max_repeats": 0}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                run([reply("x")], **kwargs)


class EventTests(unittest.TestCase):
    def test_event_order_and_content(self):
        seen = []
        result, _ = run([
            reply(tool_calls=[call("add", a="x", b=1)], eval_count=20, eval_duration=2_000_000_000),
            reply(tool_calls=[call("add", a=2, b=3)], eval_count=10, eval_duration=1_000_000_000),
            reply("The sum is 5.", eval_count=30, eval_duration=1_000_000_000),
        ], on_event=seen.append)
        types = [e["type"] for e in result.events]
        self.assertEqual(types, [
            "model_request", "model_reply", "tool_call_proposed", "tool_call_rejected",
            "model_request", "model_reply", "tool_call_proposed", "tool_call_executed",
            "model_request", "model_reply", "final",
        ])
        self.assertEqual(seen, result.events)
        elapsed = [e["elapsed"] for e in result.events]
        self.assertEqual(elapsed, sorted(elapsed))
        request, first_reply = result.events[0], result.events[1]
        self.assertEqual((request["iteration"], request["tool_count"], request["message_count"]), (1, 1, 1))
        self.assertEqual(first_reply["eval_count"], 20)
        self.assertEqual(first_reply["eval_duration"], 2_000_000_000)
        self.assertEqual(first_reply["tokens_per_second"], 10.0)
        self.assertIn("wall_seconds", first_reply)
        self.assertEqual(first_reply["tool_call_count"], 1)
        rejected = result.events[3]
        self.assertEqual(rejected["reason"], "wrong_type")
        self.assertEqual(rejected["name"], "add")
        executed = result.events[7]
        self.assertEqual(executed["result"], {"ok": True, "result": {"sum": 5}})
        self.assertTrue(executed["ok"])
        self.assertIn("wall_seconds", executed)
        final = result.events[-1]
        self.assertEqual((final["status"], final["text"]), ("completed", "The sum is 5."))
        self.assertEqual(final["totals"], result.totals)

    def test_totals_accumulate_tokens_and_wall_time(self):
        result, _ = run([
            reply(tool_calls=[call("add", a=1, b=1)], eval_count=20, eval_duration=2_000_000_000),
            reply("2", eval_count=40, eval_duration=2_000_000_000),
        ])
        self.assertEqual(result.totals["eval_count"], 60)
        self.assertEqual(result.totals["eval_duration"], 4_000_000_000)
        self.assertEqual(result.totals["tokens_per_second"], 15.0)
        self.assertGreater(result.totals["wall_seconds"], 0)

    def test_missing_token_stats_are_none(self):
        bare = {"message": {"role": "assistant", "content": "hi"}, "done": True}
        result, _ = run([bare])
        model_reply = result.events[1]
        self.assertIsNone(model_reply["eval_count"])
        self.assertIsNone(model_reply["tokens_per_second"])
        self.assertIsNone(result.totals["tokens_per_second"])

    def test_thinking_text_is_never_stored(self):
        result, transport = run([
            reply(tool_calls=[call("add", a=1, b=1)], thinking=THINKING),
            reply("2", thinking=THINKING),
        ], think=True)
        dumped = json.dumps([result.events, result.calls, result.totals, result.final_text])
        self.assertNotIn("SECRET-CHAIN", dumped)
        self.assertEqual(result.events[1]["thinking_chars"], len(THINKING))
        self.assertEqual(result.totals["thinking_chars"], 2 * len(THINKING))
        for message in transport.requests[1]["messages"]:
            self.assertNotIn("thinking", message)

    def test_text_is_bounded_and_scrubbed(self):
        long_text = "word " * 2000 + LEAK
        result, _ = run([
            reply(long_text, tool_calls=[call("add", a=1, b=1)]),
            reply("Result at " + LEAK),
        ])
        dumped = json.dumps([result.events, result.calls, result.final_text])
        self.assertNotIn("/Users/tester", dumped)
        self.assertNotIn("sha256-", dumped)
        self.assertLessEqual(len(result.events[1]["text"]), tool_loop.MAX_TEXT_CHARS + 3)
        self.assertIn("[path]", result.final_text)

    def test_arguments_and_results_are_scrubbed_and_bounded(self):
        echo = Tool(name="echo", description="Echo.",
                    parameters={"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
                    handler=lambda args: {"echo": " ".join([args["text"]] * 3)})
        result, _ = run([reply(tool_calls=[call("echo", text=LEAK)]), reply("ok")], reg=registry(echo))
        dumped = json.dumps([result.events, result.calls])
        self.assertNotIn("/Users/tester", dumped)
        self.assertNotIn("sha256-", dumped)
        long_echo = registry(Tool(name="echo", description="Echo.", parameters=None,
                                  handler=lambda args: {"echo": "y" * 100_000}))
        result, _ = run([reply(tool_calls=[call("echo")]), reply("ok")], reg=long_echo)
        executed = next(e for e in result.events if e["type"] == "tool_call_executed")
        self.assertLessEqual(len(json.dumps(executed["result"])), tool_loop.MAX_EVENT_CHARS + 200)

    def test_event_callback_failures_do_not_break_the_loop(self):
        def broken(event):
            raise RuntimeError("ui exploded")

        result, _ = run([reply("hi")], on_event=broken)
        self.assertEqual(result.status, "completed")

    def test_result_is_json_serializable(self):
        result, _ = run([reply(tool_calls=[call("add", a=1, b=1)]), reply("2")])
        json.dumps(result.to_dict())
        self.assertEqual(result.to_dict()["status"], "completed")


class ChatTransportTests(unittest.TestCase):
    def make(self, replies=None, **kwargs):
        sent = []

        def post(path, payload=None):
            sent.append((path, copy.deepcopy(payload)))
            return replies.pop(0) if replies else reply("ok")

        return ChatTransport("http://127.0.0.1:11435", post=post, **kwargs), sent

    def test_loopback_only(self):
        for url in ("http://example.com:11435", "http://localhost:11435", "https://127.0.0.1", "http://10.0.0.5:11434",
                    "http://user:pw@127.0.0.1:11435", "http://127.0.0.1:11435/api"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                ChatTransport(url)
        self.assertEqual(ChatTransport("http://127.0.0.1:11435/").endpoint, "http://127.0.0.1:11435")
        self.assertEqual(ChatTransport("http://[::1]:11435").endpoint, "http://[::1]:11435")

    def test_cloud_tags_are_rejected(self):
        transport, sent = self.make()
        for tag in ("gemma4:cloud", "qwen3-coder-cloud", "bad tag", ""):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                transport.chat(tag, [{"role": "user", "content": "x"}])
        self.assertEqual(sent, [])

    def test_payload_defaults(self):
        transport, sent = self.make()
        transport.chat("gemma4:e4b", [{"role": "user", "content": "x"}], tools=[{"type": "function"}])
        path, payload = sent[0]
        self.assertEqual(path, "/api/chat")
        self.assertEqual(payload["model"], "gemma4:e4b")
        self.assertIs(payload["stream"], False)
        self.assertIs(payload["think"], False)
        self.assertEqual(payload["options"], {"num_ctx": 4096})
        self.assertEqual(payload["tools"], [{"type": "function"}])
        self.assertNotIn("keep_alive", payload)

    def test_payload_carries_num_ctx_seed_temperature_think_and_keep_alive(self):
        transport, sent = self.make(num_ctx=8192, seed=7, temperature=0, keep_alive="5m")
        transport.chat("gemma4:e4b", [{"role": "user", "content": "x"}], think=True)
        payload = sent[0][1]
        self.assertEqual(payload["options"], {"num_ctx": 8192, "seed": 7, "temperature": 0})
        self.assertIs(payload["think"], True)
        self.assertEqual(payload["keep_alive"], "5m")
        self.assertNotIn("tools", payload)

    def test_format_is_sent_only_when_given(self):
        transport, sent = self.make()
        schema = {"type": "object", "properties": {"label": {"type": "string", "enum": ["a", "b"]}}, "required": ["label"]}
        transport.chat("gemma4:e4b", [{"role": "user", "content": "x"}], format=schema)
        transport.chat("gemma4:e4b", [{"role": "user", "content": "x"}], format="json")
        transport.chat("gemma4:e4b", [{"role": "user", "content": "x"}])
        self.assertEqual(sent[0][1]["format"], schema)
        self.assertEqual(sent[1][1]["format"], "json")
        self.assertNotIn("format", sent[2][1])

    def test_invalid_options_are_rejected(self):
        for kwargs in ({"num_ctx": 0}, {"num_ctx": True}, {"num_ctx": "4096"}, {"seed": -1}, {"seed": 1.5},
                       {"temperature": 3}, {"temperature": True}, {"keep_alive": "forever"}, {"keep_alive": True},
                       {"timeout": 0}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                ChatTransport("http://127.0.0.1:11435", **kwargs)

    def test_messages_must_be_a_non_empty_list(self):
        transport, _ = self.make()
        with self.assertRaises(ValueError):
            transport.chat("gemma4:e4b", [])

    def test_unload_sends_keep_alive_zero(self):
        transport, sent = self.make([{"done": True}])
        transport.unload("gemma4:e4b")
        self.assertEqual(sent[0], ("/api/chat", {"model": "gemma4:e4b", "messages": [], "stream": False,
                                                  "keep_alive": 0}))

    def test_default_post_enforces_the_response_size_limit(self):
        class Oversized:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, limit):
                return b"x" * limit

        with patch("pudu_agent.gemma4_smoke.urlopen", return_value=Oversized()):
            transport = ChatTransport("http://127.0.0.1:11435")
            with self.assertRaises(OllamaError):
                transport.chat("gemma4:e4b", [{"role": "user", "content": "x"}])

    def test_run_tool_loop_works_through_chat_transport(self):
        transport, sent = self.make([reply(tool_calls=[call("add", a=2, b=3)]), reply("5")], seed=1)
        result = run_tool_loop(transport, "gemma4:e4b", registry(), [{"role": "user", "content": "2+3?"}])
        self.assertEqual(result.status, "completed")
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[1][1]["messages"][-1]["role"], "tool")
        self.assertEqual(sent[1][1]["options"]["seed"], 1)


@unittest.skipUnless(os.environ.get("PUDU_LIVE_OLLAMA") == "1", "set PUDU_LIVE_OLLAMA=1 to run against local Ollama")
class LiveSmokeTests(unittest.TestCase):
    def test_add_and_time_of_day_against_local_gemma4(self):
        url = os.environ.get("PUDU_OLLAMA_URL", "http://127.0.0.1:11435")
        transport = ChatTransport(url, num_ctx=4096, seed=7, temperature=0, keep_alive="2m", timeout=300)
        reg = registry(
            add_tool(),
            Tool(name="get_time_of_day", description="Return the current part of the day.", parameters=None,
                 handler=lambda args: {"part": "morning"}),
        )
        events = []
        try:
            result = run_tool_loop(
                transport, "gemma4:e4b", reg,
                [{"role": "user", "content": "Use the add tool to compute 17 + 25, then call get_time_of_day, "
                                             "then answer in one short sentence."}],
                max_iterations=6, on_event=events.append)
        finally:
            transport.unload("gemma4:e4b")
        print("LIVE", json.dumps(result.to_dict(), ensure_ascii=False))
        self.assertIn(result.status, {"completed", "max_iterations"})
        executed = [c for c in result.calls if c["state"] == "executed"]
        self.assertTrue(any(c["name"] == "add" and c["result"]["result"]["sum"] == 42 for c in executed))


if __name__ == "__main__":
    unittest.main()
