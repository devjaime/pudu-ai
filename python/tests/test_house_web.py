import json
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pudu_agent import house, pycon_web
from pudu_agent.house import SCENARIOS, run_house_scenario
from pudu_agent.model_client import ModelInfo, OllamaError
from pudu_agent.pycon_web import DemoService, HouseService, create_server

DIGEST = "sha256:abc"
MODEL = "gemma4:e4b"


class FakeClient:
    def __init__(self, models=None):
        self.models = models if models is not None else [ModelInfo(MODEL, DIGEST)]

    def list_model_details(self):
        return self.models


def tool_call(name, **arguments):
    return {"function": {"name": name, "arguments": arguments}}


def reply(content="", tool_calls=None):
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {"message": message, "done": True, "eval_count": 10, "eval_duration": 500_000_000,
            "prompt_eval_count": 30}


class ScriptedTransport:
    num_ctx = 4096
    seed = 7
    temperature = 0

    def __init__(self, replies, gate=None):
        self.replies = list(replies)
        self.gate = gate

    def chat(self, model, messages, tools=None, think=False):
        if self.gate is not None:
            self.gate.wait(timeout=3)
        return self.replies.pop(0)


class HouseWebBase(unittest.TestCase):
    replies = None

    def setUp(self):
        self.client = FakeClient()
        self.gate = None
        self.transport_requests = []
        self.replies = [reply(tool_calls=[tool_call("set_water_valve", open=False),
                                          tool_call("set_light", room="bano_2", on=True),
                                          tool_call("notify", message="Fuga en el baño 2.")]),
                        reply("Válvula cerrada."), reply("Válvula cerrada.")]

        def transport_factory(endpoint):
            self.transport_requests.append(endpoint)
            return ScriptedTransport(list(self.replies), gate=self.gate)

        self.house = HouseService(client_factory=lambda endpoint, **kwargs: self.client,
                                  transport_factory=transport_factory)
        self.server = create_server(DemoService(client_factory=lambda endpoint, **kwargs: self.client,
                                                fixture_exists=lambda: True), house=self.house)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def close_server(self):
        if self.gate is not None:
            self.gate.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, path, method="GET", body=None, headers=None):
        payload = None if body is None else json.dumps(body).encode()
        return urlopen(Request(self.base + path, data=payload, method=method, headers=headers or {}))

    def post(self, body, headers=None):
        return self.request("/api/house/runs", "POST", body, headers)

    def error_status(self, path, method="GET", body=None, headers=None):
        with self.assertRaises(HTTPError) as raised:
            self.request(path, method, body, headers)
        return raised.exception.code

    def wait_for(self, run_id, status, timeout=3):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            run = json.load(self.request(f"/api/house/runs/{run_id}"))
            if run["status"] == status:
                return run
            time.sleep(0.005)
        self.fail(f"run never reached {status}: {run['status']}")


class HouseCatalogRouteTests(HouseWebBase):
    def test_get_house_returns_layout_scenarios_devices_and_initial_state(self):
        response = self.request("/api/house")
        self.assertEqual(response.headers.get_content_type(), "application/json")
        payload = json.load(response)
        self.assertEqual(payload["schema"], "pudu.house/v1")
        self.assertEqual(len(payload["layout"]["rooms"]), 10)
        self.assertEqual(payload["layout"]["devices"][0].keys(), {"id", "type", "room", "x", "z"})
        self.assertEqual(payload["state"]["schema"], "pudu.house-state/v1")
        self.assertEqual([item["id"] for item in payload["scenarios"]], [s.id for s in SCENARIOS])
        for item in payload["scenarios"]:
            self.assertTrue(item["prompt"] and item["title"] and item["description"])
        self.assertEqual(payload["limits"]["max_prompt_chars"], house.MAX_PROMPT_CHARS)
        self.assertEqual(payload["limits"]["max_changes"], house.MAX_DEVICE_CHANGES)
        self.assertIn("dispositivos simulados", payload["label"])

    def test_house_responses_carry_the_strict_csp_and_no_store(self):
        response = self.request("/api/house")
        self.assertEqual(response.headers["Content-Security-Policy"], pycon_web.CONTENT_SECURITY_POLICY)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")

    def test_unknown_house_routes_are_not_found(self):
        for path in ("/api/house/", "/api/house/runs", "/api/house/state", "/api/house/runs/../x",
                     "/api/house/runs/" + "g" * 32, "/api/house/runs/" + "a" * 31, "/api/house/runs/" + "a" * 32 + "/x"):
            with self.subTest(path=path):
                self.assertEqual(self.error_status(path), 404)

    def test_unknown_run_id_is_not_found(self):
        self.assertEqual(self.error_status("/api/house/runs/" + "0" * 32), 404)


