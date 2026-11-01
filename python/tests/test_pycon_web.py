import ast
import json
import io
import os
import shutil
import threading
import tempfile
import textwrap
import time
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
from pathlib import Path
import uuid
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pudu_agent.model_client import ModelInfo
from pudu_agent.pycon_web import DemoService, _bounded_text, _safe_relative_reference, create_server
from pudu_agent import pycon_web


class FakeClient:
    def __init__(self, models=None):
        self.models = models or [ModelInfo("qwen2.5:7b", "sha256:abc")]

    def list_model_details(self):
        return self.models


class TextSafetyTests(unittest.TestCase):
    def test_bounded_text_redacts_unc_roots_and_absolute_windows_paths(self):
        text = _bounded_text(r"UNC \\server\share \\server\share\private\file.txt C:\Users\Jane\secret.txt D:/private/file", 400)
        self.assertNotIn("server", text)
        self.assertNotIn("share", text)
        self.assertNotIn("Users", text)
        self.assertNotIn("private", text)
        self.assertNotIn("secret.txt", text)
        self.assertGreaterEqual(text.count("[local path]"), 4)


class WebCliTests(unittest.TestCase):
    def test_help_exposes_ollama_url(self):
        output = io.StringIO()
        with self.assertRaises(SystemExit) as raised, redirect_stdout(output):
            pycon_web.main(["--help"])
        self.assertEqual(raised.exception.code, 0)
        self.assertIn("--ollama-url OLLAMA_URL", output.getvalue())

    def test_custom_endpoint_is_validated_and_forwarded_to_service(self):
        server = unittest.mock.Mock()
        server.server_port = 8765
        with patch.object(pycon_web, "DemoService") as service_factory, \
             patch.object(pycon_web, "create_server", return_value=server) as create:
            self.assertEqual(pycon_web.main(["--ollama-url", " http://127.0.0.1:11435/ "]), 0)
        service_factory.assert_called_once_with(endpoint="http://127.0.0.1:11435")
        create.assert_called_once_with(service=service_factory.return_value, host="127.0.0.1", port=8765)
        server.serve_forever.assert_called_once()
        server.server_close.assert_called_once()

    def test_default_endpoint_is_preserved(self):
        server = unittest.mock.Mock()
        server.server_port = 8765
        with patch.object(pycon_web, "DemoService") as service_factory, \
             patch.object(pycon_web, "create_server", return_value=server):
            self.assertEqual(pycon_web.main([]), 0)
        service_factory.assert_called_once_with(endpoint=pycon_web.DEFAULT_OLLAMA_URL)

    def test_custom_endpoint_is_used_by_service_preflight(self):
        seen = []
        service = DemoService(endpoint="http://127.0.0.1:11435/",
                              client_factory=lambda endpoint, **kwargs: seen.append(endpoint) or FakeClient(),
                              fixture_exists=lambda: True)
        preflight = service.preflight()
        self.assertEqual(preflight["ollama_endpoint"], "http://127.0.0.1:11435")
        self.assertTrue(preflight["ready"])
        self.assertEqual(seen, ["http://127.0.0.1:11435"])

    def test_invalid_endpoint_is_rejected_before_service_or_bind(self):
        for endpoint in ("http://example.com", "http://localhost:11435", "http://127.0.0.1:11435/path"):
            with self.subTest(endpoint=endpoint), \
                 patch.object(pycon_web, "DemoService") as service_factory, \
                 patch.object(pycon_web, "create_server") as create:
                with self.assertRaises(ValueError):
                    pycon_web.main(["--ollama-url", endpoint])
                service_factory.assert_not_called()
                create.assert_not_called()

    def test_safe_relative_reference_rejects_dot_components_everywhere(self):
        for reference in (".", "..", "docs/.", "docs/..", "docs/../secret"):
            with self.subTest(reference=reference):
                self.assertFalse(_safe_relative_reference(reference))
        self.assertTrue(_safe_relative_reference("python/pudu_agent/demo.py:23"))


