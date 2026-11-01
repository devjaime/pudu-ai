import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";

import * as journey from "../../docs/demos/pycon-2026/web/journey-model.mjs";
import * as review from "../../docs/demos/pycon-2026/web/review-model.mjs";
import { assertScenesFramed } from "./scene_frame.mjs";

const ROOT = new URL("../../", import.meta.url);
const EVIDENCE = new URL("docs/demos/pycon-2026/evidence/", ROOT);
const readJson = async (name) => JSON.parse(await readFile(new URL(name, EVIDENCE), "utf8"));
const snapshot = await readJson("pudu-ai-snapshot.json");
const profile = await readJson("repo-profile.json");
const smoke = await readJson("gemma4-e4b-smoke.json");
const run = await readJson("review-watch-run.json");
const plist = await readFile(new URL("docs/demos/pycon-2026/review-watch/com.pudu.review-watch.plist.example", ROOT), "utf8");

const RUN_LABEL = "medido en este equipo; una corrida sobre commits de este mismo repositorio";
const PROJECTION = "proyección aritmética, no medida 24 h";
const EXAMPLE = "ejemplo documentado, no instalado";
const VERIFIED = "verificado contra el diff";
const OUTSIDE = "fuera del diff";
const CORROBORATED = "corroborado por la regla determinista";

const visibleIds = (mode) => journey.visibleChapterIndices(mode).map((index) => journey.CHAPTERS[index].id);
const transcript = (data = run) => review.buildReviewTranscript(data);
const specs = (data = run) => review.buildReviewSpecs(data);
const boxOf = (view, id) => view.boxes.find((item) => item.id === id);
const streamOf = (view, id) => view.streams.find((item) => item.id === id);

const leaves = (node) => (node && typeof node === "object" ? Object.values(node).flatMap(leaves) : [String(node)]);
const allText = (item) => [
  item.title, item.concept.title, item.concept.text,
  ...item.beats.flatMap((entry) => [entry.note, entry.command || "", ...entry.lines.map((line) => line.text), ...(entry.visual ? [leaves(entry.visual).join(" ")] : [])]),
  ...item.concepts.flatMap((concept) => [concept.title, concept.text]),
].join("\n");
const sceneText = (view) => [view.caption, ...view.legend.map((entry) => entry.label), ...view.boxes.map((item) => item.label)].join("\n");

const modelFindings = run.commits.flatMap((item) => item.model.findings);
const deterministicFindings = run.commits.flatMap((item) => item.deterministic.findings);
const countLabel = (label) => modelFindings.filter((item) => item.label === label).length;

// ---------------------------------------------------------------- registry, minutes and totals

test("the revisar chapter sits right after clasificar, only in the 60-minute talk, and the totals stay exact", () => {
  const ids = journey.CHAPTERS.map((chapter) => chapter.id);
  const at = ids.indexOf("revisar");
  assert.equal(ids[at - 1], "clasificar");
  assert.equal(ids[at + 1], "buscar", "the repository search chapter follows");
  const chapter = journey.CHAPTERS[at];
  assert.deepEqual({ domId: chapter.domId, short: chapter.short, optional: chapter.optional, minutes: chapter.minutes, title: chapter.title },
    { domId: "revisar", short: "Revisor 24/7", optional: true, minutes: [0, 3], title: "Un revisor local 24/7: primero reglas, después el modelo" });
  assert.equal(chapter.anchors[0], "revisar-title");
  assert.ok(!visibleIds("30").includes("revisar") && visibleIds("60").includes("revisar"));
  assert.equal(visibleIds("30").length, 17);
  assert.equal(visibleIds("60").length, 27);
  assert.equal(journey.talkPlan("30").total, 30);
  assert.equal(journey.talkPlan("60").total, 60);
  for (const item of journey.talkPlan("60").items) assert.ok(item.minutes >= (item.optional ? 2 : 1), item.id);
  assert.equal(journey.parseHash("#cap-revisar.2", journey.CHAPTERS).chapter, at);
  assert.equal(journey.parseHash("#revisar-title", journey.CHAPTERS).chapter, at);
});

