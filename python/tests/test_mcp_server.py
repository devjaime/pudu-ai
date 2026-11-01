import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pudu_agent import mcp_server

CORE = '''\
class Base:
    def run(self):
        return helper()


def helper():
    return 1
'''

UTILS = '''\
from pkg.core import Base, helper


class Mixin:
    def generate(self, prompt):
        return helper()
'''

MODEL = '''\
from pkg.gen.utils import Mixin


class ModelA(Mixin):
    def go(self):
        return self.generate("x")
'''

NEW_TOOLS = ("pudu_find_symbol", "pudu_who_imports", "pudu_who_calls", "pudu_read_lines")


def frame(payload):
    raw = json.dumps(payload).encode("utf-8")
    return f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii") + raw


def parse_frames(data):
    messages = []
    while data:
        head, _, rest = data.partition(b"\r\n\r\n")
        length = int(head.split(b":", 1)[1])
        messages.append(json.loads(rest[:length].decode("utf-8")))
        data = rest[length:]
    return messages


def serve(*requests):
    stdin = io.BytesIO(b"".join(frame(request) for request in requests))
    stdout = io.BytesIO()
    mcp_server.serve(stdin, stdout)
    return parse_frames(stdout.getvalue())


def call(name, arguments, req_id=1):
    return {"jsonrpc": "2.0", "id": req_id, "method": "tools/call", "params": {"name": name, "arguments": arguments}}


class RepoCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve() / "repo"
        for rel, text in {"src/pkg/__init__.py": "", "src/pkg/core.py": CORE, "src/pkg/gen/__init__.py": "",
                          "src/pkg/gen/utils.py": UTILS, "src/pkg/models/__init__.py": "", "src/pkg/models/a.py": MODEL}.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf8")
        self.outside = Path(self.tmp.name).resolve() / "secret.txt"
        self.outside.write_text("TOP-SECRET\n", encoding="utf8")
        env = mock.patch.dict(os.environ, {mcp_server.ENV_REPO: str(self.root)})
        env.start()
        self.addCleanup(env.stop)
        mcp_server.reset_cache()

    def run_tool(self, name, arguments):
        (response,) = serve(call(name, arguments))
        return response

    def payload(self, response):
        self.assertNotIn("error", response)
        text = response["result"]["content"][0]["text"]
        return response["result"].get("isError", False), json.loads(text)


