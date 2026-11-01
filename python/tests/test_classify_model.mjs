import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";

import * as model from "../../docs/demos/pycon-2026/web/journey-model.mjs";
import { assertScenesFramed } from "./scene_frame.mjs";

const EVIDENCE = new URL("../../docs/demos/pycon-2026/evidence/", import.meta.url);
const read = async (name) => JSON.parse(await readFile(new URL(name, EVIDENCE), "utf8"));
const snapshot = await read("pudu-ai-snapshot.json");
const profile = await read("repo-profile.json");
const smoke = await read("gemma4-e4b-smoke.json");
const dataset = await read("classify-dataset.json");
const evaluation = await read("classify-eval.json");
const classify = { dataset, evaluation };

const LABEL = "medido en este equipo · conjunto pequeño etiquetado a mano";
const visibleIds = (mode) => model.visibleChapterIndices(mode).map((index) => model.CHAPTERS[index].id);
const specs = () => model.buildSceneSpecs(snapshot, smoke, classify);
const transcript = (data = classify) => model.buildPuduTranscripts(snapshot, profile, smoke, null, data).clasificar;
const byTag = (tag) => evaluation.models.find((entry) => entry.tag === tag);
const big = byTag("gemma4:e4b");
const small = byTag("gemma3:1b");
const diagonal = (entry) => entry.confusion.matrix.reduce((sum, row, index) => sum + row[index], 0);
const boxOf = (view, id) => view.boxes.find((item) => item.id === id);

const leaves = (node) => (node && typeof node === "object" ? Object.values(node).flatMap(leaves) : [String(node)]);
const allText = (item) => [
  item.title, item.concept.title, item.concept.text,
  ...item.beats.flatMap((entry) => [entry.note, entry.command || "", ...entry.lines.map((line) => line.text), ...(entry.visual ? [leaves(entry.visual).join(" ")] : [])]),
  ...item.concepts.flatMap((concept) => [concept.title, concept.text]),
].join("\n");
const sceneText = (view) => [view.caption, ...view.legend.map((entry) => entry.label), ...view.boxes.map((item) => item.label)].join("\n");

// ---------------------------------------------------------------- registry, minutes and totals

test("the clasificar chapter sits right after gemma, only in the 60-minute talk, and the totals stay exact", () => {
  const ids = model.CHAPTERS.map((chapter) => chapter.id);
  const at = ids.indexOf("clasificar");
  assert.equal(ids[at - 1], "gemma");
  assert.equal(ids[at + 1], "revisar", "the 24/7 review chapter follows");
  const chapter = model.CHAPTERS[at];
  assert.deepEqual({ domId: chapter.domId, short: chapter.short, optional: chapter.optional, minutes: chapter.minutes, title: chapter.title },
    { domId: "clasificar", short: "Clasificar", optional: true, minutes: [0, 4], title: "Clasificar y evaluar: ¿cuándo confiar en un modelo local?" });
  assert.equal(chapter.anchors[0], "clasificar-title");
  assert.ok(!visibleIds("30").includes("clasificar") && visibleIds("60").includes("clasificar"));
  assert.equal(visibleIds("30").length, 17);
  assert.equal(visibleIds("60").length, 26);
  assert.equal(model.talkPlan("30").total, 30);
  assert.equal(model.talkPlan("60").total, 60);
  for (const item of model.talkPlan("60").items) assert.ok(item.minutes >= (item.optional ? 2 : 1), item.id);
  assert.equal(model.parseHash("#cap-clasificar.3", model.CHAPTERS).chapter, at);
  assert.equal(model.parseHash("#clasificar-title", model.CHAPTERS).chapter, at);
});

test("the use case condenses the Transformers case chapters and leaves the 30-minute talk untouched", () => {
  const minutes = Object.fromEntries(model.CHAPTERS.map((entry) => [entry.id, entry.minutes]));
  for (const [id, expected] of Object.entries({ repositorio: [3, 1], impacto: [1, 1], medicion: [1, 1], estados: [1, 1], identidad: [1, 1], ast: [1, 1], ubicaciones: [1, 1] })) {
    assert.deepEqual(minutes[id], expected, id);
  }
  assert.deepEqual(model.CHAPTERS.filter((entry) => !entry.optional).map((entry) => entry.minutes[0]), [1, 3, 2, 3, 3, 2, 3, 3, 1, 1, 1, 1, 1, 1, 1, 2, 1]);
});