class HouseRunRouteTests(HouseWebBase):
    def test_scenario_run_completes_and_exposes_events_with_diffs_state_and_checks(self):
        accepted = json.load(self.post({"model": MODEL, "digest": DIGEST, "scenario": "fuga_bano_2"}))
        self.assertRegex(accepted["run_id"], r"^[0-9a-f]{32}$")
        run = self.wait_for(accepted["run_id"], "completed")
        self.assertEqual(run["scenario"]["id"], "fuga_bano_2")
        self.assertEqual(run["model"], MODEL)
        executed = [event for event in run["events"] if event["type"] == "tool_call_executed"]
        self.assertEqual([event["diff"][0]["device"] for event in executed], ["valvula_agua", "luz_bano_2", "notificaciones"])
        valve = next(item for item in run["state"]["devices"] if item["id"] == "valvula_agua")
        self.assertEqual(valve["state"], {"open": False})
        self.assertEqual(run["checks"]["passed"], run["checks"]["total"])
        self.assertEqual(run["checks"]["label"], "comprobación determinista del estado final")
        self.assertEqual(run["final_text"], "Válvula cerrada.")
        self.assertIsNone(run["error"])
        self.assertEqual(run["totals"]["executed_calls"], 3)
        self.assertEqual(run["state_before"]["changes_used"], 0)
        self.assertEqual(self.transport_requests, [pycon_web.DEFAULT_OLLAMA_URL])

    def test_custom_prompt_run_has_no_checks(self):
        accepted = json.load(self.post({"model": MODEL, "prompt": "Apague la luz del living."}))
        run = self.wait_for(accepted["run_id"], "completed")
        self.assertIsNone(run["checks"])
        self.assertTrue(run["scenario"]["custom"])

    def test_digest_is_optional_but_checked_when_given(self):
        self.assertEqual(self.post({"model": MODEL, "scenario": "fuga_bano_2"}).status, 202)
        self.wait_for(next(iter(self.house.runs)), "completed")
        self.assertEqual(self.error_status("/api/house/runs", "POST",
                                           {"model": MODEL, "digest": "sha256:other", "scenario": "fuga_bano_2"}), 400)

    def test_events_support_an_incremental_cursor(self):
        accepted = json.load(self.post({"model": MODEL, "scenario": "fuga_bano_2"}))
        run = self.wait_for(accepted["run_id"], "completed")
        total = len(run["events"])
        self.assertGreater(total, 4)
        self.assertEqual([event["seq"] for event in run["events"]], sorted(event["seq"] for event in run["events"]))
        later = json.load(self.request(f"/api/house/runs/{accepted['run_id']}?after=3"))
        self.assertEqual([event["seq"] for event in later["events"]], list(range(4, total + 1)))
        self.assertEqual(later["event_count"], total)
        self.assertEqual(self.error_status(f"/api/house/runs/{accepted['run_id']}?after=abc"), 404)

    def test_request_allowlist_rejects_bad_bodies(self):
        bad_bodies = [
            {},
            {"model": MODEL},
            {"scenario": "fuga_bano_2"},
            {"model": MODEL, "scenario": "fuga_bano_2", "prompt": "hola"},
            {"model": MODEL, "scenario": "fuga_bano_2", "extra": 1},
            {"model": MODEL, "scenario": "no_existe"},
            {"model": MODEL, "scenario": 5},
            {"model": MODEL, "prompt": ""},
            {"model": MODEL, "prompt": "   "},
            {"model": MODEL, "prompt": "x" * (house.MAX_PROMPT_CHARS + 1)},
            {"model": MODEL, "prompt": 5},
            {"model": 5, "scenario": "fuga_bano_2"},
            {"model": MODEL, "digest": 5, "scenario": "fuga_bano_2"},
            {"model": "otro:modelo", "scenario": "fuga_bano_2"},
            {"model": "gemma4:cloud", "scenario": "fuga_bano_2"},
            {"model": "../../etc", "scenario": "fuga_bano_2"},
        ]
        for body in bad_bodies:
            with self.subTest(body=body):
                self.assertEqual(self.error_status("/api/house/runs", "POST", body), 400)
        self.assertEqual(self.transport_requests, [])
        self.assertEqual(self.house.runs, {})

    def test_malformed_json_and_non_objects_are_rejected(self):
        for raw in (b"not json", b"[1]", b"\xff\xfe"):
            with self.subTest(raw=raw):
                request = Request(self.base + "/api/house/runs", data=raw, method="POST",
                                  headers={"Content-Type": "application/json"})
                with self.assertRaises(HTTPError) as raised:
                    urlopen(request)
                self.assertEqual(raised.exception.code, 400)

    def test_body_over_the_cap_is_refused(self):
        oversized = Request(self.base + "/api/house/runs", data=b"{" + b" " * 5000 + b"}", method="POST",
                            headers={"Content-Type": "application/json"})
        with self.assertRaises(HTTPError) as raised:
            urlopen(oversized)
        self.assertEqual(raised.exception.code, 413)
        self.assertEqual(self.house.runs, {})

    def test_post_to_other_house_paths_is_not_found_and_mutations_check_host_and_origin(self):
        self.assertEqual(self.error_status("/api/house", "POST", {}), 404)
        body = {"model": MODEL, "scenario": "fuga_bano_2"}
        self.assertEqual(self.error_status("/api/house/runs", "POST", body, {"Host": "evil.example"}), 403)
        self.assertEqual(self.error_status("/api/house/runs", "POST", body, {"Origin": "https://evil.example"}), 403)
        self.assertEqual(self.house.runs, {})

    def test_only_one_house_run_is_active_at_a_time(self):
        self.gate = threading.Event()
        first = json.load(self.post({"model": MODEL, "scenario": "fuga_bano_2"}))
        self.assertEqual(self.error_status("/api/house/runs", "POST", {"model": MODEL, "scenario": "buenas_noches"}),
                         409)
        running = json.load(self.request(f"/api/house/runs/{first['run_id']}"))
        self.assertIn(running["status"], {"queued", "running"})
        self.assertIsNone(running["checks"])
        self.gate.set()
        self.wait_for(first["run_id"], "completed")
        self.assertEqual(self.post({"model": MODEL, "scenario": "fuga_bano_2"}).status, 202)

    def test_live_state_is_readable_while_the_run_is_in_progress(self):
        self.gate = threading.Event()
        accepted = json.load(self.post({"model": MODEL, "scenario": "fuga_bano_2"}))
        run = json.load(self.request(f"/api/house/runs/{accepted['run_id']}"))
        self.assertEqual(run["state"]["schema"], "pudu.house-state/v1")
        self.assertEqual(run["state"]["changes_used"], 0)
        self.gate.set()
        self.wait_for(accepted["run_id"], "completed")

    def test_uninstalled_model_and_unavailable_inventory(self):
        self.client.models = []
        self.assertEqual(self.error_status("/api/house/runs", "POST", {"model": MODEL, "scenario": "fuga_bano_2"}), 400)

        def broken(endpoint, **kwargs):
            raise OllamaError("down")

        self.house.client_factory = broken
        self.assertEqual(self.error_status("/api/house/runs", "POST", {"model": MODEL, "scenario": "fuga_bano_2"}), 503)

    def test_model_text_is_scrubbed_and_failures_do_not_leak_exception_text(self):
        self.replies = [reply(tool_calls=[tool_call("notify", message="ver /Users/someone/x")]),
                        reply("Listo en /Users/someone/project https://example.com/x"),
                        reply("Listo en /Users/someone/project https://example.com/x")]
        accepted = json.load(self.post({"model": MODEL, "scenario": "fuga_bano_2"}))
        run = self.wait_for(accepted["run_id"], "completed")
        dumped = json.dumps(run, ensure_ascii=False)
        self.assertNotIn("/Users", dumped)
        self.assertNotIn("example.com", dumped)

        def exploding_runner(*args, **kwargs):
            raise RuntimeError("secret /Users/someone/boom")

        self.house.runner = exploding_runner
        failed = json.load(self.post({"model": MODEL, "scenario": "fuga_bano_2"}))
        run = self.wait_for(failed["run_id"], "failed")
        self.assertEqual(run["error"], "House run failed.")
        self.assertNotIn("secret", json.dumps(run))

    def test_retained_runs_are_capped(self):
        for _ in range(pycon_web.MAX_RUNS + 3):
            accepted = json.load(self.post({"model": MODEL, "scenario": "fuga_bano_2"}))
            self.wait_for(accepted["run_id"], "completed")
        self.assertLessEqual(len(self.house.runs), pycon_web.MAX_RUNS)
        self.assertEqual(self.error_status(f"/api/house/runs/{'0' * 32}"), 404)