test("the minutes come from the chapters that had the most room and the 30-minute talk is untouched", () => {
  const minutes = Object.fromEntries(journey.CHAPTERS.map((entry) => [entry.id, entry.minutes]));
  for (const [id, expected] of Object.entries({ gemma: [0, 2], hibrido: [0, 2], repositorio: [3, 1], clasificar: [0, 3], casa: [2, 5], demostracion: [0, 2] })) {
    assert.deepEqual(minutes[id], expected, id);
  }
  assert.deepEqual(journey.CHAPTERS.filter((entry) => !entry.optional).map((entry) => entry.minutes[0]), [1, 3, 2, 3, 3, 2, 3, 3, 1, 1, 1, 1, 1, 1, 1, 2, 1]);
});

// ---------------------------------------------------------------- facts

test("the review facts need the right schema and complete commits", () => {
  const facts = review.reviewFacts(run);
  assert.ok(facts);
  assert.equal(facts.count, run.commits.length);
  for (const broken of [null, {}, { ...run, schema: "other" }, { ...run, commits: [] }, { ...run, commits: run.commits.slice(0, 1) }, { ...run, totals: null }, { ...run, projection: {} }]) {
    assert.equal(review.reviewFacts(broken), null);
  }
  const damaged = structuredClone(run);
  delete damaged.commits[2].model.timing;
  assert.equal(review.reviewFacts(damaged), null, "a commit without model timing is not usable");
  const labels = structuredClone(run);
  labels.commits[1].model.findings[0].label = "inventado";
  assert.equal(review.reviewFacts(labels), null, "an unknown cross-check label is not usable");
});

test("the evidence says what the chapter relies on", () => {
  assert.equal(run.label, RUN_LABEL);
  assert.equal(run.projection.label, PROJECTION);
  assert.equal(run.settings.num_ctx, 4096);
  assert.equal(run.prompt.revisions, 0);
  assert.ok(run.commits.length >= 6 && run.commits.length <= 8);
});

test("the featured commit is the first with a location outside the diff, otherwise the riskiest one with the most findings", () => {
  const facts = review.reviewFacts(run);
  assert.equal(facts.commits[facts.featured].short, "bc250c4");
  assert.equal(facts.commits[facts.featured].model.risk, "medium");
  const edited = structuredClone(run);
  const target = edited.commits[4];
  target.model.findings = [{ ...edited.commits[1].model.findings[0], line: 9999, label: OUTSIDE, reason: "line_not_in_hunk",
    checks: { ...edited.commits[1].model.findings[0].checks, line_in_hunk: false } }];
  target.cross_check = { total: 1, verified: 0, outside_diff: 1, corroborated: 0 };
  assert.equal(review.reviewFacts(edited).featured, 4);
});

test("a model finding that sits on a deterministic finding is counted as coinciding with the rules", () => {
  const facts = review.reviewFacts(run);
  const coinciding = facts.commits.reduce((sum, item) => sum + item.model.findings.filter((found) => item.deterministic.findings.some((rule) => rule.file === found.file && rule.line === found.line)).length, 0);
  assert.equal(facts.coinciding, coinciding);
  assert.equal(facts.coinciding, 19);
  assert.equal(facts.unseen, modelFindings.filter((found) => found.checks.in_prompt === false).length);
  assert.ok(facts.unseen > 0 && facts.unseen < facts.totals.model_findings);
});

// ---------------------------------------------------------------- the pipeline scene

test("the pipeline scene is built only from the run evidence and leaves the journey scenes untouched", () => {
  assert.equal(specs(null), null);
  assert.equal(specs({ ...run, schema: "other" }), null);
  assert.deepEqual(Object.keys(journey.buildSceneSpecs(snapshot, smoke)), ["memory", "stream", "compare", "senses", "hybrid"]);
  const all = specs();
  assert.deepEqual(Object.keys(all), ["pipeline"]);
  assert.equal(all.pipeline.length, 3);
  for (const [step, view] of all.pipeline.entries()) {
    const ids = view.boxes.map((item) => item.id);
    assert.equal(new Set(ids).size, ids.length, `pipeline:${step} has unique ids`);
    assert.ok(view.legend.length >= 4 && view.caption.length > 40);
    for (const item of view.boxes) for (const key of ["x", "y", "z", "w", "h", "d", "opacity"]) assert.ok(Number.isFinite(item[key]), `pipeline:${step}:${item.id}.${key}`);
    for (const stream of view.streams) {
      assert.ok(stream.rate > 0 && Number.isFinite(stream.rate), `${stream.id} has particles`);
      assert.equal(stream.from.length, 3);
      assert.ok(stream.to[0] > stream.from[0], `${stream.id} flows to the right`);
    }
  }
});

