import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
README = ROOT / "README.md"
README_ES = ROOT / "README.es.md"
RUNBOOK = ROOT / "docs/demos/pycon-2026/DEMO_RUNBOOK.es.md"
JOURNEY_MODEL = ROOT / "docs/demos/pycon-2026/web/journey-model.mjs"
WEB_COMMAND = "PYTHONPATH=python python3 -m pudu_agent.pycon_web --ollama-url http://127.0.0.1:11435 --port 8765"


class PyConWebDocumentationTests(unittest.TestCase):
    def test_readme_has_bilingual_web_quick_paths_and_valid_runbook_link(self):
        text = README.read_text(encoding="utf-8")
        for required in ("English quick path — web", "Español — acceso rápido web", WEB_COMMAND,
                         "http://127.0.0.1:8765", "OLLAMA_NO_CLOUD=1", "not API attestation",
                         "no demuestra corrección factual"):
            with self.subTest(required=required):
                self.assertIn(required, text)
        links = re.findall(r"\[[^]]+\]\(([^)]+)\)", text)
        self.assertIn("docs/demos/pycon-2026/DEMO_RUNBOOK.es.md", links)
        self.assertTrue((ROOT / "docs/demos/pycon-2026/DEMO_RUNBOOK.es.md").is_file())

    def test_runbook_documents_web_flow_and_direct_cli_fallback(self):
        text = RUNBOOK.read_text(encoding="utf-8")
        for required in ("Terminal 1", "Terminal 2", "OLLAMA_HOST=127.0.0.1:11435 OLLAMA_NO_CLOUD=1 ollama serve",
                         "OLLAMA_HOST=127.0.0.1:11435 ollama list", WEB_COMMAND,
                         "http://127.0.0.1:8765", "--port 8766", "Actualizar modelos", "Iniciar una corrida", "NOT_RUN",
                         "horizonte de polling no cancela", "no demuestra que sus afirmaciones sean ciertas",
                         "Ctrl-C", "ollama pull",
                         "pudu_agent.transformers_ollama_demo --ollama-url http://127.0.0.1:11435"):
            with self.subTest(required=required):
                self.assertIn(required, text)
        for target in ("evidence/report.md", "evidence/report.json"):
            self.assertTrue((RUNBOOK.parent / target).exists(), target)
        self.assertIn("pycon-2026-transformers-demo.mp4", text)


def journey_chapters():
    """(id, title, optional, minutes30, minutes60) read from the CHAPTERS registry of the journey."""
    text = JOURNEY_MODEL.read_text(encoding="utf-8")
    block = text[text.index("export const CHAPTERS = ["):text.index("];", text.index("export const CHAPTERS = ["))]
    rows = re.findall(r'\{ id: "([^"]+)".*?title: "([^"]+)".*?minutes: \[(\d+), (\d+)\](, optional: true)? \}', block)
    return [(i, t, bool(o), int(a), int(b)) for i, t, a, b, o in rows]


