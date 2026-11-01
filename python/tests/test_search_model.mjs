import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";

import * as journey from "../../docs/demos/pycon-2026/web/journey-model.mjs";
import * as search from "../../docs/demos/pycon-2026/web/search-model.mjs";
import { assertScenesFramed } from "./scene_frame.mjs";

const ROOT = new URL("../../", import.meta.url);
const EVIDENCE = new URL("docs/demos/pycon-2026/evidence/", ROOT);
const readJson = async (name) => JSON.parse(await readFile(new URL(name, EVIDENCE), "utf8"));
const snapshot = await readJson("pudu-ai-snapshot.json");
const profile = await readJson("repo-profile.json");
const smoke = await readJson("gemma4-e4b-smoke.json");
const run = await readJson("repo-agent-run.json");

const RUN_LABEL = "medido en este equipo; fixture transformers v5.20.2; una corrida por pregunta; seed fijo";
const VERDICT_ES = { pass: "correcta", partial: "parcial", fail: "incorrecta", no_citations: "sin citas" };

const visibleIds = (mode) => journey.visibleChapterIndices(mode).map((index) => journey.CHAPTERS[index].id);
const transcript = (data = run, repo = profile) => search.buildSearchTranscript(data, repo);
const specs = (data = run, repo = profile) => search.buildSearchSpecs(data, repo);
const boxOf = (view, id) => view.boxes.find((item) => item.id === id);
const subNames = profile.subpackages.map((item) => item.name);
const subOf = (path) => search.mapSubpackage(path, subNames);

const leaves = (node) => (node && typeof node === "object" ? Object.values(node).flatMap(leaves) : [String(node)]);
const allText = (item) => [
  item.title, item.concept.title, item.concept.text,
  ...item.beats.flatMap((entry) => [entry.note, entry.command || "", ...entry.lines.map((line) => line.text), ...(entry.visual ? [leaves(entry.visual).join(" ")] : [])]),
  ...item.concepts.flatMap((concept) => [concept.title, concept.text]),
].join("\n");
const sceneText = (view) => [view.caption, ...view.legend.map((entry) => entry.label), ...view.boxes.map((item) => item.label)].join("\n");

// ---------------------------------------------------------------- registry, minutes and totals

test("the buscar chapter sits right after revisar, only in the 60-minute talk, and the totals stay exact", () => {
  const ids = journey.CHAPTERS.map((chapter) => chapter.id);
  const at = ids.indexOf("buscar");
  assert.equal(ids[at - 1], "revisar");
  assert.equal(ids[at + 1], "agentlab");
  const chapter = journey.CHAPTERS[at];
  assert.deepEqual({ domId: chapter.domId, short: chapter.short, optional: chapter.optional, minutes: chapter.minutes, title: chapter.title },
    { domId: "buscar", short: "Buscar", optional: true, minutes: [0, 3], title: "El modelo al volante: buscar en un repositorio gigante" });
  assert.equal(chapter.anchors[0], "buscar-title");
  assert.ok(!visibleIds("30").includes("buscar") && visibleIds("60").includes("buscar"));
  assert.equal(visibleIds("30").length, 17);
  assert.equal(visibleIds("60").length, 27);
  assert.equal(journey.talkPlan("30").total, 30);
  assert.equal(journey.talkPlan("60").total, 60);
  for (const item of journey.talkPlan("60").items) assert.ok(item.minutes >= (item.optional ? 2 : 1), item.id);
  assert.equal(journey.parseHash("#cap-buscar.2", journey.CHAPTERS).chapter, at);
  assert.equal(journey.parseHash("#buscar-title", journey.CHAPTERS).chapter, at);
});

test("the minutes come from three optional chapters and the 30-minute talk is untouched", () => {
  const minutes = Object.fromEntries(journey.CHAPTERS.map((entry) => [entry.id, entry.minutes]));
  for (const [id, expected] of Object.entries({ clasificar: [0, 3], gemma: [0, 2], hibrido: [0, 2], buscar: [0, 3], revisar: [0, 3], casa: [2, 5], repositorio: [3, 1] })) {
    assert.deepEqual(minutes[id], expected, id);
  }
  assert.deepEqual(journey.CHAPTERS.filter((entry) => !entry.optional).map((entry) => entry.minutes[0]), [1, 3, 2, 3, 3, 2, 3, 3, 1, 1, 1, 1, 1, 1, 1, 2, 1]);
  assert.deepEqual(Object.fromEntries(journey.CHAPTERS.map((entry) => [entry.id, entry.minutes[1]])), {
    portada: 1, maquina: 3, estimar: 3, medir: 4, variacion: 2, contraste: 4, puntaje: 2, elegir: 3, lanzamiento: 2, gemma: 2,
    clasificar: 3, revisar: 3, buscar: 3, agentlab: 4, trabajador: 2, hibrido: 2, repositorio: 1, impacto: 1, metodo: 1, identidad: 1, ast: 1,
    ubicaciones: 1, medicion: 1, estados: 1, demostracion: 2, casa: 5, cierre: 2,
  });
});

