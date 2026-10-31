import base64
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zlib

from pudu_agent import gemma4_smoke

THINKING_TEXT = "SECRET-CHAIN-OF-THOUGHT " * 20
FAKE_BLOB = "/Users/tester/.ollama/models/blobs/sha256-" + "ab" * 32


def _png(width=3, height=2):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + b"\xff\x00\x00" * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def _chat_reply(content="respuesta", thinking="", tool_calls=None, eval_count=210, eval_duration=10_000_000_000,
                load_duration=2_500_000_000):
    message = {"role": "assistant", "content": content}
    if thinking:
        message["thinking"] = thinking
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {"model": "gemma4:e4b", "message": message, "done": True, "eval_count": eval_count,
            "eval_duration": eval_duration, "load_duration": load_duration}


SHOW = {
    "details": {"family": "gemma4", "parameter_size": "7.5B", "quantization_level": "Q4_K_M",
                "format": "gguf", "families": ["gemma4"]},
    "model_info": {"general.architecture": "gemma4", "gemma4.context_length": 131072,
                   "general.file_path": FAKE_BLOB},
    "capabilities": ["completion", "vision", "audio", "tools", "thinking"],
    "modelfile": f"FROM {FAKE_BLOB}",
}


class FakeTransport:
    """Records every request and answers from a per-path script, with no network."""

    def __init__(self, chat_replies=None, show=SHOW, version="0.30.11"):
        self.calls = []
        self.chat_replies = list(chat_replies or [])
        self.show = show
        self.version = version

    def __call__(self, path, payload=None):
        self.calls.append((path, payload))
        if path == "/api/version":
            return {"version": self.version}
        if path == "/api/show":
            return self.show
        if path == "/api/chat":
            return self.chat_replies.pop(0) if self.chat_replies else _chat_reply()
        raise AssertionError(f"unexpected path {path}")

    def chats(self):
        return [payload for path, payload in self.calls if path == "/api/chat"]


def _run(transport=None, **overrides):
    transport = transport or FakeTransport()
    ticks = iter(float(n) for n in range(0, 1000, 3))
    kwargs = dict(transport=transport, model="gemma4:e4b", image_bytes=_png(), image_name="gemma4-vision-input.png",
                  machine="Mac mini M4 16 GB", today=lambda: "2026-10-31", clock=lambda: next(ticks))
    kwargs.update(overrides)
    return gemma4_smoke.collect_smoke(**kwargs), transport