class HouseServiceTests(unittest.TestCase):
    def test_default_transport_is_a_4k_loopback_chat_transport(self):
        service = HouseService(client_factory=lambda endpoint, **kwargs: FakeClient())
        transport = service.transport_factory(service.endpoint)
        self.assertEqual(transport.num_ctx, 4096)
        self.assertEqual(transport.seed, house.DEFAULT_SEED)
        self.assertEqual(transport.temperature, 0)

    def test_non_loopback_endpoints_are_refused(self):
        with self.assertRaises(ValueError):
            HouseService(endpoint="http://example.com:11434")

    def test_event_buffer_is_bounded(self):
        self.assertLessEqual(pycon_web.MAX_HOUSE_EVENTS, 500)

    def test_service_runs_the_real_runner_end_to_end(self):
        service = HouseService(client_factory=lambda endpoint, **kwargs: FakeClient(),
                               transport_factory=lambda endpoint: ScriptedTransport(
                                   [reply(tool_calls=[tool_call("set_water_valve", open=False)]), reply("ok")]),
                               runner=run_house_scenario)
        started = service.start(MODEL, None, "fuga_bano_2", None)
        deadline = time.monotonic() + 3
        while service.get_run(started["run_id"])["status"] != "completed" and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertEqual(service.get_run(started["run_id"])["status"], "completed")
        self.assertIsNone(service.get_run("0" * 32))
        self.assertIsNone(service.get_run("zz"))


if __name__ == "__main__":
    unittest.main()
