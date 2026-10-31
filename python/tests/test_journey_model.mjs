import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";

import * as model from "../../docs/demos/pycon-2026/web/journey-model.mjs";

const EVIDENCE = new URL("../../docs/demos/pycon-2026/evidence/", import.meta.url);
const profile = JSON.parse(await readFile(new URL("repo-profile.json", EVIDENCE), "utf8"));
const report = JSON.parse(await readFile(new URL("report.json", EVIDENCE), "utf8"));
const snapshot = JSON.parse(await readFile(new URL("pudu-ai-snapshot.json", EVIDENCE), "utf8"));

const flatten = (value) => JSON.stringify(value);

test("numbers use Spanish thousands separators and decimal commas", () => {
  assert.equal(model.formatInt(2764), "2.764");
  assert.equal(model.formatInt("2764"), "2.764");
  assert.equal(model.formatInt(1166534), "1.166.534");
  assert.equal(model.formatInt(531), "531");
  assert.equal(model.formatInt(0), "0");
  assert.equal(model.formatInt(816502), "816.502");
  assert.equal(model.formatInt(Number.NaN), "—");
  assert.equal(model.formatDecimal(99.55, 2), "99,55");
  assert.equal(model.formatDecimal(2.8, 1), "2,8");
  assert.equal(model.formatPercent(89.1, 1), "89,1 %");
});