// ---------------------------------------------------------------- facts and the repository map

test("the search facts need both documents on the right schemas and complete questions", () => {
  const facts = search.searchFacts(run, profile);
  assert.ok(facts);
  assert.equal(facts.questions.length, 4);
  for (const broken of [null, {}, { ...run, schema: "other" }, { ...run, questions: [] }, { ...run, questions: run.questions.slice(0, 1) }, { ...run, totals: null }, { ...run, tools: [] }]) {
    assert.equal(search.searchFacts(broken, profile), null);
  }
  assert.equal(search.searchFacts(run, null), null);
  assert.equal(search.searchFacts(run, { ...profile, schema: "other" }), null);
  assert.equal(search.searchFacts(run, { ...profile, subpackages: [] }), null);
  const damaged = structuredClone(run);
  delete damaged.questions[1].grade;
  assert.equal(search.searchFacts(damaged, profile), null, "a question without a grade is not usable");
  const trace = structuredClone(run);
  trace.questions[0].trace = "nope";
  assert.equal(search.searchFacts(trace, profile), null);
});

test("the evidence says what the chapter relies on", () => {
  assert.equal(run.label, RUN_LABEL);
  assert.equal(run.fixture.tag, "v5.20.2");
  assert.equal(profile.repository.tag, "v5.20.2");
  assert.equal(run.model.tag, "gemma4:e4b");
  assert.equal(run.questions.length, 4);
  assert.equal(run.tools.length, 5);
  assert.equal(run.prompt.tuned_per_question, false);
});

test("a path maps to the subpackage that contains it, or to the part outside src", () => {
  assert.equal(subOf("src/transformers/generation/utils.py"), "generation");
  assert.equal(subOf("src/transformers/models/gemma3/modeling_gemma3.py"), "models");
  assert.equal(subOf("src/transformers/cache_utils.py"), "(top-level)");
  assert.equal(subOf("src/transformers/utils/dummy_pt_objects.py"), "utils");
  assert.equal(subOf("docs/source/ar/llm_tutorial.md"), search.OTHER_NAME);
  assert.equal(subOf("tests/generation/test_utils.py"), search.OTHER_NAME);
  assert.equal(subOf("src/transformers/unknown_dir/x.py"), search.OTHER_NAME);
  assert.equal(subOf(""), search.OTHER_NAME);
});

// ---------------------------------------------------------------- the repository map scene

test("the map scene is built only from the evidence and leaves the other scenes untouched", () => {
  assert.equal(specs(null), null);
  assert.equal(specs({ ...run, schema: "other" }), null);
  assert.equal(specs(run, null), null);
  assert.deepEqual(Object.keys(journey.buildSceneSpecs(snapshot, smoke)), ["memory", "stream", "compare", "senses", "hybrid"]);
  const all = specs();
  assert.deepEqual(Object.keys(all), ["repomap"]);
  assert.equal(all.repomap.length, 1 + run.questions.length);
  for (const [step, view] of all.repomap.entries()) {
    const ids = view.boxes.map((item) => item.id);
    assert.equal(new Set(ids).size, ids.length, `repomap:${step} has unique ids`);
    assert.ok(view.legend.length >= 2 && view.caption.length > 40);
    for (const item of view.boxes) for (const key of ["x", "y", "z", "w", "h", "d", "opacity"]) assert.ok(Number.isFinite(item[key]), `repomap:${step}:${item.id}.${key}`);
    for (const stream of view.streams) {
      assert.ok(stream.rate > 0 && Number.isFinite(stream.rate));
      assert.equal(stream.from.length, 3);
      assert.equal(stream.to.length, 3);
    }
  }
});