test("the overview has the four stages in order and a queue block per commit", () => {
  const [view] = specs().pipeline;
  const order = ["gate:rules", "block:model", "gate:diff", "block:log"].map((id) => boxOf(view, id).x);
  assert.deepEqual(order, [...order].sort((a, b) => a - b));
  const queue = view.boxes.filter((item) => item.id.startsWith("commit:"));
  assert.deepEqual(queue.map((item) => item.id), run.commits.map((item) => `commit:${item.short}`));
  assert.ok(queue.every((item) => item.x < boxOf(view, "gate:rules").x));
  assert.equal(boxOf(view, "tag:rules").label, "reglas deterministas");
  assert.equal(boxOf(view, "tag:model").label, run.model.tag);
  assert.equal(boxOf(view, "tag:diff").label, "verificación contra el diff");
  assert.equal(boxOf(view, "tag:log").label, "registro (JSONL)");
  const zs = ["tag:rules", "tag:model", "tag:diff", "tag:log"].map((id) => boxOf(view, id).z);
  for (let index = 1; index < zs.length; index += 1) assert.notEqual(zs[index], zs[index - 1], "neighbouring stage labels sit at different depths");
});

test("finding particles are colored by label and their density follows the counts, with none for a label that has no findings", () => {
  const [view] = specs().pipeline;
  const labelStreams = Object.fromEntries([["verified", VERIFIED], ["outside", OUTSIDE], ["corroborated", CORROBORATED]].map(([key, label]) => [key, streamOf(view, `findings:${key}`)]));
  const colors = view.legend.reduce((acc, entry) => ({ ...acc, [entry.label.split(" ·")[0]]: entry.color }), {});
  assert.equal(colors[VERIFIED], "#7fe0a8");
  assert.equal(colors[OUTSIDE], "#ff7a59");
  assert.equal(colors[CORROBORATED], "#56b4e9");
  assert.ok(colors["determinista"]);
  assert.equal(new Set(Object.values(colors)).size, Object.keys(colors).length, "every legend color is different");
  assert.equal(labelStreams.verified.color, "#7fe0a8");
  assert.ok(labelStreams.verified.rate > 0);
  assert.equal(countLabel(OUTSIDE), 0);
  assert.equal(labelStreams.outside, undefined, "no outside-of-diff particles when there were none");
  assert.equal(labelStreams.corroborated, undefined);
  const deterministic = streamOf(view, "findings:rules");
  const ratio = deterministic.rate / labelStreams.verified.rate;
  assert.ok(Math.abs(ratio - deterministicFindings.length / countLabel(VERIFIED)) < 0.05);
  const labels = view.legend.map((entry) => entry.label).join("\n");
  assert.ok(labels.includes(`${OUTSIDE} · 0`) && labels.includes(`${VERIFIED} · ${countLabel(VERIFIED)}`));
});

test("with a hallucinated location in the evidence a red stream appears and the other densities keep their ratio", () => {
  const edited = structuredClone(run);
  const found = edited.commits[1].model.findings;
  found[0] = { ...found[0], line: 9999, label: OUTSIDE, reason: "line_not_in_hunk", checks: { ...found[0].checks, line_in_hunk: false } };
  edited.commits[1].cross_check = { total: found.length, verified: found.length - 1, outside_diff: 1, corroborated: 0 };
  edited.totals.findings_by_label[OUTSIDE] = 1;
  edited.totals.findings_by_label[VERIFIED] -= 1;
  const [view] = specs(edited).pipeline;
  const outside = streamOf(view, "findings:outside");
  assert.equal(outside.color, "#ff7a59");
  assert.ok(outside.rate > 0 && outside.rate < streamOf(view, "findings:verified").rate);
});