class ProtocolTests(RepoCase):
    def test_initialize_and_tools_list_over_framed_json_rpc(self):
        responses = serve({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                          {"jsonrpc": "2.0", "method": "notifications/initialized"},
                          {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertEqual([item["id"] for item in responses], [1, 2])
        self.assertEqual(responses[0]["result"]["serverInfo"]["name"], "pudu-ai")
        names = [tool["name"] for tool in responses[1]["result"]["tools"]]
        self.assertEqual(names, ["pudu_repo_search", "pudu_repo_graph", *NEW_TOOLS])

    def test_every_new_tool_has_a_closed_object_schema_with_bounds(self):
        (response,) = serve({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tools = {tool["name"]: tool for tool in response["result"]["tools"]}
        for name in NEW_TOOLS:
            with self.subTest(name=name):
                schema = tools[name]["inputSchema"]
                self.assertEqual(schema["type"], "object")
                self.assertTrue(schema["required"])
                self.assertNotIn("repo", schema["properties"], "the repository root is fixed by the server environment")
                self.assertTrue(tools[name]["description"].strip())
        read = tools["pudu_read_lines"]["inputSchema"]["properties"]
        self.assertEqual(read["start"]["minimum"], 1)
        self.assertIn("maximum", read["end"])
        self.assertEqual(tools["pudu_find_symbol"]["inputSchema"]["properties"]["kind"]["enum"], ["class", "function", "method"])

    def test_without_a_fixed_root_the_repo_argument_is_offered(self):
        with mock.patch.dict(os.environ, clear=False):
            os.environ.pop(mcp_server.ENV_REPO)
            (response,) = serve({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tools = {tool["name"]: tool for tool in response["result"]["tools"]}
        for name in NEW_TOOLS:
            self.assertIn("repo", tools[name]["inputSchema"]["properties"])

    def test_unknown_tool_and_unknown_method_are_json_rpc_errors(self):
        responses = serve(call("pudu_nope", {}, 7), {"jsonrpc": "2.0", "id": 8, "method": "resources/list"})
        self.assertIn("unknown tool", responses[0]["error"]["message"])
        self.assertIn("unknown method", responses[1]["error"]["message"])


class FindSymbolTests(RepoCase):
    def test_finds_a_method_with_lines(self):
        is_error, data = self.payload(self.run_tool("pudu_find_symbol", {"name": "Mixin.generate"}))
        self.assertFalse(is_error)
        self.assertEqual(data["definitions"][0]["path"], "src/pkg/gen/utils.py")
        self.assertEqual(data["definitions"][0]["line"], 5)
        self.assertEqual(data["definitions"][0]["kind"], "method")

    def test_kind_enum_and_missing_name_are_rejected(self):
        is_error, data = self.payload(self.run_tool("pudu_find_symbol", {"name": "Mixin", "kind": "module"}))
        self.assertTrue(is_error)
        self.assertEqual(data["kind"], "enum_violation")
        is_error, data = self.payload(self.run_tool("pudu_find_symbol", {}))
        self.assertTrue(is_error)
        self.assertEqual(data["kind"], "missing_argument")

    def test_an_oversized_name_is_rejected(self):
        is_error, data = self.payload(self.run_tool("pudu_find_symbol", {"name": "x" * 500}))
        self.assertTrue(is_error)
        self.assertEqual(data["kind"], "too_long")


class WhoTests(RepoCase):
    def test_who_imports_resolves_the_package_prefix(self):
        is_error, data = self.payload(self.run_tool("pudu_who_imports", {"module": "pkg.gen.utils"}))
        self.assertFalse(is_error)
        self.assertEqual([item["path"] for item in data["importers"]], ["src/pkg/models/a.py"])

    def test_who_calls_lists_the_enclosing_function(self):
        is_error, data = self.payload(self.run_tool("pudu_who_calls", {"symbol": "helper"}))
        self.assertFalse(is_error)
        self.assertEqual({(item["path"], item["caller"]) for item in data["calls"]},
                         {("src/pkg/core.py", "Base.run"), ("src/pkg/gen/utils.py", "Mixin.generate")})

    def test_listings_are_bounded_to_fifteen_items(self):
        many = "\n".join(f"def f{i}():\n    helper()\n" for i in range(40))
        (self.root / "src/pkg/many.py").write_text("from pkg.core import helper\n" + many, encoding="utf8")
        mcp_server.reset_cache()
        _, data = self.payload(self.run_tool("pudu_who_calls", {"symbol": "helper"}))
        self.assertEqual(len(data["calls"]), 15)
        self.assertTrue(data["truncated"])
        self.assertGreater(data["total"], 15)

    def test_unexpected_arguments_are_rejected(self):
        is_error, data = self.payload(self.run_tool("pudu_who_calls", {"symbol": "helper", "shell": "rm -rf /"}))
        self.assertTrue(is_error)
        self.assertEqual(data["kind"], "unexpected_argument")


class ReadLinesTests(RepoCase):
    def test_reads_a_numbered_range(self):
        is_error, data = self.payload(self.run_tool("pudu_read_lines", {"path": "src/pkg/core.py", "start": 1, "end": 2}))
        self.assertFalse(is_error)
        self.assertEqual(data["lines"], ["1: class Base:", "2:     def run(self):"])

    def test_the_span_is_capped_at_sixty_lines(self):
        is_error, data = self.payload(self.run_tool("pudu_read_lines", {"path": "src/pkg/core.py", "start": 1, "end": 200}))
        self.assertTrue(is_error)
        self.assertIn("start + 60", data["message"])

    def test_bounds_come_from_the_schema(self):
        for arguments in ({"path": "src/pkg/core.py", "start": 0, "end": 2},
                          {"path": "src/pkg/core.py", "start": 1, "end": 10 ** 9},
                          {"path": "src/pkg/core.py", "start": "1", "end": 2}):
            with self.subTest(arguments=arguments):
                is_error, data = self.payload(self.run_tool("pudu_read_lines", arguments))
                self.assertTrue(is_error)
                self.assertIn(data["kind"], ("out_of_range", "wrong_type"))

    def test_confinement_attacks_are_refused_and_leak_nothing(self):
        (self.root / "link.txt").symlink_to(self.outside)
        attacks = ["../secret.txt", "src/../../secret.txt", str(self.outside), "/etc/passwd", "link.txt", ".git/config",
                   "src\\..\\..\\secret.txt", "C:\\Windows\\win.ini", "src/pkg/core.py\x00.txt", ""]
        for attack in attacks:
            with self.subTest(attack=attack):
                response = self.run_tool("pudu_read_lines", {"path": attack, "start": 1, "end": 3})
                is_error, data = self.payload(response)
                self.assertTrue(is_error)
                self.assertNotIn("TOP-SECRET", json.dumps(response))
                self.assertNotIn("lines", data)

    def test_a_repo_argument_cannot_move_the_fixed_root(self):
        is_error, data = self.payload(self.run_tool("pudu_read_lines", {"path": "secret.txt", "start": 1, "end": 1, "repo": str(self.outside.parent)}))
        self.assertTrue(is_error)
        self.assertNotIn("TOP-SECRET", json.dumps(data))
        is_error, _ = self.payload(self.run_tool("pudu_read_lines", {"path": "src/pkg/core.py", "start": 1, "end": 1}))
        self.assertFalse(is_error)

    def test_the_fixed_root_ignores_the_repo_argument_for_every_new_tool(self):
        other = Path(self.tmp.name) / "other"
        other.mkdir()
        (other / "x.py").write_text("def only_there():\n    pass\n", encoding="utf8")
        _, data = self.payload(self.run_tool("pudu_find_symbol", {"name": "only_there", "repo": str(other)}))
        self.assertEqual(data["definitions"], [])


class RootResolutionTests(RepoCase):
    def test_a_missing_directory_is_a_tool_error(self):
        with mock.patch.dict(os.environ, {mcp_server.ENV_REPO: str(self.root / "missing")}):
            mcp_server.reset_cache()
            is_error, data = self.payload(self.run_tool("pudu_find_symbol", {"name": "helper"}))
        self.assertTrue(is_error)
        self.assertIn("directory", data["message"])

    def test_without_a_fixed_root_the_repo_argument_selects_it(self):
        with mock.patch.dict(os.environ):
            os.environ.pop(mcp_server.ENV_REPO)
            _, data = self.payload(self.run_tool("pudu_find_symbol", {"name": "helper", "repo": str(self.root)}))
        self.assertEqual(data["definitions"][0]["path"], "src/pkg/core.py")

    def test_the_index_is_built_once_per_root(self):
        self.run_tool("pudu_find_symbol", {"name": "helper"})
        (self.root / "src/pkg/late.py").write_text("def late():\n    pass\n", encoding="utf8")
        _, data = self.payload(self.run_tool("pudu_find_symbol", {"name": "late"}))
        self.assertEqual(data["definitions"], [], "the cached index is not rebuilt on each call")


class LegacyToolsTests(RepoCase):
    def test_the_fixed_root_also_governs_repo_search(self):
        with mock.patch.object(mcp_server, "handle_search", return_value={"ok": True}) as search:
            response = self.run_tool("pudu_repo_search", {"repo": "/", "query": "helper"})
        self.assertNotIn("error", response)
        self.assertEqual(search.call_args.args[0]["repo"], str(self.root))


class StdioFramingTests(RepoCase):
    def test_a_real_subprocess_speaks_the_same_framing(self):
        import subprocess
        import sys

        env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
        payload = frame({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        done = subprocess.run([sys.executable, "-m", "pudu_agent", "mcp"], input=payload, capture_output=True, env=env, timeout=30)
        names = [tool["name"] for tool in parse_frames(done.stdout)[0]["result"]["tools"]]
        self.assertEqual(names[-4:], list(NEW_TOOLS))


if __name__ == "__main__":
    unittest.main()