class WebApiTests(unittest.TestCase):
    def setUp(self):
        self.client = FakeClient()
        self.calls = []
        self.release_runner = threading.Event()
        self.block_runner = False
        self.runner_error = None
        self.manifest_id = str(uuid.uuid4())
        self.runner_response = {"schema": "pudu.transformers-ollama-analysis/v1", "summary": "bounded result",
                                "findings": []}

        def runner(args, *, progress_callback=None, expected_model_digest=None):
            self.calls.append((args.model, expected_model_digest))
            if self.block_runner:
                self.release_runner.wait(timeout=2)
            if self.runner_error:
                raise self.runner_error
            if progress_callback:
                progress_callback("evidence", "Evidence collected")
                progress_callback("generation", "Generation completed")
            return self.runner_response, f".pudu-ai/pycon-demo/{self.manifest_id}.json"

        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.project_root = Path(self.root.name)
        self._write_assets()
        self.service = DemoService(client_factory=lambda endpoint, **kwargs: self.client,
                                    runner=runner, fixture_exists=lambda: True)
        self.service.project_root = self.project_root
        self.server = create_server(self.service)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def _write_assets(self):
        assets = {
            "docs/demos/pycon-2026/web/index.html": "<!doctype html><title>Presentation</title>",
            "docs/demos/pycon-2026/web/styles.css": "body { color: white; }",
            "docs/demos/pycon-2026/web/app.js": "'use strict';",
            "docs/demos/pycon-2026/web/run-state.mjs": "export {};",
            "docs/demos/pycon-2026/web/journey.js": "export {};",
            "docs/demos/pycon-2026/web/journey.css": "/* journey */",
            "docs/demos/pycon-2026/web/journey-model.mjs": "export const CHAPTERS = [];",
            "docs/demos/pycon-2026/web/house-model.mjs": "export const HEADER_LABEL = 'x';",
            "docs/demos/pycon-2026/web/house.js": "export {};",
            "docs/demos/pycon-2026/web/review-model.mjs": "export const REVIEW_SCHEMA = 'x';",
            "docs/demos/pycon-2026/web/search-model.mjs": "export const SEARCH_SCHEMA = 'x';",
            "docs/demos/pycon-2026/web/vendor/three.module.js": "export const REVISION = '187';",
            "docs/demos/pycon-2026/web/vendor/three.core.js": "export const CORE = true;",
            "docs/demos/pycon-2026/evidence/report.json": '{"schema":"pudu.report/v1"}',
            "docs/demos/pycon-2026/evidence/repo-profile.json": '{"schema":"pudu.transformers-repo-profile/v1"}',
            "docs/demos/pycon-2026/evidence/pudu-ai-snapshot.json": '{"schema":"pudu.talk-snapshot/v1"}',
            "docs/demos/pycon-2026/evidence/gemma4-e4b-smoke.json": '{"schema":"pudu.gemma4-smoke/v1"}',
            "docs/demos/pycon-2026/evidence/model-memory.json": '{"schema":"pudu.model-memory/v1"}',
            "docs/demos/pycon-2026/evidence/house-runs.json": '{"schema":"pudu.house-runs/v1"}',
            "docs/demos/pycon-2026/evidence/classify-dataset.json": '{"schema":"pudu.classify-dataset/v1"}',
            "docs/demos/pycon-2026/evidence/classify-eval.json": '{"schema":"pudu.classify-eval/v1"}',
            "docs/demos/pycon-2026/evidence/review-watch-run.json": '{"schema":"pudu.review-watch-run/v1"}',
            "docs/demos/pycon-2026/evidence/repo-agent-run.json": '{"schema":"pudu.repo-agent-run/v1"}',
            "docs/demos/pycon-2026/evidence/report.md": "# Deterministic report\n",
            "docs/demos/pycon-2026/DEMO_RUNBOOK.es.md": "# Guía de demostración\n",
            "docs/demos/pycon-2026/transformers-demo.captions.es.vtt": "WEBVTT\n",
            "docs/demos/pycon-2026/pycon-2026-transformers-demo.mp4": "fake-video",
        }
        for relative, content in assets.items():
            path = self.project_root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        png = self.project_root / "docs/demos/pycon-2026/evidence/gemma4-vision-input.png"
        png.write_bytes(b"\x89PNG\r\n\x1a\n\x00\xff")
        for relative in sorted({spec["path"] for spec in pycon_web.JOURNEY_CODE_SPEC}):
            target = self.project_root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(pycon_web.PROJECT_ROOT / relative, target)
        manifest = self.project_root / ".pudu-ai" / "pycon-demo" / f"{self.manifest_id}.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text('{"model":{"tag":"local"},"api_key":"example-secret",'
                            '"details":"/Volumes/KINGSTON/private"}', encoding="utf-8")

    def request(self, path, method="GET", body=None, headers=None):
        payload = None if body is None else json.dumps(body).encode()
        request = Request(self.base + path, data=payload, method=method, headers=headers or {})
        return urlopen(request)

    def test_models_and_preflight_are_read_only(self):
        preflight = json.load(self.request("/api/preflight"))
        models = json.load(self.request("/api/models"))
        self.assertEqual(preflight["fixture"]["revision"], "18329f1065382e54db698e242cf98bd3f3e5a766")
        self.assertEqual(models["models"], [{"tag": "qwen2.5:7b", "digest": "sha256:abc"}])
        self.assertEqual(self.calls, [])

    def test_run_requires_and_revalidates_exact_tag_and_digest(self):
        with self.assertRaises(HTTPError):
            self.request("/api/runs", "POST", {"model": "qwen2.5:7b"})
        self.assertEqual(self.calls, [])
        response = self.request("/api/runs", "POST", {"model": "qwen2.5:7b", "digest": "sha256:abc"})
        run_id = json.load(response)["run_id"]
        self.assertEqual(self.calls, [("qwen2.5:7b", "sha256:abc")])
        result = json.load(self.request(f"/api/runs/{run_id}"))
        self.assertEqual(result["status"], "completed")
        self.assertNotIn("prompt_text", result)

    def test_changed_digest_blocks_run(self):
        self.client.models = [ModelInfo("qwen2.5:7b", "sha256:changed")]
        with self.assertRaises(HTTPError):
            self.request("/api/runs", "POST", {"model": "qwen2.5:7b", "digest": "sha256:abc"})
        self.assertEqual(self.calls, [])

    def test_mutation_requires_same_host_and_origin(self):
        with self.assertRaises(HTTPError):
            self.request("/api/runs", "POST", {"model": "qwen2.5:7b", "digest": "sha256:abc"},
                         {"Host": "evil.example"})
        with self.assertRaises(HTTPError):
            self.request("/api/runs", "POST", {"model": "qwen2.5:7b", "digest": "sha256:abc"},
                         {"Origin": "https://evil.example"})
        self.assertEqual(self.calls, [])

    def test_body_limit_and_fixed_routes_reject_oversize_and_traversal(self):
        oversized = Request(self.base + "/api/runs", data=b"{" + b" " * 5000 + b"}", method="POST",
                            headers={"Content-Type": "application/json"})
        with self.assertRaises(HTTPError):
            urlopen(oversized)
        for path in ("/../etc/passwd", "/api/runs/../secret", "/api/anything"):
            with self.assertRaises(HTTPError):
                self.request(path)
        self.assertEqual(self.calls, [])

    def test_run_events_preserve_observed_order_and_are_bounded(self):
        run_id = json.load(self.request("/api/runs", "POST", {"model": "qwen2.5:7b", "digest": "sha256:abc"}))[
            "run_id"]
        events = json.load(self.request(f"/api/runs/{run_id}/events"))["events"]
        stages = [event["stage"] for event in events]
        self.assertLess(stages.index("evidence"), stages.index("generation"))
        self.assertLessEqual(len(events), 100)

    def test_only_one_analysis_run_can_be_active(self):
        self.block_runner = True
        first = json.load(self.request("/api/runs", "POST", {"model": "qwen2.5:7b", "digest": "sha256:abc"}))
        deadline = time.monotonic() + 1
        while self.service.get_run(first["run_id"])["status"] != "running" and time.monotonic() < deadline:
            time.sleep(0.005)
        with self.assertRaises(HTTPError) as raised:
            self.request("/api/runs", "POST", {"model": "qwen2.5:7b", "digest": "sha256:abc"})
        self.assertEqual(raised.exception.code, 409)
        self.release_runner.set()

    def test_failure_and_result_limits_are_reported_as_bounded_failed_runs(self):
        self.runner_error = RuntimeError("injected failure")
        run_id = json.load(self.request("/api/runs", "POST", {"model": "qwen2.5:7b", "digest": "sha256:abc"}))["run_id"]
        deadline = time.monotonic() + 1
        while self.service.get_run(run_id)["status"] == "queued" and time.monotonic() < deadline:
            time.sleep(0.005)
        failed = self.service.get_run(run_id)
        self.assertEqual(failed["status"], "failed")
        self.assertLessEqual(len(failed["error"]), 400)
        exposed = json.dumps({"status": failed, "events": self.service.get_events(run_id)})
        self.assertNotIn("injected failure", exposed)
        self.assertNotIn("API_KEY=", exposed)
        self.runner_error = None
        self.runner_response = {"summary": "x" * (16 * 1024), "findings": []}
        second = json.load(self.request("/api/runs", "POST", {"model": "qwen2.5:7b", "digest": "sha256:abc"}))["run_id"]
        deadline = time.monotonic() + 1
        while self.service.get_run(second)["status"] == "queued" and time.monotonic() < deadline:
            time.sleep(0.005)
        bounded = self.service.get_run(second)
        self.assertEqual(bounded["status"], "completed")
        self.assertLessEqual(len(json.dumps(bounded).encode("utf-8")), 16 * 1024)

    def test_model_output_is_redacted_and_projected_recursively(self):
        self.runner_response = {
            "schema": "pudu.transformers-ollama-analysis/v1",
            "summary": "WORKSPACE_API_KEY=example-secret /Volumes/KINGSTON/private C:\\Users\\Jane\\private.txt " + "z" * 5000,
            "findings": [{"label": "UNRESOLVED", "claim": "Authorization: Bearer bearer-secret",
                          "rationale": "Nested secret", "evidence_refs": ["python/pudu_agent/demo.py:23",
                          "../secret", "/private/path"]}],
            "nested": {"API_KEY": "nested-secret", "deep": {"message": "token=deep-secret"}},
        }
        run_id = json.load(self.request("/api/runs", "POST", {"model": "qwen2.5:7b", "digest": "sha256:abc"}))[
            "run_id"]
        deadline = time.monotonic() + 1
        while self.service.get_run(run_id)["status"] == "queued" and time.monotonic() < deadline:
            time.sleep(0.005)
        body = json.dumps(self.service.get_run(run_id), ensure_ascii=False)
        for secret in ("example-secret", "KINGSTON/private", "C:\\\\Users", "Jane\\\\private.txt",
                       "bearer-secret", "nested-secret", "deep-secret"):
            self.assertNotIn(secret, body)
        self.assertIn("python/pudu_agent/demo.py:23", body)
        self.assertNotIn("../secret", body)
        self.assertLessEqual(len(body.encode("utf-8")), 16 * 1024)

    def test_exception_text_is_not_exposed_in_status_or_events(self):
        self.runner_error = RuntimeError("API_KEY=runner-secret C:\\private\\credential.txt")
        run_id = json.load(self.request("/api/runs", "POST", {"model": "qwen2.5:7b", "digest": "sha256:abc"}))[
            "run_id"]
        deadline = time.monotonic() + 1
        while self.service.get_run(run_id)["status"] == "queued" and time.monotonic() < deadline:
            time.sleep(0.005)
        payload = json.dumps({"status": self.service.get_run(run_id), "events": self.service.get_events(run_id)})
        self.assertNotIn("runner-secret", payload)
        self.assertNotIn("credential.txt", payload)
        self.assertEqual(self.service.get_run(run_id)["error"], "Analysis failed.")

    def test_manifest_route_is_uuid_confined_and_redacted(self):
        response = json.load(self.request(f"/api/manifests/{self.manifest_id}"))
        body = json.dumps(response)
        self.assertNotIn("example-secret", body)
        self.assertNotIn("/Volumes/KINGSTON/private", body)
        with self.assertRaises(HTTPError) as raised:
            self.request("/api/manifests/../secret")
        self.assertEqual(raised.exception.code, 404)
        with self.assertRaises(HTTPError):
            self.request("/api/manifests/not-a-uuid")

    def test_manifest_route_rejects_symlinks_and_oversized_files(self):
        manifest_dir = self.project_root / ".pudu-ai" / "pycon-demo"
        (manifest_dir / f"{self.manifest_id}.json").unlink()
        outside = self.project_root / "outside.json"
        outside.write_text('{"secret":"outside"}', encoding="utf-8")
        (manifest_dir / f"{self.manifest_id}.json").symlink_to(outside)
        with self.assertRaises(HTTPError):
            self.request(f"/api/manifests/{self.manifest_id}")
        (manifest_dir / f"{self.manifest_id}.json").unlink()
        (manifest_dir / f"{self.manifest_id}.json").write_text("x" * (64 * 1024 + 1), encoding="utf-8")
        with self.assertRaises(HTTPError):
            self.request(f"/api/manifests/{self.manifest_id}")

    def test_presentation_asset_routes_use_only_the_fixed_allowlist(self):
        for route in ("/", "/web/styles.css", "/web/app.js", "/web/run-state.mjs", "/web/journey.js",
                      "/web/journey.css", "/web/journey-model.mjs", "/web/house-model.mjs", "/web/house.js", "/web/review-model.mjs", "/web/search-model.mjs",
                      "/web/vendor/three.module.js", "/web/vendor/three.core.js"):
            with self.subTest(route=route):
                response = self.request(route)
                self.assertIn(response.headers.get_content_type(), {"text/html", "text/css", "text/javascript"})
                self.assertGreater(len(response.read()), 0)
        for route in ("/web/../../etc/passwd", "/web/other.js", "/web/vendor/other.js",
                      "/web/vendor/../app.js", "/web/vendor/three.module.min.js"):
            with self.subTest(route=route), self.assertRaises(HTTPError):
                self.request(route)
        routes = ("report.json", "report.md", "runbook.es.md", "captions.es.vtt", "video.mp4", "repo-profile.json",
                  "pudu-ai-snapshot.json", "gemma4-e4b-smoke.json", "gemma4-vision-input.png", "model-memory.json",
                  "house-runs.json", "classify-dataset.json", "classify-eval.json", "review-watch-run.json", "repo-agent-run.json")
        for route in routes:
            with self.subTest(route=route):
                response = self.request(f"/api/presentation/{route}")
                self.assertTrue(response.headers.get_content_type())
                self.assertGreater(len(response.read()), 0)
        for route in ("../../etc/passwd", "unknown.txt", "report.json/../../secret"):
            with self.subTest(route=route), self.assertRaises(HTTPError):
                self.request(f"/api/presentation/{route}")

    def test_repo_profile_is_served_as_json_from_the_evidence_directory(self):
        response = self.request("/api/presentation/repo-profile.json")
        self.assertEqual(response.headers.get_content_type(), "application/json")
        self.assertEqual(json.load(response)["schema"], "pudu.transformers-repo-profile/v1")
        self.assertEqual(pycon_web.PRESENTATION_ASSETS["repo-profile.json"],
                         ("docs/demos/pycon-2026/evidence/repo-profile.json", "application/json", 512 * 1024))

    def test_talk_snapshot_is_served_as_json_from_the_evidence_directory(self):
        response = self.request("/api/presentation/pudu-ai-snapshot.json")
        self.assertEqual(response.headers.get_content_type(), "application/json")
        self.assertEqual(json.load(response)["schema"], "pudu.talk-snapshot/v1")
        self.assertEqual(pycon_web.PRESENTATION_ASSETS["pudu-ai-snapshot.json"],
                         ("docs/demos/pycon-2026/evidence/pudu-ai-snapshot.json", "application/json", 512 * 1024))

    def test_gemma4_smoke_json_is_served_from_the_evidence_directory(self):
        response = self.request("/api/presentation/gemma4-e4b-smoke.json")
        self.assertEqual(response.headers.get_content_type(), "application/json")
        self.assertEqual(json.load(response)["schema"], "pudu.gemma4-smoke/v1")
        self.assertEqual(pycon_web.PRESENTATION_ASSETS["gemma4-e4b-smoke.json"],
                         ("docs/demos/pycon-2026/evidence/gemma4-e4b-smoke.json", "application/json", 256 * 1024))

    def test_model_memory_json_is_served_from_the_evidence_directory(self):
        response = self.request("/api/presentation/model-memory.json")
        self.assertEqual(response.headers.get_content_type(), "application/json")
        self.assertEqual(json.load(response)["schema"], "pudu.model-memory/v1")
        self.assertEqual(pycon_web.PRESENTATION_ASSETS["model-memory.json"],
                         ("docs/demos/pycon-2026/evidence/model-memory.json", "application/json", 256 * 1024))

    def test_house_runs_json_is_served_from_the_evidence_directory(self):
        response = self.request("/api/presentation/house-runs.json")
        self.assertEqual(response.headers.get_content_type(), "application/json")
        self.assertEqual(json.load(response)["schema"], "pudu.house-runs/v1")
        self.assertEqual(pycon_web.PRESENTATION_ASSETS["house-runs.json"],
                         ("docs/demos/pycon-2026/evidence/house-runs.json", "application/json", 512 * 1024))

    def test_classification_dataset_and_eval_are_served_from_the_evidence_directory(self):
        for name, schema in (("classify-dataset.json", "pudu.classify-dataset/v1"), ("classify-eval.json", "pudu.classify-eval/v1")):
            with self.subTest(name=name):
                response = self.request(f"/api/presentation/{name}")
                self.assertEqual(response.headers.get_content_type(), "application/json")
                self.assertEqual(json.load(response)["schema"], schema)
                self.assertEqual(pycon_web.PRESENTATION_ASSETS[name],
                                 (f"docs/demos/pycon-2026/evidence/{name}", "application/json", 256 * 1024))

    def test_review_watch_run_is_served_from_the_evidence_directory(self):
        response = self.request("/api/presentation/review-watch-run.json")
        self.assertEqual(response.headers.get_content_type(), "application/json")
        self.assertEqual(json.load(response)["schema"], "pudu.review-watch-run/v1")
        self.assertEqual(pycon_web.PRESENTATION_ASSETS["review-watch-run.json"],
                         ("docs/demos/pycon-2026/evidence/review-watch-run.json", "application/json", 256 * 1024))

    def test_repo_agent_run_is_served_from_the_evidence_directory(self):
        response = self.request("/api/presentation/repo-agent-run.json")
        self.assertEqual(response.headers.get_content_type(), "application/json")
        self.assertEqual(json.load(response)["schema"], "pudu.repo-agent-run/v1")
        self.assertEqual(pycon_web.PRESENTATION_ASSETS["repo-agent-run.json"],
                         ("docs/demos/pycon-2026/evidence/repo-agent-run.json", "application/json", 256 * 1024))

    def test_gemma4_vision_input_is_served_as_a_binary_png(self):
        response = self.request("/api/presentation/gemma4-vision-input.png")
        self.assertEqual(response.headers.get_content_type(), "image/png")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response.read(), b"\x89PNG\r\n\x1a\n\x00\xff")
        self.assertEqual(pycon_web.PRESENTATION_ASSETS["gemma4-vision-input.png"],
                         ("docs/demos/pycon-2026/evidence/gemma4-vision-input.png", "image/png", 1024 * 1024))

    def test_every_response_carries_the_strict_same_origin_csp_and_referrer_policy(self):
        expected = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                    "media-src 'self'; connect-src 'self'; font-src 'self'; base-uri 'none'; "
                    "form-action 'self'; frame-ancestors 'none'")
        self.assertEqual(pycon_web.CONTENT_SECURITY_POLICY, expected)
        routes = ("/", "/web/app.js", "/web/vendor/three.module.js", "/api/preflight", "/api/models",
                  "/api/presentation/report.json", "/api/presentation/repo-profile.json",
                  "/api/presentation/pudu-ai-snapshot.json", "/api/presentation/gemma4-e4b-smoke.json",
                  "/api/presentation/model-memory.json", "/api/presentation/gemma4-vision-input.png", "/api/journey/code", f"/api/manifests/{self.manifest_id}")
        for route in routes:
            with self.subTest(route=route):
                response = self.request(route)
                self.assertEqual(response.headers["Content-Security-Policy"], expected)
                self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
                self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        for route in ("/api/anything", "/web/other.js", "/api/journey/other"):
            with self.subTest(route=route), self.assertRaises(HTTPError) as raised:
                self.request(route)
            self.assertEqual(raised.exception.headers["Content-Security-Policy"], expected)
            self.assertEqual(raised.exception.headers["Referrer-Policy"], "no-referrer")
        with self.assertRaises(HTTPError) as raised:
            self.request("/api/preflight", "PUT", {})
        self.assertEqual(raised.exception.headers["Content-Security-Policy"], expected)

    def test_journey_code_route_returns_resolved_snippets_as_json(self):
        response = self.request("/api/journey/code")
        self.assertEqual(response.headers.get_content_type(), "application/json")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        raw = response.read()
        self.assertLessEqual(len(raw), 128 * 1024)
        payload = json.loads(raw)
        self.assertEqual(payload["schema"], "pudu.journey-code/v1")
        self.assertEqual([item["id"] for item in payload["snippets"]],
                         [spec["id"] for spec in pycon_web.JOURNEY_CODE_SPEC])
        for item in payload["snippets"]:
            self.assertEqual(set(item), {"id", "title", "path", "language", "start_line", "end_line", "code"})
            self.assertIn(item["language"], {"python", "typescript"})

    def test_unknown_journey_routes_and_traversal_are_not_found(self):
        for route in ("/api/journey/other", "/api/journey/code/extra", "/api/journey/", "/api/journey/../code",
                      "/api/journey/code?path=/etc/passwd"):
            with self.subTest(route=route), self.assertRaises(HTTPError) as raised:
                self.request(route)
            self.assertEqual(raised.exception.code, 404)

    def test_journey_code_failure_is_reported_without_exposing_paths(self):
        (self.project_root / "python/pudu_agent/transformers_report.py").write_text("x = 1\n", encoding="utf-8")
        with self.assertRaises(HTTPError) as raised:
            self.request("/api/journey/code")
        self.assertEqual(raised.exception.code, 503)
        body = raised.exception.read().decode("utf-8")
        self.assertNotIn(str(self.project_root), body)
        self.assertIn("unavailable", body)

    def test_start_rejects_unknown_fields_and_bad_json(self):
        with self.assertRaises(HTTPError):
            self.request("/api/runs", "POST", {"model": "qwen2.5:7b", "digest": "sha256:abc", "path": "/tmp"})
        self.assertEqual(self.calls, [])