test("the second view follows one commit through the stages with its own counts", () => {
  const facts = review.reviewFacts(run);
  const item = facts.commits[facts.featured];
  const [overview, single] = specs().pipeline;
  const cube = boxOf(single, `commit:${item.short}`);
  assert.ok(cube);
  assert.ok(boxOf(overview, `commit:${item.short}`), "the same block id exists in the overview, so it tweens along the belt");
  assert.equal(single.boxes.filter((entry) => entry.id.startsWith("commit:")).length, 1);
  assert.ok(cube.x > boxOf(single, "gate:rules").x && cube.x < boxOf(single, "gate:diff").x, "it is past the rules and before the verification");
  const model = item.model.findings.length;
  assert.ok(boxOf(single, "tag:rules").label.includes(`${item.deterministic.findings.length} hallazgos`));
  assert.ok(boxOf(single, "tag:model").label.includes(`${model} hallazgos`));
  assert.ok(boxOf(single, "tag:diff").label.includes(`${item.cross_check.verified} verificados`) && boxOf(single, "tag:diff").label.includes(`${item.cross_check.outside_diff} fuera`));
  assert.ok(single.caption.includes(item.short) && single.caption.includes(item.subject));
  const verified = streamOf(single, "findings:verified");
  assert.ok(verified && verified.rate > 0);
  const state = journey.createSpecState();
  journey.applySpec(state, overview, { instant: true });
  journey.applySpec(state, single);
  assert.ok(state.boxes.get(`commit:${item.short}`).target.x === cube.x);
});

test("the totals view draws one bar per label with a height proportional to its count and names the hallucination rate", () => {
  const view = specs().pipeline[2];
  const bars = {
    rules: [boxOf(view, "bar:rules"), deterministicFindings.length],
    verified: [boxOf(view, "bar:verified"), countLabel(VERIFIED)],
    outside: [boxOf(view, "bar:outside"), countLabel(OUTSIDE)],
    corroborated: [boxOf(view, "bar:corroborated"), countLabel(CORROBORATED)],
  };
  const unit = bars.verified[0].h / bars.verified[1];
  assert.ok(unit > 0);
  for (const [key, [bar, count]] of Object.entries(bars)) {
    assert.ok(bar, key);
    assert.equal(bar.label, String(count));
    if (count) assert.ok(Math.abs(bar.h - count * unit) < 1e-9, `${key} height`);
    else assert.ok(bar.h > 0 && bar.h < unit, "an empty label still shows a thin marker");
    assert.equal(bar.y, bar.h / 2, "bars stand on the floor");
  }
  assert.equal(bars.verified[0].color, "#7fe0a8");
  assert.equal(bars.outside[0].color, "#ff7a59");
  assert.equal(bars.corroborated[0].color, "#56b4e9");
  assert.ok(view.caption.includes("0 %") && view.caption.includes(`${run.totals.model_findings}`));
  assert.ok(sceneText(view).includes(`${journey.formatNum(run.totals.wall_seconds_mean, 1)} s`));
});

test("every pipeline view stays inside the canvas at the three target viewports", () => {
  assertScenesFramed(journey, specs());
});

test("every pipeline caption carries the honesty label", () => {
  for (const view of specs().pipeline) assert.ok(view.caption.includes("medido en este equipo"), view.caption);
});

// ---------------------------------------------------------------- the transcript

test("the revisar transcript needs the run evidence and is built apart from the journey transcripts", () => {
  assert.equal(transcript(null), null);
  assert.equal(transcript({ ...run, schema: "other" }), null);
  assert.ok(!("revisar" in journey.buildPuduTranscripts(snapshot, profile, smoke)));
  const item = transcript();
  assert.equal(item.id, "revisar");
  assert.equal(item.title, "Un revisor local 24/7: primero reglas, después el modelo");
  assert.equal(item.disclaimer, journey.DISCLAIMER);
  assert.deepEqual(item.snippets, ["review-ast-rules", "review-cross-check"]);
  assert.equal(item.concepts.length, 2);
  assert.equal(item.beats.length, 9);
  assert.deepEqual(item.beats.map((entry, index) => (entry.view === "scene" ? index : null)).filter((index) => index !== null), [2, 3, 6]);
  assert.deepEqual(item.beats.filter((entry) => entry.view === "scene").map((entry) => entry.scene), [0, 1, 2].map((step) => ({ kind: "pipeline", step })));
  const all = specs();
  for (const entry of item.beats) {
    assert.ok(entry.note.length > 20);
    assert.ok(["terminal", "scene"].includes(entry.view));
    if (entry.view === "scene") assert.ok(all[entry.scene.kind][entry.scene.step]);
    if (entry.snippet) assert.ok(item.snippets.includes(entry.snippet));
    for (const line of entry.lines) assert.ok(["out", "ok", "warn", "dim"].includes(line.kind));
  }
});