class PyConJourneyDocumentationTests(unittest.TestCase):
    def setUp(self):
        self.runbook = RUNBOOK.read_text(encoding="utf-8")
        self.readme = README.read_text(encoding="utf-8")
        self.readme_es = README_ES.read_text(encoding="utf-8")

    def test_registry_is_parsed_completely(self):
        chapters = journey_chapters()
        self.assertEqual(len(chapters), 27)
        self.assertEqual(sum(row[3] for row in chapters), 30)
        self.assertEqual(sum(row[4] for row in chapters), 60)
        self.assertEqual(sum(1 for row in chapters if row[2]), 10)

    def test_the_classification_chapter_is_optional_after_gemma_and_the_case_chapters_make_room(self):
        chapters = {row[0]: row for row in journey_chapters()}
        order = [row[0] for row in journey_chapters()]
        self.assertEqual(order[order.index("gemma") + 1], "clasificar")
        self.assertTrue(chapters["clasificar"][2])
        self.assertEqual(chapters["clasificar"][3:], (0, 3))
        self.assertEqual(chapters["clasificar"][1], "Clasificar y evaluar: ¿cuándo confiar en un modelo local?")
        for chapter_id, minutes in {"repositorio": 1, "impacto": 1, "medicion": 1, "estados": 1}.items():
            with self.subTest(chapter=chapter_id):
                self.assertEqual(chapters[chapter_id][4], minutes)

    def test_runbook_documents_the_classification_chapter_and_its_generator(self):
        notes = self.runbook[self.runbook.index("Qué decir en cada capítulo"):]
        row = next(line for line in notes.splitlines() if line.startswith("| `clasificar` |"))
        for required in ("JSON válido", "respuesta correcta", "gemma4:e4b", "gemma3:1b", "conjunto pequeño etiquetado a mano",
                         "no es un benchmark público", "matriz de confusión", "misma semilla", "semilla distinta",
                         "Validez estructural ≠ veracidad", "regla determinista"):
            with self.subTest(required=required):
                self.assertIn(required, row)
        start = self.runbook.index("### Regenerar los datos de la charla")
        regeneration = self.runbook[start:self.runbook.index("### Comandos pudu-ai en vivo", start)]
        for required in ("PYTHONPATH=python python3 -m pudu_agent.classify_eval", "classify-eval.json", "classify-dataset.json",
                         "un modelo a la vez", "/api/ps"):
            with self.subTest(required=required):
                self.assertIn(required, regeneration)
        sequence = self.runbook[self.runbook.index("## Secuencia completa de charla — 60 minutos"):]
        self.assertIn("27 capítulos", sequence)
        self.assertIn("| 26–29 | Opcional: clasificar y evaluar | `clasificar` |", sequence)

    def test_the_review_chapter_is_optional_after_clasificar_and_takes_its_minutes_from_gemma_hibrido_and_repositorio(self):
        chapters = {row[0]: row for row in journey_chapters()}
        order = [row[0] for row in journey_chapters()]
        self.assertEqual(order[order.index("clasificar") + 1], "revisar")
        self.assertEqual(order[order.index("revisar") + 1], "buscar")
        self.assertTrue(chapters["revisar"][2])
        self.assertEqual(chapters["revisar"][3:], (0, 3))
        self.assertEqual(chapters["revisar"][1], "Un revisor local 24/7: primero reglas, después el modelo")
        for chapter_id, minutes in {"gemma": 2, "hibrido": 2, "repositorio": 1}.items():
            with self.subTest(chapter=chapter_id):
                self.assertEqual(chapters[chapter_id][4], minutes)

    def test_runbook_documents_the_review_chapter_its_generator_and_the_sequence(self):
        notes = self.runbook[self.runbook.index("Qué decir en cada capítulo"):]
        row = next(line for line in notes.splitlines() if line.startswith("| `revisar` |"))
        for required in ("ejemplo documentado, no instalado", "launchd", "primero reglas", "gemma4:e4b", "verificado contra el diff",
                         "fuera del diff", "corroborado por la regla determinista", "proyección aritmética, no medida 24 h",
                         "una corrida sobre commits de este mismo repositorio", "Validez estructural ≠ veracidad", "persona",
                         "solo lectura", "loopback"):
            with self.subTest(required=required):
                self.assertIn(required, row)
        start = self.runbook.index("### Regenerar los datos de la charla")
        regeneration = self.runbook[start:self.runbook.index("### Comandos pudu-ai en vivo", start)]
        for required in ("PYTHONPATH=python python3 -m pudu_agent.review_record", "review-watch-run.json", "pudu_agent.review_watch",
                         "un modelo a la vez", "/api/ps", "review-watch/README.md"):
            with self.subTest(required=required):
                self.assertIn(required, regeneration)
        sequence = self.runbook[self.runbook.index("## Secuencia completa de charla — 60 minutos"):]
        self.assertIn("| 29–32 | Opcional: revisor local 24/7 | `revisar` |", sequence)
        table = self.runbook[self.runbook.index("### Capítulos y minutos"):self.runbook.index("### Qué decir en cada capítulo")]
        self.assertIn("27 en 60 min", table)

    def test_the_search_chapter_is_optional_after_revisar_and_takes_its_minutes_from_three_optional_chapters(self):
        chapters = {row[0]: row for row in journey_chapters()}
        order = [row[0] for row in journey_chapters()]
        self.assertEqual(order[order.index("revisar") + 1], "buscar")
        self.assertEqual(order[order.index("buscar") + 1], "agentlab")
        self.assertTrue(chapters["buscar"][2])
        self.assertEqual(chapters["buscar"][3:], (0, 3))
        self.assertEqual(chapters["buscar"][1], "El modelo al volante: buscar en un repositorio gigante")
        for chapter_id, minutes in {"clasificar": 3, "gemma": 2, "hibrido": 2, "casa": 5}.items():
            with self.subTest(chapter=chapter_id):
                self.assertEqual(chapters[chapter_id][4], minutes)

    def test_runbook_documents_the_search_chapter_its_generator_and_the_sequence(self):
        notes = self.runbook[self.runbook.index("Qué decir en cada capítulo"):]
        row = next(line for line in notes.splitlines() if line.startswith("| `buscar` |"))
        for required in ("gemma4:e4b", "decide qué buscar", "solo lectura", "acotad", "file:line", "verdad de referencia", "ripgrep",
                         "una corrida por pregunta", "fixture transformers v5.20.2", "citas alucinadas", "El modelo dijo",
                         "El código comprobó", "no es un benchmark", "Validez estructural ≠ veracidad"):
            with self.subTest(required=required):
                self.assertIn(required, row)
        start = self.runbook.index("### Regenerar los datos de la charla")
        regeneration = self.runbook[start:self.runbook.index("### Comandos pudu-ai en vivo", start)]
        for required in ("PYTHONPATH=python python3 -m pudu_agent.repo_agent_record", "repo-agent-run.json", "pudu_agent.repo_agent_eval",
                         "un modelo a la vez", "/api/ps", "PUDU_TRANSFORMERS_FIXTURE"):
            with self.subTest(required=required):
                self.assertIn(required, regeneration)
        sequence = self.runbook[self.runbook.index("## Secuencia completa de charla — 60 minutos"):]
        self.assertIn("| 32–35 | Opcional: buscar en un repositorio gigante | `buscar` |", sequence)
        self.assertIn("27 capítulos", sequence)

    def test_the_house_closes_both_modes_and_replaces_the_live_transformers_run_in_the_short_talk(self):
        chapters = {row[0]: row for row in journey_chapters()}
        self.assertEqual([row[0] for row in journey_chapters()][-3:], ["demostracion", "casa", "cierre"])
        self.assertTrue(chapters["demostracion"][2])
        self.assertEqual(chapters["demostracion"][3], 0)
        self.assertGreaterEqual(chapters["demostracion"][4], 2, "optional chapters keep at least two minutes")
        self.assertFalse(chapters["casa"][2])
        self.assertEqual(chapters["casa"][3], 2, "the house takes the 30-minute budget of the live run")
        self.assertGreaterEqual(chapters["casa"][4], 2)
        for chapter_id, _title, optional, short, long in journey_chapters():
            with self.subTest(chapter=chapter_id):
                self.assertGreaterEqual(long, 2 if optional else 1)
                self.assertGreaterEqual(short, 0 if optional else 1)

    def test_runbook_documents_the_house_chapter_and_its_plan_b(self):
        notes = self.runbook[self.runbook.index("Qué decir en cada capítulo"):]
        casa = next(line for line in notes.splitlines() if line.startswith("| `casa` |"))
        for required in ("gemma4:e4b", "dispositivos simulados", "comprobación determinista", "El modelo dijo",
                         "El código comprobó", "puerta_con_alarma", "buenas_noches"):
            with self.subTest(required=required):
                self.assertIn(required, casa)
        for required in ("Plan B", "Ollama", "reproduce la grabación automáticamente", "house-runs.json",
                         "pudu_agent.house_record"):
            with self.subTest(required=required):
                self.assertIn(required, self.runbook)

    def test_runbook_documents_the_web_journey_controls_and_launch(self):
        for required in ("Recorrido web de la charla", "export PUDU_TRANSFORMERS_FIXTURE", "ArrowLeft", "PageUp",
                         "PageDown", "Espacio", "Home", "End", "1–9", "Charla: 30 min / 60 min",
                         "Vista 2D", "WebGL", "puede estar ocupado", "--port 8766"):
            with self.subTest(required=required):
                self.assertIn(required, self.runbook)

    def test_runbook_chapter_tables_follow_the_registry_in_both_modes(self):
        chapters = journey_chapters()
        for mode, column in (("30", 3), ("60", 4)):
            heading = f"Secuencia completa de charla — {mode} minutos"
            self.assertIn(heading, self.runbook)
        for chapter_id, title, optional, short, long in chapters:
            with self.subTest(chapter=chapter_id):
                row = next((line for line in self.runbook.splitlines()
                            if line.startswith("|") and f"`{chapter_id}`" in line and title in line), None)
                self.assertIsNotNone(row, f"runbook table row for {chapter_id}")
                self.assertEqual("opcional" in row, optional, row)
                self.assertIn(f"| {short} " if short else "| — ", row)
                self.assertIn(f"| {long} ", row)
        self.assertIn("**Total** | **30**", self.runbook)
        self.assertIn("**Total** | **60**", self.runbook)

    def test_runbook_documents_data_regeneration_redaction_and_pudu_ai_commands(self):
        for required in ('PYTHONPATH=python python3 -m pudu_agent.transformers_repo_profile "$DEMO_ROOT/transformers"',
                         "PYTHONPATH=python python3 -m pudu_agent.talk_snapshot", "repo-profile.json",
                         "pudu-ai-snapshot.json", "capture_conditions", "no es idéntico byte a byte",
                         "nunca ejecuta un benchmark",
                         "rg -n '/Users|/private|/Volumes|sha256-' docs/demos/pycon-2026/evidence/pudu-ai-snapshot.json",
                         "npm run pudu-ai -- hardware --json --no-network", "npx --no-install tsx src/cli/index.ts",
                         "npx pudu-ai", "0.2.18", "benchmark", "presión de memoria",
                         "cierre las aplicaciones pesadas", "recarga forzada", "ast-grep", "no instale nada durante la charla"):
            with self.subTest(required=required):
                self.assertIn(required, self.runbook)

    def test_runbook_documents_the_memory_table_and_the_pre_talk_memory_checklist(self):
        gemma_note = next(line for line in self.runbook.splitlines() if line.startswith("| `gemma` | «"))
        for required in ("¿Entra en mi máquina?", "RSS", "model_memory_probe", "un modelo", "131.072", "declarado, no probado"):
            with self.subTest(required=required):
                self.assertIn(required, gemma_note)
        start = self.runbook.index("### Antes de la charla — memoria")
        checklist = self.runbook[start:self.runbook.index("### Terminal 1", start)]
        for required in ("reinicie", "Ollama.app", "11435", "aplicaciones pesadas", "un modelo a la vez",
                         "PYTHONPATH=python python3 -m pudu_agent.model_memory_probe", "precaliente", "model-memory.json"):
            with self.subTest(required=required):
                self.assertIn(required, checklist)

    def test_runbook_presenter_notes_keep_the_honesty_rules(self):
        for required in ("Qué decir en cada capítulo", "medido el 2026-09-07", "no se ejecuta en vivo", "bytes, no tokens", "NOT_RUN",
                         "estimado", "medido"):
            with self.subTest(required=required):
                self.assertIn(required, self.runbook)
        notes = self.runbook[self.runbook.index("Qué decir en cada capítulo"):]
        for chapter_id, *_ in journey_chapters():
            with self.subTest(chapter=chapter_id):
                self.assertIn(f"`{chapter_id}`", notes)

    def test_readmes_mention_the_journey_snapshots_and_the_npm_script(self):
        for name, text in (("README.md", self.readme), ("README.es.md", self.readme_es)):
            for required in ("Agent Lab", "pudu_agent.talk_snapshot", "pudu_agent.transformers_repo_profile",
                             "npm run pudu-ai --", "docs/demos/pycon-2026/DEMO_RUNBOOK.es.md", "pudu-ai-snapshot.json"):
                with self.subTest(file=name, required=required):
                    self.assertIn(required, text)
        self.assertIn("30", self.readme_es)
        self.assertIn("60", self.readme_es)

    def test_readmes_count_the_optional_chapters_and_name_the_classification_eval(self):
        for name, text, needle in (("README.md", self.readme, "adds ten optional chapters"),
                                   ("README.es.md", self.readme_es, "suma diez capítulos opcionales")):
            with self.subTest(file=name):
                self.assertIn(needle, text)
                self.assertIn("pudu_agent.classify_eval", text)
                self.assertIn("classify-eval.json", text)
                self.assertIn("pudu_agent.review_watch", text)
                self.assertIn("review-watch-run.json", text)
                self.assertIn("pudu_agent.repo_agent_record", text)
                self.assertIn("repo-agent-run.json", text)


if __name__ == "__main__":
    unittest.main()