MODULE = '''"""Module doc."""


def alpha(x):
    """Doc."""
    first = 1
    marker_start = 2
    middle = 3
    marker_end = 4
    return first


@decorator
def beta():
    return 1
'''


NESTED_MODULE = '''import ast


class Visitor:
    def other(self):
        pass
    def visit(self, node):
        name = node
        return name
'''

TS_SOURCE = '''import { x } from "y";

export function alpha() {
  const a = 1;
  // start-here
  const b = 2;
  // end-here
  return a + b;
}
// end-here (later)
const same = 1; const same2 = 2;
'''


def _ts_spec(**changes):
    spec = {"id": "ts-demo", "title": "Demo", "path": "demo.ts", "language": "typescript",
            "start": "start-here", "end": "end-here"}
    spec.update(changes)
    return spec


def _spec(**changes):
    spec = {"id": "demo", "title": "Demo", "path": "demo.py", "function": "alpha", "start": None, "end": None}
    spec.update(changes)
    return spec


class JourneyCodeResolverTests(unittest.TestCase):
    def test_whole_function_includes_decorators_and_exact_lines(self):
        resolved = pycon_web._resolve_snippet(_spec(function="beta"), MODULE)
        self.assertEqual((resolved["start_line"], resolved["end_line"]), (13, 15))
        self.assertEqual(resolved["code"], "@decorator\ndef beta():\n    return 1")
        whole = pycon_web._resolve_snippet(_spec(), MODULE)
        self.assertEqual((whole["start_line"], whole["end_line"]), (4, 10))
        self.assertTrue(whole["code"].startswith("def alpha(x):\n"))

    def test_anchors_select_an_inclusive_statement_range_and_skip_the_docstring(self):
        resolved = pycon_web._resolve_snippet(_spec(start="marker_start", end="marker_end"), MODULE)
        self.assertEqual((resolved["start_line"], resolved["end_line"]), (7, 9))
        self.assertEqual(resolved["code"], "    marker_start = 2\n    middle = 3\n    marker_end = 4")
        first = pycon_web._resolve_snippet(_spec(end="middle"), MODULE)
        self.assertEqual((first["start_line"], first["end_line"]), (6, 8))
        last = pycon_web._resolve_snippet(_spec(start="middle"), MODULE)
        self.assertEqual((last["start_line"], last["end_line"]), (8, 10))

    def test_missing_function_or_anchor_raises_a_clear_error(self):
        with self.assertRaisesRegex(ValueError, "function 'gamma'"):
            pycon_web._resolve_snippet(_spec(function="gamma"), MODULE)
        with self.assertRaisesRegex(ValueError, "start anchor 'nowhere'"):
            pycon_web._resolve_snippet(_spec(start="nowhere"), MODULE)
        with self.assertRaisesRegex(ValueError, "end anchor 'nowhere'"):
            pycon_web._resolve_snippet(_spec(end="nowhere"), MODULE)

    def test_end_anchor_is_only_searched_from_the_start_statement(self):
        with self.assertRaisesRegex(ValueError, "end anchor 'first = 1'"):
            pycon_web._resolve_snippet(_spec(start="middle", end="first = 1"), MODULE)

    def test_nested_functions_resolve_only_when_the_spec_asks_for_them(self):
        nested = _spec(function="visit", nested=True)
        resolved = pycon_web._resolve_snippet(nested, NESTED_MODULE)
        self.assertEqual((resolved["start_line"], resolved["end_line"]), (7, 9))
        self.assertTrue(resolved["code"].startswith("    def visit(self"))
        with self.assertRaisesRegex(ValueError, "function 'visit'"):
            pycon_web._resolve_snippet(_spec(function="visit"), NESTED_MODULE)

    def test_oversized_payload_is_refused(self):
        with patch.object(pycon_web, "MAX_JOURNEY_CODE_BYTES", 64):
            with self.assertRaisesRegex(ValueError, "exceeds"):
                pycon_web._journey_code_payload(pycon_web.PROJECT_ROOT)


