import copy
import json
import unittest

from pudu_agent import json_task
from pudu_agent.json_task import JsonTaskError, build_chat, run_json_task, validate_answer
from pudu_agent.model_client import OllamaError
from pudu_agent.tool_loop import ChatTransport

LABELS = ["bugfix", "feature", "docs"]
SCHEMA = {
    "type": "object",
    "properties": {
        "label": {"type": "string", "enum": LABELS},
        "reason": {"type": "string", "minLength": 3, "maxLength": 20},
    },
    "required": ["label", "reason"],
}
MESSAGES = [{"role": "user", "content": "Clasifica: arregla un error"}]


def reply(content, eval_count=10, eval_duration=500_000_000, prompt_eval_count=40, load_duration=0):
    return {"model": "gemma4:e4b", "message": {"role": "assistant", "content": content}, "done": True,
            "eval_count": eval_count, "eval_duration": eval_duration, "prompt_eval_count": prompt_eval_count,
            "load_duration": load_duration, "total_duration": 900_000_000}


class FakeChat:
    def __init__(self, replies):
        self.replies = list(replies)
        self.sent = []

    def chat(self, model, messages, tools=None, think=False, format=None):
        self.sent.append({"model": model, "messages": copy.deepcopy(messages), "format": copy.deepcopy(format),
                          "think": think})
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def kinds(result):
    return [error["kind"] for error in result["errors"]]


class ValidateAnswerTests(unittest.TestCase):
    def test_valid_answer_returns_the_value(self):
        value, errors = validate_answer('{"label": "bugfix", "reason": "corrige"}', SCHEMA)
        self.assertEqual(errors, [])
        self.assertEqual(value, {"label": "bugfix", "reason": "corrige"})

    def test_not_json_and_not_an_object(self):
        for text in ("", "bugfix", "{'label': 'bugfix'}", '{"label": "bugfix"', "[1, 2]", '"bugfix"', "7", "null"):
            with self.subTest(text=text):
                value, errors = validate_answer(text, SCHEMA)
                self.assertIsNone(value)
                self.assertIn(errors[0]["kind"], {"not_json", "not_object"})
        self.assertEqual(validate_answer("[1]", SCHEMA)[1][0]["kind"], "not_object")
        self.assertEqual(validate_answer("nope", SCHEMA)[1][0]["kind"], "not_json")

    def test_exact_key_set_is_enforced(self):
        _, missing = validate_answer('{"label": "bugfix"}', SCHEMA)
        self.assertEqual([(e["kind"], e["field"]) for e in missing], [("missing_key", "reason")])
        _, extra = validate_answer('{"label": "bugfix", "reason": "corrige", "score": 1}', SCHEMA)
        self.assertEqual([(e["kind"], e["field"]) for e in extra], [("unexpected_key", "score")])

    def test_types_are_checked_and_bool_is_not_a_number(self):
        _, errors = validate_answer('{"label": 3, "reason": "corrige"}', SCHEMA)
        self.assertEqual([(e["kind"], e["field"]) for e in errors], [("wrong_type", "label")])
        numeric = {"type": "object", "properties": {"n": {"type": "integer"}, "x": {"type": "number"},
                                                     "b": {"type": "boolean"}}, "required": ["n", "x", "b"]}
        self.assertEqual(validate_answer('{"n": 3, "x": 2.5, "b": true}', numeric)[1], [])
        _, bad = validate_answer('{"n": true, "x": "2", "b": 1}', numeric)
        self.assertEqual(sorted(e["field"] for e in bad), ["b", "n", "x"])
        self.assertTrue(all(e["kind"] == "wrong_type" for e in bad))
        _, floaty = validate_answer('{"n": 3.0, "x": 1, "b": false}', numeric)
        self.assertEqual([(e["kind"], e["field"]) for e in floaty], [("wrong_type", "n")])

    def test_enum_violation_is_caught_even_when_the_json_is_well_formed(self):
        for label in ("Bugfix", "bug", "bugfix ", "fix", ""):
            with self.subTest(label=label):
                value, errors = validate_answer(json.dumps({"label": label, "reason": "corrige"}), SCHEMA)
                self.assertEqual([(e["kind"], e["field"]) for e in errors], [("enum_violation", "label")])
                self.assertEqual(errors[0]["allowed"], LABELS)
                self.assertIsNone(value)

    def test_string_bounds(self):
        _, short = validate_answer('{"label": "docs", "reason": "ab"}', SCHEMA)
        self.assertEqual([(e["kind"], e["field"]) for e in short], [("too_short", "reason")])
        _, long = validate_answer(json.dumps({"label": "docs", "reason": "x" * 21}), SCHEMA)
        self.assertEqual([(e["kind"], e["field"]) for e in long], [("too_long", "reason")])
        self.assertEqual(validate_answer(json.dumps({"label": "docs", "reason": "x" * 20}), SCHEMA)[1], [])
        self.assertEqual(validate_answer(json.dumps({"label": "docs", "reason": "x" * 3}), SCHEMA)[1], [])

    def test_strings_without_a_bound_use_the_default_maximum(self):
        loose = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}
        _, errors = validate_answer(json.dumps({"text": "x" * (json_task.DEFAULT_MAX_STRING + 1)}), loose)
        self.assertEqual(kinds({"errors": errors}), ["too_long"])

    def test_schema_must_be_a_supported_object_schema(self):
        for bad in (None, [], {"type": "array"}, {"type": "object", "properties": []},
                    {"type": "object", "properties": {"a": {"type": "array"}}},
                    {"type": "object", "properties": {"a": {"type": "string", "pattern": "x"}}},
                    {"type": "object", "properties": {"a": {"type": "string", "enum": []}}},
                    {"type": "object", "properties": {"a": {"type": "integer", "enum": ["x"]}}},
                    {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["b"]},
                    {"type": "object", "properties": {"a": {"type": "string", "minLength": 5, "maxLength": 2}}}):
            with self.subTest(schema=bad), self.assertRaises(ValueError):
                validate_answer("{}", bad)

    def test_all_errors_are_reported_together(self):
        _, errors = validate_answer('{"label": "nope", "reason": "x", "score": 1}', SCHEMA)
        self.assertEqual(sorted(kinds({"errors": errors})), ["enum_violation", "too_short", "unexpected_key"])