// ---------------------------------------------------------------- facts

test("the classification facts need both documents with the right schemas", () => {
  assert.ok(model.classifyFacts(classify));
  for (const broken of [null, {}, { dataset }, { evaluation }, { dataset: { ...dataset, schema: "other" }, evaluation }, { dataset, evaluation: { ...evaluation, schema: "other" } }]) {
    assert.equal(model.classifyFacts(broken), null);
  }
  assert.equal(model.classifyFacts({ dataset, evaluation: { ...evaluation, models: [big] } }), null, "two usable models are needed");
  const broken = structuredClone(evaluation);
  broken.models[1].confusion.matrix[0] = [1];
  assert.equal(model.classifyFacts({ dataset, evaluation: broken }), null, "a malformed matrix drops the model");
  const shifted = structuredClone(evaluation);
  shifted.models[0].predictions[0].id = "other";
  assert.equal(model.classifyFacts({ dataset, evaluation: shifted }), null, "predictions must line up with the dataset");
});

test("the bigger model is the one with more parameters, whatever the order in the evidence", () => {
  const reversed = { dataset, evaluation: { ...evaluation, models: [...evaluation.models].reverse() } };
  const facts = model.classifyFacts(reversed);
  assert.equal(facts.big.tag, "gemma4:e4b");
  assert.equal(facts.small.tag, "gemma3:1b");
  assert.equal(facts.correctOf(facts.big), diagonal(big));
  assert.deepEqual(model.buildSceneSpecs(snapshot, smoke, reversed).confusion[0], specs().confusion[0]);
});

test("the evidence says what the chapter relies on", () => {
  assert.equal(evaluation.label, "medido en este equipo; conjunto pequeño etiquetado a mano; 24 ítems × 3 repeticiones");
  assert.equal(dataset.label, "conjunto etiquetado a mano para esta charla; no es un benchmark público");
  assert.equal(evaluation.settings.num_ctx, 4096);
  assert.equal(big.valid.rate, 1);
  assert.equal(small.valid.rate, 1);
  assert.ok(diagonal(big) > diagonal(small), "the bigger model is more accurate on this set");
});

// ---------------------------------------------------------------- the confusion scene

test("the confusion scene is built only from the classification evidence and keeps the other scenes untouched", () => {
  assert.deepEqual(Object.keys(model.buildSceneSpecs(snapshot, smoke)), ["memory", "stream", "compare", "senses", "hybrid"]);
  assert.deepEqual(Object.keys(model.buildSceneSpecs(snapshot, smoke, { dataset })), ["memory", "stream", "compare", "senses", "hybrid"]);
  const all = specs();
  assert.deepEqual(Object.keys(all), ["memory", "stream", "compare", "senses", "hybrid", "confusion"]);
  assert.deepEqual(all.senses, model.buildSceneSpecs(snapshot, smoke).senses);
  assert.equal(all.confusion.length, 3);
  for (const [step, view] of all.confusion.entries()) {
    const ids = view.boxes.map((item) => item.id);
    assert.equal(new Set(ids).size, ids.length, `confusion:${step} has unique ids`);
    assert.ok(view.legend.length >= 2 && view.caption.length > 20);
    assert.deepEqual(view.streams, []);
    for (const item of view.boxes) for (const key of ["x", "y", "z", "w", "h", "d", "opacity"]) assert.ok(Number.isFinite(item[key]), `confusion:${step}:${item.id}.${key}`);
  }
});