class TypeScriptAnchorResolverTests(unittest.TestCase):
    def test_range_runs_from_the_first_start_line_through_the_first_end_line_inclusive(self):
        resolved = pycon_web._resolve_snippet(_ts_spec(), TS_SOURCE)
        self.assertEqual((resolved["start_line"], resolved["end_line"]), (5, 7))
        self.assertEqual(resolved["code"], "  // start-here\n  const b = 2;\n  // end-here")

    def test_start_and_end_may_be_the_same_line_and_end_skip_selects_a_later_match(self):
        single = pycon_web._resolve_snippet(_ts_spec(start="const b", end="const b"), TS_SOURCE)
        self.assertEqual((single["start_line"], single["end_line"]), (6, 6))
        later = pycon_web._resolve_snippet(_ts_spec(end="end-here", end_skip=1), TS_SOURCE)
        self.assertEqual((later["start_line"], later["end_line"]), (5, 10))

    def test_end_anchor_is_only_searched_from_the_start_line(self):
        with self.assertRaisesRegex(ValueError, "end anchor 'const a = 1'"):
            pycon_web._resolve_snippet(_ts_spec(start="end-here", end="const a = 1"), TS_SOURCE)
        after = pycon_web._resolve_snippet(_ts_spec(start="const b", end="return a"), TS_SOURCE)
        self.assertEqual((after["start_line"], after["end_line"]), (6, 8))

    def test_missing_anchors_raise_clear_errors(self):
        with self.assertRaisesRegex(ValueError, "start anchor 'nowhere'"):
            pycon_web._resolve_snippet(_ts_spec(start="nowhere"), TS_SOURCE)
        with self.assertRaisesRegex(ValueError, "end anchor 'nowhere'"):
            pycon_web._resolve_snippet(_ts_spec(end="nowhere"), TS_SOURCE)
        with self.assertRaisesRegex(ValueError, "end anchor"):
            pycon_web._resolve_snippet(_ts_spec(end_skip=5), TS_SOURCE)

    def test_typescript_specs_need_both_anchors(self):
        for changes in ({"start": None}, {"end": None}):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "anchor"):
                pycon_web._resolve_snippet(_ts_spec(**changes), TS_SOURCE)