class RunJsonTaskTests(unittest.TestCase):
    def test_valid_run_returns_value_timing_and_tokens(self):
        chat = FakeChat([reply('{"label": "bugfix", "reason": "corrige un error"}', eval_count=20,
                               eval_duration=1_000_000_000, prompt_eval_count=60, load_duration=2_000_000_000)])
        clock = iter([10.0, 11.5])
        result = run_json_task(chat, "gemma4:e4b", MESSAGES, SCHEMA, clock=lambda: next(clock))
        self.assertTrue(result["valid"])
        self.assertEqual(result["value"], {"label": "bugfix", "reason": "corrige un error"})
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["timing"], {"wall_seconds": 1.5, "load_seconds": 2.0})
        self.assertEqual(result["tokens"], {"eval_count": 20, "prompt_eval_count": 60, "eval_duration": 1_000_000_000,
                                            "tokens_per_second": 20.0})
        self.assertEqual(result["raw_bounded"], '{"label": "bugfix", "reason": "corrige un error"}')

    def test_the_schema_goes_as_format_and_json_mode_is_available(self):
        chat = FakeChat([reply('{"label": "docs", "reason": "documenta"}')] * 2)
        run_json_task(chat, "gemma4:e4b", MESSAGES, SCHEMA)
        run_json_task(chat, "gemma4:e4b", MESSAGES, SCHEMA, format_mode="json")
        self.assertEqual(chat.sent[0]["format"], SCHEMA)
        self.assertEqual(chat.sent[1]["format"], "json")
        self.assertIs(chat.sent[0]["think"], False)
        with self.assertRaises(ValueError):
            run_json_task(chat, "gemma4:e4b", MESSAGES, SCHEMA, format_mode="regex")

    def test_well_formed_but_wrong_enum_is_invalid_not_an_error(self):
        chat = FakeChat([reply('{"label": "arreglo", "reason": "corrige"}')])
        result = run_json_task(chat, "gemma4:e4b", MESSAGES, SCHEMA)
        self.assertFalse(result["valid"])
        self.assertIsNone(result["value"])
        self.assertEqual(kinds(result), ["enum_violation"])
        self.assertIn("arreglo", result["raw_bounded"])

    def test_transport_failure_is_returned_as_an_invalid_result(self):
        chat = FakeChat([OllamaError("Ollama request failed: HTTP Error 500")])
        result = run_json_task(chat, "gemma4:e4b", MESSAGES, SCHEMA)
        self.assertFalse(result["valid"])
        self.assertEqual(kinds(result), ["transport_error"])
        self.assertEqual(result["raw_bounded"], "")
        self.assertIsNone(result["tokens"]["eval_count"])

    def test_raw_output_is_scrubbed_and_bounded(self):
        leak = "/Users/tester/project/a.py sha256-" + "ab" * 32
        chat = FakeChat([reply(leak + " " + "z" * 2000)])
        result = run_json_task(chat, "gemma4:e4b", MESSAGES, SCHEMA)
        self.assertNotIn("/Users", result["raw_bounded"])
        self.assertNotIn("sha256-ab", result["raw_bounded"])
        self.assertLessEqual(len(result["raw_bounded"]), json_task.MAX_RAW_CHARS + 3)

    def test_missing_message_is_a_transport_error(self):
        chat = FakeChat([{"done": True}])
        result = run_json_task(chat, "gemma4:e4b", MESSAGES, SCHEMA)
        self.assertEqual(kinds(result), ["transport_error"])

    def test_cloud_tags_and_bad_input_are_rejected_before_any_request(self):
        chat = FakeChat([])
        for tag in ("gemma4:cloud", "qwen3-coder-cloud", "bad tag", ""):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                run_json_task(chat, tag, MESSAGES, SCHEMA)
        with self.assertRaises(ValueError):
            run_json_task(chat, "gemma4:e4b", [], SCHEMA)
        with self.assertRaises(ValueError):
            run_json_task(chat, "gemma4:e4b", MESSAGES, {"type": "array"})
        self.assertEqual(chat.sent, [])

    def test_a_non_object_wall_reply_is_not_trusted(self):
        chat = FakeChat([reply('{"label": "bugfix", "reason": "corrige"}', eval_count=True, eval_duration=-5)])
        result = run_json_task(chat, "gemma4:e4b", MESSAGES, SCHEMA)
        self.assertTrue(result["valid"])
        self.assertIsNone(result["tokens"]["eval_count"])
        self.assertIsNone(result["tokens"]["tokens_per_second"])


REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "risk": {"type": "string", "enum": ["low", "medium", "high"]},
        "findings": {
            "type": "array", "maxItems": 2,
            "items": {"type": "object", "properties": {"line": {"type": "integer"},
                                                       "kind": {"type": "string", "enum": ["bug", "style"]},
                                                       "message": {"type": "string", "maxLength": 10}},
                      "required": ["line", "kind", "message"]},
        },
    },
    "required": ["risk", "findings"],
}


def review(findings, risk="low"):
    return json.dumps({"risk": risk, "findings": findings})


class ArrayFieldTests(unittest.TestCase):
    def test_a_valid_array_of_objects_is_returned_as_data(self):
        text = review([{"line": 3, "kind": "bug", "message": "uno"}, {"line": 9, "kind": "style", "message": "dos"}])
        value, errors = validate_answer(text, REVIEW_SCHEMA)
        self.assertEqual(errors, [])
        self.assertEqual(value["findings"][1], {"line": 9, "kind": "style", "message": "dos"})
        self.assertEqual(validate_answer(review([]), REVIEW_SCHEMA)[1], [])

    def test_item_problems_carry_an_indexed_field_path(self):
        text = review([{"line": 3, "kind": "bug", "message": "uno"}, {"line": "9", "kind": "oops", "message": "x" * 11}])
        value, errors = validate_answer(text, REVIEW_SCHEMA)
        self.assertIsNone(value)
        self.assertEqual(sorted((e["kind"], e["field"]) for e in errors),
                         [("enum_violation", "findings[1].kind"), ("too_long", "findings[1].message"),
                          ("wrong_type", "findings[1].line")])

    def test_item_keys_are_exact(self):
        _, errors = validate_answer(review([{"line": 3, "kind": "bug"}, {"line": 1, "kind": "bug", "message": "a", "x": 1}]),
                                    REVIEW_SCHEMA)
        self.assertEqual(sorted((e["kind"], e["field"]) for e in errors),
                         [("missing_key", "findings[0].message"), ("unexpected_key", "findings[1].x")])

    def test_array_length_and_item_type_are_enforced(self):
        full = {"line": 1, "kind": "bug", "message": "a"}
        _, long = validate_answer(review([full, full, full]), REVIEW_SCHEMA)
        self.assertEqual([(e["kind"], e["field"]) for e in long], [("too_many_items", "findings")])
        _, scalar = validate_answer(review(["bug"]), REVIEW_SCHEMA)
        self.assertEqual([(e["kind"], e["field"]) for e in scalar], [("wrong_type", "findings[0]")])
        _, notlist = validate_answer(json.dumps({"risk": "low", "findings": {"a": 1}}), REVIEW_SCHEMA)
        self.assertEqual([(e["kind"], e["field"]) for e in notlist], [("wrong_type", "findings")])
        minimum = copy.deepcopy(REVIEW_SCHEMA)
        minimum["properties"]["findings"]["minItems"] = 1
        self.assertEqual([e["kind"] for e in validate_answer(review([]), minimum)[1]], ["too_few_items"])

    def test_the_array_schema_must_be_well_formed(self):
        def with_findings(**spec):
            return {"type": "object", "properties": {"findings": spec}, "required": ["findings"]}

        item = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]}
        for bad in (with_findings(type="array"),
                    with_findings(type="array", items={"type": "string"}),
                    with_findings(type="array", items=item, maxItems=-1),
                    with_findings(type="array", items=item, minItems=3, maxItems=2),
                    with_findings(type="array", items=item, enum=[[]]),
                    with_findings(type="array", items={"type": "object", "properties": {"b": {"type": "array", "items": item}}}),
                    with_findings(type="array", items={"type": "object", "properties": {"b": {"type": "string", "pattern": "x"}}}),
                    {"type": "object", "properties": {"s": {"type": "string", "maxItems": 2}}}):
            with self.subTest(schema=bad), self.assertRaises(ValueError):
                validate_answer("{}", bad)

    def test_run_json_task_sends_the_array_schema_and_reports_the_indexed_error(self):
        chat = FakeChat([reply(review([{"line": 3, "kind": "oops", "message": "uno"}]))])
        result = run_json_task(chat, "gemma4:e4b", MESSAGES, REVIEW_SCHEMA)
        self.assertEqual(chat.sent[0]["format"], REVIEW_SCHEMA)
        self.assertFalse(result["valid"])
        self.assertEqual(result["errors"][0]["field"], "findings[0].kind")


class BuildChatTests(unittest.TestCase):
    def test_build_chat_is_loopback_only_and_carries_seed_temperature_and_context(self):
        sent = []
        chat = build_chat("http://127.0.0.1:11435", seed=7, temperature=0.7, post=lambda path, payload=None: sent.append(payload) or reply("{}"))
        self.assertIsInstance(chat, ChatTransport)
        chat.chat("gemma4:e4b", MESSAGES, format="json")
        self.assertEqual(sent[0]["options"], {"num_ctx": 4096, "seed": 7, "temperature": 0.7})
        self.assertEqual(sent[0]["format"], "json")
        for url in ("http://example.com:11435", "http://localhost:11435", "https://127.0.0.1"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                build_chat(url, seed=1, temperature=0)
        self.assertEqual(json_task.NUM_CTX, 4096)


if __name__ == "__main__":
    unittest.main()