test("each model's view has one bar per non-zero cell, as tall as its count, green on the diagonal and orange off it", () => {
  const [first, second] = specs().confusion;
  const colors = new Set(first.legend.map((entry) => entry.color));
  const { labels } = dataset;
  assert.equal(colors.size, 2);
  for (const [view, entry] of [[first, big], [second, small]]) {
    const bars = view.boxes.filter((item) => item.id.startsWith("cell:"));
    const expected = entry.confusion.matrix.flat().filter((count) => count > 0).length;
    assert.equal(bars.length, expected);
    const unit = bars[0].h / Number(bars[0].label);
    assert.ok(unit > 0);
    labels.forEach((gold, row) => labels.forEach((predicted, column) => {
      const count = entry.confusion.matrix[row][column];
      const bar = boxOf(view, `cell:${entry.tag}:${gold}:${predicted}`);
      if (!count) { assert.equal(bar, undefined, `${gold}->${predicted} is empty`); return; }
      assert.ok(Math.abs(bar.h - count * unit) < 1e-9, `${gold}->${predicted} height`);
      assert.equal(bar.label, String(count));
      assert.equal(bar.y, bar.h / 2, "bars stand on the floor");
      assert.equal(bar.color, row === column ? "#7fe0a8" : "#ff7a59", `${gold}->${predicted} color`);
    }));
    const columnOf = (name) => boxOf(view, `cell:${entry.tag}:${name}:${name}`);
    assert.ok(new Set(labels.map((name) => columnOf(name)?.x).filter(Number.isFinite)).size >= 1);
  }
  assert.ok(first.legend.some((entry) => entry.label.includes("acierto")));
  assert.ok(first.legend.some((entry) => entry.label.includes("confusión")));
});

test("rows grow away from the viewer in label order and columns grow to the right, so the grid reads like the matrix", () => {
  const [view] = specs().confusion;
  const { labels } = dataset;
  const diag = labels.map((name) => boxOf(view, `cell:${big.tag}:${name}:${name}`)).filter(Boolean);
  assert.equal(diag.length, labels.filter((name, index) => big.confusion.matrix[index][index] > 0).length);
  const xs = diag.map((item) => item.x);
  const zs = diag.map((item) => item.z);
  assert.deepEqual(xs, [...xs].sort((a, b) => a - b), "columns increase to the right");
  assert.deepEqual(zs, [...zs].sort((a, b) => b - a), "the first row is the farthest one");
});

test("the axes are tagged with every class name", () => {
  const { labels } = dataset;
  for (const [step, entry] of [[0, big], [1, small]]) {
    const view = specs().confusion[step];
    for (const name of labels) {
      assert.equal(boxOf(view, `row:${entry.tag}:${name}`).label, name);
      assert.equal(boxOf(view, `col:${entry.tag}:${name}`).label, name);
    }
    assert.ok(boxOf(view, `axis-rows:${entry.tag}`).label.includes("etiqueta de referencia"));
    assert.ok(boxOf(view, `axis-columns:${entry.tag}`).label.includes("respuesta del modelo"));
    assert.ok(boxOf(view, `title:${entry.tag}`).label.includes(`${diagonal(entry)} de ${dataset.items.length}`));
    // Neighbouring column labels sit at different depths so they never overlap on a narrow screen.
    const depths = labels.map((name) => boxOf(view, `col:${entry.tag}:${name}`).z);
    for (let index = 1; index < depths.length; index += 1) assert.notEqual(depths[index], depths[index - 1]);
  }
});

test("the third view puts both models side by side on the same scale", () => {
  const views = specs().confusion;
  const both = views[2];
  const floors = both.boxes.filter((item) => item.id.startsWith("floor:"));
  assert.deepEqual(floors.map((item) => item.id), [`floor:${big.tag}`, `floor:${small.tag}`]);
  assert.ok(floors[0].x < 0 && floors[1].x > 0 && floors[0].w === floors[1].w);
  const first = boxOf(both, `cell:${big.tag}:bugfix:bugfix`);
  const alone = boxOf(views[0], `cell:${big.tag}:bugfix:bugfix`);
  assert.equal(first.h, alone.h, "same scale as the single view");
  assert.equal(boxOf(both, `row:${small.tag}:bugfix`), undefined, "the rows are labeled once");
  assert.ok(boxOf(both, `row:${big.tag}:bugfix`));
  assert.equal(both.boxes.filter((item) => item.id.startsWith("cell:")).length,
    big.confusion.matrix.flat().filter(Boolean).length + small.confusion.matrix.flat().filter(Boolean).length);
});

test("the captions state the counts of the evidence and say which classes were never answered", () => {
  const [first, second, both] = specs().confusion;
  assert.ok(first.caption.includes(`${diagonal(big)} de 24`) && first.caption.includes(big.tag));
  assert.ok(second.caption.includes(`${diagonal(small)} de 24`) && second.caption.includes("Nunca respondió refactor y tests"));
  assert.ok(!first.caption.includes("Nunca respondió"));
  assert.ok(small.per_class.filter((row) => row.predicted === 0).map((row) => row.label).join() === "refactor,tests");
  assert.ok(both.caption.includes(`${diagonal(big)} de 24`) && both.caption.includes(`${diagonal(small)} de 24`));
  for (const view of specs().confusion) assert.ok(view.caption.includes(LABEL), view.caption);
});

