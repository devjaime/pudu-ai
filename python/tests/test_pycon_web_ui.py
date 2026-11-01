"""Static and route contracts for the local PyCon presentation UI."""

import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import tempfile
import threading
import unittest
from pudu_agent.pycon_web import PRESENTATION_ASSETS, PRESENTATION_UI_ASSETS


ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "docs/demos/pycon-2026/web"


class Landmarks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []
        self.ids = set()
        self.labels = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append(tag)
        if attrs.get("id"):
            self.ids.add(attrs["id"])
        if tag == "label":
            self.labels.append(attrs.get("for"))


class PresentationUiTests(unittest.TestCase):
    def test_fixed_ui_routes_are_exact_and_traversal_is_not_routed(self):
        self.assertEqual(set(PRESENTATION_UI_ASSETS), {
            "/", "/web/styles.css", "/web/app.js", "/web/run-state.mjs", "/web/journey.js", "/web/journey.css",
            "/web/journey-model.mjs", "/web/house-model.mjs", "/web/house.js", "/web/review-model.mjs",
            "/web/search-model.mjs", "/web/vendor/three.module.js", "/web/vendor/three.core.js"})
        self.assertEqual(PRESENTATION_UI_ASSETS["/"],
                         ("docs/demos/pycon-2026/web/index.html", "text/html; charset=utf-8", 256 * 1024))
        self.assertEqual(PRESENTATION_UI_ASSETS["/web/journey.js"],
                         ("docs/demos/pycon-2026/web/journey.js", "text/javascript; charset=utf-8", 256 * 1024))
        self.assertEqual(PRESENTATION_UI_ASSETS["/web/journey.css"],
                         ("docs/demos/pycon-2026/web/journey.css", "text/css; charset=utf-8", 256 * 1024))
        self.assertEqual(PRESENTATION_UI_ASSETS["/web/journey-model.mjs"],
                         ("docs/demos/pycon-2026/web/journey-model.mjs", "text/javascript; charset=utf-8", 256 * 1024))
        self.assertEqual(PRESENTATION_UI_ASSETS["/web/house-model.mjs"],
                         ("docs/demos/pycon-2026/web/house-model.mjs", "text/javascript; charset=utf-8", 256 * 1024))
        self.assertEqual(PRESENTATION_UI_ASSETS["/web/house.js"],
                         ("docs/demos/pycon-2026/web/house.js", "text/javascript; charset=utf-8", 256 * 1024))
        self.assertEqual(PRESENTATION_UI_ASSETS["/web/review-model.mjs"],
                         ("docs/demos/pycon-2026/web/review-model.mjs", "text/javascript; charset=utf-8", 256 * 1024))
        self.assertEqual(PRESENTATION_UI_ASSETS["/web/search-model.mjs"],
                         ("docs/demos/pycon-2026/web/search-model.mjs", "text/javascript; charset=utf-8", 256 * 1024))
        for route in ("/web/vendor/three.module.js", "/web/vendor/three.core.js"):
            relative, content_type, limit = PRESENTATION_UI_ASSETS[route]
            self.assertEqual(relative, "docs/demos/pycon-2026" + route)
            self.assertEqual(content_type, "text/javascript; charset=utf-8")
            self.assertEqual(limit, 2 * 1024 * 1024)
        self.assertNotIn("/web/../../etc/passwd", PRESENTATION_UI_ASSETS)
        self.assertNotIn("/web/other.js", PRESENTATION_UI_ASSETS)
        self.assertNotIn("/web/vendor/other.js", PRESENTATION_UI_ASSETS)

    def test_gemma4_evidence_is_in_the_presentation_allowlist_with_the_right_types(self):
        self.assertEqual(PRESENTATION_ASSETS["gemma4-e4b-smoke.json"][1], "application/json")
        self.assertEqual(PRESENTATION_ASSETS["gemma4-vision-input.png"][1], "image/png")
        self.assertEqual(PRESENTATION_ASSETS["model-memory.json"][1], "application/json")
        self.assertEqual(PRESENTATION_ASSETS["house-runs.json"][1], "application/json")
        self.assertEqual(PRESENTATION_ASSETS["classify-dataset.json"][1], "application/json")
        self.assertEqual(PRESENTATION_ASSETS["classify-eval.json"][1], "application/json")
        self.assertEqual(PRESENTATION_ASSETS["review-watch-run.json"][1], "application/json")
        self.assertEqual(PRESENTATION_ASSETS["repo-agent-run.json"][1], "application/json")

    def test_every_committed_presentation_asset_exists_and_fits_its_own_size_cap(self):
        for name in ("gemma4-e4b-smoke.json", "gemma4-vision-input.png", "model-memory.json", "house-runs.json",
                     "classify-dataset.json", "classify-eval.json", "review-watch-run.json", "repo-agent-run.json"):
            relative, _content_type, limit = PRESENTATION_ASSETS[name]
            with self.subTest(name=name):
                path = ROOT / relative
                self.assertTrue(path.is_file(), relative)
                self.assertLessEqual(path.stat().st_size, limit)

    def test_every_ui_asset_exists_and_fits_its_own_size_cap(self):
        for route, (relative, _content_type, limit) in PRESENTATION_UI_ASSETS.items():
            with self.subTest(route=route):
                path = ROOT / relative
                self.assertTrue(path.is_file(), relative)
                self.assertLessEqual(path.stat().st_size, limit)

    def test_vendored_three_matches_the_recorded_hashes_and_license(self):
        vendor = WEB / "vendor"
        readme = (vendor / "README.md").read_text(encoding="utf-8")
        self.assertIn("three@0.187.0", readme)
        self.assertIn("MIT", readme)
        for name in ("three.module.js", "three.core.js", "three.LICENSE"):
            with self.subTest(name=name):
                digest = hashlib.sha256((vendor / name).read_bytes()).hexdigest()
                self.assertIn(f"`{name}` | `{digest}`", readme)
        self.assertIn("MIT License", (vendor / "three.LICENSE").read_text(encoding="utf-8"))
        self.assertIn("./three.core.js", (vendor / "three.module.js").read_text(encoding="utf-8"))

    def test_stage_status_is_not_rendered_as_evidence_or_marked_confirmed(self):
        script = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertIn("presentStage(stage)", script)
        self.assertIn("${stageView.label} · ${stageView.status}", script)
        self.assertNotIn('"status confirmed", stage.status', script)

    def test_pending_poll_keeps_run_and_resume_action(self):
        script = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertRegex(script, r"if \(outcome\.kind === \"pending\"\) \{[\s\S]*?return;\s*\}\s*activeRunId = null;")
        self.assertIn('resumeButton.addEventListener("click", () => pollActiveRun(activeRunId))', script)
        self.assertIn("Boolean(activeRunId)", script)

    def test_html_has_accessible_presentation_and_run_landmarks(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        parser = Landmarks()
        parser.feed(html)
        for landmark in ("header", "nav", "main", "section", "footer", "button", "label"):
            self.assertIn(landmark, parser.tags)
        for element_id in ("report", "run-status", "model-select", "run-button", "findings", "artifacts"):
            self.assertIn(element_id, parser.ids)
        self.assertIn("resume-run", parser.ids)
        self.assertIn('aria-live="polite"', html)
        self.assertIn('role="alert"', html)
        self.assertIn("skip-link", html)

    def test_presentation_contract_uses_spanish_evidence_and_narrative_labels(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        script = (WEB / "app.js").read_text(encoding="utf-8")
        joined = html + script
        for phrase in ("LLMs frente a repositorios gigantes", "búsqueda literal", "AST", "grafo",
                       "evidencia acotada", "modelo local", "verificación", "CONFIRMED", "INFERRED",
                       "UNRESOLVED", "no demuestra el impacto completo en tiempo de ejecución"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase.casefold(), joined.casefold())
        self.assertIn("/api/presentation/report.json", script)
        self.assertIn("/api/preflight", script)
        self.assertIn("/api/models", script)
        self.assertIn("/api/runs", script)
        self.assertIn("/events", script)
        self.assertIn("factual", joined.lower())

    def test_value_precedes_method_and_names_decision_outcome(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        visible_text = re.sub(r"<[^>]+>", " ", html)
        visible_text = re.sub(r"\s+", " ", visible_text).casefold()
        self.assertLess(html.index("id=\"impacto\""), html.index("id=\"metodo\""))
        for phrase in ("¿Qué puede romper este cambio?", "antes de aprobar", "3.682", "816.502",
                       "8 candidatos", "600+", "no estaba respaldada", "impacto completo en tiempo de ejecución sigue sin demostrarse"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase.casefold(), visible_text)
        self.assertIn("href=\"#impacto\"", html)

    def test_repository_context_precedes_method_and_explains_python_stack(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        visible_text = re.sub(r"<[^>]+>", " ", html)
        visible_text = re.sub(r"\s+", " ", visible_text).casefold()
        self.assertLess(html.index("id=\"repositorio\""), html.index("id=\"impacto\""))
        self.assertLess(html.index("id=\"impacto\""), html.index("id=\"metodo\""))
        for phrase in ("framework de definición de modelos", "2.764 archivos python",
                       "1.709 archivos python de pruebas", "531 directorios de modelos",
                       "python 3.10+", "pytorch 2.6+", "huggingface-hub", "tokenizers",
                       "safetensors", "http.server", "ast", "repositorios python grandes"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase.casefold(), visible_text)
        self.assertIn("href=\"#repositorio\"", html)

    def test_mobile_report_grid_can_shrink_without_horizontal_overflow(self):
        css = (WEB / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".report-grid{grid-template-columns:minmax(0,1fr)}", css)
        self.assertIn(".claim,.notice{overflow-wrap:anywhere}", css)

    def test_static_assets_have_no_remote_or_unsafe_rendering_patterns(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        script = (WEB / "app.js").read_text(encoding="utf-8")
        css = (WEB / "styles.css").read_text(encoding="utf-8")
        combined = html + script + css
        self.assertNotRegex(combined, r"https?://|//(?:fonts|cdn)\.")
        self.assertNotRegex(html, r"<script\b[^>]*>(?!\s*</script>)")
        self.assertNotRegex(script, r"\beval\s*\(|new\s+Function\s*\(|innerHTML")
        self.assertIn("textContent", script)
        self.assertIn("prefers-reduced-motion", css)
        self.assertIn(":focus-visible", css)
        self.assertRegex(css, r"min-width:\s*320px")


class JourneyShellTests(unittest.TestCase):
    def test_repository_chapter_follows_the_local_model_chapters(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        positions = [html.index(f'data-chapter="{chapter}"') for chapter in ("portada", "repositorio", "impacto", "metodo")]
        self.assertEqual(positions, sorted(positions))

    def test_index_loads_journey_assets_and_exposes_chapter_navigation(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        parser = Landmarks()
        parser.feed(html)
        self.assertIn('<link rel="stylesheet" href="/web/journey.css">', html)
        self.assertIn('<script type="module" src="/web/journey.js"></script>', html)
        for element_id in ("journey-nav", "journey-progress", "journey-announcer", "repo-stage", "repo-stats",
                           "repo-view-toggle", "repo-tooltip"):
            with self.subTest(element_id=element_id):
                self.assertIn(element_id, parser.ids)
        self.assertRegex(html, r'<nav[^>]*id="journey-nav"[^>]*aria-label="[^"]+"')
        self.assertRegex(html, r'id="journey-announcer"[^>]*aria-live="polite"')
        self.assertRegex(html, r'aria-label="Capítulo anterior"')
        self.assertRegex(html, r'aria-label="Capítulo siguiente"')

    def test_visible_copy_in_new_markup_uses_usted_not_voseo(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        visible = re.sub(r"<[^>]+>", " ", html)
        for voseo in ("pulsá", "validá", "mirá", "tenés", "podés", "elegí", "avanzá", "hacé"):
            with self.subTest(word=voseo):
                self.assertNotIn(voseo, visible.casefold())

    def test_journey_scripts_follow_the_same_safe_rendering_rules(self):
        for name in ("journey.js", "journey-model.mjs"):
            text = (WEB / name).read_text(encoding="utf-8")
            with self.subTest(name=name):
                self.assertNotRegex(text, r"https?://|//(?:fonts|cdn)\.")
                self.assertNotRegex(text, r"\beval\s*\(|new\s+Function\s*\(")
                self.assertNotRegex(text, r"innerHTML|insertAdjacentHTML|outerHTML|document\.write")
                self.assertNotRegex(text, r"setAttribute\(\s*[\"']style[\"']")
                self.assertNotRegex(text, r"<style|importScripts|XMLHttpRequest|WebSocket")
        script = (WEB / "journey.js").read_text(encoding="utf-8")
        self.assertIn("textContent", script)
        self.assertIn("/api/presentation/repo-profile.json", script)
        self.assertIn("/web/vendor/three.module.js", script)
        self.assertIn("prefers-reduced-motion", script)
        self.assertIn("/web/journey-model.mjs", script)
        css = (WEB / "journey.css").read_text(encoding="utf-8")
        self.assertIn("prefers-reduced-motion", css)
        self.assertIn(":focus-visible", css)
        self.assertNotRegex(css, r"https?://|@import|url\(\s*[\"']?(?!data:)")

    def test_chapter_stage_clips_offset_chapters_so_anchor_jumps_cannot_scroll_it(self):
        # Inactive chapters sit translated 3rem sideways; overflow:hidden still lets a bare
        # section hash (e.g. /#demostracion) scroll the stage and shift the visible chapter.
        css = (WEB / "journey.css").read_text(encoding="utf-8")
        rule = re.search(r"\.journey-ready \.chapters\{([^}]*)\}", css).group(1)
        self.assertIn("overflow:clip", rule)

    def test_step_chapters_follow_the_journey_order_and_close_with_the_build_recap(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        order = ["portada", "maquina", "estimar", "medir", "variacion", "contraste", "puntaje", "elegir",
                 "lanzamiento", "gemma", "clasificar", "revisar", "buscar", "agentlab", "trabajador", "hibrido", "repositorio", "impacto", "metodo", "identidad", "ast",
                 "ubicaciones", "medicion", "estados", "demostracion", "casa", "cierre"]
        self.assertEqual(re.findall(r'<section class="chapter[^"]*"[^>]*data-chapter="([a-z]+)"', html), order)
        for chapter in ("identidad", "ast", "ubicaciones", "medicion", "estados"):
            with self.subTest(chapter=chapter):
                self.assertRegex(html, rf'data-chapter="{chapter}"[\s\S]*?data-step-root="{chapter}"')
        self.assertLess(html.index('data-chapter="estados"'), html.index('id="evidencia"'))
        self.assertLess(html.index('id="evidencia"'), html.index('data-chapter="demostracion"'))
        self.assertIn('id="demo-code-root"', html)
        visible = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).casefold()
        self.assertIn("automatizar la recolección trazable", visible)
        self.assertIn("conclusiones quedan bajo control humano", visible)
        self.assertIn("cómo se construyó", visible)
        for module in ("transformers_evidence", "transformers_report", "transformers_repo_profile", "pycon_web"):
            with self.subTest(module=module):
                self.assertIn(module, html)
        self.assertEqual(html.count('class="journey-dot"'), len(order))

    def test_playback_labels_every_terminal_as_a_recorded_reproduction(self):
        model = (WEB / "journey-model.mjs").read_text(encoding="utf-8")
        script = (WEB / "journey.js").read_text(encoding="utf-8")
        self.assertIn("Reproducción de una corrida registrada — no se ejecuta en vivo", model)
        self.assertIn("DISCLAIMER", script)
        self.assertIn("/api/journey/code", script)
        self.assertIn("/api/presentation/report.json", script)
        self.assertIn("buildTranscripts", script)
        for needle in ('"ArrowRight"', '"ArrowLeft"', '"PageDown"', '"PageUp"', '"Home"', '"End"', 'case " "'):
            with self.subTest(key=needle):
                self.assertIn(needle, script)
        css = (WEB / "journey.css").read_text(encoding="utf-8")
        for selector in (".tui-screen", ".code-body", ".playbar", ".step-layout"):
            with self.subTest(selector=selector):
                self.assertIn(selector, css)

    def test_html_has_no_inline_styles_or_style_blocks(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertNotRegex(html, r"\sstyle\s*=")
        self.assertNotRegex(html, r"<style\b")

    def test_static_repository_numbers_match_the_committed_profile(self):
        import json
        profile = json.loads((ROOT / "docs/demos/pycon-2026/evidence/repo-profile.json").read_text(encoding="utf-8"))
        html = (WEB / "index.html").read_text(encoding="utf-8")
        visible = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
        dotted = lambda value: f"{value:,}".replace(",", ".")
        self.assertIn(f"{dotted(profile['totals']['source_files'])} archivos Python", visible)
        self.assertIn(f"{dotted(profile['totals']['test_files'])} archivos Python de pruebas", visible)
        self.assertIn(f"{profile['totals']['model_directories']} directorios de modelos", visible)


class LocalModelChapterTests(unittest.TestCase):
    NEW = ("maquina", "estimar", "medir", "variacion", "contraste", "puntaje", "elegir", "lanzamiento", "gemma",
           "clasificar", "revisar", "buscar", "agentlab", "trabajador", "hibrido")
    OPTIONAL = ("variacion", "puntaje", "lanzamiento", "gemma", "clasificar", "revisar", "buscar", "trabajador", "hibrido", "demostracion")

    def setUp(self):
        self.html = (WEB / "index.html").read_text(encoding="utf-8")
        self.script = (WEB / "journey.js").read_text(encoding="utf-8")
        self.model = (WEB / "journey-model.mjs").read_text(encoding="utf-8")
        self.css = (WEB / "journey.css").read_text(encoding="utf-8")
        self.visible = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", self.html)).casefold()

    def test_new_chapters_exist_and_come_before_the_repository_chapter(self):
        repository = self.html.index('data-chapter="repositorio"')
        previous = self.html.index('data-chapter="portada"')
        for chapter in self.NEW:
            with self.subTest(chapter=chapter):
                position = self.html.index(f'data-chapter="{chapter}"')
                self.assertGreater(position, previous)
                self.assertLess(position, repository)
                previous = position
                self.assertRegex(self.html, rf'data-chapter="{chapter}"[\s\S]*?data-step-root="{chapter}"')
                self.assertIn(f'data-nav="{chapter}"', self.html)

    def test_optional_chapters_are_badged_and_hidden_from_the_dots_in_short_mode(self):
        for chapter in self.OPTIONAL:
            with self.subTest(chapter=chapter):
                self.assertRegex(self.html, rf'<section class="chapter[^"]*"[^>]*data-chapter="{chapter}"[^>]*data-optional="true"')
                self.assertRegex(self.html, rf'<li[^>]*data-optional="true"[^>]*><a class="journey-dot"[^>]*data-nav="{chapter}"')
        self.assertIn("opcional", self.visible)
        self.assertIn("opt-badge", self.html)
        self.assertIn("[data-optional=\"true\"][hidden]", self.css)

    def test_talk_length_toggle_is_accessible_and_persisted_per_session(self):
        self.assertRegex(self.html, r'id="talk-mode"[^>]*role="group"[^>]*aria-label="Duración de la charla"')
        for minutes in ("30", "60"):
            self.assertRegex(self.html, rf'<button[^>]*data-talk-mode="{minutes}"[^>]*aria-pressed="(?:true|false)"')
        self.assertIn("charla", self.visible)
        self.assertIn("sessionStorage", self.script)
        self.assertIn("talk-timing", self.html)
        self.assertIn("aria-live", self.html[self.html.index('id="talk-timing"') - 200:self.html.index('id="talk-timing"') + 200])

    def test_journey_loads_the_snapshot_and_keeps_estimates_apart_from_measurements(self):
        self.assertIn("/api/presentation/pudu-ai-snapshot.json", self.script)
        self.assertIn("buildPuduTranscripts", self.script)
        self.assertIn("buildSceneSpecs", self.script)
        for phrase in ("no se ejecuta en vivo", "solo estimado", "medido el", "source: estimated", "estimado",
                       "no disponible en este equipo"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.model)
        for needle in ("Solo en este equipo",):
            self.assertIn(needle, self.html)

    def test_no_voseo_or_tuteo_across_html_and_scripts(self):
        combined = (self.html + self.script + self.model).casefold()
        for word in ("pulsá", "validá", "tenés", "podés", "hacé", "seleccioná", "mirá", "elegí", "avanzá", "usá "):
            with self.subTest(word=word):
                self.assertNotIn(word, combined)

    def test_scenes_have_fallbacks_and_follow_the_view_toggle_and_reduced_motion(self):
        for needle in ("SpecScene3D", "SpecSvgView", "webglAvailable", "reduceMotion", "visibilitychange", "devicePixelRatio",
                       "forceContextLoss", "prefers-reduced-motion"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.script)
        self.assertIn("Math.min(window.devicePixelRatio || 1, 2)", self.script)
        self.assertIn("sessionStorage", self.script)

    def test_scenes_frame_their_content_and_the_mobile_label_rule_can_win_the_cascade(self):
        for needle in ("fitCamera", "labelAnchor", "measureLabels", "framedCamera"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.script)
        mobile = re.search(r"@media\(max-width:760px\)\{[\s\S]*?\n\}", self.css).group(0)
        base = re.search(r"\n\.scene-label\{[^}]*\}", self.css).group(0)
        self.assertIn("font-size:.9rem", base)
        # A bare `.scene-label` rule inside the media block loses to the later base rule; it must be more specific.
        self.assertRegex(mobile, r"\.scene-labels \.scene-label\{font-size:")

    def test_gemma_chapter_loads_the_memory_evidence_with_a_schema_check_and_renders_it_with_the_table_visual(self):
        self.assertIn("/api/presentation/model-memory.json", self.script)
        self.assertIn("pudu.model-memory/v1", self.script)
        self.assertIn("journeyData.memory", self.script)
        self.assertIn("buildPuduTranscripts(data.snapshot, data.profile, data.smoke, data.memory, data.classify)", self.script)
        # The beat reuses the DOM-built table visual; the evidence is optional, so a failed load only hides that beat.
        self.assertIn("¿Entra en mi máquina?", self.model)
        self.assertIn("medido en este equipo · RSS de llama-server", self.model)
        self.assertNotIn("innerHTML", self.script)

    def test_committed_memory_evidence_is_a_complete_redacted_measurement(self):
        data = json.loads((ROOT / PRESENTATION_ASSETS["model-memory.json"][0]).read_text(encoding="utf-8"))
        self.assertEqual(data["schema"], "pudu.model-memory/v1")
        self.assertEqual(data["contexts"], [4096, 32768])
        self.assertGreaterEqual(len(data["models"]), 4)
        for model in data["models"]:
            with self.subTest(tag=model["tag"]):
                self.assertEqual([run["requested_context"] for run in model["runs"]], data["contexts"])
                for run in model["runs"]:
                    self.assertEqual(run["status"], "ok")
                    self.assertGreater(run["rss_gb"], 0)
                    self.assertLessEqual(run["num_ctx"], model["context_length"])
        self.assertNotRegex(json.dumps(data), r"/(?:Users|Volumes|private|opt|var)/|sha256-")
        self.assertEqual(data["system"]["before"]["total_ram_gb"], 16.0)

    def test_gemma_chapter_loads_the_smoke_evidence_and_renders_the_vision_input_safely(self):
        self.assertIn("/api/presentation/gemma4-e4b-smoke.json", self.script)
        self.assertIn("pudu.gemma4-smoke/v1", self.script)
        self.assertIn("/api/presentation/${image.file}", self.model)
        self.assertIn('createElement("img")', self.script)
        self.assertIn("vision-thumb", self.css)
        self.assertIn("senses", self.model)
        for phrase in ("audio · declarado, no probado", "una corrida de humo", "lo que inventó", "el modelo propone, el código ejecuta"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.model)
        self.assertIn("Un modelo local, varios sentidos", self.html)
        self.assertIn('data-nav="gemma"', self.html)

    def test_classification_chapter_loads_both_evidence_files_with_schema_checks_and_renders_without_unsafe_apis(self):
        for route in ("/api/presentation/classify-dataset.json", "/api/presentation/classify-eval.json",
                      "pudu.classify-dataset/v1", "pudu.classify-eval/v1", "journeyData.classify",
                      "buildPuduTranscripts(data.snapshot, data.profile, data.smoke, data.memory, data.classify)",
                      "buildSceneSpecs(data.snapshot, data.smoke, data.classify)"):
            with self.subTest(route=route):
                self.assertIn(route, self.script)
        self.assertIn("Clasificar y evaluar: ¿cuándo confiar en un modelo local?", self.html)
        self.assertIn('data-nav="clasificar"', self.html)
        section = self.html[self.html.index('data-chapter="clasificar"'):self.html.index('data-chapter="agentlab"')]
        self.assertIn("conjunto pequeño etiquetado a mano", section)
        self.assertIn('aria-labelledby="clasificar-title"', section)
        self.assertIn('id="clasificar-title"', section)
        self.assertNotRegex(self.html + self.model, r"https?://")
        for phrase in ("medido en este equipo · conjunto pequeño etiquetado a mano", "Validez estructural ≠ veracidad",
                       "confusion", "no es un benchmark público"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.model)
        self.assertIn("No se pudo cargar la evidencia de la evaluación de clasificación", self.script)
        for forbidden in ("innerHTML", "eval(", "new Function"):
            self.assertNotIn(forbidden, self.script)

    def test_review_chapter_loads_the_run_evidence_with_a_schema_check_and_merges_its_own_module(self):
        review = (WEB / "review-model.mjs").read_text(encoding="utf-8")
        for needle in ("/api/presentation/review-watch-run.json", "pudu.review-watch-run/v1", "journeyData.review",
                       'from "/web/review-model.mjs"', "buildReviewTranscript(data.review)", "buildReviewSpecs(data.review)",
                       "No se pudo cargar la evidencia del revisor local"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.script)
        self.assertIn('from "./journey-model.mjs"', review)
        self.assertIn("Un revisor local 24/7: primero reglas, después el modelo", self.html)
        self.assertIn('data-nav="revisar"', self.html)
        section = self.html[self.html.index('data-chapter="revisar"'):self.html.index('data-chapter="agentlab"')]
        self.assertIn('data-optional="true"', section)
        self.assertIn('aria-labelledby="revisar-title"', section)
        self.assertIn('id="revisar-title"', section)
        self.assertIn('data-step-root="revisar"', section)
        self.assertIn("medido en este equipo", section)
        self.assertNotRegex(self.html + review, r"https?://")
        for phrase in ("ejemplo documentado, no instalado", "proyección aritmética, no medida 24 h", "pipeline",
                       "verificado contra el diff", "fuera del diff", "corroborado por la regla determinista",
                       "Validez estructural ≠ veracidad", "medido en este equipo; una corrida sobre commits de este mismo repositorio"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, review)
        for forbidden in ("innerHTML", "eval(", "new Function"):
            self.assertNotIn(forbidden, review)

    def test_search_chapter_loads_the_run_evidence_with_a_schema_check_and_merges_its_own_module(self):
        search = (WEB / "search-model.mjs").read_text(encoding="utf-8")
        for needle in ("/api/presentation/repo-agent-run.json", "pudu.repo-agent-run/v1", "journeyData.search",
                       'from "/web/search-model.mjs"', "buildSearchTranscript(data.search, data.profile)",
                       "buildSearchSpecs(data.search, data.profile)", "No se pudo cargar la evidencia de la búsqueda con herramientas"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.script)
        self.assertIn('from "./journey-model.mjs"', search)
        self.assertIn("El modelo al volante: buscar en un repositorio gigante", self.html)
        self.assertIn('data-nav="buscar"', self.html)
        section = self.html[self.html.index('data-chapter="buscar"'):self.html.index('data-chapter="agentlab"')]
        self.assertIn('data-optional="true"', section)
        self.assertIn('aria-labelledby="buscar-title"', section)
        self.assertIn('id="buscar-title"', section)
        self.assertIn('data-step-root="buscar"', section)
        self.assertIn("una corrida registrada", section)
        self.assertNotRegex(self.html + search, r"https?://")
        for phrase in ("medido en este equipo; fixture transformers v5.20.2; una corrida por pregunta; seed fijo", "repomap",
                       "el modelo dijo", "el código comprobó", "alucinadas", "fuera de src"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, search)
        for forbidden in ("innerHTML", "eval(", "new Function"):
            self.assertNotIn(forbidden, search)

    def test_committed_classification_evidence_is_labeled_and_redacted(self):
        dataset = json.loads((ROOT / PRESENTATION_ASSETS["classify-dataset.json"][0]).read_text(encoding="utf-8"))
        evaluation = json.loads((ROOT / PRESENTATION_ASSETS["classify-eval.json"][0]).read_text(encoding="utf-8"))
        self.assertEqual(dataset["label"], "conjunto etiquetado a mano para esta charla; no es un benchmark público")
        self.assertEqual(evaluation["dataset"]["items"], len(dataset["items"]))
        self.assertTrue(evaluation["label"].startswith("medido en este equipo; conjunto pequeño etiquetado a mano; "))
        for data in (dataset, evaluation):
            self.assertNotRegex(json.dumps(data), r"/(?:Users|Volumes|private|opt|var)/|sha256-")

    def test_hybrid_chapter_is_illustrative_loopback_only_and_renders_without_unsafe_apis(self):
        self.assertIn("Local y nube, sin perder el control", self.html)
        self.assertIn('data-nav="hibrido"', self.html)
        self.assertIn("Local + cloud", self.html)
        section = self.html[self.html.index('data-chapter="hibrido"'):self.html.index('data-chapter="repositorio"')]
        self.assertIn("diseño ilustrativo · no se ejecuta en esta charla", section.casefold())
        self.assertNotRegex(self.html + self.model, r"https?://")
        for phrase in ("diseño ilustrativo · no se ejecuta en esta charla", "solo evidencia redactada, nunca el repositorio completo",
                       "nube con evidencia redactada", "siempre local + humano", "hybrid"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.model)
        self.assertIn("Solo en este equipo", self.html)
        self.assertIn("hibrido", self.script)
        for forbidden in ("innerHTML", "eval(", "new Function"):
            self.assertNotIn(forbidden, self.script)

    def test_hybrid_redaction_example_is_what_the_real_scrub_function_produces(self):
        from pudu_agent.gemma4_smoke import scrub

        before = "error en /Users/ana/proyecto/src/auth.py (blob sha256-cafebabedeadbeef) de ana"
        after = "error en [path] (blob [blob]) de [user]"
        self.assertEqual(scrub(before, extra_terms=("ana",)), after)
        self.assertIn(before, self.model)
        self.assertIn(after, self.model)

    def test_stat_counters_never_wrap(self):
        rule = re.search(r"\.stat-value\{[^}]*\}", self.css).group(0)
        self.assertIn("white-space:nowrap", rule)
        self.assertIn("tabular-nums", rule)
        self.assertIn("overflow", rule)


class HouseChapterTests(unittest.TestCase):
    """The finale: a three.js house that a local model controls through validated tool calls on simulated devices."""

    def setUp(self):
        self.html = (WEB / "index.html").read_text(encoding="utf-8")
        self.script = (WEB / "house.js").read_text(encoding="utf-8")
        self.model = (WEB / "house-model.mjs").read_text(encoding="utf-8")
        self.css = (WEB / "journey.css").read_text(encoding="utf-8")
        self.journey = (WEB / "journey.js").read_text(encoding="utf-8")
        start = self.html.index('data-chapter="casa"')
        self.section = self.html[start:self.html.index('data-chapter="cierre"')]
        self.visible = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", self.section))

    def test_casa_is_the_finale_right_before_the_closing_chapter_and_has_a_nav_dot(self):
        self.assertLess(self.html.index('data-chapter="demostracion"'), self.html.index('data-chapter="casa"'))
        self.assertLess(self.html.index('data-chapter="casa"'), self.html.index('data-chapter="cierre"'))
        self.assertRegex(self.html, r'<a class="journey-dot" href="#casa" data-nav="casa">')
        dots = re.findall(r'data-nav="([a-z]+)"', self.html)
        self.assertEqual(dots[-2:], ["casa", "cierre"])
        self.assertNotRegex(self.section, r'data-optional="true"')
        self.assertIn('id="casa-title"', self.section)
        self.assertIn("Una casa completa, controlada por un modelo local", self.section)
        self.assertIn('id="house-root"', self.section)

    def test_the_transformers_live_run_is_optional_so_the_short_talk_ends_with_the_house(self):
        self.assertRegex(self.html, r'<section class="chapter demo"[^>]*data-chapter="demostracion"[^>]*data-optional="true"')
        self.assertRegex(self.html, r'<li[^>]*data-optional="true"[^>]*><a class="journey-dot"[^>]*data-nav="demostracion"')

    def test_the_labels_name_simulation_live_mode_and_the_recording(self):
        for label in ("Dispositivos simulados · el modelo corre en este equipo", "En vivo",
                      "Reproducción de una corrida registrada (", "Ver corrida registrada", "Iniciar",
                      "Comprobación determinista del estado final", "El modelo dijo", "El código comprobó", "política: "):
            with self.subTest(label=label):
                self.assertTrue(label in self.script or label in self.model or label in self.section, label)
        self.assertIn("ninguna acción toca hardware real", self.visible.casefold())

    def test_the_controller_uses_the_house_api_polls_and_falls_back_to_the_recording(self):
        for needle in ("/api/house", "/api/house/runs", "/api/models", "/api/presentation/house-runs.json",
                       "runRequest", "pollPath", "chooseModel", "recordedRun", "recordedLabel", "replaySchedule",
                       "promptStatus", "setTimeout", "AbortController"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.script)
        self.assertRegex(self.script, r"600")
        self.assertIn("HTTP", self.script)

    def test_house_scripts_follow_the_safe_rendering_rules_and_use_the_vendored_three(self):
        for name, text in (("house.js", self.script), ("house-model.mjs", self.model)):
            with self.subTest(name=name):
                self.assertNotRegex(text, r"https?://|//(?:fonts|cdn)\.")
                self.assertNotRegex(text, r"\beval\s*\(|new\s+Function\s*\(")
                self.assertNotRegex(text, r"innerHTML|insertAdjacentHTML|outerHTML|document\.write")
                self.assertNotRegex(text, r"setAttribute\(\s*[\"']style[\"']")
                self.assertNotRegex(text, r"<style|importScripts|XMLHttpRequest|WebSocket")
        self.assertIn('import("/web/vendor/three.module.js")', self.script)
        self.assertIn('from "/web/house-model.mjs"', self.script)
        self.assertIn("textContent", self.script)
        self.assertNotIn("document.", self.model)

    def test_reduced_motion_and_missing_webgl_use_the_top_down_svg_view(self):
        for needle in ("prefers-reduced-motion", "reduceMotion", "webglAvailable", "HouseSvgView", "HouseScene3D",
                       "forceContextLoss", "visibilitychange", "devicePixelRatio", "PointLight", "emissive",
                       "createElementNS", "Vista 2D", "Vista 3D", "webglcontextlost"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.script)
        self.assertIn("prefers-reduced-motion", self.css)
        self.assertRegex(self.css, r"\.house-layout\{[^}]*grid-template-columns")

    def test_the_layout_never_overflows_on_narrow_screens(self):
        self.assertRegex(self.css, r"\.house-layout>\*\{[^}]*min-width:0")
        self.assertRegex(self.css, r"@media\(max-width:1100px\)\{[^@]*\.house-layout\{grid-template-columns:minmax\(0,1fr\)")
        for needle in (".house-log", "overflow-wrap:anywhere", ".house-policy", ".house-contrast"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.css)
        self.assertNotRegex(self.css, r"https?://|@import")

    def test_copy_uses_usted_and_never_tutea(self):
        copy = f"{self.visible} {self.script} {self.model}".casefold()
        for tuteo in ("puedes", "tienes", "elige ", "pulsa ", "haz ", "mira ", "escribe ", "selecciona "):
            with self.subTest(word=tuteo):
                self.assertNotIn(tuteo, copy)
        for voseo in ("pulsá", "tenés", "podés", "elegí", "escribí"):
            self.assertNotIn(voseo, copy)

    def test_every_number_comes_from_the_api_or_the_evidence_not_from_literals_in_the_copy(self):
        # The limits and counts are read from the API (`limits`, `layout`) and the recording; the copy has no literals.
        self.assertNotRegex(self.visible, r"\d")
        self.assertIn("limits.max_prompt_chars", self.script)
        self.assertIn("total_area_m2", self.script)
        self.assertNotRegex(self.script, r"[\"'`][^\"'`\n]*\b(?:280|130[.,]5)\b[^\"'`\n]*[\"'`]")

    def test_journey_wires_the_chapter_and_hands_it_the_shared_code_panel(self):
        self.assertIn('import("/web/house.js")', self.journey)
        self.assertIn("createHouseChapter", self.journey)
        self.assertIn("house-policy-lock", self.journey)
        self.assertIn("tool-call-validation", self.journey)
        self.assertNotRegex(self.journey, r"hooks\.casa\s*=\s*\{[^}]*innerHTML")


if __name__ == "__main__":
    unittest.main()