test("the overview has one block per profiled subpackage plus the outside, with heights that follow the file counts", () => {
  const overview = specs().repomap[0];
  const blocks = overview.boxes.filter((item) => item.id.startsWith("sub:"));
  assert.equal(blocks.length, profile.subpackages.length + 1);
  const heights = new Map(profile.subpackages.map((item) => [item.name, boxOf(overview, `sub:${item.name}`).h]));
  const bySize = [...profile.subpackages].sort((a, b) => b.files - a.files);
  for (let i = 1; i < bySize.length; i += 1) assert.ok(heights.get(bySize[i - 1].name) >= heights.get(bySize[i].name), `${bySize[i - 1].name} is not shorter than ${bySize[i].name}`);
  assert.deepEqual(overview.streams, []);
  assert.ok(boxOf(overview, `sub:${search.OTHER_NAME}`).wire, "the outside is drawn as an outline, not as a profiled block");
  assert.ok(overview.caption.includes("medido en este equipo") || overview.caption.includes("perfil"));
  assert.ok(overview.caption.includes(String(profile.totals.source_files).replace(/\B(?=(\d{3})+(?!\d))/g, ".")));
});

test("a question view lights exactly the subpackages its tool calls touched, in the color of the first call", () => {
  const all = specs();
  run.questions.forEach((question, index) => {
    const view = all.repomap[index + 1];
    const touched = new Map();
    for (const step of question.trace) for (const path of step.touched) if (!touched.has(subOf(path))) touched.set(subOf(path), step.name);
    const dim = Math.min(...view.boxes.filter((item) => item.id.startsWith("sub:")).map((item) => item.opacity));
    for (const [name] of touched) {
      const block = boxOf(view, `sub:${name}`);
      assert.ok(block.opacity > dim + 0.3, `${question.id}: ${name} is lit`);
      assert.ok(boxOf(view, `call:${name}`), `${question.id}: ${name} carries its call numbers`);
    }
    for (const block of view.boxes.filter((item) => item.id.startsWith("sub:"))) {
      const name = block.id.slice(4);
      if (!touched.has(name)) assert.equal(block.opacity, dim, `${question.id}: ${name} stays dim`);
    }
    const colors = new Set([...touched].map(([name]) => boxOf(view, `sub:${name}`).color));
    assert.ok(colors.size >= 1);
  });
});

test("the call tags number the calls and the trail streams connect consecutive subpackages", () => {
  const all = specs();
  const question = run.questions.find((item) => item.id === "herencia");
  const view = all.repomap[1 + run.questions.indexOf(question)];
  const tagTexts = view.boxes.filter((item) => item.id.startsWith("call:")).map((item) => item.label).join(" | ");
  for (const step of question.trace.filter((item) => item.touched.length)) assert.ok(tagTexts.includes(`${step.index} ${step.name}`), `${step.index} ${step.name}`);
  const anchors = [];
  for (const step of question.trace) {
    if (!step.touched.length) continue;
    const counts = new Map();
    for (const path of step.touched) counts.set(subOf(path), (counts.get(subOf(path)) || 0) + 1);
    anchors.push([...counts].sort((a, b) => b[1] - a[1])[0][0]);
  }
  const hops = anchors.slice(1).filter((name, i) => name !== anchors[i]).length;
  assert.equal(view.streams.length, hops);
  assert.ok(view.streams.every((stream) => stream.id.startsWith("trail:")));
});

test("beacons show what the code verified: green for correct citations, red for wrong ones, hollow for expected locations nobody cited", () => {
  const all = specs();
  run.questions.forEach((question, index) => {
    const view = all.repomap[index + 1];
    const tally = (verdict) => question.grade.citations.filter((item) => item.verdict === verdict && !["hallucinated"].includes(item.verdict)).length;
    const shown = (prefix) => view.boxes.filter((item) => item.id.startsWith(prefix)).reduce((sum, item) => sum + Number(/\d+/.exec(item.label)[0]), 0);
    assert.equal(shown("ok:"), tally("correct"), `${question.id} correct`);
    assert.equal(shown("bad:"), tally("wrong"), `${question.id} wrong`);
    const covered = new Set(question.grade.citations.filter((item) => item.verdict === "correct").map((item) => item.matched));
    assert.equal(shown("miss:"), question.truth.expected.length - covered.size, `${question.id} missing`);
  });
});