test("every confusion view stays inside the canvas at the three target viewports", () => {
  assertScenesFramed(model, { confusion: specs().confusion });
});

test("the scene tweens from one model to the other: shared ids keep their identity and only the second model fades in", () => {
  const [first, , both] = specs().confusion;
  const ids = new Set(first.boxes.map((item) => item.id));
  const shared = both.boxes.filter((item) => ids.has(item.id));
  assert.ok(shared.length >= first.boxes.length - 2, "the first model's boxes survive into the pair view");
  const state = model.createSpecState();
  model.applySpec(state, first, { instant: true });
  model.applySpec(state, both);
  const step = model.stepSpec(state, 0.1);
  assert.ok(step.boxes.length > first.boxes.length);
});

// ---------------------------------------------------------------- the transcript

test("the clasificar transcript needs the classification evidence and sits right after gemma", () => {
  assert.ok(!("clasificar" in model.buildPuduTranscripts(snapshot, profile, smoke)));
  assert.ok(!("clasificar" in model.buildPuduTranscripts(snapshot, profile, smoke, null, { dataset })));
  const transcripts = model.buildPuduTranscripts(snapshot, profile, smoke, null, classify);
  const keys = Object.keys(transcripts);
  assert.equal(keys[keys.indexOf("gemma") + 1], "clasificar");
  assert.equal(keys[keys.indexOf("clasificar") + 1], "agentlab");
  const item = transcripts.clasificar;
  assert.equal(item.id, "clasificar");
  assert.equal(item.title, "Clasificar y evaluar: ¿cuándo confiar en un modelo local?");
  assert.equal(item.disclaimer, model.DISCLAIMER);
  assert.deepEqual(item.snippets, ["json-enum-validation", "classify-accuracy-confusion"]);
  assert.equal(item.concepts.length, 2);
  assert.equal(item.beats.length, 11);
  assert.deepEqual(item.beats.slice(4, 7).map((entry) => entry.scene), [0, 1, 2].map((step) => ({ kind: "confusion", step })));
  const all = specs();
  for (const entry of item.beats) {
    assert.ok(entry.note.length > 20);
    assert.ok(["terminal", "scene"].includes(entry.view));
    if (entry.view === "scene") assert.ok(all[entry.scene.kind][entry.scene.step]);
    if (entry.snippet) assert.ok(item.snippets.includes(entry.snippet));
    for (const line of entry.lines) assert.ok(["out", "ok", "warn", "dim"].includes(line.kind));
  }
  for (const id of keys) if (!["clasificar", "gemma", "hibrido"].includes(id)) assert.deepEqual(transcripts[id], model.buildPuduTranscripts(snapshot, profile, smoke)[id]);
});

test("every beat carries the honesty label and no beat claims anything was run live", () => {
  const item = transcript();
  for (const [index, entry] of item.beats.entries()) {
    const text = [entry.note, ...entry.lines.map((line) => line.text), entry.visual?.caption || ""].join("\n");
    if (index === 1 || index === 10) continue; // the schema and the closing rule carry it in their notes below
    assert.ok(text.includes(LABEL), `beat ${index} carries the label`);
  }
  assert.ok(item.beats[10].note.includes(LABEL));
  assert.ok(item.beats[2].note.includes("evidencia") && item.beats[2].lines.some((line) => line.text === LABEL));
  assert.ok(!/en vivo/i.test(allText(item).replace(model.DISCLAIMER, "")));
});

test("the task beat shows the generator command, the six classes with their counts and the handmade label", () => {
  const [task] = transcript().beats;
  assert.equal(task.command, "PYTHONPATH=python python3 -m pudu_agent.classify_eval --models gemma4:e4b,gemma3:1b --repeats 3 --seed 7");
  assert.equal(task.visual.type, "table");
  assert.deepEqual(task.visual.rows.map((row) => row[0]), dataset.labels);
  assert.deepEqual(task.visual.rows.map((row) => row[2]), ["4", "4", "4", "4", "4", "4"]);
  assert.deepEqual(task.visual.rows.map((row) => row[1]), dataset.labels.map((name) => dataset.label_definitions[name]));
  const text = allText({ ...transcript(), beats: [task] });
  assert.ok(text.includes("etiquetada a mano") || text.includes("escrita a mano"));
  assert.ok(text.includes("no es un benchmark público"));
  assert.ok(text.includes("4 de 24 títulos son ambiguos"));
});