test("the first beat presents the loop and launchd as a documented example that is not installed", () => {
  const [first] = transcript().beats;
  const text = [first.note, ...first.lines.map((line) => line.text)].join("\n");
  assert.ok(text.includes(EXAMPLE));
  assert.ok(first.lines.some((line) => line.text.includes("com.pudu.review-watch.plist.example")));
  assert.ok(first.command.startsWith("PYTHONPATH=python python3 -m pudu_agent.review_watch --repo "));
  const interval = /<string>--interval<\/string>\s*<string>(\d+)<\/string>/.exec(plist)[1];
  assert.ok(first.command.includes(`--interval ${interval}`), "the interval is the one of the documented plist");
  assert.ok(text.includes(`${interval} s`));
  assert.equal(first.visual.type, "cards");
  assert.deepEqual(first.visual.cards.map((card) => card.title), ["Solo lectura", "Solo loopback", "Acotado"]);
  assert.ok(first.visual.cards[2].text.includes(String(run.settings.num_ctx)) && first.visual.cards[2].text.includes(String(run.settings.max_findings)));
  assert.equal(first.status.state, "warn");
});

test("the deterministic playback lists every commit of the run with what the rules measured and found", () => {
  const beat = transcript().beats[1];
  assert.equal(beat.command, "PYTHONPATH=python python3 -m pudu_agent.review_record");
  assert.equal(beat.snippet, "review-ast-rules");
  assert.equal(beat.visual.type, "table");
  assert.deepEqual(beat.visual.columns, ["Commit", "Archivos Python", "Funciones nuevas", "Complejidad máx.", "Hallazgos deterministas"]);
  assert.equal(beat.visual.rows.length, run.commits.length);
  run.commits.forEach((item, index) => {
    const row = beat.visual.rows[index];
    assert.equal(row[0], item.short);
    assert.equal(row[1], `${item.deterministic.files_parsed} de ${item.diff.files_reviewed}`);
    assert.equal(row[2], String(item.deterministic.functions_checked));
    assert.equal(row[3], String(item.deterministic.max_complexity));
    assert.equal(row[4], String(item.deterministic.findings.length));
  });
  const text = beat.lines.map((line) => line.text).join("\n");
  assert.ok(text.includes(item0().subject) && text.includes("determinista"));
  assert.ok(text.includes(`${deterministicFindings.length} hallazgos deterministas`));
  assert.ok(text.includes(`complejidad ${deterministicFindings.length}`), "the rule kinds are counted");
  assert.ok(text.includes("ninguna regla de seguridad"), "no security rule fired in this run");
  assert.ok(text.includes(`umbral ${run.settings.complexity_limit}`));
});

function item0() {
  return run.commits[0];
}

test("the cross-check beat compares the model with the diff commit by commit and says validity is not truth", () => {
  const beat = transcript().beats[4];
  assert.equal(beat.snippet, "review-cross-check");
  assert.deepEqual(beat.visual.columns, ["Commit", "Riesgo", "Hallazgos del modelo", "Verificados", "Fuera del diff", "Corroborados", "Tiempo"]);
  run.commits.forEach((item, index) => {
    const row = beat.visual.rows[index];
    assert.equal(row[0], item.short);
    assert.equal(row[2], String(item.cross_check.total));
    assert.equal(row[3], String(item.cross_check.verified));
    assert.equal(row[4], String(item.cross_check.outside_diff));
    assert.equal(row[5], String(item.cross_check.corroborated));
    assert.equal(row[6], `${journey.formatNum(item.timing.wall_seconds, 1)} s`);
  });
  const text = beat.lines.map((line) => line.text).join("\n") + beat.note;
  assert.ok(text.includes(`JSON válido: ${run.totals.model_valid} de ${run.totals.model_calls}`));
  assert.ok(text.includes("Validez estructural ≠ veracidad"));
  assert.ok(text.includes(run.model.tag) && text.includes("temperatura 0"));
});