test("a hallucinated citation appears as a red tag without a subpackage", () => {
  const edited = structuredClone(run);
  const question = edited.questions[0];
  question.grade.citations.push({ raw: "x.py:1", path: "src/transformers/nope.py", line: 1, end_line: null, verdict: "hallucinated", reason: "path does not exist", matched: null });
  question.grade.counts.hallucinated += 1;
  question.grade.counts.citations += 1;
  const view = specs(edited).repomap[1];
  const tag = boxOf(view, "tag:hallucinated");
  assert.ok(tag && /1/.test(tag.label) && /inexistente/.test(tag.label));
  assert.equal(boxOf(specs().repomap[1], "tag:hallucinated"), undefined);
});

test("every map view stays inside the canvas at the three target viewports", () => {
  assertScenesFramed(journey, specs());
});

test("every map caption carries the honesty label", () => {
  for (const view of specs().repomap) assert.ok(view.caption.includes("medido en este equipo"), view.caption);
});

// ---------------------------------------------------------------- the transcript

test("the buscar transcript needs both documents and is built apart from the journey transcripts", () => {
  assert.equal(transcript(null), null);
  assert.equal(transcript({ ...run, schema: "other" }), null);
  assert.equal(transcript(run, null), null);
  assert.ok(!("buscar" in journey.buildPuduTranscripts(snapshot, profile, smoke)));
  const item = transcript();
  assert.equal(item.id, "buscar");
  assert.equal(item.title, "El modelo al volante: buscar en un repositorio gigante");
  assert.equal(item.disclaimer, journey.DISCLAIMER);
  assert.deepEqual(item.snippets, ["repo-read-lines", "repo-citation-grader"]);
  assert.equal(item.concepts.length, 2);
  assert.equal(item.beats.length, 12);
  assert.deepEqual(item.beats.map((entry, index) => (entry.view === "scene" ? index : null)).filter((index) => index !== null), [1, 3, 5, 7, 9]);
  assert.deepEqual(item.beats.filter((entry) => entry.view === "scene").map((entry) => entry.scene), [0, 1, 2, 3, 4].map((step) => ({ kind: "repomap", step })));
  const all = specs();
  for (const entry of item.beats) {
    assert.ok(entry.note.length > 20);
    assert.ok(["terminal", "scene"].includes(entry.view));
    if (entry.view === "scene") assert.ok(all[entry.scene.kind][entry.scene.step]);
    if (entry.snippet) assert.ok(item.snippets.includes(entry.snippet));
    for (const line of entry.lines) assert.ok(["out", "ok", "warn", "dim"].includes(line.kind));
  }
});

test("the first beat presents the five read-only bounded tools with the limits of the evidence", () => {
  const [first] = transcript().beats;
  const text = [first.note, ...first.lines.map((line) => line.text), leaves(first.visual).join(" ")].join("\n");
  assert.equal(first.command, "PYTHONPATH=python python3 -m pudu_agent.repo_agent_record");
  for (const tool of run.tools) assert.ok(text.includes(tool.name), tool.name);
  assert.ok(/solo lectura/i.test(text));
  assert.ok(text.includes(String(run.settings.max_iterations)) && text.includes(String(run.settings.max_list)) && text.includes(String(run.settings.num_ctx)));
  assert.ok(text.includes("decide qué buscar") || text.includes("el modelo decide"));
  assert.equal(first.snippet, "repo-read-lines");
  assert.ok(first.find.length >= 1);
  assert.equal(first.visual.type, "cards");
  assert.equal(first.visual.cards.length, run.tools.length);
});

test("each question beat replays the tool calls, the model's answer and the verdict per citation", () => {
  const item = transcript();
  run.questions.forEach((question, index) => {
    const entry = item.beats[2 + index * 2];
    assert.equal(entry.view, "terminal");
    const lines = entry.lines.map((line) => line.text);
    const text = lines.join("\n");
    assert.ok(text.includes(question.text), `${question.id} question`);
    for (const step of question.trace) {
      assert.ok(lines.some((line) => line.startsWith(`▶ ${step.name}(`)), `${question.id} call ${step.index}`);
      assert.ok(text.includes(step.summary), `${question.id} summary ${step.index}`);
    }
    assert.ok(text.includes("el modelo dijo") && text.includes("el código comprobó"));
    const firstAnswerLine = question.answer.split("\n").map((line) => line.trim()).find(Boolean);
    assert.ok(text.includes(firstAnswerLine.slice(0, 40)), `${question.id} answer`);
    const marks = entry.lines.filter((line) => /^[✓✗~]/.test(line.text));
    const shown = Math.min(question.grade.citations.length, 8);
    assert.equal(marks.length, shown, `${question.id} one mark per shown citation`);
    question.grade.citations.slice(0, shown).forEach((citation, at) => {
      assert.ok(marks[at].text.includes(`${citation.path}${citation.line ? `:${citation.line}` : ""}`));
      assert.equal(marks[at].text.startsWith("✓"), citation.verdict === "correct");
      assert.equal(marks[at].kind, citation.verdict === "correct" ? "ok" : "warn");
    });
    assert.ok(text.includes(`veredicto: ${VERDICT_ES[question.grade.verdict]}`));
    assert.equal(entry.visual.type, "table");
    assert.deepEqual(entry.visual.columns, ["El modelo dijo", "El código comprobó", "Detalle"]);
    const expectedRows = question.grade.citations.length + question.truth.expected.length - question.grade.covered;
    assert.equal(entry.visual.rows.length, Math.min(expectedRows, 12));
    assert.ok(entry.note.includes("medido en este equipo"));
  });
});