test("the schema beat prints the enum from the dataset and points at the validation code", () => {
  const schema = transcript().beats[1];
  assert.equal(schema.snippet, "json-enum-validation");
  const line = schema.lines.find((entry) => entry.text.startsWith("format (esquema JSON): "));
  const parsed = JSON.parse(line.text.replace("format (esquema JSON): ", ""));
  assert.deepEqual(parsed, { type: "object", properties: { label: { type: "string", enum: dataset.labels } }, required: ["label"] });
  assert.ok(schema.lines.some((entry) => entry.text.includes("4096")));
  assert.ok(schema.lines.some((entry) => entry.text.includes("fuera del enum")));
});

test("the playback shows one real item that the bigger model got right and the smaller one got wrong, as valid JSON", () => {
  const beat = transcript().beats[2];
  const text = beat.lines.map((line) => line.text).join("\n");
  const shown = dataset.items.find((item) => text.includes(`título: ${item.text}`));
  assert.ok(shown, "the title comes from the dataset");
  const index = dataset.items.indexOf(shown);
  assert.equal(big.predictions[index].greedy[0], shown.gold);
  assert.notEqual(small.predictions[index].greedy[0], shown.gold);
  assert.ok(!shown.ambiguous, "an unambiguous item is preferred");
  assert.ok(text.includes(`referencia (escrita por una persona): ${shown.gold}`));
  assert.ok(text.includes(`${big.tag} → ${big.predictions[index].raw}`));
  assert.ok(text.includes(`${small.tag} → ${small.predictions[index].raw}`));
  assert.ok(text.includes(`${big.tag}: JSON válido ✓ · respuesta correcta ✓`));
  assert.ok(text.includes(`${small.tag}: JSON válido ✓ · respuesta incorrecta ✗ (respondió ${small.predictions[index].greedy[0]}; la referencia es ${shown.gold})`));
  assert.ok(text.includes("los dos devolvieron JSON válido"));
  const kindOf = (tag) => beat.lines.find((line) => line.text.startsWith(`${tag}: JSON válido ✓`)).kind;
  assert.deepEqual([kindOf(big.tag), kindOf(small.tag)], ["ok", "warn"]);
});

test("the valid-versus-correct beat compares both numbers for each model and repeats the rule of the talk", () => {
  const beat = transcript().beats[3];
  assert.equal(beat.visual.type, "table");
  assert.deepEqual(beat.visual.columns, ["Modelo", "JSON válido", "Correctas", "Exactitud sobre válidas", "Exactitud sobre todas"]);
  assert.deepEqual(beat.visual.rows[0], [big.tag, "24 de 24", `${diagonal(big)} de 24`, "95,8 %", "95,8 %"]);
  assert.deepEqual(beat.visual.rows[1], [small.tag, "24 de 24", `${diagonal(small)} de 24`, "54,2 %", "54,2 %"]);
  assert.equal(big.accuracy.valid, big.accuracy.all);
  const text = beat.lines.map((line) => line.text).join("\n") + beat.note;
  assert.ok(text.includes("Validez estructural ≠ veracidad"));
  assert.ok(text.includes("un inválido cuenta como error"));
  assert.equal(beat.snippet, "classify-accuracy-confusion");
});

test("the precision and recall table has one row per class and says when a class was never answered", () => {
  const beat = transcript().beats[7];
  assert.equal(beat.visual.type, "table");
  assert.equal(beat.visual.rows.length, dataset.labels.length);
  const row = (name) => beat.visual.rows.find((entry) => entry[0] === name);
  assert.deepEqual(row("tests"), ["tests", "100 %", "75 %", "sin respuestas", "0 %"]);
  assert.deepEqual(row("refactor"), ["refactor", "100 %", "100 %", "sin respuestas", "0 %"]);
  assert.deepEqual(row("bugfix"), ["bugfix", "80 %", "100 %", "57,1 %", "100 %"]);
  const text = beat.lines.map((line) => line.text).join("\n");
  assert.ok(text.includes("nunca respondió refactor y tests"));
  assert.ok(text.includes("único error de gemma4:e4b"));
  assert.ok(text.includes("ítem marcado como ambiguo"), "the only miss of the bigger model is an ambiguous item");
});