class EndpointTests(unittest.TestCase):
    def test_non_loopback_ollama_urls_are_rejected(self):
        for url in ("http://example.com:11434", "http://192.168.1.5:11434", "https://127.0.0.1:11435",
                    "http://localhost.evil.test:11434", "http://127.0.0.1:11435/api"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                gemma4_smoke.build_transport(url)

    def test_loopback_url_is_accepted_and_normalised(self):
        self.assertEqual(gemma4_smoke.build_transport("http://127.0.0.1:11435/").endpoint, "http://127.0.0.1:11435")

    def test_cloud_model_tags_are_rejected(self):
        for tag in ("gemma4:cloud", "gpt-oss-cloud", "", "bad tag"):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                gemma4_smoke.validate_model(tag)
        self.assertEqual(gemma4_smoke.validate_model("gemma4:e4b"), "gemma4:e4b")

    def test_main_rejects_a_non_loopback_url_before_any_request(self):
        with patch.object(gemma4_smoke, "build_transport", wraps=gemma4_smoke.build_transport), \
                patch("sys.stderr", new_callable=io.StringIO), self.assertRaises(SystemExit) as caught:
            gemma4_smoke.main(["--ollama-url", "http://example.com:11434"])
        self.assertEqual(caught.exception.code, 2)


class PayloadTests(unittest.TestCase):
    def setUp(self):
        _, self.transport = _run()
        self.text, self.vision, self.tools, self.thinking = self.transport.chats()

    def test_every_probe_is_a_non_streaming_chat_request_for_the_model(self):
        self.assertEqual(len(self.transport.chats()), 4)
        for payload in self.transport.chats():
            self.assertEqual(payload["model"], "gemma4:e4b")
            self.assertIs(payload["stream"], False)
            self.assertEqual(len(payload["messages"]), 1)
            self.assertEqual(payload["messages"][0]["role"], "user")

    def test_text_probe_disables_thinking_and_carries_no_image_or_tools(self):
        self.assertIs(self.text["think"], False)
        self.assertEqual(self.text["messages"][0]["content"], "En dos frases: qué es un AST en Python?")
        self.assertNotIn("images", self.text["messages"][0])
        self.assertNotIn("tools", self.text)

    def test_vision_probe_sends_the_screenshot_as_base64(self):
        self.assertIs(self.vision["think"], False)
        self.assertEqual(self.vision["messages"][0]["content"],
                         "Describe en 3 viñetas qué muestra esta captura de pantalla.")
        self.assertEqual([base64.b64decode(item) for item in self.vision["messages"][0]["images"]], [_png()])

    def test_tools_probe_declares_exactly_one_search_code_function(self):
        self.assertIs(self.tools["think"], False)
        self.assertEqual(self.tools["messages"][0]["content"],
                         "Encuentra dónde se define la función generate en src/transformers/generation.")
        self.assertEqual(len(self.tools["tools"]), 1)
        function = self.tools["tools"][0]
        self.assertEqual(function["type"], "function")
        self.assertEqual(function["function"]["name"], "search_code")
        parameters = function["function"]["parameters"]
        self.assertEqual(set(parameters["properties"]), {"pattern", "path"})
        self.assertEqual(parameters["required"], ["pattern", "path"])

    def test_thinking_probe_enables_thinking(self):
        self.assertIs(self.thinking["think"], True)
        self.assertEqual(self.thinking["messages"][0]["content"],
                         "Un PR cambia la firma de GenerationMixin.generate. Nombra 2 riesgos, una línea cada uno.")

    def test_probes_run_in_a_fixed_order(self):
        smoke, _ = _run()
        self.assertEqual(list(smoke["probes"]), ["text", "vision", "tools", "thinking"])


class MeasurementTests(unittest.TestCase):
    def test_tokens_per_second_is_eval_count_over_eval_duration(self):
        self.assertEqual(gemma4_smoke.tokens_per_second(_chat_reply(eval_count=212, eval_duration=10_000_000_000)), 21.2)
        self.assertEqual(gemma4_smoke.tokens_per_second(_chat_reply(eval_count=167, eval_duration=10_000_000_000)), 16.7)

    def test_tokens_per_second_is_none_without_usable_counters(self):
        for reply in ({"eval_count": 5}, {"eval_duration": 0, "eval_count": 5}, {"eval_count": 0, "eval_duration": 9},
                      {"eval_count": "x", "eval_duration": 9}, {}):
            with self.subTest(reply=reply):
                self.assertIsNone(gemma4_smoke.tokens_per_second(reply))

    def test_probe_records_rate_load_wall_and_prompt(self):
        replies = [_chat_reply(eval_count=212, load_duration=13_300_000_000)] + [_chat_reply()] * 3
        smoke, _ = _run(FakeTransport(replies))
        text = smoke["probes"]["text"]
        self.assertEqual(text["tokens_per_second"], 21.2)
        self.assertEqual(text["eval_count"], 212)
        self.assertEqual(text["load_seconds"], 13.3)
        self.assertEqual(text["wall_seconds"], 3.0)
        self.assertEqual(text["prompt"], "En dos frases: qué es un AST en Python?")
        self.assertIs(text["think"], False)
        self.assertEqual(text["answer"], "respuesta")
        self.assertIs(text["answer_truncated"], False)

    def test_long_answers_are_truncated_to_the_bound(self):
        long = "a" * (gemma4_smoke.MAX_ANSWER_CHARS + 500)
        smoke, _ = _run(FakeTransport([_chat_reply(content=long)] * 4))
        text = smoke["probes"]["text"]
        self.assertEqual(len(text["answer"]), gemma4_smoke.MAX_ANSWER_CHARS)
        self.assertIs(text["answer_truncated"], True)

    def test_tool_calls_are_recorded_only_for_the_tools_probe(self):
        call = {"function": {"name": "search_code", "arguments": {"pattern": "def generate",
                                                                   "path": "src/transformers/generation"}}}
        replies = [_chat_reply(), _chat_reply(), _chat_reply(content="", tool_calls=[call]), _chat_reply()]
        smoke, _ = _run(FakeTransport(replies))
        self.assertEqual(smoke["probes"]["tools"]["tool_calls"],
                         [{"name": "search_code", "arguments": {"pattern": "def generate",
                                                                "path": "src/transformers/generation"}}])
        for name in ("text", "vision", "thinking"):
            self.assertNotIn("tool_calls", smoke["probes"][name])


class ThinkingTests(unittest.TestCase):
    def test_only_the_thinking_character_count_is_kept(self):
        replies = [_chat_reply()] * 3 + [_chat_reply(content="1. Riesgo A\n2. Riesgo B", thinking=THINKING_TEXT)]
        smoke, _ = _run(FakeTransport(replies))
        thinking = smoke["probes"]["thinking"]
        self.assertEqual(thinking["thinking_chars"], len(THINKING_TEXT))
        self.assertEqual(thinking["answer"], "1. Riesgo A\n2. Riesgo B")
        self.assertNotIn("SECRET-CHAIN-OF-THOUGHT", json.dumps(smoke, ensure_ascii=False))
        self.assertNotIn("thinking", {key for probe in smoke["probes"].values() for key in probe} - {"thinking_chars"})

    def test_probes_without_thinking_report_zero_characters(self):
        smoke, _ = _run()
        self.assertEqual({probe["thinking_chars"] for probe in smoke["probes"].values()}, {0})


class MetadataTests(unittest.TestCase):
    def test_model_metadata_comes_from_api_show(self):
        smoke, transport = _run()
        self.assertEqual(smoke["model"], {
            "tag": "gemma4:e4b", "architecture": "gemma4", "parameter_size": "7.5B", "quantization": "Q4_K_M",
            "context_length": 131072, "capabilities": ["completion", "vision", "audio", "tools", "thinking"]})
        self.assertIn(("/api/show", {"model": "gemma4:e4b"}), transport.calls)

    def test_context_length_is_found_under_any_architecture_prefix(self):
        show = dict(SHOW, model_info={"general.architecture": "other", "other.context_length": 4096})
        smoke, _ = _run(FakeTransport(show=show))
        self.assertEqual(smoke["model"]["context_length"], 4096)

    def test_version_machine_and_capture_date_are_recorded(self):
        smoke, _ = _run()
        self.assertEqual(smoke["ollama_version"], "0.30.11")
        self.assertEqual(smoke["machine"], "Mac mini M4 16 GB")
        self.assertEqual(smoke["captured"], "2026-10-31")

    def test_image_input_records_name_size_and_dimensions_only(self):
        smoke, _ = _run()
        self.assertEqual(smoke["image"], {"file": "gemma4-vision-input.png", "bytes": len(_png()),
                                          "width": 3, "height": 2})
        self.assertNotIn(base64.b64encode(_png()).decode(), json.dumps(smoke))

    def test_non_png_images_are_rejected(self):
        with self.assertRaises(ValueError):
            gemma4_smoke.png_dimensions(b"not a png")

    def test_default_capture_date_is_the_utc_iso_date(self):
        self.assertRegex(gemma4_smoke.utc_today(), r"^\d{4}-\d{2}-\d{2}$")


class SchemaTests(unittest.TestCase):
    def test_schema_id_and_labels(self):
        smoke, _ = _run()
        self.assertEqual(smoke["schema"], "pudu.gemma4-smoke/v1")
        self.assertEqual(gemma4_smoke.SMOKE_SCHEMA, "pudu.gemma4-smoke/v1")
        labels = smoke["labels"]
        self.assertIn("single smoke run", labels["measurement"])
        self.assertIn("not a llama-bench benchmark", labels["measurement"])
        self.assertIn("declared by capabilities", labels["audio"])
        self.assertIn("not exercised", labels["audio"])


class RedactionTests(unittest.TestCase):
    def test_paths_and_blob_digests_never_reach_the_output(self):
        leaky = _chat_reply(content=f"Vea {FAKE_BLOB} y /Users/tester/proyecto/app.py", thinking="")
        show = dict(SHOW, details=dict(SHOW["details"], quantization_level=f"Q4 {FAKE_BLOB}"))
        smoke, _ = _run(FakeTransport([leaky] * 4, show=show))
        text = json.dumps(smoke, ensure_ascii=False)
        self.assertIsNone(gemma4_smoke.find_forbidden(text))
        self.assertNotIn("sha256-", text)
        self.assertNotIn("/Users", text)
        self.assertIn("[path]", smoke["probes"]["text"]["answer"])

    def test_tool_call_arguments_are_redacted_too(self):
        call = {"function": {"name": "search_code", "arguments": {"pattern": "x", "path": "/Users/tester/repo/src"}}}
        smoke, _ = _run(FakeTransport([_chat_reply(), _chat_reply(), _chat_reply(tool_calls=[call]), _chat_reply()]))
        self.assertNotIn("/Users", json.dumps(smoke))

    def test_write_refuses_content_that_still_holds_a_forbidden_fragment(self):
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(ValueError):
            gemma4_smoke.write_smoke({"schema": gemma4_smoke.SMOKE_SCHEMA, "leak": "/Users/x/y"}, Path(folder) / "o.json")


class SerializationTests(unittest.TestCase):
    def test_output_is_sorted_indented_and_newline_terminated(self):
        smoke, _ = _run()
        with tempfile.TemporaryDirectory() as folder:
            path = gemma4_smoke.write_smoke(smoke, Path(folder) / "nested" / "smoke.json")
            text = Path(path).read_text(encoding="utf-8")
        self.assertTrue(text.endswith("}\n"))
        self.assertEqual(text, json.dumps(smoke, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        self.assertIn('\n  "captured"', text)

    def test_two_identical_runs_serialise_to_identical_bytes(self):
        outputs = []
        for _ in range(2):
            smoke, _ = _run()
            with tempfile.TemporaryDirectory() as folder:
                outputs.append(Path(gemma4_smoke.write_smoke(smoke, Path(folder) / "o.json")).read_bytes())
        self.assertEqual(outputs[0], outputs[1])


class MainTests(unittest.TestCase):
    def test_main_writes_the_evidence_file_through_the_injected_transport(self):
        transport = FakeTransport()
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder) / "shot.png"
            image.write_bytes(_png())
            out = Path(folder) / "smoke.json"
            with patch.object(gemma4_smoke, "build_transport", return_value=transport):
                self.assertEqual(gemma4_smoke.main(["--image", str(image), "--out", str(out),
                                                    "--machine", "Test box"]), 0)
            written = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(written["machine"], "Test box")
        self.assertEqual(written["image"]["file"], "shot.png")
        self.assertEqual(written["schema"], "pudu.gemma4-smoke/v1")

    def test_defaults_target_the_isolated_loopback_ollama_and_the_default_machine_label(self):
        args = gemma4_smoke.parse_args([])
        self.assertEqual(args.ollama_url, "http://127.0.0.1:11435")
        self.assertEqual(args.model, "gemma4:e4b")
        self.assertEqual(args.machine, "Mac mini M4 16 GB")
        self.assertEqual(args.out, gemma4_smoke.DEFAULT_OUTPUT)
        self.assertEqual(args.image, gemma4_smoke.DEFAULT_IMAGE)


class TransportTests(unittest.TestCase):
    def test_transport_posts_json_to_the_loopback_endpoint_and_parses_the_reply(self):
        seen = {}

        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def fake_urlopen(request, timeout):
            seen.update(url=request.full_url, method=request.get_method(), data=request.data, timeout=timeout)
            return Response(b'{"version": "0.30.11"}')

        with patch.object(gemma4_smoke, "urlopen", fake_urlopen):
            transport = gemma4_smoke.build_transport("http://127.0.0.1:11435", timeout=600)
            self.assertEqual(transport("/api/version"), {"version": "0.30.11"})
            self.assertEqual(seen["method"], "GET")
            transport("/api/show", {"model": "gemma4:e4b"})
        self.assertEqual(seen["url"], "http://127.0.0.1:11435/api/show")
        self.assertEqual(seen["method"], "POST")
        self.assertEqual(json.loads(seen["data"]), {"model": "gemma4:e4b"})
        self.assertEqual(seen["timeout"], 600)


if __name__ == "__main__":
    unittest.main()