test("the first question beat also shows the citation grader code", () => {
  const item = transcript();
  assert.equal(item.beats[2].snippet, "repo-citation-grader");
  assert.ok(item.beats[2].find.length >= 1);
});

test("a question the model answered without a citation is graded as such and the expected locations show as uncited", () => {
  const question = run.questions.find((entry) => entry.grade.verdict === "no_citations");
  assert.ok(question, "the recorded run has an answer without citations");
  const entry = transcript().beats[2 + run.questions.indexOf(question) * 2];
  const text = entry.lines.map((line) => line.text).join("\n");
  assert.ok(text.includes("veredicto: sin citas"));
  assert.ok(text.includes("○"), "the expected locations the model never cited are listed");
  assert.ok(entry.visual.rows.some((row) => row[0] === "(sin cita)"));
});

test("the totals beat reports the measured numbers and the hallucinated-citation rate", () => {
  const entry = transcript().beats[10];
  const text = [entry.note, ...entry.lines.map((line) => line.text), entry.visual.caption].join("\n");
  const { totals } = run;
  assert.ok(text.includes(`${totals.citations}`));
  assert.ok(text.includes(`alucinadas: ${totals.hallucinated}`), "hallucinated citations are counted");
  assert.ok(text.includes(journey.pct(totals.hallucinated_rate)), "the rate is shown");
  assert.ok(text.includes(`${totals.tool_calls_executed}`));
  assert.ok(text.includes(journey.formatNum(totals.wall_seconds_mean, 1).replace(".", ",")) || text.includes(journey.formatNum(totals.wall_seconds_mean, 2)));
  assert.equal(entry.visual.type, "table");
  assert.equal(entry.visual.rows.length, run.questions.length);
  assert.ok(text.includes("medido en este equipo"));
});

test("the closing beat names the failures of the recorded run and says what the run cannot show", () => {
  const entry = transcript().beats[11];
  assert.equal(entry.visual.type, "cards");
  const text = [entry.note, ...entry.lines.map((line) => line.text), leaves(entry.visual).join(" ")].join("\n");
  for (const question of run.questions.filter((item) => item.grade.verdict !== "pass")) assert.ok(text.includes(question.id), question.id);
  assert.ok(/no es un benchmark/i.test(text));
  assert.ok(/una corrida por pregunta/i.test(text));
});

test("a run with a perfect score does not invent failures", () => {
  const edited = structuredClone(run);
  for (const question of edited.questions) {
    question.grade.verdict = "pass";
    question.grade.recall = 1;
    question.grade.covered = question.grade.expected;
  }
  const text = allText(transcript(edited));
  assert.ok(!text.includes("no citó nada"));
});

test("every beat that reports a measurement carries the run label and none claims anything ran live", () => {
  const item = transcript();
  for (const [index, entry] of item.beats.entries()) {
    const text = [entry.note, ...entry.lines.map((line) => line.text), entry.visual?.caption || ""].join("\n");
    assert.ok(text.includes(RUN_LABEL) || text.includes("medido en este equipo"), `beat ${index} carries an honesty label`);
  }
  assert.ok(!/en vivo/i.test(allText(item).replace(journey.DISCLAIMER, "")));
});