test("the repeatability beat reports the same seed and a different seed per repeat, for both models", () => {
  const beat = transcript().beats[8];
  assert.deepEqual(beat.visual.columns, ["Modelo", "Misma semilla", "Semilla distinta", "Temperatura 0"]);
  assert.deepEqual(beat.visual.rows[0], [big.tag, "24 de 24 (100 %)", "24 de 24 (100 %)", "24 de 24 (100 %)"]);
  assert.deepEqual(beat.visual.rows[1], [small.tag, "24 de 24 (100 %)", "14 de 24 (58,3 %)", "24 de 24 (100 %)"]);
  const text = beat.lines.map((line) => line.text).join("\n");
  assert.ok(text.includes("temperatura 0,7") && text.includes("3 repeticiones") && text.includes("semilla 7"));
  assert.ok(text.includes("10 ítems cambiaron de etiqueta"));
  assert.ok(text.includes("ningún ítem cambió de etiqueta"));
  assert.ok(text.includes("repetible no es correcto"));
  assert.ok(text.includes(`acertó ${diagonal(small)} de 24`));
});

test("the latency beat reports p50, p95, tokens per second and the total wall time of the evidence", () => {
  const beat = transcript().beats[9];
  assert.deepEqual(beat.visual.columns, ["Modelo", "Latencia p50", "Latencia p95", "Tokens por segundo", "Tiempo total"]);
  const [first, second] = beat.visual.rows;
  assert.deepEqual(first, [big.tag, "1,14 s", "1,26 s", "34,3 t/s", "261 s"]);
  assert.deepEqual(second, [small.tag, "0,42 s", "0,49 s", "100 t/s", "95 s"]);
  assert.equal(big.latency.p50, 1.144);
  assert.equal(small.throughput.tokens_per_second, 100);
  const text = beat.lines.map((line) => line.text).join("\n");
  assert.ok(text.includes("216 llamadas medidas") && text.includes("la carga del modelo"));
  assert.ok(text.includes("incluye leer el prompt"));
});

test("the closing rule of thumb has four cards and is backed only by numbers of the evidence", () => {
  const beat = transcript().beats[10];
  assert.equal(beat.visual.type, "cards");
  assert.deepEqual(beat.visual.cards.map((card) => card.title), ["Modelo pequeño", "Modelo local más grande", "Regla determinista", "Antes de confiar"]);
  const cards = beat.visual.cards;
  assert.equal(cards[0].badge, small.tag);
  assert.equal(cards[1].badge, big.tag);
  assert.ok(cards[0].text.includes("0,42 s") && cards[0].text.includes(`${diagonal(small)} de 24`) && cards[0].text.includes("refactor y tests"));
  assert.ok(cards[1].text.includes(`${diagonal(big)} de 24`) && cards[1].text.includes("1,14 s"));
  assert.ok(cards[2].text.includes("no se midió ninguna regla"), "no number is claimed for the deterministic rule");
  assert.ok(cards[3].text.includes("muestra pequeña"));
  assert.ok(beat.note.includes(LABEL));
  assert.equal(beat.status.state, "warn");
});

// ---------------------------------------------------------------- numbers, copy and navigation

const spanish = (token) => {
  const clean = token.replace(/[.,]+$/, "");
  if (clean.includes(",")) return { value: Number(clean.replace(/\./g, "").replace(",", ".")), decimals: clean.split(",")[1].length };
  if (/^[1-9]\d{0,2}(\.\d{3})+$/.test(clean)) return { value: Number(clean.replace(/\./g, "")), decimals: 0 };
  const dot = clean.split(".")[1];
  return { value: Number(clean), decimals: dot ? dot.length : 0 };
};
const tokensOf = (text) => (text.match(/(?<![\w.,-])\d[\d.,]*/g) || []).map(spanish).filter((item) => Number.isFinite(item.value));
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

function derivedFor(entry) {
  const count = dataset.items.length;
  return [
    diagonal(entry), count - diagonal(entry), diagonal(entry) / count * 100,
    ...["greedy", "same_seed", "different_seed"].flatMap((key) => [entry.repeatability[key].total - entry.repeatability[key].identical, entry.repeatability[key].share * 100]),
    ...entry.per_class.flatMap((row) => [row.precision === null ? 0 : row.precision * 100, row.recall * 100, row.predicted]),
    entry.accuracy.valid * 100, entry.accuracy.all * 100, entry.valid.rate * 100,
  ];
}