test("the findings beat shows what actually happened: a verified finding, no invented location, and how little the model added", () => {
  const facts = review.reviewFacts(run);
  const beat = transcript().beats[5];
  const text = beat.lines.map((line) => line.text).join("\n");
  assert.ok(text.includes(VERIFIED));
  assert.ok(text.includes(`${OUTSIDE}: 0 de ${run.totals.model_findings}`), "the absence of hallucinated locations is stated, not hidden");
  assert.ok(text.includes(`${facts.coinciding} de ${run.totals.model_findings} hallazgos del modelo coinciden`));
  assert.ok(text.includes(`${facts.unseen} de ${run.totals.model_findings} citan líneas que no estaban`));
  assert.ok(text.includes("no que la afirmación sea cierta"));
  assert.equal(beat.visual.type, "table");
  const shown = facts.commits[facts.featured].model.findings;
  assert.equal(beat.visual.rows.length, shown.length);
  assert.deepEqual(beat.visual.rows[0].slice(0, 1), [`${shown[0].file.split("/").pop()}:${shown[0].line}`]);
});

test("when the evidence has a location outside the diff the beat shows it next to a verified one", () => {
  const edited = structuredClone(run);
  const item = edited.commits[1];
  const found = item.model.findings;
  found[0] = { ...found[0], file: "python/pudu_agent/inventado.py", line: 9999, label: OUTSIDE, reason: "file_not_in_diff",
    checks: { ...found[0].checks, file_in_diff: false, line_in_hunk: false } };
  item.cross_check = { total: found.length, verified: found.length - 1, outside_diff: 1, corroborated: 0 };
  const beat = transcript(edited).beats[5];
  const text = beat.lines.map((line) => line.text).join("\n");
  assert.ok(text.includes(`${OUTSIDE} (file_not_in_diff)`) || text.includes("file_not_in_diff"));
  assert.ok(text.includes("inventado.py:9999"));
  assert.ok(text.includes(VERIFIED));
  assert.ok(!text.includes(`${OUTSIDE}: 0 de`));
});

test("the totals beat reports the measured numbers and labels the projection as arithmetic", () => {
  const beat = transcript().beats[7];
  const text = beat.lines.map((line) => line.text).join("\n");
  const mean = journey.formatNum(run.totals.wall_seconds_mean, 1);
  assert.ok(text.includes(`${mean} s por commit`));
  assert.ok(text.includes(`${journey.formatNum(run.totals.tokens_per_second, 1)} t/s`));
  assert.ok(text.includes(PROJECTION));
  assert.ok(text.includes(`${journey.formatNum(run.projection.commits_per_hour, 1)} commits por hora`));
  assert.ok(text.includes("no se midió ninguna jornada de 24 h"));
  assert.equal(beat.visual.type, "table");
  const rows = Object.fromEntries(beat.visual.rows.map((row) => [row[0], row]));
  assert.equal(rows["Segundos por commit"][2], "medido en este equipo");
  assert.equal(rows["Commits por hora"][2], PROJECTION);
  assert.equal(rows["Commits por día"][2], PROJECTION);
  assert.equal(rows["Commits por hora"][1], journey.formatNum(run.projection.commits_per_hour, 1));
  assert.ok(beat.note.includes(PROJECTION));
});

test("the closing beat says when to hand the work to a person and is backed by the run", () => {
  const beat = transcript().beats[8];
  assert.equal(beat.visual.type, "cards");
  assert.deepEqual(beat.visual.cards.map((card) => card.title), ["Riesgo medio o alto", "Afirmaciones de seguridad", "Fuera del diff o inválido", "Lo que nadie comprobó"]);
  const [riskCard, securityCard, invalidCard, limitsCard] = beat.visual.cards;
  assert.ok(riskCard.text.includes(`${run.totals.risk.medium} commit con riesgo medio`) && riskCard.text.includes(`${run.totals.risk.high} con riesgo alto`));
  assert.ok(securityCard.text.includes("el modelo no marcó ninguna") || securityCard.text.includes("0"));
  assert.ok(invalidCard.text.includes(`${run.totals.model_invalid} respuestas inválidas`));
  assert.ok(limitsCard.text.includes("no ejecuta pruebas"));
  assert.ok(beat.note.includes("persona"));
});

// ---------------------------------------------------------------- honesty, numbers, copy and navigation