const spanish = (token) => {
  const clean = token.replace(/[.,]+$/, "");
  if (clean.includes(",")) return { value: Number(clean.replace(/\./g, "").replace(",", ".")), decimals: clean.split(",")[1].length };
  if (/^[1-9]\d{0,2}(\.\d{3})+$/.test(clean)) return { value: Number(clean.replace(/\./g, "")), decimals: 0 };
  const dot = clean.split(".")[1];
  return { value: Number(clean), decimals: dot ? dot.length : 0 };
};
const tokensOf = (text) => (text.match(/(?<![\w.,-])\d[\d.,]*/g) || []).map(spanish).filter((entry) => Number.isFinite(entry.value));
const numbersIn = (value) => {
  const found = [];
  const walk = (node) => {
    if (typeof node === "number") found.push(node);
    else if (typeof node === "string") for (const match of node.match(/\d+(?:\.\d+)?/g) || []) found.push(Number(match));
    else if (node && typeof node === "object") Object.values(node).forEach(walk);
  };
  walk(value);
  return found;
};

test("every number in the chapter is backed by the evidence or an explicit derivation", () => {
  const known = [...numbersIn(run), ...numbersIn(profile.totals), ...numbersIn(profile.repository), profile.subpackages.length, 0, 1, 2, 3, 4, 5, 24,
    run.totals.hallucinated_rate * 100, run.questions.length, run.tools.length];
  const backed = ({ value, decimals }) => known.some((candidate) => Math.abs(candidate - value) <= 0.5 * 10 ** -decimals + 1e-9);
  const strip = (text) => text.replace(/[\w./-]+\.py(:\d+)?/g, "").replace(/gemma\d?:\w+/g, "").replace(/\bv\d+\.\d+\.\d+\b/g, "");
  for (const token of tokensOf(strip(allText(transcript())))) assert.ok(backed(token), `number ${token.value} is not backed by the data`);
  for (const view of specs().repomap) for (const token of tokensOf(strip(sceneText(view)))) assert.ok(backed(token), `scene number ${token.value} is not backed by the data`);
});

test("the numbers follow the evidence: changing it changes the chapter", () => {
  const edited = structuredClone(run);
  edited.totals.wall_seconds_mean = 12.34;
  edited.totals.tokens_per_second = 41.7;
  const changed = allText(transcript(edited));
  assert.ok(changed.includes("12,3 s") && changed.includes("41,7 t/s"));
  assert.ok(!allText(transcript()).includes("41,7 t/s"));
});

test("the chapter copy uses usted and never voseo or tuteo", () => {
  let copy = allText(transcript()) + specs().repomap.map(sceneText).join("\n");
  for (const question of run.questions) {
    copy = copy.replace(question.text, "");
    for (const line of question.answer.split("\n").map((entry) => entry.trim()).filter(Boolean)) copy = copy.replace(line, "");
  }
  const joined = copy.toLowerCase();
  for (const word of ["pulsá", "validá", "mirá", "tenés", "podés", "elegí", "avanzá", "hacé", "seleccioná", "fijate", "tienes", "puedes"]) {
    assert.ok(!joined.includes(word), word);
  }
  for (const pattern of [/\bmira\b/, /\btu\b/, /\btus\b/, /\bvos\b/, /\busa\b/, /\belige\b/]) assert.ok(!pattern.test(joined), String(pattern));
  assert.ok(joined.includes("compruebe") || joined.includes("revise"));
});

test("the chapter names no vendor, carries no link and never claims a benchmark", () => {
  const text = allText(transcript()) + specs().repomap.map(sceneText).join("\n");
  assert.ok(!/https?:/.test(text));
  for (const word of ["openai", "anthropic", "gpt", "claude"]) assert.ok(!text.toLowerCase().includes(word), word);
  assert.ok(!/\bbenchmark\b/i.test(text.replace(/no es un benchmark/gi, "")));
});

test("the beats feed the navigation reducer in the 60-minute talk", () => {
  const counts = journey.CHAPTERS.map((chapter) => (chapter.id === "buscar" ? transcript().beats.length : 3));
  const visible = journey.visibleChapterIndices("60");
  const at = journey.CHAPTERS.findIndex((chapter) => chapter.id === "buscar");
  let state = { chapter: at, beat: 0 };
  for (let step = 0; step < 11; step += 1) state = journey.navigateIn(state, { type: "next" }, counts, visible);
  assert.deepEqual(state, { chapter: at, beat: 11 });
  assert.equal(journey.navigateIn(state, { type: "next" }, counts, visible).chapter, at + 1);
  const short = journey.visibleChapterIndices("30");
  assert.equal(journey.navigateIn({ chapter: at - 2, beat: 0 }, { type: "next" }, counts, short).chapter, short.find((index) => index > at));
});