test("every number in the chapter is backed by the evidence or an explicit derivation", () => {
  const item = transcript();
  const known = [...numbersIn(evaluation), ...numbersIn(dataset), ...derivedFor(big), ...derivedFor(small), 0, 1, 2, 3, 4, 6, 24,
    dataset.labels.length, dataset.items.length / dataset.labels.length];
  const backed = ({ value, decimals }) => known.some((candidate) => Math.abs(candidate - value) <= 0.5 * 10 ** -decimals + 1e-9);
  const itemTexts = dataset.items.map((entry) => entry.text);
  let copy = allText(item);
  for (const text of itemTexts) copy = copy.replace(text, "");
  for (const entry of [big, small]) for (const prediction of entry.predictions) copy = copy.replace(prediction.raw, "");
  copy = copy.replace(/ítem c\d\d/g, "").replace(/\bc\d\d\b/g, "").replace(/src\/[\w/.]+/g, "");
  for (const token of tokensOf(copy)) assert.ok(backed(token), `number ${token.value} is not backed by the data`);
  for (const view of specs().confusion) for (const token of tokensOf(sceneText(view))) assert.ok(backed(token), `scene number ${token.value} is not backed by the data`);
});

test("the numbers follow the evidence: changing it changes the chapter", () => {
  const edited = structuredClone(evaluation);
  edited.models.find((entry) => entry.tag === "gemma3:1b").latency.p50 = 9.87;
  edited.models.find((entry) => entry.tag === "gemma3:1b").confusion.matrix[3] = [0, 0, 0, 4, 0, 0];
  const changed = model.buildPuduTranscripts(snapshot, profile, smoke, null, { dataset, evaluation: edited }).clasificar;
  const text = allText(changed);
  assert.ok(text.includes("9,87 s"));
  assert.ok(!allText(transcript()).includes("9,87 s"));
  const view = model.buildSceneSpecs(snapshot, smoke, { dataset, evaluation: edited }).confusion[1];
  assert.ok(boxOf(view, "cell:gemma3:1b:refactor:refactor"));
});

test("the chapter copy uses usted and never voseo or tuteo", () => {
  let copy = allText(transcript()) + specs().confusion.map(sceneText).join("\n");
  for (const entry of dataset.items) copy = copy.replace(entry.text, "");
  const joined = copy.toLowerCase();
  for (const word of ["pulsá", "validá", "mirá", "tenés", "podés", "elegí", "avanzá", "hacé", "seleccioná", "fijate", "tienes", "puedes", "mira ", "tu ", "tus ", "vos "]) {
    assert.ok(!joined.includes(word), word);
  }
  assert.ok(joined.includes("mida con sus"));
});

test("the chapter names no vendor, carries no link and never claims a public benchmark", () => {
  const text = allText(transcript());
  assert.ok(!/https?:/.test(text));
  for (const word of ["openai", "anthropic", "gpt", "claude"]) assert.ok(!text.toLowerCase().includes(word), word);
  assert.ok(!/\bmejor del mundo\b|\bestado del arte\b/i.test(text));
});

test("the beats feed the navigation reducer in the 60-minute talk", () => {
  const transcripts = model.buildPuduTranscripts(snapshot, profile, smoke, null, classify);
  const counts = model.CHAPTERS.map((chapter) => transcripts[chapter.id]?.beats.length ?? 1);
  const visible = model.visibleChapterIndices("60");
  const at = model.CHAPTERS.findIndex((chapter) => chapter.id === "clasificar");
  assert.equal(counts[at], 11);
  let state = { chapter: at, beat: 0 };
  for (let step = 0; step < 10; step += 1) state = model.navigateIn(state, { type: "next" }, counts, visible);
  assert.deepEqual(state, { chapter: at, beat: 10 });
  assert.equal(model.navigateIn(state, { type: "next" }, counts, visible).chapter, at + 1);
  const short = model.visibleChapterIndices("30");
  assert.equal(model.navigateIn({ chapter: at - 1, beat: 0 }, { type: "next" }, counts, short).chapter, short.find((index) => index > at));
});