class JourneyCodeSpecTests(unittest.TestCase):
    PYTHON_IDS = ["fixture-identity", "python-files", "ast-parse", "targeted-scan", "inheritance-scan",
                  "context-measurement", "report-stages", "repo-profile-complexity", "ollama-fixture-guard"]
    PUDU_IDS = ["fit-formula", "llama-bench-invocation", "bench-presets", "score-weights", "measured-origin",
                "intent-router", "rg-search", "code-graph"]
    GEMMA_IDS = ["gemma-probe-payload", "gemma-tokens-per-second"]
    HYBRID_IDS = ["redaction-scrub", "cloud-tag-guard"]
    HOUSE_IDS = ["house-policy-lock", "tool-call-validation"]
    CLASSIFY_IDS = ["json-enum-validation", "classify-accuracy-confusion"]
    REVIEW_IDS = ["review-ast-rules", "review-cross-check"]
    SEARCH_IDS = ["repo-read-lines", "repo-citation-grader"]
    EXPECTED_IDS = PYTHON_IDS + PUDU_IDS + GEMMA_IDS + HYBRID_IDS + HOUSE_IDS + CLASSIFY_IDS + REVIEW_IDS + SEARCH_IDS
    ALLOWED_PATHS = {
        "python/pudu_agent/transformers_evidence.py", "python/pudu_agent/transformers_report.py",
        "python/pudu_agent/transformers_repo_profile.py", "python/pudu_agent/transformers_ollama_demo.py",
        "python/pudu_agent/protocol.py", "python/pudu_agent/search.py", "python/pudu_agent/graph.py",
        "src/compatibility/local.ts", "src/benchmark/engine.ts", "src/benchmark/presets.ts",
        "src/benchmark/score.ts", "src/storage/benchmarks.ts", "python/pudu_agent/gemma4_smoke.py",
        "python/pudu_agent/model_client.py", "python/pudu_agent/house.py", "python/pudu_agent/tool_loop.py",
        "python/pudu_agent/json_task.py", "python/pudu_agent/classify_eval.py", "python/pudu_agent/review_watch.py",
        "python/pudu_agent/repo_agent.py", "python/pudu_agent/repo_agent_eval.py",
    }

    def setUp(self):
        self.payload = pycon_web._journey_code_payload(pycon_web.PROJECT_ROOT)
        self.snippets = {item["id"]: item for item in self.payload["snippets"]}

    def test_every_spec_id_resolves_in_order(self):
        self.assertEqual([spec["id"] for spec in pycon_web.JOURNEY_CODE_SPEC], self.EXPECTED_IDS)
        self.assertEqual(list(self.snippets), self.EXPECTED_IDS)
        self.assertEqual(self.payload["schema"], "pudu.journey-code/v1")

    def test_line_numbers_match_the_real_files(self):
        for item in self.snippets.values():
            with self.subTest(snippet=item["id"]):
                lines = (pycon_web.PROJECT_ROOT / item["path"]).read_text(encoding="utf-8").split("\n")
                self.assertGreaterEqual(item["start_line"], 1)
                self.assertLessEqual(item["start_line"], item["end_line"])
                self.assertEqual("\n".join(lines[item["start_line"] - 1:item["end_line"]]), item["code"])
                self.assertFalse(item["path"].startswith("/"))
                self.assertLessEqual(item["end_line"] - item["start_line"] + 1, 60)
                if item["language"] == "python":
                    ast.parse(textwrap.dedent(item["code"]))
                else:
                    self.assertTrue(item["path"].endswith(".ts"))

    def test_languages_follow_the_file_type(self):
        for item in self.snippets.values():
            with self.subTest(snippet=item["id"]):
                self.assertEqual(item["language"], "typescript" if item["path"].endswith(".ts") else "python")
        self.assertEqual([item["language"] for item in self.snippets.values()],
                         ["python"] * len(self.PYTHON_IDS) + ["typescript"] * 5 + ["python"] * 3 + ["python"] * len(self.GEMMA_IDS)
                         + ["python"] * len(self.HYBRID_IDS) + ["python"] * len(self.HOUSE_IDS)
                         + ["python"] * len(self.CLASSIFY_IDS) + ["python"] * len(self.REVIEW_IDS) + ["python"] * len(self.SEARCH_IDS))

    def test_snippets_show_the_code_the_chapters_describe(self):
        expectations = {
            "fixture-identity": ("EXPECTED_COMMIT", "EXPECTED_TAG"),
            "python-files": ("def _python_files", "rglob"),
            "ast-parse": ("def _parse", "ast.parse"),
            "targeted-scan": ("GenerationMixin", "GenerationConfig"),
            "inheritance-scan": ("models", "GenerationMixin"),
            "context-measurement": ("def _context_measurement", "byte_reduction_percent"),
            "report-stages": ("def build_report", "FIXTURE_IDENTITY"),
            "repo-profile-complexity": ("def _function_complexity", "ast.BoolOp"),
            "ollama-fixture-guard": ("def _validate_fixture", "fixture identity mismatch"),
            "fit-formula": ("quantFactor", "Q4_K_M: 0.65", "ratio <= 0.35", "bandwidthGuess"),
            "llama-bench-invocation": ('commandExists("llama-bench")', "llama-bench not found", '"-m"', '"-o"',
                                       "spawnTracked(bench, args"),
            "bench-presets": ("PRESETS", "quick:", "standard:", "stress:"),
            "score-weights": ("weight: 35", "weight: 25", "S: 60", "peakSwapGb"),
            "measured-origin": ('z.enum(["measured"])',),
            "intent-router": ("def classify_intent", "RELATIONSHIP", "IMPACT", '"TEXT"'),
            "rg-search": ('"--json"', "subprocess.run", "rg not found"),
            "code-graph": ("def visit_Call", "calls", "RESOLVED"),
            "gemma-probe-payload": ("def _payload", '"images"', '"think"', '"tools"'),
            "gemma-tokens-per-second": ("def tokens_per_second", "eval_count", "eval_duration"),
            "redaction-scrub": ("def scrub", "PATH_RE", "BLOB_RE", '"[blob]"', '"[user]"'),
            "cloud-tag-guard": ("def select_model", "_is_cloud_tag", "cloud model tags are not supported"),
            "house-policy-lock": ("def set_lock", "unlock_blocked_alarm_away", "PolicyViolation", '== "away"'),
            "tool-call-validation": ("def validate", "unknown_tool", "unexpected_argument", "missing_argument",
                                     "_validate_value"),
            "json-enum-validation": ("def _check_field", "enum_violation", '"enum"', "wrong_type", "too_long"),
            "classify-accuracy-confusion": ("correct", "valid_count", "matrix", "labels.index(predicted)", "invalid"),
            "review-ast-rules": ("def _call_finding", "eval_exec", "shell_true", "pickle_load", "yaml_unsafe_load", "SafeLoader"),
            "review-cross-check": ("def cross_check", "file_in_diff", "line_in_hunk", "LABEL_OUTSIDE", "LABEL_CORROBORATED",
                                   "SECURITY_RULES"),
            "repo-read-lines": ("def confine_path", '".."', "resolve(strict=True)", "relative_to(root)", ".git", "is_file()"),
            "repo-citation-grader": ("def _grade_citation", "hallucinated", "file_only", "line out of range", "path does not exist",
                                     "_overlaps"),
        }
        for snippet_id, needles in expectations.items():
            for needle in needles:
                with self.subTest(snippet=snippet_id, needle=needle):
                    self.assertIn(needle, self.snippets[snippet_id]["code"])
        self.assertNotIn("def collect_evidence", self.snippets["fixture-identity"]["code"])
        self.assertNotIn("energy", self.snippets["fit-formula"]["code"])
        self.assertLessEqual(len(json.dumps(self.payload).encode("utf-8")), 128 * 1024)

    def test_sources_are_only_the_fixed_allowlisted_files(self):
        self.assertEqual({spec["path"] for spec in pycon_web.JOURNEY_CODE_SPEC}, self.ALLOWED_PATHS)
        for spec in pycon_web.JOURNEY_CODE_SPEC:
            with self.subTest(snippet=spec["id"]):
                self.assertRegex(spec["path"], r"^(python/pudu_agent/[a-z0-9_]+\.py|src/[a-z]+/[a-z-]+\.ts)$")
                self.assertIn(spec["language"], {"python", "typescript"})


if __name__ == "__main__":
    unittest.main()