test("color ramp is clamped, monotone from cool to warm and returns hex", () => {
  assert.deepEqual(model.rampColor(-5), model.rampColor(0));
  assert.deepEqual(model.rampColor(5), model.rampColor(1));
  for (const t of [0, 0.25, 0.5, 0.75, 1]) {
    const color = model.rampColor(t);
    assert.match(color.hex, /^#[0-9a-f]{6}$/);
    for (const channel of [color.r, color.g, color.b]) assert.ok(channel >= 0 && channel <= 255);
  }
  const cool = model.rampColor(0);
  const warm = model.rampColor(1);
  assert.ok(warm.r > cool.r, "warm end has more red");
  assert.ok(warm.b < cool.b, "cool end has more blue");
  assert.equal(model.complexityT(5, 0, 10), 0.5);
  assert.equal(model.complexityT(3, 3, 3), 0);
});

test("node layout is deterministic, finite and keeps models at the center", () => {
  const first = model.layoutNodes(profile.subpackages);
  const second = model.layoutNodes(structuredClone(profile.subpackages));
  assert.deepEqual(first, second);
  assert.equal(first.length, profile.subpackages.length);
  const center = first.find((node) => node.name === "models");
  assert.deepEqual([center.x, center.y, center.z], [0, 0, 0]);
  for (const node of first) {
    for (const value of [node.x, node.y, node.z, node.radius, node.t]) assert.ok(Number.isFinite(value), node.name);
    assert.ok(node.t >= 0 && node.t <= 1);
    assert.ok(node.radius > 0);
  }
  const largest = first.reduce((a, b) => (a.radius > b.radius ? a : b));
  assert.equal(largest.name, "models");
  const names = new Set(first.map((node) => node.name));
  assert.equal(names.size, first.length);
  // no two non-central nodes overlap
  const outer = first.filter((node) => node.name !== "models");
  for (let i = 0; i < outer.length; i += 1) {
    for (let j = i + 1; j < outer.length; j += 1) {
      const d = Math.hypot(outer[i].x - outer[j].x, outer[i].y - outer[j].y, outer[i].z - outer[j].z);
      assert.ok(d > outer[i].radius + outer[j].radius, `${outer[i].name}/${outer[j].name}`);
    }
  }
});

test("model halo has one point per model directory and is reproducible", () => {
  const count = profile.totals.model_directories;
  const halo = model.layoutHalo(count);
  assert.equal(halo.length, count);
  assert.deepEqual(halo, model.layoutHalo(count));
  for (const point of halo) {
    assert.equal(point.length, 3);
    assert.ok(point.every(Number.isFinite));
  }
  const picks = model.pickLargestIndices(count, profile.largest_models.length);
  assert.equal(picks.length, 10);
  assert.equal(new Set(picks).size, 10);
  assert.ok(picks.every((index) => index >= 0 && index < count));
});

test("edges carry log-scaled weight, curved controls and the import direction", () => {
  const nodes = model.layoutNodes(profile.subpackages);
  const edges = model.buildEdges(profile.import_edges, nodes);
  assert.equal(edges.length, profile.import_edges.length);
  const heaviest = edges.reduce((a, b) => (a.count > b.count ? a : b));
  assert.equal(heaviest.weight, 1);
  assert.equal(heaviest.source, "models");
  assert.equal(heaviest.target, "(top-level)");
  const lightest = edges.reduce((a, b) => (a.count < b.count ? a : b));
  assert.ok(lightest.weight > 0 && lightest.weight < 0.2);
  const toGeneration = edges.find((edge) => edge.source === "models" && edge.target === "generation");
  assert.equal(toGeneration.count, 370);
  const a = [0, 0, 0];
  const b = [2, 4, 6];
  assert.deepEqual(model.quadBezier(a, [1, 1, 1], b, 0), a);
  assert.deepEqual(model.quadBezier(a, [1, 1, 1], b, 1), b);
  for (const edge of edges) assert.ok(edge.control.every(Number.isFinite));
  assert.deepEqual(model.buildEdges([{ source: "x", target: "models", count: 3 }], nodes), []);
});

test("composition shares and histogram come from the profile totals", () => {
  const shares = model.compositionShares(profile.subpackages, profile.totals);
  assert.equal(shares[0].name, "models");
  assert.ok(shares[0].fileShare > 0.89 && shares[0].fileShare < 0.9);
  const fileTotal = shares.reduce((sum, row) => sum + row.fileShare, 0);
  assert.ok(Math.abs(fileTotal - 1) < 1e-9);
  const lineTotal = shares.reduce((sum, row) => sum + row.lineShare, 0);
  assert.ok(Math.abs(lineTotal - 1) < 1e-9);
  const bars = model.histogramBars(profile.complexity.histogram);
  assert.equal(bars.length, 5);
  assert.equal(Math.max(...bars.map((bar) => bar.relative)), 1);
  assert.equal(bars[0].bucket, "1-5");
  const total = bars.reduce((sum, bar) => sum + bar.functions, 0);
  assert.equal(total, profile.totals.functions);
  assert.ok(Math.abs(bars.reduce((sum, bar) => sum + bar.share, 0) - 1) < 1e-9);
});

test("subpackage tooltip rows format real values only", () => {
  const rows = model.tooltipRows(profile.subpackages.find((item) => item.name === "generation"));
  const text = flatten(rows);
  for (const needle of ["25", "19.912", "121", "633", "4,07", "72"]) assert.ok(text.includes(needle), needle);
  assert.equal(model.displayName("(top-level)"), "(nivel superior)");
  assert.equal(model.displayName("generation"), "generation");
});

test("navigation reducer steps through beats, then chapters, within bounds", () => {
  const beats = [1, 2, 1, 3];
  let state = { chapter: 0, beat: 0 };
  state = model.navigate(state, { type: "next" }, beats);
  assert.deepEqual(state, { chapter: 1, beat: 0 });
  state = model.navigate(state, { type: "next" }, beats);
  assert.deepEqual(state, { chapter: 1, beat: 1 });
  state = model.navigate(state, { type: "next" }, beats);
  assert.deepEqual(state, { chapter: 2, beat: 0 });
  state = model.navigate(state, { type: "prev" }, beats);
  assert.deepEqual(state, { chapter: 1, beat: 1 }, "going back lands on the last beat of the previous chapter");
  state = model.navigate(state, { type: "prev" }, beats);
  assert.deepEqual(state, { chapter: 1, beat: 0 });
  state = model.navigate(state, { type: "goto", chapter: 3 }, beats);
  assert.deepEqual(state, { chapter: 3, beat: 0 });
  state = model.navigate({ chapter: 3, beat: 2 }, { type: "next" }, beats);
  assert.deepEqual(state, { chapter: 3, beat: 2 }, "next is a no-op at the very end");
  assert.deepEqual(model.navigate({ chapter: 0, beat: 0 }, { type: "prev" }, beats), { chapter: 0, beat: 0 });
  assert.deepEqual(model.navigate(state, { type: "home" }, beats), { chapter: 0, beat: 0 });
  assert.deepEqual(model.navigate({ chapter: 0, beat: 0 }, { type: "end" }, beats), { chapter: 3, beat: 2 });
  assert.deepEqual(model.navigate(state, { type: "goto", chapter: 99 }, beats), { chapter: 3, beat: 0 });
  assert.deepEqual(model.navigate(state, { type: "goto", chapter: -4 }, beats), { chapter: 0, beat: 0 });
  assert.deepEqual(model.navigate(state, { type: "unknown" }, beats), state);
  assert.deepEqual(model.navigate({ chapter: 1, beat: 9 }, { type: "next" }, beats), { chapter: 2, beat: 0 });
});

test("hash routing round-trips chapter ids and resolves legacy anchors", () => {
  const chapters = model.CHAPTERS;
  assert.ok(chapters.length >= 6);
  assert.equal(new Set(chapters.map((chapter) => chapter.id)).size, chapters.length);
  assert.equal(chapters[0].id, "portada");
  assert.equal(chapters[0].id, "portada");
  assert.ok(chapters.findIndex((c) => c.id === "agentlab") < chapters.findIndex((c) => c.id === "repositorio"),
    "the local-model chapters now come before the repository chapter");
  assert.ok(chapters.findIndex((c) => c.id === "repositorio") < chapters.findIndex((c) => c.id === "impacto"));
  assert.ok(chapters.findIndex((c) => c.id === "impacto") < chapters.findIndex((c) => c.id === "metodo"));
  for (const [index, chapter] of chapters.entries()) {
    assert.deepEqual(model.parseHash(model.hashFor(chapter.id), chapters), { chapter: index, beat: 0 });
    assert.deepEqual(model.parseHash(model.hashFor(chapter.id, 2), chapters), { chapter: index, beat: 2 });
  }
  assert.equal(model.hashFor("repositorio"), "#cap-repositorio");
  assert.equal(model.hashFor("repositorio", 1), "#cap-repositorio.1");
  assert.equal(model.parseHash("#repositorio", chapters).chapter, chapters.findIndex((c) => c.id === "repositorio"));
  assert.equal(model.parseHash("#impacto", chapters).chapter, chapters.findIndex((c) => c.id === "impacto"));
  assert.equal(model.parseHash("#inicio", chapters).chapter, 0);
  assert.equal(model.parseHash("#evidencia", chapters).chapter >= 0, true);
  assert.equal(model.parseHash("#artifacts", chapters).chapter >= 0, true);
  assert.equal(model.parseHash("", chapters), null);
  assert.equal(model.parseHash("#nope", chapters), null);
  assert.equal(model.parseHash("#cap-nope", chapters), null);
  assert.equal(model.parseHash("#cap-repositorio.x", chapters).beat, 0);
});

test("the 2D projection is deterministic and keeps depth ordering information", () => {
  const nodes = model.layoutNodes(profile.subpackages);
  const a = nodes.map((node) => model.projectIso(node, 0.6, 0.35));
  const b = nodes.map((node) => model.projectIso(node, 0.6, 0.35));
  assert.deepEqual(a, b);
  for (const point of a) assert.ok(Number.isFinite(point.x) && Number.isFinite(point.y) && Number.isFinite(point.depth));
  const center = a[nodes.findIndex((node) => node.name === "models")];
  assert.deepEqual([center.x, center.y], [0, 0]);
});

test("profile numbers used by the journey match the committed report", () => {
  assert.equal(profile.totals.source_files, 2764);
  assert.equal(profile.focus.generation_mixin.direct_subclasses_in_src, 408);
  assert.equal(report.repository.tag, profile.repository.tag);
  assert.equal(report.repository.revision, profile.repository.revision);
});

// ---------------------------------------------------------------- PJ-004: playback model

const STEP_IDS = ["identidad", "ast", "ubicaciones", "medicion", "estados"];
const PUDU_IDS = ["maquina", "estimar", "medir", "variacion", "contraste", "puntaje", "elegir", "lanzamiento", "agentlab", "trabajador"];
// With the smoke evidence two more chapters exist: gemma after lanzamiento and hibrido after trabajador.
const PUDU_IDS_WITH_SMOKE = PUDU_IDS.flatMap((id) => (id === "lanzamiento" ? [id, "gemma"] : id === "trabajador" ? [id, "hibrido"] : [id]));

test("the journey has the step chapters between the method and the live model", () => {
  const ids = model.CHAPTERS.map((chapter) => chapter.id);
  assert.deepEqual(ids, ["portada", ...PUDU_IDS_WITH_SMOKE, "repositorio", "impacto", "metodo", ...STEP_IDS, "demostracion", "casa", "cierre"]);
  assert.equal(model.parseHash("#evidencia", model.CHAPTERS).chapter, ids.indexOf("estados"));
  assert.equal(model.parseHash("#artifacts", model.CHAPTERS).chapter, ids.indexOf("cierre"));
});

test("dedent removes the common indentation and keeps relative structure", () => {
  assert.equal(model.dedent("    a\n      b\n\n    c\n"), "a\n  b\n\nc");
  assert.equal(model.dedent("x\n  y"), "x\n  y");
  assert.equal(model.dedent(""), "");
  assert.equal(model.dedent("\t\ta\n\t\t\tb"), "a\n\tb");
});

test("python tokenizer classifies keywords, definitions, strings, comments and numbers", () => {
  const lines = model.highlightPython('def scan(path, limit=600):  # bounded\n    return "a\\"b" if limit else None');
  assert.equal(lines.length, 2);
  const flat = (line) => line.map((token) => `${token.type}:${token.text}`);
  assert.ok(flat(lines[0]).includes("keyword:def"));
  assert.ok(flat(lines[0]).includes("def:scan"));
  assert.ok(flat(lines[0]).includes("number:600"));
  assert.ok(flat(lines[0]).includes("comment:# bounded"));
  assert.ok(flat(lines[1]).includes("keyword:return"));
  assert.ok(flat(lines[1]).includes('string:"a\\"b"'));
  assert.ok(flat(lines[1]).includes("keyword:if"));
  assert.ok(flat(lines[1]).includes("const:None"));
  for (const line of lines) assert.equal(line.map((token) => token.text).join("").length > 0, true);
  const triple = model.highlightPython('x = """a\nb # not a comment\nc""" + 1');
  assert.equal(triple[1].length, 1);
  assert.equal(triple[1][0].type, "string");
  assert.ok(triple[2].some((token) => token.type === "number" && token.text === "1"));
  const prefixed = model.highlightPython('f"{x}" + rb"y" + class_name');
  assert.equal(prefixed[0][0].type, "string");
  assert.equal(prefixed[0][0].text, 'f"{x}"');
  assert.ok(prefixed[0].some((token) => token.type === "string" && token.text === 'rb"y"'));
  assert.ok(prefixed[0].every((token) => token.text !== "class" || token.type === "keyword"));
  const roundTrip = "class A(B):\n    x = [1, 2.5, 0x1F]  # c";
  assert.equal(model.highlightPython(roundTrip).map((line) => line.map((token) => token.text).join("")).join("\n"), roundTrip);
});

test("matchLines finds the highlighted lines by substring", () => {
  const lines = ["a = 1", "b = ast.parse(x)", "except SyntaxError:", "return None"];
  assert.deepEqual(model.matchLines(lines, ["ast.parse", "except"]), [1, 2]);
  assert.deepEqual(model.matchLines(lines, []), []);
  assert.deepEqual(model.matchLines(lines, ["missing"]), []);
});

const collectText = (transcript) => [
  transcript.title, transcript.concept.title, transcript.concept.text,
  ...transcript.beats.flatMap((beat) => [beat.note, ...beat.lines.map((line) => line.text)]),
].join("\n");

const numberTokens = (text) => (text.match(/\d[\d.,]*/g) || []).map((token) => token.replace(/[.,]+$/, "").replace(/[.,]/g, ""));

test("transcripts are built from the report and profile and are labeled as recorded playback", () => {
  const transcripts = model.buildTranscripts(report, profile);
  assert.deepEqual(Object.keys(transcripts), STEP_IDS);
  assert.match(model.DISCLAIMER, /no se ejecuta en vivo/);
  assert.equal(model.DISCLAIMER, "Reproducción de una corrida registrada — no se ejecuta en vivo");
  const allowed = new Set([...numberTokens(JSON.stringify(report)), ...numberTokens(JSON.stringify(profile)), "0"]);
  for (const id of STEP_IDS) {
    const transcript = transcripts[id];
    assert.equal(transcript.id, id);
    assert.equal(transcript.disclaimer, model.DISCLAIMER);
    assert.ok(transcript.beats.length >= 4, id);
    assert.ok(transcript.snippets.length >= 1);
    for (const beat of transcript.beats) {
      assert.ok(Array.isArray(beat.lines));
      assert.ok(typeof beat.note === "string" && beat.note.length > 10);
      assert.ok(Array.isArray(beat.find));
      if (beat.snippet) assert.ok(transcript.snippets.includes(beat.snippet), `${id}:${beat.snippet}`);
      for (const line of beat.lines) assert.ok(["out", "ok", "warn", "dim", "stage"].includes(line.kind));
    }
    for (const token of numberTokens(collectText(transcript))) {
      assert.ok(allowed.has(token), `${id}: number ${token} is not backed by the report or the profile`);
    }
  }
});

test("identity, locations and measurement transcripts carry the recorded values", () => {
  const transcripts = model.buildTranscripts(report, profile);
  const identity = collectText(transcripts.identidad) + JSON.stringify(transcripts.identidad.beats.map((beat) => beat.command));
  assert.ok(identity.includes(report.repository.revision));
  assert.ok(identity.includes(report.repository.tag));
  assert.ok(identity.includes("rev-parse --show-toplevel"));
  assert.ok(identity.includes("status --porcelain"));
  assert.ok(identity.includes("VERIFIED"));
  const locations = collectText(transcripts.ubicaciones);
  assert.ok(locations.includes("src/transformers/generation/utils.py:495"));
  assert.ok(locations.includes("src/transformers/pipelines/text_generation.py:394"));
  assert.ok(locations.includes(String(profile.focus.generation_mixin.direct_subclasses_in_src)));
  const inheritance = report.claims.find((claim) => claim.id === "inheritance").sources;
  for (const source of inheritance) assert.ok(locations.includes(source.path), source.path);
  const measurement = transcripts.medicion;
  const text = collectText(measurement);
  for (const needle of ["3.682", "816.502", "99,55", "13", "bytes, no tokens", "equivalencia semántica"]) {
    assert.ok(text.includes(needle), needle);
  }
  const bytes = measurement.beats.find((beat) => beat.visual?.type === "bytes");
  assert.deepEqual(
    [bytes.visual.metadata, bytes.visual.source, bytes.visual.files, bytes.visual.percent],
    [report.context_reduction.evidence_metadata_bytes, report.context_reduction.cited_source_file_bytes,
      report.context_reduction.cited_source_files, report.context_reduction.byte_reduction_percent],
  );
});

test("the stage transcript keeps NOT_RUN visible and reuses the stage labels", () => {
  const states = model.buildTranscripts(report, profile).estados;
  const text = collectText(states);
  for (const stage of report.stages) assert.ok(text.includes(stage.name), stage.name);
  assert.ok(text.includes("NOT_RUN"));
  const pipeline = states.beats.filter((beat) => beat.visual?.type === "stages");
  assert.ok(pipeline.length >= 5);
  const last = pipeline[pipeline.length - 1].visual;
  assert.deepEqual(last.stages.map((stage) => stage.name), report.stages.map((stage) => stage.name));
  const notRun = last.stages.filter((stage) => stage.status === "NOT_RUN");
  assert.deepEqual(notRun.map((stage) => stage.name), ["RUNTIME_TESTS", "MODEL_ANALYSIS"]);
  for (const stage of notRun) {
    assert.equal(stage.className, "stage-not-run");
    assert.equal(stage.label, "No ejecutada");
  }
  assert.equal(pipeline[0].visual.revealed, 1);
  assert.equal(last.revealed, report.stages.length);
});

test("transcript beats feed the navigation reducer as beat counts", () => {
  const transcripts = model.buildTranscripts(report, profile);
  const counts = model.CHAPTERS.map((chapter) => transcripts[chapter.id]?.beats.length ?? 1);
  assert.equal(counts.length, model.CHAPTERS.length);
  let state = { chapter: model.CHAPTERS.findIndex((chapter) => chapter.id === "identidad"), beat: 0 };
  for (let step = 0; step < counts[state.chapter] - 1; step += 1) state = model.navigate(state, { type: "next" }, counts);
  assert.equal(state.beat, counts[state.chapter] - 1);
  assert.equal(model.navigate(state, { type: "next" }, counts).chapter, state.chapter + 1);
});

// ---------------------------------------------------------------- PJ-007: local-model chapters

const WORKER_FLOW = JSON.parse(await readFile(new URL("../../../diagrams/local-task-worker-flow.json", EVIDENCE), "utf8"));
const SNIPPET_IDS = ["fit-formula", "llama-bench-invocation", "bench-presets", "score-weights", "measured-origin",
  "intent-router", "rg-search", "code-graph", "gemma-probe-payload", "gemma-tokens-per-second", "redaction-scrub", "cloud-tag-guard"];
const visibleIds = (mode) => model.visibleChapterIndices(mode).map((index) => model.CHAPTERS[index].id);

test("talk-length modes hide optional chapters in 30 min and keep the registry order in 60 min", () => {
  assert.equal(model.DEFAULT_TALK_MODE, "30");
  assert.equal(model.normalizeTalkMode("60"), "60");
  assert.equal(model.normalizeTalkMode(60), "60");
  assert.equal(model.normalizeTalkMode("45"), "30");
  assert.equal(model.normalizeTalkMode(null), "30");
  const optional = model.CHAPTERS.filter((chapter) => chapter.optional).map((chapter) => chapter.id);
  assert.deepEqual(optional, ["variacion", "puntaje", "lanzamiento", "gemma", "trabajador", "hibrido", "demostracion"]);
  assert.equal(visibleIds("60").length, model.CHAPTERS.length);
  assert.equal(visibleIds("30").length, model.CHAPTERS.length - optional.length);
  for (const id of optional) assert.ok(!visibleIds("30").includes(id), id);
  const order = visibleIds("60");
  assert.ok(order.indexOf("variacion") === order.indexOf("medir") + 1);
  assert.ok(order.indexOf("trabajador") === order.indexOf("agentlab") + 1);
  assert.ok(order.indexOf("agentlab") < order.indexOf("repositorio"));
});

test("the talk plan numbers the visible chapters and totals about 30 or 60 minutes", () => {
  for (const [mode, target] of [["30", 30], ["60", 60]]) {
    const plan = model.talkPlan(mode);
    assert.equal(plan.mode, mode);
    assert.equal(plan.total, target, mode);
    assert.equal(plan.items.length, visibleIds(mode).length);
    plan.items.forEach((item, index) => {
      assert.equal(item.number, index + 1);
      assert.ok(item.minutes >= 1, `${item.id} has a time budget`);
    });
    assert.equal(plan.items[plan.items.length - 1].cumulative, target);
    assert.equal(plan.items.reduce((sum, item) => sum + item.minutes, 0), target);
  }
  const sixty = model.talkPlan("60");
  for (const item of sixty.items.filter((entry) => entry.optional)) assert.ok(item.minutes >= 2, item.id);
  assert.equal(model.talkPlan("garbage").mode, "30");
});

test("navigateIn skips chapters that are hidden in the selected mode", () => {
  const counts = model.CHAPTERS.map(() => 2);
  const visible = model.visibleChapterIndices("30");
  const at = (id) => model.CHAPTERS.findIndex((chapter) => chapter.id === id);
  let state = { chapter: at("medir"), beat: 1 };
  state = model.navigateIn(state, { type: "next" }, counts, visible);
  assert.deepEqual(state, { chapter: at("contraste"), beat: 0 }, "variacion is skipped going forward");
  state = model.navigateIn(state, { type: "prev" }, counts, visible);
  assert.deepEqual(state, { chapter: at("medir"), beat: 1 }, "and going back");
  assert.deepEqual(model.navigateIn({ chapter: at("medir"), beat: 0 }, { type: "goto", chapter: at("variacion") }, counts, visible),
    { chapter: at("contraste"), beat: 0 }, "a hidden target resolves to the next visible chapter");
  assert.deepEqual(model.navigateIn({ chapter: 0, beat: 0 }, { type: "nth", position: 3 }, counts, visible),
    { chapter: visible[3], beat: 0 });
  assert.deepEqual(model.navigateIn({ chapter: 0, beat: 0 }, { type: "nth", position: 99 }, counts, visible),
    { chapter: visible[visible.length - 1], beat: 0 });
  assert.deepEqual(model.navigateIn({ chapter: 3, beat: 0 }, { type: "end" }, counts, visible),
    { chapter: model.CHAPTERS.length - 1, beat: 1 });
  assert.deepEqual(model.navigateIn({ chapter: at("variacion"), beat: 0 }, { type: "next" }, counts, visible),
    { chapter: at("contraste"), beat: 1 }, "a hidden current chapter first snaps to the next visible one");
  assert.equal(model.chapterPosition(at("contraste"), visible), visible.indexOf(at("contraste")));
  assert.equal(model.chapterPosition(at("variacion"), visible), visible.indexOf(at("contraste")));
  const everything = model.visibleChapterIndices("60");
  assert.deepEqual(model.navigateIn({ chapter: at("medir"), beat: 1 }, { type: "next" }, counts, everything),
    { chapter: at("variacion"), beat: 0 });
});

test("the unified-memory layout uses the real model sizes and fills the machine memory", () => {
  const volume = model.memoryVolume(snapshot);
  assert.equal(volume.totalGb, snapshot.machine.memoryGb);
  assert.equal(volume.blocks.length, snapshot.models.length);
  let cursor = 0;
  for (const [index, block] of volume.blocks.entries()) {
    const source = snapshot.models[index];
    assert.equal(block.tag, source.tag);
    assert.equal(block.gb, source.size_bytes / 1e9);
    assert.equal(block.x0, cursor);
    cursor += block.gb;
    assert.ok(Math.abs(block.x1 - cursor) < 1e-9);
  }
  assert.ok(Math.abs(volume.usedGb - snapshot.models.reduce((sum, item) => sum + item.size_bytes, 0) / 1e9) < 1e-9);
  assert.ok(Math.abs(volume.usedGb + volume.freeGb - 16) < 1e-9);
  assert.ok(volume.usedGb < volume.totalGb);
});

test("quantization morph multiplies the parameters by the parsed GB-per-billion factors", () => {
  const steps = model.quantMorph(snapshot, "qwen3:8b");
  assert.deepEqual(steps.map((step) => step.quant), ["F16", "Q8_0", "Q4_K_M"]);
  assert.deepEqual(steps.map((step) => step.gb), [16, 8.8, 5.2]);
  assert.deepEqual(steps.map((step) => step.factor), [2.0, 1.1, 0.65]);
  const measured = snapshot.models.find((item) => item.tag === "qwen3:8b");
  assert.equal(steps[2].gb, measured.estimate.required_gb, "Q4_K_M reproduces the estimate that pudu-ai printed");
  assert.deepEqual(steps.map((step) => step.grade), ["D", "B", "S"]);
  assert.ok(steps[0].ratio > steps[1].ratio && steps[1].ratio > steps[2].ratio);
  const tweaked = structuredClone(snapshot);
  tweaked.formulas.fit.quantization_gb_per_billion.Q8_0 = 2;
  assert.equal(model.quantMorph(tweaked, "qwen3:8b")[1].gb, 16, "the factors come from the snapshot, not from constants");
  assert.deepEqual(model.quantMorph(snapshot, "missing:tag"), []);
});

test("grades from the ratio follow the parsed bands, including both boundaries", () => {
  const bands = snapshot.formulas.fit.grade_bands;
  const cases = [[0.1, "S"], [0.35, "S"], [0.36, "A"], [0.5, "A"], [0.7, "B"], [0.9, "C"], [0.91, "D"], [1.15, "D"], [1.16, "F"], [5, "F"]];
  for (const [ratio, grade] of cases) assert.equal(model.gradeFromRatio(ratio, bands), grade, String(ratio));
  for (const entry of snapshot.models) {
    const ratio = entry.estimate.required_gb / snapshot.machine.memoryGb;
    assert.equal(model.gradeFromRatio(ratio, bands), entry.estimate.grade, entry.tag);
  }
});

test("measured grades are reproduced from the snapshot thresholds", () => {
  const dims = Object.fromEntries(snapshot.formulas.score.dimensions.map((item) => [item.dimension, item.thresholds]));
  assert.equal(model.gradeFromThresholds(19.93, dims.speed), "C");
  assert.equal(model.gradeFromThresholds(60, dims.speed), "S");
  assert.equal(model.gradeFromThresholds(-500, dims.memory), "F");
  const total = snapshot.machine.memoryGb;
  for (const run of snapshot.benchmarks) {
    assert.equal(model.gradeFromThresholds(run.tg_tps, dims.speed), run.grades.speed, `${run.model} speed`);
    assert.equal(model.gradeFromThresholds(100 - (run.peak_memory_gb / total) * 100, dims.memory), run.grades.memory, `${run.model} memory`);
    assert.equal(model.gradeFromThresholds(4 - run.peak_swap_gb, dims.swap), run.grades.swap, `${run.model} swap`);
  }
});

test("the score breakdown reproduces the recorded score from weights and grade points", () => {
  for (const run of snapshot.benchmarks) {
    const breakdown = model.scoreBreakdown(snapshot, run);
    assert.equal(breakdown.total, run.score, `${run.model} ${run.tg_tps}`);
    assert.deepEqual(breakdown.rows.filter((row) => row.measured).map((row) => row.dimension), ["speed", "memory", "swap"]);
    assert.deepEqual(breakdown.rows.filter((row) => !row.measured).map((row) => row.dimension), ["energy", "thermal"]);
    assert.equal(breakdown.measuredWeight, 70);
    for (const row of breakdown.rows) assert.equal(row.weight, snapshot.formulas.score.dimensions.find((d) => d.dimension === row.dimension).weight);
  }
  const first = model.scoreBreakdown(snapshot, snapshot.benchmarks[0]);
  assert.equal(first.rows[0].points, 55);
  assert.equal(first.weightedSum, 55 * 35 + 55 * 25 + 40 * 10);
});

test("particle rates grow with the measured generation speed and use the recorded runs", () => {
  assert.equal(model.particleRate(0), 0);
  assert.ok(model.particleRate(20) < model.particleRate(100));
  assert.equal(model.particleRate(40, 0.5), 2 * model.particleRate(20, 0.5));
  const rates = model.streamRates(snapshot);
  const qwen = rates.find((item) => item.tag === "qwen3:8b");
  const gemma = rates.find((item) => item.tag === "gemma3:1b");
  assert.ok(Math.abs(qwen.tg - 19.32) < 0.01, String(qwen.tg));
  assert.ok(Math.abs(gemma.tg - 101.32) < 0.01, String(gemma.tg));
  assert.ok(gemma.rate > qwen.rate);
  assert.ok(Math.abs(gemma.rate / qwen.rate - gemma.tg / qwen.tg) < 0.01);
  assert.equal(rates.find((item) => item.tag === "qwen3.5:4b"), undefined, "an unmeasured model has no stream");
  assert.ok(qwen.pp > 200 && gemma.pp > 2000);
});

test("stream particles are deterministic, bounded and burst only inside the burst window", () => {
  const stream = { id: "s", from: [-5, 0, 0], to: [5, 0, 0], rate: 10, travel: 2 };
  const a = model.streamParticles(stream, 1.3);
  assert.deepEqual(a, model.streamParticles(stream, 1.3));
  assert.equal(a.length, 20);
  for (const p of a) {
    assert.ok(p.t >= 0 && p.t <= 1);
    assert.ok(p.position[0] >= -5 - 1e-9 && p.position[0] <= 5 + 1e-9);
  }
  assert.ok(model.streamParticles({ ...stream, rate: 100 }, 0).length > a.length);
  assert.equal(model.streamParticles({ ...stream, rate: 100000 }, 0).length <= 240, true);
  assert.deepEqual(model.streamParticles({ ...stream, rate: 0 }, 1), []);
  const burst = { ...stream, rate: 30, travel: 0.7, burst: { on: 0.9, period: 3.2 } };
  assert.ok(model.streamParticles(burst, 0.5).length > 0);
  assert.equal(model.streamParticles(burst, 2.4).length, 0, "quiet between bursts");
  assert.ok(model.streamParticles(burst, 3.2 + 0.5).length > 0, "the burst repeats every period");
});

test("estimated and measured series come straight from the snapshot", () => {
  const series = model.estimateVsMeasured(snapshot);
  assert.deepEqual(series.map((row) => row.tag), snapshot.models.map((item) => item.tag));
  const small = series.find((row) => row.tag === "qwen3.5:4b");
  assert.equal(small.measured, null);
  assert.equal(small.estimated.tps, 38.5);
  const qwen = series.find((row) => row.tag === "qwen3:8b");
  assert.equal(qwen.estimated.tps, 19.2);
  assert.equal(qwen.estimated.requiredGb, 5.2);
  assert.ok(Math.abs(qwen.measured.tgMean - 19.32) < 0.01);
  assert.deepEqual([qwen.measured.tgMin, qwen.measured.tgMax], [17.78, 20.25]);
  assert.equal(qwen.measured.peakMemoryMax, 14.34);
  assert.equal(qwen.measured.peakSwapMax, 3.2);
  assert.equal(qwen.measured.peakRssMax, 4.94);
  assert.equal(qwen.measured.score, 53);
  assert.equal(qwen.measured.runs, 3);
  assert.deepEqual(qwen.measured.dates, ["2026-09-07"]);
  assert.equal(series.find((row) => row.tag === "gemma3:1b").measured.score, 81);
});

// ----- TypeScript highlighting

test("typescript tokenizer classifies keywords, strings, templates, comments, numbers and names", () => {
  const code = 'export function estimate(model: Model, quant = "Q4_K_M"): number {\n  // bounded\n  const x = `a ${1}`; /* b */ return 60_000 + 0.65;\n}';
  const lines = model.highlightTypeScript(code);
  assert.equal(lines.length, 4);
  const flat = (line) => line.map((token) => `${token.type}:${token.text}`);
  assert.ok(flat(lines[0]).includes("keyword:export"));
  assert.ok(flat(lines[0]).includes("keyword:function"));
  assert.ok(flat(lines[0]).includes("def:estimate"));
  assert.ok(flat(lines[0]).includes('string:"Q4_K_M"'));
  assert.ok(flat(lines[0]).includes("builtin:number"));
  assert.ok(flat(lines[1]).includes("comment:// bounded"));
  assert.ok(flat(lines[2]).includes("keyword:const"));
  assert.ok(flat(lines[2]).includes("string:`a ${1}`"));
  assert.ok(flat(lines[2]).includes("comment:/* b */"));
  assert.ok(flat(lines[2]).includes("keyword:return"));
  assert.ok(flat(lines[2]).includes("number:60_000"));
  assert.ok(flat(lines[2]).includes("number:0.65"));
  const joined = lines.map((line) => line.map((token) => token.text).join("")).join("\n");
  assert.equal(joined, code, "tokens always round-trip to the source");
  const block = model.highlightTypeScript("a /* x\n y */ b\n`t\nu` c");
  assert.equal(block[1][0].type, "comment");
  assert.ok(block[1].some((token) => token.type === "plain" && token.text.includes("b")));
  assert.equal(block[3][0].type, "string");
  const snippetTs = ["const params = model.paramsBillions ?? 8;", "if (ratio <= 0.35) grade = \"S\";", "else if (x) { await y; }", "return new Map<string, number>();"];
  for (const line of snippetTs) {
    const joinedLine = model.highlightTypeScript(line)[0].map((token) => token.text).join("");
    assert.equal(joinedLine, line);
  }
  assert.ok(model.highlightTypeScript("else if (x) { await y; }")[0].some((token) => token.type === "keyword" && token.text === "await"));
  assert.ok(model.highlightTypeScript("return new Map();")[0].some((token) => token.type === "keyword" && token.text === "new"));
});

test("highlightCode dispatches on the snippet language and keeps Python unchanged", () => {
  const py = "def f(x):  # c\n    return None";
  assert.deepEqual(model.highlightCode(py, "python"), model.highlightPython(py));
  assert.deepEqual(model.highlightCode(py), model.highlightPython(py));
  const ts = "const a = 1; // c";
  assert.deepEqual(model.highlightCode(ts, "typescript"), model.highlightTypeScript(ts));
  assert.notDeepEqual(model.highlightCode(ts, "typescript"), model.highlightPython(ts));
});

// ----- scene specs

test("spec state eases toward the next spec and can jump when motion is reduced", () => {
  const box = (w) => ({ id: "b", kind: "block", x: 0, y: 0, z: 0, w, h: 1, d: 1, color: "#fff", opacity: 1, wire: false, label: "" });
  const state = model.createSpecState();
  model.applySpec(state, { camera: { yaw: 0, pitch: 0.3, span: 10, center: [0, 0, 0] }, boxes: [box(16)], streams: [] }, { instant: true });
  assert.equal(model.stepSpec(state, 0.016).boxes[0].w, 16);
  model.applySpec(state, { camera: { yaw: 0, pitch: 0.3, span: 10, center: [0, 0, 0] }, boxes: [box(5.2)], streams: [] });
  let previous = 16;
  let view = null;
  for (let index = 0; index < 20; index += 1) {
    view = model.stepSpec(state, 0.05);
    assert.ok(view.boxes[0].w < previous && view.boxes[0].w >= 5.2);
    previous = view.boxes[0].w;
  }
  assert.equal(view.animating, true);
  for (let index = 0; index < 400; index += 1) view = model.stepSpec(state, 0.05);
  assert.equal(view.boxes[0].w, 5.2);
  assert.equal(view.animating, false);
  model.applySpec(state, { camera: { yaw: 0, pitch: 0.3, span: 10, center: [0, 0, 0] }, boxes: [], streams: [] });
  for (let index = 0; index < 400; index += 1) view = model.stepSpec(state, 0.05);
  assert.deepEqual(view.boxes, [], "a box that left the spec fades out and is removed");
  model.applySpec(state, { camera: { yaw: 0, pitch: 0.3, span: 10, center: [0, 0, 0] }, boxes: [box(3)], streams: [] }, { instant: true });
  assert.equal(model.stepSpec(state, 0).boxes[0].w, 3);
});

test("shadeColor darkens and lightens hex colors and ignores anything else", () => {
  assert.equal(model.shadeColor("#808080", 0), "#808080");
  assert.equal(model.shadeColor("#808080", -1), "#000000");
  assert.equal(model.shadeColor("#808080", 1), "#ffffff");
  assert.equal(model.shadeColor("#ff0000", -0.5), "#800000");
  assert.equal(model.shadeColor("red", 0.5), "red");
});

test("every scene spec carries a legend for the SVG and 3D views", () => {
  const specs = model.buildSceneSpecs(snapshot);
  for (const [kind, list] of Object.entries(specs)) {
    for (const [step, spec] of list.entries()) {
      assert.ok(Array.isArray(spec.legend) && spec.legend.length >= 2, `${kind}:${step}`);
      for (const item of spec.legend) assert.ok(/^#[0-9a-f]{6}$/i.test(item.color) && item.label.length > 2);
    }
  }
});

test("camera distance grows with the span and shrinks on wider viewports", () => {
  assert.ok(model.cameraDistance(20, 1.5, 42) > model.cameraDistance(10, 1.5, 42));
  assert.ok(model.cameraDistance(20, 0.6, 42) > model.cameraDistance(20, 1.8, 42));
  assert.ok(Number.isFinite(model.cameraDistance(20, 0, 42)));
});

// Independent re-implementation of the three.js camera used by SpecScene3D (position orbits the target, lookAt target,
// vertical fov, spec z mirrored into world z) so the framing contract is checked without trusting the fitting code.
function projectWith(camera, fov, width, height) {
  const [cx, cy, cz] = camera.center;
  const target = [cx, cy, -cz];
  const cosP = Math.cos(camera.pitch);
  const dir = [Math.sin(camera.yaw) * cosP, Math.sin(camera.pitch), Math.cos(camera.yaw) * cosP];
  const position = target.map((value, i) => value + dir[i] * camera.distance);
  const forward = dir.map((value) => -value);
  const rightRaw = [-forward[2], 0, forward[0]];
  const rightLen = Math.hypot(...rightRaw);
  const right = rightRaw.map((value) => value / rightLen);
  const up = [
    right[1] * forward[2] - right[2] * forward[1],
    right[2] * forward[0] - right[0] * forward[2],
    right[0] * forward[1] - right[1] * forward[0],
  ];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const tanV = Math.tan((fov * Math.PI) / 360);
  const tanH = tanV * (width / height);
  return (point) => {
    const rel = point.map((value, i) => value - position[i]);
    const depth = dot(rel, forward);
    return { depth, x: (dot(rel, right) / (depth * tanH) * 0.5 + 0.5) * width, y: (-dot(rel, up) / (depth * tanV) * 0.5 + 0.5) * height };
  };
}

const FRAME_VIEWPORTS = [
  { name: "1920x1080", width: 1534, height: 462, charPx: 8.4, linePx: 20 },
  { name: "1366x768", width: 1244, height: 328, charPx: 8.4, linePx: 20 },
  { name: "390x844", width: 345, height: 361, charPx: 5.9, linePx: 14 },
];

function assertScenesFramed(specs) {
  const fov = 30;
  for (const viewport of FRAME_VIEWPORTS) {
    for (const [kind, list] of Object.entries(specs)) {
      for (const [step, spec] of list.entries()) {
        const where = `${kind}:${step}@${viewport.name}`;
        const camera = model.fitCamera(spec, { ...viewport, fov });
        assert.ok(Number.isFinite(camera.distance) && camera.distance > 0, `${where} distance`);
        assert.equal(camera.center.length, 3);
        const project = projectWith(camera, fov, viewport.width, viewport.height);
        let [minX, maxX, minY, maxY] = [Infinity, -Infinity, Infinity, -Infinity];
        const take = (x, y) => { minX = Math.min(minX, x); maxX = Math.max(maxX, x); minY = Math.min(minY, y); maxY = Math.max(maxY, y); };
        for (const box of spec.boxes) {
          if (box.opacity <= 0.05) continue;
          for (const dx of [-1, 1]) for (const dy of [-1, 1]) for (const dz of [-1, 1]) {
            const point = project([box.x + (dx * box.w) / 2, box.y + (dy * box.h) / 2, -(box.z + (dz * box.d) / 2)]);
            assert.ok(point.depth > 0.1, `${where}:${box.id} in front of the camera`);
            take(point.x, point.y);
          }
          if (box.label) {
            const anchor = model.labelAnchor(box);
            const point = project([anchor.point[0], anchor.point[1], -anchor.point[2]]);
            const textWidth = box.label.length * viewport.charPx;
            const [left, right] = anchor.align === "end" ? [point.x - textWidth, point.x]
              : anchor.align === "start" ? [point.x + 6, point.x + 6 + textWidth] : [point.x - textWidth / 2, point.x + textWidth / 2];
            take(left, point.y - 6 - viewport.linePx);
            take(right, point.y - 6);
          }
        }
        assert.ok(minX >= 8 && maxX <= viewport.width - 8, `${where} horizontal ${minX.toFixed(0)}..${maxX.toFixed(0)} of ${viewport.width}`);
        assert.ok(minY >= 8 && maxY <= viewport.height - 8, `${where} vertical ${minY.toFixed(0)}..${maxY.toFixed(0)} of ${viewport.height}`);
        const fillX = (maxX - minX) / viewport.width;
        const fillY = (maxY - minY) / viewport.height;
        assert.ok(Math.max(fillX, fillY) >= 0.6, `${where} is not zoomed out needlessly (fill ${fillX.toFixed(2)}/${fillY.toFixed(2)})`);
      }
    }
  }
}

test("fitCamera frames every box and label of every scene beat inside the canvas at the three target viewports", () => {
  assertScenesFramed(model.buildSceneSpecs(snapshot));
});

test("fitCamera keeps the authored angles, pulls back for narrower canvases and survives an empty scene", () => {
  const spec = model.buildSceneSpecs(snapshot).compare[1];
  const wide = model.fitCamera(spec, { width: 1534, height: 462, charPx: 8.4, linePx: 20 });
  const narrow = model.fitCamera(spec, { width: 345, height: 361, charPx: 5.9, linePx: 14 });
  assert.equal(wide.yaw, spec.camera.yaw);
  assert.equal(wide.pitch, spec.camera.pitch);
  assert.ok(narrow.distance > wide.distance * 0.5 && Number.isFinite(narrow.distance));
  const empty = model.fitCamera({ camera: spec.camera, boxes: [] }, { width: 800, height: 400 });
  assert.ok(Number.isFinite(empty.distance) && empty.distance > 0);
  assert.deepEqual(empty.center, spec.camera.center);
  const ghost = model.fitCamera({ camera: spec.camera, boxes: spec.boxes.map((box) => ({ ...box, opacity: 0 })) }, { width: 800, height: 400 });
  assert.ok(Number.isFinite(ghost.distance));
});

test("stepSpec tweens an explicit camera distance together with the rest of the camera", () => {
  const state = model.createSpecState();
  const spec = (distance) => ({ camera: { yaw: 0, pitch: 0.3, span: 10, center: [0, 0, 0], distance }, boxes: [], streams: [] });
  model.applySpec(state, spec(20), { instant: true });
  model.applySpec(state, spec(40));
  const mid = model.stepSpec(state, 0.1).camera.distance;
  assert.ok(mid > 20 && mid < 40);
  assert.equal(model.stepSpec(state, 100).camera.distance, 40);
});

test("scene specs encode real sizes, the morph, the ratio overlay and the swap overflow", () => {
  const specs = model.buildSceneSpecs(snapshot);
  assert.deepEqual(Object.keys(specs), ["memory", "stream", "compare"]);
  assert.equal(specs.memory.length, 5);
  assert.equal(specs.stream.length, 3);
  assert.equal(specs.compare.length, 2);
  for (const [kind, list] of Object.entries(specs)) {
    for (const [step, spec] of list.entries()) {
      const ids = spec.boxes.map((item) => item.id);
      assert.equal(new Set(ids).size, ids.length, `${kind}:${step} has unique ids`);
      assert.ok(spec.camera.span > 0 && spec.camera.center.length === 3);
      assert.ok(typeof spec.caption === "string" && spec.caption.length > 5, `${kind}:${step} caption`);
      for (const item of spec.boxes) for (const key of ["x", "y", "z", "w", "h", "d", "opacity"]) assert.ok(Number.isFinite(item[key]), `${kind}:${step}:${item.id}.${key}`);
    }
  }
  const inventory = specs.memory[0];
  const volume = inventory.boxes.find((item) => item.id === "volume");
  assert.equal(volume.w, 16);
  for (const entry of snapshot.models) assert.equal(inventory.boxes.find((item) => item.id === `block:${entry.tag}`).w, entry.size_bytes / 1e9);
  assert.deepEqual([1, 2, 3].map((step) => specs.memory[step].boxes.find((item) => item.id === "block:qwen3:8b").w), [16, 8.8, 5.2]);
  assert.ok(specs.memory[1].boxes.find((item) => item.id === "block:gemma3:1b").opacity < 0.3, "others are dimmed during the morph");
  const overlay = specs.memory[4].boxes.filter((item) => item.id.startsWith("est:"));
  assert.deepEqual(overlay.map((item) => item.w), snapshot.models.map((item) => item.estimate.required_gb));
  assert.ok(overlay.every((item) => item.wire));
  const lanes = specs.stream[2].streams;
  assert.equal(lanes.length, 2);
  const rates = model.streamRates(snapshot);
  const laneRate = (tag) => lanes.find((item) => item.id === `tg:${tag}`).rate;
  assert.equal(laneRate("qwen3:8b"), model.particleRate(rates.find((item) => item.tag === "qwen3:8b").tg));
  assert.ok(laneRate("gemma3:1b") > laneRate("qwen3:8b"));
  assert.equal(specs.stream[1].streams.length, 1);
  assert.ok(specs.stream[0].streams[0].burst, "prompt processing is drawn as a burst");
  const memoryRows = specs.compare[1].boxes;
  const swap = memoryRows.find((item) => item.id === "swap:qwen3:8b");
  assert.ok(swap && swap.x - swap.w / 2 >= 8 - 1e-9, "swap is drawn outside the 16 GB volume");
  assert.equal(swap.w, 3.2);
  assert.equal(memoryRows.find((item) => item.id === "sys:qwen3:8b").w, 14.34);
  assert.equal(memoryRows.find((item) => item.id === "swap:qwen3.5:4b"), undefined);
  assert.ok(memoryRows.find((item) => item.id === "none:qwen3.5:4b").label.includes("sin medición"));
  const bars = specs.compare[0].boxes;
  const gap = bars.find((item) => item.id === "meas:qwen3.5:4b");
  assert.ok(gap.wire && /sin medición/.test(gap.label));
  assert.ok(bars.find((item) => item.id === "meas:gemma3:1b").h > bars.find((item) => item.id === "meas:qwen3:8b").h * 4);
});

test("the fixture graph used by the Agent Lab chapter agrees with the recorded counts", () => {
  const graph = model.FIXTURE_GRAPH;
  assert.equal(graph.nodes.length, snapshot.agent_lab.graph.node_count);
  assert.equal(graph.edges.length, snapshot.agent_lab.graph.edge_count);
  for (const kind of ["calls", "definitions"]) {
    assert.equal(graph.edges.filter((edge) => edge.type === kind).length, snapshot.agent_lab.graph.edge_kinds[kind]);
  }
  const callers = graph.edges.filter((edge) => edge.type === "calls" && edge.target === "validate_user").map((edge) => edge.source).sort();
  assert.deepEqual(callers, snapshot.agent_lab.graph.calls_into_validate_user.map((item) => item.from).sort());
  const ids = new Set(graph.nodes.map((node) => node.id));
  for (const edge of graph.edges) assert.ok(ids.has(edge.source) && ids.has(edge.target));
  for (const node of graph.nodes) assert.ok(Number.isFinite(node.x) && Number.isFinite(node.y));
});

// ----- transcripts for the pudu-ai chapters

const leaves = (node) => (node && typeof node === "object" ? Object.values(node).flatMap(leaves) : [String(node)]);
const allText = (transcript) => [
  transcript.title, transcript.concept.title, transcript.concept.text,
  ...transcript.beats.flatMap((item) => [item.note, item.command || "", ...item.lines.map((line) => line.text),
    ...(item.visual ? [leaves(item.visual).join(" ")] : [])]),
].join("\n");
// A displayed number is backed when it is a rounding (at its own precision) of a value in the data.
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
const dataValues = [
  ...numbersIn(snapshot), ...numbersIn(profile), ...numbersIn(report), ...numbersIn(WORKER_FLOW.cards), ...numbersIn(WORKER_FLOW.nodes),
  0, 1, 2, 3,
];
const totalBytes = snapshot.models.reduce((sum, item) => sum + item.size_bytes, 0) / 1e9;
const derivedValues = [
  ...snapshot.models.map((item) => item.size_bytes / 1e9), totalBytes, 16 - totalBytes,
  8 * 2.0, 8 * 1.1, 8 * 0.65, 8, 16 / 16, 8.8 / 16, 5.2 / 16, ...snapshot.models.map((item) => item.estimate.required_gb / 16),
  19.32, 101.32, 225.71, 2052.73, 52.857, 80.714, 12.8, 2.8,
  55 * 35, 55 * 25, 40 * 10, 55 * 35 + 55 * 25 + 40 * 10, 100 * 35, 70 * 25, 100 * 35 + 70 * 25 + 40 * 10, 35 + 25 + 10,
  ...snapshot.benchmarks.map((run) => run.peak_memory_gb / 16 * 100),
];
const allowedValues = [...dataValues, ...derivedValues];
const isBacked = ({ value, decimals }) => allowedValues.some((known) => Math.abs(known - value) <= 0.5 * 10 ** -decimals + 1e-9);

test("the pudu-ai transcripts cover the new chapters and are labeled as recorded", () => {
  const transcripts = model.buildPuduTranscripts(snapshot, profile);
  assert.deepEqual(Object.keys(transcripts), PUDU_IDS);
  for (const id of PUDU_IDS) {
    const transcript = transcripts[id];
    assert.equal(transcript.id, id);
    assert.equal(transcript.disclaimer, model.DISCLAIMER);
    assert.ok(transcript.beats.length >= 3, id);
    assert.ok(transcript.concept.title && transcript.concept.text.length > 30, id);
    for (const snippet of transcript.snippets) assert.ok(SNIPPET_IDS.includes(snippet), `${id}:${snippet}`);
    for (const item of transcript.beats) {
      assert.ok(typeof item.note === "string" && item.note.length > 10, id);
      assert.ok(Array.isArray(item.find) && Array.isArray(item.lines));
      assert.ok(["terminal", "scene"].includes(item.view), `${id} view`);
      if (item.snippet) assert.ok(transcript.snippets.includes(item.snippet), `${id}:${item.snippet}`);
      for (const line of item.lines) assert.ok(["out", "ok", "warn", "dim"].includes(line.kind), `${id} line kind`);
      if (item.view === "scene") {
        assert.ok(item.scene && model.buildSceneSpecs(snapshot)[item.scene.kind]?.[item.scene.step], `${id} scene reference`);
        assert.equal(item.command, null, "scene beats never fake a terminal");
      }
    }
  }
  assert.equal(transcripts.maquina.beats.filter((item) => item.view === "scene").length, 5);
  assert.deepEqual(transcripts.maquina.beats.filter((item) => item.scene).map((item) => item.scene.kind), Array(5).fill("memory"));
  assert.ok(transcripts.medir.beats.some((item) => item.scene?.kind === "stream"));
  assert.ok(transcripts.contraste.beats.some((item) => item.scene?.kind === "compare"));
});

test("every number in the pudu-ai transcripts is backed by the snapshot, the profile or a derived value", () => {
  const transcripts = model.buildPuduTranscripts(snapshot, profile);
  for (const id of PUDU_IDS) {
    for (const item of tokensOf(allText(transcripts[id]))) {
      assert.ok(isBacked(item), `${id}: number ${item.value} is not backed by the data`);
    }
  }
});

test("the transcripts keep estimates and measurements apart, with dates and honest gaps", () => {
  const transcripts = model.buildPuduTranscripts(snapshot, profile);
  const text = Object.fromEntries(PUDU_IDS.map((id) => [id, allText(transcripts[id])]));
  assert.match(text.estimar, /source: estimated/);
  assert.match(text.estimar, /estimado/);
  assert.match(text.medir, /medido el 2026-09-07/);
  assert.ok(text.medir.includes("llama-bench"));
  assert.match(text.contraste, /solo estimado \(sin medición\)/);
  assert.ok(text.contraste.includes("qwen3.5:4b"));
  assert.match(text.elegir, /H-CODE-REVIEW/);
  assert.match(text.elegir, /H-CODE-TESTS/);
  assert.match(text.elegir, /estimado/);
  for (const name of snapshot.agents_detected) assert.ok(text.lanzamiento.includes(name), name);
  assert.match(text.lanzamiento, /no se ejecuta/);
  assert.match(text.agentlab, /no disponible en este equipo/);
  assert.ok(text.agentlab.includes(model.formatInt(profile.totals.source_files)), "the bridge names the Transformers file count");
  assert.ok(text.agentlab.includes("ESTIMATED"));
  assert.ok(text.agentlab.includes("auth.py:7") && text.agentlab.includes("auth.py:12"));
  assert.ok(text.maquina.includes("Apple M4") && text.maquina.includes("Metal"));
  for (const tag of snapshot.models.map((item) => item.tag)) assert.ok(text.maquina.includes(tag), tag);
  assert.ok(text.variacion.includes("17,78") && text.variacion.includes("20,25"));
  assert.match(text.puntaje, /53/);
  assert.match(text.puntaje, /81/);
  assert.ok(text.trabajador.includes("127.0.0.1"));
  for (const card of WORKER_FLOW.cards) for (const item of card.items.slice(0, 1)) assert.ok(item.length > 0);
  assert.ok(text.trabajador.includes(WORKER_FLOW.nodes.find((node) => node.id === "context").sublabel.split(" · ")[0].replace("arch.", "archivos")),
    "the worker context limit comes from the documented flow");
});

test("the pudu-ai copy uses usted and never voseo or tú", () => {
  const transcripts = model.buildPuduTranscripts(snapshot, profile);
  const joined = PUDU_IDS.map((id) => allText(transcripts[id])).join("\n").toLowerCase();
  for (const word of ["pulsá", "validá", "mirá", "tenés", "podés", "elegí", "avanzá", "hacé", "seleccioná", "fijate", "tienes", "puedes", "mira "]) {
    assert.ok(!joined.includes(word), word);
  }
});

test("the pudu-ai beats feed the navigation reducer and the talk plan stays consistent", () => {
  const transcripts = { ...model.buildTranscripts(report, profile), ...model.buildPuduTranscripts(snapshot, profile) };
  const counts = model.CHAPTERS.map((chapter) => transcripts[chapter.id]?.beats.length ?? 1);
  const visible = model.visibleChapterIndices("60");
  let state = { chapter: 0, beat: 0 };
  let steps = 0;
  while (steps < 500) {
    const next = model.navigateIn(state, { type: "next" }, counts, visible);
    if (next.chapter === state.chapter && next.beat === state.beat) break;
    state = next;
    steps += 1;
  }
  assert.equal(state.chapter, model.CHAPTERS.length - 1);
  assert.equal(steps, counts.reduce((sum, value) => sum + value, 0) - 1);
});

test("the worker flow chapter data is taken from the documented diagram", () => {
  const flow = model.WORKER_FLOW;
  assert.deepEqual(flow.nodes.map((node) => node.id), WORKER_FLOW.nodes.map((node) => node.id));
  assert.deepEqual(flow.edges.map((edge) => [edge.from, edge.to]), WORKER_FLOW.edges.map((edge) => [edge.from, edge.to]));
  for (const node of flow.nodes) {
    const source = WORKER_FLOW.nodes.find((item) => item.id === node.id);
    assert.equal(node.sublabel, source.sublabel);
    assert.equal(node.tag, source.tag);
  }
  assert.deepEqual(flow.lanes, WORKER_FLOW.lanes.map((lane) => lane.id));
});

test("the oblique projection recedes up and to the right with depth", () => {
  const near = model.projectOblique([2, 1, 0]);
  const far = model.projectOblique([2, 1, 4]);
  assert.deepEqual(near, { x: 2, y: -1 });
  assert.ok(far.x > near.x && far.y < near.y);
  assert.deepEqual(model.projectOblique([2, 1, 4]), far);
});

// ---------------------------------------------------------------- GH-002: the Gemma 4 chapter

const smoke = JSON.parse(await readFile(new URL("gemma4-e4b-smoke.json", EVIDENCE), "utf8"));
const GEMMA_TPS = { text: 18.7, vision: 16.7, tools: 32.0, thinking: 19.1 };

test("the gemma chapter sits after lanzamiento, only in the 60-minute talk, and the budgets still add up", () => {
  const ids = model.CHAPTERS.map((chapter) => chapter.id);
  const at = ids.indexOf("gemma");
  assert.equal(ids[at - 1], "lanzamiento");
  assert.equal(ids[at + 1], "agentlab");
  const chapter = model.CHAPTERS[at];
  assert.deepEqual({ domId: chapter.domId, short: chapter.short, optional: chapter.optional, minutes: chapter.minutes, title: chapter.title },
    { domId: "gemma", short: "Gemma 4", optional: true, minutes: [0, 4], title: "Un modelo local, varios sentidos" });
  assert.equal(chapter.anchors[0], "gemma-title");
  assert.ok(!visibleIds("30").includes("gemma"));
  assert.equal(visibleIds("30").length, 17);
  assert.equal(visibleIds("60").length, 24);
  assert.equal(model.talkPlan("30").total, 30);
  assert.equal(model.talkPlan("60").total, 60);
  assert.equal(model.parseHash("#cap-gemma.2", model.CHAPTERS).chapter, at);
  for (const item of model.talkPlan("60").items) assert.ok(item.minutes >= (item.optional ? 2 : 1), item.id);
});

test("the senses scene is built only from the smoke evidence and keeps the other scenes untouched", () => {
  assert.deepEqual(Object.keys(model.buildSceneSpecs(snapshot)), ["memory", "stream", "compare"]);
  assert.deepEqual(Object.keys(model.buildSceneSpecs(snapshot, { schema: "other" })), ["memory", "stream", "compare"]);
  const specs = model.buildSceneSpecs(snapshot, smoke);
  assert.deepEqual(Object.keys(specs), ["memory", "stream", "compare", "senses", "hybrid"]);
  assert.deepEqual(specs.memory, model.buildSceneSpecs(snapshot).memory);
  assert.equal(specs.senses.length, 3);
  for (const [step, spec] of specs.senses.entries()) {
    const ids = spec.boxes.map((item) => item.id);
    assert.equal(new Set(ids).size, ids.length, `senses:${step} has unique ids`);
    assert.ok(spec.legend.length >= 2 && spec.caption.length > 20);
    for (const item of spec.boxes) for (const key of ["x", "y", "z", "w", "h", "d", "opacity"]) assert.ok(Number.isFinite(item[key]), `senses:${step}:${item.id}.${key}`);
  }
});

test("senses view 0 sizes the weights with parameters times GB per billion and labels them as estimated", () => {
  const view = model.buildSceneSpecs(snapshot, smoke).senses[0];
  const factor = snapshot.formulas.fit.quantization_gb_per_billion[smoke.model.quantization];
  const gb = Math.round(Number.parseFloat(smoke.model.parameter_size) * factor * 100) / 100;
  assert.equal(gb, 4.88);
  assert.equal(view.boxes.find((item) => item.id === "volume").w, snapshot.machine.memoryGb);
  const block = view.boxes.find((item) => item.id === `block:${smoke.model.tag}`);
  assert.equal(block.w, gb);
  assert.ok(block.label.includes("estimado") && block.label.includes("7,5") && block.label.includes("0,65"), block.label);
  assert.ok(Math.abs(block.x - block.w / 2 - -snapshot.machine.memoryGb / 2) < 1e-9, "the block starts at the left edge of the volume");
  assert.ok(view.caption.includes("estimado"));
});

test("senses view 1 draws one stream per probed sense at its measured rate and audio as declared only", () => {
  const view = model.buildSceneSpecs(snapshot, smoke).senses[1];
  assert.deepEqual(view.streams.map((stream) => stream.id), ["text", "vision", "tools", "thinking"].map((name) => `sense:${name}`));
  for (const [name, tps] of Object.entries(GEMMA_TPS)) {
    assert.equal(smoke.probes[name].tokens_per_second, tps, `the fixture still says ${name} ${tps}`);
    assert.equal(view.streams.find((stream) => stream.id === `sense:${name}`).rate, model.particleRate(tps));
    const label = view.boxes.find((item) => item.id === `rate:${name}`).label;
    assert.ok(label.includes(model.formatNum(tps, 1)) && label.includes("t/s"), label);
  }
  assert.ok(view.boxes.find((item) => item.id === "rate:text").label.startsWith("texto"));
  assert.ok(view.boxes.find((item) => item.id === "rate:vision").label.startsWith("imagen"));
  assert.ok(view.boxes.find((item) => item.id === "rate:tools").label.startsWith("tools"));
  assert.ok(view.boxes.find((item) => item.id === "rate:thinking").label.startsWith("thinking"));
  const audio = view.boxes.filter((item) => item.id.includes("audio"));
  assert.ok(audio.length >= 2);
  assert.ok(audio.some((item) => item.label === "audio · declarado, no probado"));
  assert.ok(audio.filter((item) => item.kind !== "tag").every((item) => item.wire), "audio is drawn as an outline, never as a solid");
  assert.ok(!view.streams.some((stream) => stream.id.includes("audio")), "no particles flow for audio");
  assert.ok(smoke.model.capabilities.includes("audio"));
  assert.ok(view.caption.includes("una corrida de humo"));
});

test("senses view 2 compares the declared context window with the installed models and the tokens the run used", () => {
  const view = model.buildSceneSpecs(snapshot, smoke).senses[2];
  const widthOf = (id) => view.boxes.find((item) => item.id === id).w;
  const unit = widthOf(`ctx:${snapshot.models[1].tag}`) / snapshot.models[1].context_length;
  assert.ok(unit > 0);
  assert.ok(Math.abs(widthOf(`ctx:${smoke.model.tag}`) - smoke.model.context_length * unit) < 1e-9);
  for (const entry of snapshot.models) assert.ok(Math.abs(widthOf(`ctx:${entry.tag}`) - entry.context_length * unit) < 1e-9, entry.tag);
  const generated = Object.values(smoke.probes).reduce((sum, probe) => sum + probe.eval_count, 0);
  assert.equal(generated, 902);
  assert.ok(Math.abs(widthOf("used") - generated * unit) < 1e-9, "the used sliver is drawn to scale");
  const text = view.boxes.map((item) => item.label).join(" ") + view.caption;
  assert.ok(text.includes(model.formatInt(smoke.model.context_length)));
  assert.ok(text.includes("declarado") && text.includes("902") && text.includes("0,69"));
  assert.ok(text.includes("no incluye"), "the sliver says that prompt and image tokens are not counted");
});

test("every senses view stays inside the canvas at the three target viewports", () => {
  const { senses } = model.buildSceneSpecs(snapshot, smoke);
  assertScenesFramed({ senses });
});

test("the gemma transcript only exists with the smoke evidence and sits right after lanzamiento", () => {
  assert.ok(!("gemma" in model.buildPuduTranscripts(snapshot, profile)));
  assert.ok(!("gemma" in model.buildPuduTranscripts(snapshot, profile, { schema: "other" })));
  const transcripts = model.buildPuduTranscripts(snapshot, profile, smoke);
  assert.deepEqual(Object.keys(transcripts), PUDU_IDS_WITH_SMOKE);
  const gemma = transcripts.gemma;
  assert.equal(gemma.id, "gemma");
  assert.equal(gemma.disclaimer, model.DISCLAIMER);
  assert.deepEqual(gemma.snippets, ["gemma-probe-payload", "gemma-tokens-per-second"]);
  assert.deepEqual(gemma.beats.slice(0, 3).map((item) => item.scene), [0, 1, 2].map((step) => ({ kind: "senses", step })));
  assert.equal(gemma.beats.length, 8);
  const specs = model.buildSceneSpecs(snapshot, smoke);
  for (const item of gemma.beats) {
    assert.ok(item.note.length > 10);
    assert.ok(["terminal", "scene"].includes(item.view));
    if (item.view === "scene") assert.ok(specs[item.scene.kind][item.scene.step]);
    if (item.snippet) assert.ok(gemma.snippets.includes(item.snippet));
    for (const line of item.lines) assert.ok(["out", "ok", "warn", "dim"].includes(line.kind));
  }
  for (const id of Object.keys(transcripts)) if (id !== "gemma" && id !== "hibrido") assert.deepEqual(transcripts[id], model.buildPuduTranscripts(snapshot, profile)[id]);
});

test("the gemma practical beats show the recorded prompts, answers and numbers from the evidence", () => {
  const gemma = model.buildPuduTranscripts(snapshot, profile, smoke).gemma;
  const [text, vision, tools, thinking, uses] = gemma.beats.slice(3);
  const beatText = (item) => [item.note, item.command || "", ...item.lines.map((line) => line.text), ...(item.visual ? [leaves(item.visual).join(" ")] : [])].join("\n");
  const kinds = (item) => item.lines.map((line) => line.kind);
  // text
  assert.match(text.command, /pudu_agent\.gemma4_smoke/);
  assert.ok(beatText(text).includes(smoke.probes.text.prompt) && beatText(text).includes(smoke.probes.text.answer.slice(0, 60)));
  assert.ok(beatText(text).includes("18,7 t/s") && beatText(text).includes("4,4 s"));
  assert.ok(beatText(text).includes("medido en este equipo · una corrida de humo"));
  assert.equal(text.snippet, "gemma-tokens-per-second");
  // vision: thumbnail data, the description and the explicit callout
  const image = vision.visual;
  assert.equal(image.type, "vision");
  assert.equal(image.src, `/api/presentation/${smoke.image.file}`);
  assert.equal(image.src, "/api/presentation/gemma4-vision-input.png");
  assert.deepEqual([image.width, image.height], [smoke.image.width, smoke.image.height]);
  assert.ok(image.alt.length > 20 && !image.alt.includes("axiomas"));
  assert.ok(beatText(vision).includes(smoke.probes.vision.prompt) && beatText(vision).includes("16,7 t/s") && beatText(vision).includes("12,5 s"));
  assert.ok(beatText(vision).includes("lo que inventó"));
  assert.ok(kinds(vision).includes("warn"));
  assert.match(beatText(vision), /Validez estructural ≠ veracidad/);
  assert.ok(image.slips.length >= 2);
  for (const slip of image.slips) assert.ok(smoke.probes.vision.answer.includes(slip.claim), `the answer still contains ${slip.claim}`);
  assert.ok(image.slips.some((slip) => slip.truth.includes("_validate_fixture")));
  assert.ok(image.slips.some((slip) => slip.truth.includes("fixture identity mismatch")));
  // tools
  const call = smoke.probes.tools.tool_calls[0];
  assert.equal(smoke.probes.tools.answer, "");
  assert.ok(beatText(tools).includes(`"name":"${call.name}"`) && beatText(tools).includes(`"pattern":"${call.arguments.pattern}"`));
  assert.ok(beatText(tools).includes(`rg -n "${call.arguments.pattern}" ${call.arguments.path}`));
  assert.ok(beatText(tools).includes("el modelo propone, el código ejecuta"));
  assert.ok(beatText(tools).includes("no se ejecutó nada"));
  assert.ok(beatText(tools).includes("32 t/s") && beatText(tools).includes("1,6 s"));
  assert.equal(tools.snippet, "gemma-probe-payload");
  // thinking: only the character count, never text; wall time against the text probe
  assert.ok(beatText(thinking).includes("2.326 caracteres"));
  assert.ok(beatText(thinking).includes(smoke.probes.thinking.answer.split("\n")[0].slice(0, 40)));
  assert.ok(beatText(thinking).includes("32,2 s") && beatText(thinking).includes("4,4 s") && beatText(thinking).includes("604") && beatText(thinking).includes("70"));
  assert.ok(beatText(thinking).includes("no se guarda ni se muestra"));
  assert.ok(beatText(thinking).includes("no es una comparación controlada"));
  // practical uses and limits
  assert.equal(uses.visual.type, "cards");
  assert.ok(uses.visual.cards.length >= 5);
  const useText = beatText(uses);
  for (const needle of ["capturas de error", "herramientas", "documentos privados", "revisión", "OCR", "una sola corrida de humo", "no es un benchmark", "audio"]) {
    assert.ok(useText.includes(needle), needle);
  }
});

test("every gemma number is backed by the smoke evidence, the snapshot or an explicit derivation", () => {
  const gemma = model.buildPuduTranscripts(snapshot, profile, smoke).gemma;
  const derived = [
    4.88, 4.875, 4.875 / 16 * 100, 902, 902 / 131072 * 100, ...snapshot.models.map((item) => item.context_length),
    smoke.model.context_length, ...Object.values(smoke.probes).map((probe) => probe.thinking_chars),
    ...Object.values(smoke.probes).map((probe) => probe.eval_count), 7.5 * 0.65, 1440, 900, smoke.image.bytes,
  ];
  const backed = ({ value, decimals }) => [...numbersIn(smoke), ...numbersIn(snapshot), ...derived, 0, 1, 2, 3, 4]
    .some((known) => Math.abs(known - value) <= 0.5 * 10 ** -decimals + 1e-9);
  for (const item of tokensOf(allText(gemma))) assert.ok(backed(item), `gemma: number ${item.value} is not backed by the data`);
  const text = allText(gemma);
  assert.ok(text.includes("medido en este equipo · una corrida de humo"));
  assert.ok(text.includes("declarado, no probado"));
  assert.ok(text.includes("estimado"));
  assert.ok(!/https?:/.test(text));
});

test("the vision slips the chapter calls out cannot drift away from the committed evidence", () => {
  assert.ok(smoke.probes.vision.answer.includes("validación de axiomas"), "the model still said validación de axiomas");
  assert.ok(smoke.probes.vision.answer.includes("valida_fixture"), "the model still named valida_fixture");
  const claims = model.GEMMA_VISION_SLIPS.map((slip) => slip.claim);
  assert.ok(claims.includes("validación de axiomas") && claims.includes("valida_fixture"));
  assert.equal(model.GEMMA_VISION_SLIPS.length, claims.length);
  const trimmed = structuredClone(smoke);
  trimmed.probes.vision.answer = "Una captura de una página web.";
  const gemma = model.buildPuduTranscripts(snapshot, profile, trimmed).gemma;
  assert.deepEqual(gemma.beats[4].visual.slips, [], "a slip is only shown when the recorded answer contains it");
});

test("the gemma copy uses usted and never voseo or tuteo", () => {
  // The recorded model answers are evidence, shown verbatim, so they are not part of the interface copy.
  let copy = allText(model.buildPuduTranscripts(snapshot, profile, smoke).gemma);
  for (const probe of Object.values(smoke.probes)) for (const line of probe.answer.split("\n")) if (line) copy = copy.replace(line, "");
  const joined = copy.toLowerCase();
  for (const word of ["pulsá", "validá", "mirá", "tenés", "podés", "elegí", "avanzá", "hacé", "seleccioná", "fijate", "tienes", "puedes", "mira "]) {
    assert.ok(!joined.includes(word), word);
  }
});

test("the gemma beats feed the navigation reducer in the 60-minute talk", () => {
  const transcripts = { ...model.buildTranscripts(report, profile), ...model.buildPuduTranscripts(snapshot, profile, smoke) };
  const counts = model.CHAPTERS.map((chapter) => transcripts[chapter.id]?.beats.length ?? 1);
  const visible = model.visibleChapterIndices("60");
  const at = model.CHAPTERS.findIndex((chapter) => chapter.id === "gemma");
  assert.equal(counts[at], 8);
  let state = { chapter: at, beat: 0 };
  for (let step = 0; step < 7; step += 1) state = model.navigateIn(state, { type: "next" }, counts, visible);
  assert.deepEqual(state, { chapter: at, beat: 7 });
  assert.equal(model.navigateIn(state, { type: "next" }, counts, visible).chapter, at + 1);
});

// ---------------------------------------------------------------- GH-003: the local + cloud chapter (illustrative design)

const ILLUSTRATIVE = "diseño ilustrativo · no se ejecuta en esta charla";
const hybridScenes = () => model.buildSceneSpecs(snapshot, smoke).hybrid;
const hybridTranscript = () => model.buildPuduTranscripts(snapshot, profile, smoke).hibrido;
const boxOf = (view, id) => view.boxes.find((item) => item.id === id);
const sceneText = (view) => [view.caption, ...view.legend.map((entry) => entry.label), ...view.boxes.map((item) => item.label)].join("\n");
const hybridCopy = () => [allText(hybridTranscript()), ...hybridScenes().map(sceneText)].join("\n");

test("the hibrido chapter sits between trabajador and repositorio, only in the 60-minute talk, and the budgets add up", () => {
  const ids = model.CHAPTERS.map((chapter) => chapter.id);
  const at = ids.indexOf("hibrido");
  assert.equal(ids[at - 1], "trabajador");
  assert.equal(ids[at + 1], "repositorio");
  const chapter = model.CHAPTERS[at];
  assert.deepEqual({ domId: chapter.domId, short: chapter.short, optional: chapter.optional, minutes: chapter.minutes, title: chapter.title },
    { domId: "hibrido", short: "Local + cloud", optional: true, minutes: [0, 4], title: "Local y nube, sin perder el control" });
  assert.equal(chapter.anchors[0], "hibrido-title");
  assert.ok(!visibleIds("30").includes("hibrido"));
  assert.equal(visibleIds("30").length, 17);
  assert.equal(visibleIds("60").length, 24);
  assert.equal(model.talkPlan("30").total, 30);
  assert.equal(model.talkPlan("60").total, 60);
  assert.equal(model.parseHash("#cap-hibrido.3", model.CHAPTERS).chapter, at);
  for (const item of model.talkPlan("60").items) assert.ok(item.minutes >= (item.optional ? 2 : 1), item.id);
  // The 60-minute budgets after the trims (maquina 4 to 3, variacion 3 to 2, puntaje 3 to 2, trabajador 3 to 2) and the
  // house finale (demostracion 4 to 2 and optional, identidad/ast/ubicaciones 2 to 1, casa 5).
  assert.deepEqual(Object.fromEntries(model.CHAPTERS.map((entry) => [entry.id, entry.minutes[1]])), {
    portada: 1, maquina: 3, estimar: 3, medir: 4, variacion: 2, contraste: 4, puntaje: 2, elegir: 3, lanzamiento: 2, gemma: 4,
    agentlab: 4, trabajador: 2, hibrido: 4, repositorio: 3, impacto: 2, metodo: 1, identidad: 1, ast: 1, ubicaciones: 1,
    medicion: 2, estados: 2, demostracion: 2, casa: 5, cierre: 2,
  });
  // The 30-minute budgets are untouched.
  assert.equal(model.CHAPTERS.filter((entry) => !entry.optional).map((entry) => entry.minutes[0]).join(","), "1,3,2,3,3,2,3,3,1,1,1,1,1,1,1,2,1");
});

test("the hybrid scene is built only from usable smoke evidence and every view is labeled as an illustrative design", () => {
  assert.ok(!("hybrid" in model.buildSceneSpecs(snapshot)));
  assert.ok(!("hybrid" in model.buildSceneSpecs(snapshot, { schema: "other" })));
  assert.deepEqual(model.buildSceneSpecs(snapshot, smoke).memory, model.buildSceneSpecs(snapshot).memory);
  const views = hybridScenes();
  assert.equal(views.length, 4);
  for (const [step, view] of views.entries()) {
    const ids = view.boxes.map((item) => item.id);
    assert.equal(new Set(ids).size, ids.length, `hybrid:${step} has unique ids`);
    assert.ok(view.legend.length >= 2);
    assert.ok(view.caption.includes(ILLUSTRATIVE), `hybrid:${step} caption is labeled illustrative`);
    for (const item of view.boxes) for (const key of ["x", "y", "z", "w", "h", "d", "opacity"]) assert.ok(Number.isFinite(item[key]), `hybrid:${step}:${item.id}.${key}`);
    // The cloud model is outside the machine and drawn only as an outline: it never runs.
    const volume = boxOf(view, "volume");
    const frontier = boxOf(view, "frontier");
    const cloud = boxOf(view, "cloud");
    assert.ok(volume && frontier && cloud, `hybrid:${step} draws the machine, the frontier and the cloud`);
    assert.ok(volume.x + volume.w / 2 <= frontier.x, "the frontier is at the edge of the machine");
    assert.ok(cloud.x - cloud.w / 2 > frontier.x + frontier.w / 2, "the cloud model sits outside the frontier");
    assert.equal(cloud.wire, true, "the cloud model is an outline");
    assert.ok(cloud.label.includes("modelo en la nube"));
  }
});

test("hybrid view 0 keeps the private inputs and the local model inside the machine, behind the frontier", () => {
  const view = hybridScenes()[0];
  const volume = boxOf(view, "volume");
  const inside = (item) => item.x - item.w / 2 >= volume.x - volume.w / 2 && item.x + item.w / 2 <= volume.x + volume.w / 2;
  for (const id of ["input:repo", "input:logs", "input:screenshots", `block:${smoke.model.tag}`]) {
    assert.ok(boxOf(view, id), id);
    assert.ok(inside(boxOf(view, id)), `${id} is inside the machine`);
  }
  const labels = view.boxes.map((item) => item.label).join(" ");
  for (const needle of ["código", "logs", "capturas", smoke.model.tag, "frontera"]) assert.ok(labels.includes(needle), needle);
  assert.deepEqual(view.streams, []);
});

test("hybrid view 1 keeps the cheap and frequent work local at the measured rates and puts a redaction filter at the boundary", () => {
  const view = hybridScenes()[1];
  const frontier = boxOf(view, "frontier");
  assert.ok(view.streams.length >= 3);
  for (const stream of view.streams) assert.ok(stream.to[0] <= frontier.x - frontier.w / 2, `${stream.id} stops before the frontier`);
  const tools = smoke.probes.tools;
  assert.equal(tools.tokens_per_second, 32);
  assert.equal(tools.wall_seconds, 1.6);
  assert.equal(view.streams.find((stream) => stream.id === "local:tools").rate, model.particleRate(tools.tokens_per_second));
  assert.equal(view.streams.find((stream) => stream.id === "local:vision").rate, model.particleRate(smoke.probes.vision.tokens_per_second));
  assert.equal(view.streams.find((stream) => stream.id === "local:extract").rate, model.particleRate(smoke.probes.text.tokens_per_second));
  const toolsLabel = boxOf(view, "rate:tools").label;
  assert.ok(toolsLabel.includes("32 t/s") && toolsLabel.includes("1,6 s") && toolsLabel.includes("medido"), toolsLabel);
  const filter = boxOf(view, "redaction-filter");
  assert.ok(filter.label.includes("redacción"));
  assert.ok(filter.x < frontier.x && filter.x + filter.w / 2 <= frontier.x - frontier.w / 2, "the filter sits just inside the frontier");
  const text = sceneText(view);
  for (const needle of ["clasificar", "extraer", "tools", "capturas", "medido"]) assert.ok(text.includes(needle), needle);
});

test("hybrid view 2 sends one thin stream of redacted evidence across the frontier and nothing else", () => {
  const view = hybridScenes()[2];
  const frontier = boxOf(view, "frontier");
  const crossing = view.streams.filter((stream) => stream.from[0] < frontier.x && stream.to[0] > frontier.x);
  assert.equal(crossing.length, 1);
  const packet = crossing[0];
  assert.equal(packet.id, "packet");
  const local = hybridScenes()[1].streams;
  for (const stream of local) {
    assert.ok(packet.spread < stream.spread, "the packet is thinner than a local stream");
    assert.ok(packet.rate < stream.rate, "the packet is sparser than a local stream");
  }
  const cloud = boxOf(view, "cloud");
  assert.ok(packet.to[0] <= cloud.x - cloud.w / 2 + 1e-9, "the packet ends at the cloud model");
  assert.ok(packet.from[0] <= boxOf(view, "redaction-filter").x + boxOf(view, "redaction-filter").w, "the packet leaves from the redaction filter");
  assert.ok(view.caption.includes("solo evidencia redactada, nunca el repositorio completo"));
  assert.ok(boxOf(view, "input:repo").opacity < 0.5, "the repository stays home, drawn dimmed");
  assert.ok(sceneText(view).includes("nunca el repositorio completo"));
});

test("hybrid view 3 brings the answer home to local deterministic checks and a human decision", () => {
  const view = hybridScenes()[3];
  const frontier = boxOf(view, "frontier");
  const volume = boxOf(view, "volume");
  const back = view.streams.find((stream) => stream.id === "answer");
  assert.ok(back.from[0] > frontier.x && back.to[0] < frontier.x, "the answer crosses back over the frontier");
  const checks = boxOf(view, "checks");
  assert.ok(checks.x + checks.w / 2 <= volume.x + volume.w / 2, "the checks run inside the machine");
  assert.ok(["AST", "rg", "pruebas"].every((word) => checks.label.includes(word)), checks.label);
  assert.ok(boxOf(view, "human").label.includes("decisión humana"));
  assert.ok(view.streams.some((stream) => stream.id === "decision"));
  assert.ok(/Validez estructural ≠ veracidad/.test(view.caption) && view.caption.includes("sin verificar"));
});

test("every hybrid view stays inside the canvas at the three target viewports", () => {
  assertScenesFramed({ hybrid: hybridScenes() });
});

test("the hibrido transcript only exists with the smoke evidence and is an alternating scene and terminal walkthrough", () => {
  assert.ok(!("hibrido" in model.buildPuduTranscripts(snapshot, profile)));
  assert.ok(!("hibrido" in model.buildPuduTranscripts(snapshot, profile, { schema: "other" })));
  const hibrido = hybridTranscript();
  assert.equal(hibrido.id, "hibrido");
  assert.equal(hibrido.title, "Local y nube, sin perder el control");
  assert.equal(hibrido.disclaimer, model.DISCLAIMER);
  assert.deepEqual(hibrido.snippets, ["redaction-scrub", "cloud-tag-guard"]);
  assert.equal(hibrido.beats.length, 9);
  assert.deepEqual(hibrido.beats.map((item) => item.view), ["scene", "terminal", "scene", "terminal", "scene", "terminal", "scene", "terminal", "terminal"]);
  assert.deepEqual(hibrido.beats.filter((item) => item.view === "scene").map((item) => item.scene), [0, 1, 2, 3].map((step) => ({ kind: "hybrid", step })));
  const specs = model.buildSceneSpecs(snapshot, smoke);
  for (const item of hibrido.beats) {
    assert.ok(item.note.length > 10);
    if (item.view === "scene") assert.ok(specs[item.scene.kind][item.scene.step]);
    if (item.snippet) assert.ok(hibrido.snippets.includes(item.snippet));
    for (const line of item.lines) assert.ok(["out", "ok", "warn", "dim"].includes(line.kind));
  }
});

test("every hibrido beat and scene carries the illustrative label and no beat claims anything was executed", () => {
  const hibrido = hybridTranscript();
  for (const [index, item] of hibrido.beats.entries()) {
    assert.ok(item.note.includes(ILLUSTRATIVE), `beat ${index} note is labeled`);
    if (item.view === "terminal") {
      assert.ok(item.lines.some((line) => line.kind === "dim" && line.text.includes(ILLUSTRATIVE)), `beat ${index} terminal is labeled`);
      assert.equal(item.command, null, `beat ${index} shows no command as if it were run`);
    }
  }
  for (const view of hybridScenes()) assert.ok(view.caption.includes(ILLUSTRATIVE));
  const copy = hybridCopy();
  assert.ok(!/ejecut(ó|aron|ado)\b/.test(copy.replace(/no se ejecuta|no se ejecutó/g, "")), "nothing is described as executed");
});

test("the hibrido beats show the routing policy, the redaction, the packet, the local checks and how to start", () => {
  const [anchor, policy, , redaction, , packet, , verification, start] = hybridTranscript().beats;
  const beatText = (item) => [item.note, ...item.lines.map((line) => line.text)].join("\n");
  // The routing decision table, one row per criterion.
  const rows = policy.lines.map((line) => line.text);
  const row = (criterion) => rows.find((text) => text.startsWith(criterion));
  assert.match(row("privacidad / código propietario"), /→ local$/);
  assert.match(row("alta frecuencia / bajo costo"), /→ local$/);
  assert.match(row("sin red en el escenario"), /→ local$/);
  assert.match(row("razonamiento largo multi-documento"), /→ nube con evidencia redactada$/);
  assert.match(row("verificación"), /→ siempre local \+ humano$/);
  assert.ok(anchor.view === "scene" && policy.view === "terminal");
  // Redaction: the example is the one the real scrub function produces (pinned in the Python suite).
  assert.ok(redaction.lines.some((line) => line.text.includes("error en /Users/ana/proyecto/src/auth.py (blob sha256-cafebabedeadbeef) de ana")));
  assert.ok(redaction.lines.some((line) => line.text.includes("error en [path] (blob [blob]) de [user]")));
  assert.equal(redaction.snippet, "redaction-scrub");
  assert.ok(redaction.find.includes("PATH_RE") && redaction.find.includes("BLOB_RE"));
  assert.ok(beatText(redaction).includes("reduce el riesgo, no lo elimina"));
  // The escalation packet: what goes out and what never does.
  const out = beatText(packet);
  for (const needle of ["hallazgos redactados", "archivo:línea", "nunca sale: el repositorio completo", "nunca sale: credenciales", "nunca sale: logs en bruto"]) {
    assert.ok(out.includes(needle), needle);
  }
  // Local verification of the answer.
  const verify = beatText(verification);
  for (const needle of ["AST", "rg", "pruebas", "Validez estructural ≠ veracidad", "conclusiones bajo control humano"]) assert.ok(verify.includes(needle), needle);
  // Getting started, tied to the client that still rejects cloud tags.
  const closing = beatText(start);
  for (const needle of ["cómo empezar", "modelo local", "modelo en la nube", "registre qué cruzó la frontera", "rechaza"]) assert.ok(closing.toLowerCase().includes(needle.toLowerCase()), needle);
  assert.equal(start.snippet, "cloud-tag-guard");
  assert.ok(start.find.includes("cloud model tags are not supported"));
});

test("the hibrido chapter shows no figure other than the measured local ones, names no vendor and carries no link", () => {
  const copy = hybridCopy();
  const allowed = [smoke.probes.tools.tokens_per_second, smoke.probes.tools.wall_seconds, smoke.probes.text.tokens_per_second, smoke.probes.vision.tokens_per_second];
  assert.deepEqual(allowed, [32, 1.6, 18.7, 16.7]);
  const figures = tokensOf(copy);
  for (const item of figures) {
    assert.ok(allowed.some((known) => Math.abs(known - item.value) <= 0.5 * 10 ** -item.decimals + 1e-9), `hibrido: number ${item.value} is not a measured local figure`);
  }
  for (const value of allowed.slice(0, 2)) assert.ok(figures.some((item) => item.value === value), `the measured ${value} is shown`);
  assert.ok(copy.includes("medido"));
  assert.ok(!/https?:/.test(copy));
  assert.ok(!/openai|anthropic|claude|gpt|gemini|google|azure|amazon|aws|bedrock|mistral|cohere|ollama cloud|\bcloud\b.*\b(?:pro|plus)\b/i.test(copy), "no vendor or cloud model is named");
});

test("the hibrido copy uses usted and never voseo or tuteo", () => {
  const joined = hybridCopy().toLowerCase();
  for (const word of ["pulsá", "validá", "mirá", "tenés", "podés", "elegí", "avanzá", "hacé", "seleccioná", "fijate", "tienes", "puedes", "mira ", "registra ", "verifica ", "usa "]) {
    assert.ok(!joined.includes(word), word);
  }
});

test("the hibrido beats feed the navigation reducer in the 60-minute talk", () => {
  const transcripts = { ...model.buildTranscripts(report, profile), ...model.buildPuduTranscripts(snapshot, profile, smoke) };
  const counts = model.CHAPTERS.map((chapter) => transcripts[chapter.id]?.beats.length ?? 1);
  const visible = model.visibleChapterIndices("60");
  const at = model.CHAPTERS.findIndex((chapter) => chapter.id === "hibrido");
  assert.equal(counts[at], 9);
  let state = { chapter: at, beat: 0 };
  for (let step = 0; step < 8; step += 1) state = model.navigateIn(state, { type: "next" }, counts, visible);
  assert.deepEqual(state, { chapter: at, beat: 8 });
  assert.equal(model.navigateIn(state, { type: "next" }, counts, visible).chapter, at + 1);
  assert.equal(model.navigateIn({ chapter: at, beat: 0 }, { type: "prev" }, counts, visible).chapter, at - 1);
});

// ---------------------------------------------------------------- GH-005: measured RAM table in the gemma chapter

const memory = JSON.parse(await readFile(new URL("model-memory.json", EVIDENCE), "utf8"));
const MEMORY_LABEL = "medido en este equipo · RSS de llama-server";
const memoryGemma = (data = memory) => model.buildPuduTranscripts(snapshot, profile, smoke, data).gemma;
const memoryBeat = (data = memory) => memoryGemma(data).beats.find((item) => item.visual?.title === "¿Entra en mi máquina?");
const gbCell = (run) => `${model.formatNum(run.rss_gb, 2)} GB`;
const runAt = (item, context) => item.runs.find((run) => run.requested_context === context);
const memoryBeatText = (item) => [item.note, item.command || "", ...item.lines.map((line) => line.text), leaves(item.visual).join(" ")].join("\n");

test("the memory evidence is a measured document that covers every installed model, not only Gemma 4", () => {
  assert.equal(memory.schema, model.MEMORY_SCHEMA);
  assert.equal(model.MEMORY_SCHEMA, "pudu.model-memory/v1");
  assert.deepEqual(memory.models.map((item) => item.tag), snapshot.models.map((item) => item.tag).concat("gemma4:e4b").sort());
  for (const item of memory.models) for (const run of item.runs) assert.equal(run.status, "ok", `${item.tag} ${run.requested_context}`);
  assert.match(memory.labels.measurement, /RSS of the llama-server process measured with ps/);
  assert.doesNotMatch(JSON.stringify(memory), /\/Users\/|\/Volumes\/|sha256-/);
});

test("without usable memory evidence the gemma chapter is unchanged and the rest keeps working", () => {
  const base = model.buildPuduTranscripts(snapshot, profile, smoke);
  assert.equal(base.gemma.beats.length, 8);
  const failedOnly = structuredClone(memory);
  for (const item of failedOnly.models) for (const run of item.runs) { run.status = "failed"; run.rss_gb = null; }
  const unusable = [null, undefined, {}, { schema: "other" }, { ...memory, models: [] }, { ...memory, models: "x" }, { ...memory, contexts: [] }, failedOnly];
  for (const data of unusable) {
    const withData = model.buildPuduTranscripts(snapshot, profile, smoke, data);
    assert.deepEqual(withData, base);
    assert.equal(withData.gemma.beats.length, 8);
  }
});

test("the memory beat sits right before the practical uses and adds exactly one beat", () => {
  const gemma = memoryGemma();
  assert.equal(gemma.beats.length, 9);
  const at = gemma.beats.findIndex((item) => item.visual?.title === "¿Entra en mi máquina?");
  assert.equal(at, 7);
  assert.equal(gemma.beats[8].visual.type, "cards");
  assert.equal(gemma.beats[at].view, "terminal");
  const base = model.buildPuduTranscripts(snapshot, profile, smoke).gemma.beats;
  assert.deepEqual([...gemma.beats.slice(0, 7), gemma.beats[8]], base);
  assert.equal(model.CHAPTERS.find((chapter) => chapter.id === "gemma").minutes[1], 4);
});

test("the memory beat feeds the navigation reducer and the other chapters are untouched", () => {
  const transcripts = { ...model.buildTranscripts(report, profile), ...model.buildPuduTranscripts(snapshot, profile, smoke, memory) };
  const counts = model.CHAPTERS.map((chapter) => transcripts[chapter.id]?.beats.length ?? 1);
  const visible = model.visibleChapterIndices("60");
  const at = model.CHAPTERS.findIndex((chapter) => chapter.id === "gemma");
  assert.equal(counts[at], 9);
  let state = { chapter: at, beat: 0 };
  for (let step = 0; step < 8; step += 1) state = model.navigateIn(state, { type: "next" }, counts, visible);
  assert.deepEqual(state, { chapter: at, beat: 8 });
  const base = model.buildPuduTranscripts(snapshot, profile, smoke);
  const withMemory = model.buildPuduTranscripts(snapshot, profile, smoke, memory);
  for (const id of Object.keys(base)) if (id !== "gemma") assert.deepEqual(withMemory[id], base[id], id);
});

test("the memory table is built from the evidence: one row per model, RAM at 4K and 32K, and the processor", () => {
  const table = memoryBeat().visual;
  assert.equal(table.type, "table");
  assert.deepEqual(table.columns, ["Modelo", "RAM a 4K", "RAM a 32K", "Procesador"]);
  assert.equal(table.rows.length, memory.models.length);
  memory.models.forEach((item, index) => {
    assert.deepEqual(table.rows[index], [item.tag, gbCell(runAt(item, 4096)), gbCell(runAt(item, 32768)), runAt(item, 4096).processor]);
  });
  assert.equal(table.caption, MEMORY_LABEL);
  // Every RAM cell is the RSS of a recorded run; none is typed by hand.
  const recorded = new Set(memory.models.flatMap((item) => item.runs.map(gbCell)));
  for (const row of table.rows) for (const cell of row.slice(1, 3)) assert.ok(recorded.has(cell), cell);
});

test("a failed or capped run is shown honestly instead of as a number", () => {
  const data = structuredClone(memory);
  const [first, second] = data.models;
  first.runs[1] = { ...first.runs[1], status: "failed", rss_gb: null, processor: null, error: "boom" };
  second.runs[0] = { ...second.runs[0], num_ctx: 2048, capped: true };
  const rows = memoryBeat(data).visual.rows;
  assert.equal(rows[0][2], "falló");
  assert.equal(rows[1][1], `${gbCell(second.runs[0])} (tope 2K)`);
  assert.ok(!memoryBeatText(memoryBeat(data)).includes("null") && !memoryBeatText(memoryBeat(data)).includes("NaN"));
});

test("the memory notes cover the declared context, one model at a time, the pre-warm and the swap state", () => {
  const item = memoryBeat();
  const text = memoryBeatText(item);
  const gemmaModel = memory.models.find((entry) => entry.tag === smoke.model.tag);
  // 1. the declared window is not a tested one
  assert.ok(text.includes(model.formatInt(gemmaModel.context_length)) && text.includes("131.072"));
  assert.match(text, /declarado, no probado en este equipo/);
  // 2. one model loaded at a time: the measured sums against the machine RAM
  const at = (context) => memory.models.map((entry) => runAt(entry, context).rss_gb).sort((a, b) => b - a);
  const sum = (context) => Math.round((at(context)[0] + at(context)[1]) * 100) / 100;
  assert.match(text, /un modelo cargado a la vez/);
  for (const context of [4096, 32768]) assert.ok(text.includes(model.formatNum(sum(context), 2)), `sum at ${context}`);
  assert.ok(text.includes(`${model.formatNum(memory.system.before.total_ram_gb)} GB de RAM`));
  // 3. pre-warm, with the measured load seconds of the chapter's model
  const loads = gemmaModel.runs.map((run) => run.load_seconds);
  assert.match(text, /precaliente/i);
  assert.ok(text.includes(`entre ${model.formatNum(Math.min(...loads), 1)} y ${model.formatNum(Math.max(...loads), 1)} s`));
  // 4. swap at capture time, the memory pressure and the advice to measure again
  assert.ok(text.includes(`${model.formatNum(memory.system.before.swap_used_gb)} a ${model.formatNum(memory.system.after.swap_used_gb)} GB de ${model.formatNum(memory.system.before.swap_total_gb)} GB`));
  assert.match(text, /presión de memoria llegó a «crítica» con qwen3:8b a 32K/);
  assert.match(text, /Vuelva a medir el día de la charla/);
  assert.ok(text.includes(MEMORY_LABEL));
  assert.match(item.command, /pudu_agent\.model_memory_probe/);
  assert.ok(text.includes(`captura del ${memory.captured}`));
});

test("a calm capture says the pressure stayed normal instead of inventing a warning", () => {
  const calm = structuredClone(memory);
  for (const item of calm.models) for (const run of item.runs) run.pressure_level = 1;
  calm.system.after.pressure_level = 1;
  const text = memoryBeatText(memoryBeat(calm));
  assert.match(text, /presión de memoria se mantuvo en «normal»/);
  assert.ok(!text.includes("crítica"));
});

test("every number in the memory beat is backed by the evidence or an explicit derivation", () => {
  const item = memoryBeat();
  const sums = [4096, 32768].map((context) => {
    const sorted = memory.models.map((entry) => runAt(entry, context).rss_gb).sort((a, b) => b - a);
    return sorted[0] + sorted[1];
  });
  const derived = [...sums, 4, 32, 4096 / 1024, 32768 / 1024, 2, 3, ...memory.models.map((entry) => entry.context_length)];
  const known = [...numbersIn(memory), ...derived, 0, 1];
  const text = memoryBeatText(item);
  for (const figure of tokensOf(text)) {
    assert.ok(known.some((value) => Math.abs(value - figure.value) <= 0.5 * 10 ** -figure.decimals + 1e-9), `memory: number ${figure.value} is not backed by the evidence`);
  }
  assert.ok(!/https?:/.test(text));
});

test("the memory beat copy uses usted and never voseo or tuteo", () => {
  const joined = memoryBeatText(memoryBeat()).toLowerCase();
  for (const word of ["pulsá", "validá", "mirá", "tenés", "podés", "elegí", "avanzá", "hacé", "seleccioná", "fijate", "tienes", "puedes", "mira ", "cierra ", "vuelve ", "precalienta"]) {
    assert.ok(!joined.includes(word), word);
  }
});

// ---------------------------------------------------------------- UC-003: the house finale

test("the casa chapter closes both modes, replaces the live Transformers run in the short talk and keeps exact totals", () => {
  const ids = model.CHAPTERS.map((chapter) => chapter.id);
  const at = ids.indexOf("casa");
  assert.equal(ids[at - 1], "demostracion");
  assert.equal(ids[at + 1], "cierre");
  const casa = model.CHAPTERS[at];
  assert.deepEqual({ domId: casa.domId, short: casa.short, optional: Boolean(casa.optional), minutes: casa.minutes, title: casa.title },
    { domId: "casa", short: "Casa", optional: false, minutes: [2, 5], title: "Una casa completa, controlada por un modelo local" });
  const live = model.CHAPTERS[ids.indexOf("demostracion")];
  assert.equal(live.optional, true);
  assert.deepEqual(live.minutes, [0, 2]);
  assert.ok(visibleIds("30").includes("casa") && !visibleIds("30").includes("demostracion"));
  assert.ok(visibleIds("60").includes("casa") && visibleIds("60").includes("demostracion"));
  assert.equal(model.talkPlan("30").total, 30);
  assert.equal(model.talkPlan("60").total, 60);
  assert.equal(model.parseHash("#casa", model.CHAPTERS).chapter, at);
  assert.equal(model.parseHash("#casa-title", model.CHAPTERS).chapter, at);
  assert.equal(model.parseHash("#cap-casa", model.CHAPTERS).chapter, at);
});