test("every beat that reports a measurement carries the run label and none claims anything ran live", () => {
  const item = transcript();
  for (const [index, entry] of item.beats.entries()) {
    const text = [entry.note, ...entry.lines.map((line) => line.text), entry.visual?.caption || ""].join("\n");
    const labeled = text.includes(RUN_LABEL) || text.includes(EXAMPLE) || text.includes(PROJECTION);
    assert.ok(labeled, `beat ${index} carries an honesty label`);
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
  const facts = review.reviewFacts(run);
  const known = [...numbersIn(run), 0, 1, 2, 3, 24, facts.coinciding, facts.unseen, run.totals.hallucinated_location_rate * 100, run.totals.model_valid, run.commits.length,
    Number(/<string>--interval<\/string>\s*<string>(\d+)<\/string>/.exec(plist)[1])];
  const backed = ({ value, decimals }) => known.some((candidate) => Math.abs(candidate - value) <= 0.5 * 10 ** -decimals + 1e-9);
  let copy = allText(transcript());
  for (const item of run.commits) for (const found of item.model.findings) copy = copy.replace(found.message, "");
  for (const item of run.commits) copy = copy.replace(new RegExp(item.subject.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "g"), "");
  copy = copy.replace(/\b[0-9a-f]{7}\b/g, "").replace(/python\/[\w/.]+|[\w]+\.py:\d+|[\w.]+\.(py|jsonl|json|plist\.example)\b/g, "").replace(/gemma\d?:\w+/g, "").replace(/\bbf?\d\b/g, "");
  for (const token of tokensOf(copy)) assert.ok(backed(token), `number ${token.value} is not backed by the data`);
  for (const view of specs().pipeline) {
    let text = sceneText(view);
    for (const item of run.commits) text = text.replace(item.subject, "").replace(item.short, "").replace(/gemma\d?:\w+/g, "");
    for (const token of tokensOf(text)) assert.ok(backed(token), `scene number ${token.value} is not backed by the data`);
  }
});

test("the numbers follow the evidence: changing it changes the chapter", () => {
  const edited = structuredClone(run);
  edited.totals.wall_seconds_mean = 12.34;
  edited.projection.seconds_per_commit = 12.34;
  edited.projection.commits_per_hour = 291.7;
  const changed = allText(transcript(edited));
  assert.ok(changed.includes("12,3 s") && changed.includes("291,7 commits por hora"));
  assert.ok(!allText(transcript()).includes("291,7"));
  const view = specs(edited).pipeline[2];
  assert.ok(sceneText(view).includes("12,3 s"));
});

test("the chapter copy uses usted and never voseo or tuteo", () => {
  let copy = allText(transcript()) + specs().pipeline.map(sceneText).join("\n");
  for (const item of run.commits) for (const found of item.model.findings) copy = copy.replace(found.message, "");
  const joined = copy.toLowerCase();
  for (const word of ["pulsá", "validá", "mirá", "tenés", "podés", "elegí", "avanzá", "hacé", "seleccioná", "fijate", "tienes", "puedes"]) {
    assert.ok(!joined.includes(word), word);
  }
  for (const pattern of [/\bmira\b/, /\btu\b/, /\btus\b/, /\bvos\b/, /\busa\b/, /\belige\b/]) assert.ok(!pattern.test(joined), String(pattern));
  assert.ok(joined.includes("instálelo") || joined.includes("instale"));
});

test("the chapter names no vendor, carries no link and never claims a benchmark or a 24-hour measurement", () => {
  const text = allText(transcript()) + specs().pipeline.map(sceneText).join("\n");
  assert.ok(!/https?:/.test(text));
  for (const word of ["openai", "anthropic", "gpt", "claude"]) assert.ok(!text.toLowerCase().includes(word), word);
  assert.ok(!/\bbenchmark\b/i.test(text.replace(/no es un benchmark/gi, "")));
});

test("the beats feed the navigation reducer in the 60-minute talk", () => {
  const counts = journey.CHAPTERS.map((chapter) => (chapter.id === "revisar" ? transcript().beats.length : 3));
  const visible = journey.visibleChapterIndices("60");
  const at = journey.CHAPTERS.findIndex((chapter) => chapter.id === "revisar");
  let state = { chapter: at, beat: 0 };
  for (let step = 0; step < 8; step += 1) state = journey.navigateIn(state, { type: "next" }, counts, visible);
  assert.deepEqual(state, { chapter: at, beat: 8 });
  assert.equal(journey.navigateIn(state, { type: "next" }, counts, visible).chapter, at + 1);
  const short = journey.visibleChapterIndices("30");
  assert.equal(journey.navigateIn({ chapter: at - 1, beat: 0 }, { type: "next" }, counts, short).chapter, short.find((index) => index > at));
});
