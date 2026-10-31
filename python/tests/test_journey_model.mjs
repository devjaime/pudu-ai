import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";

import * as model from "../../docs/demos/pycon-2026/web/journey-model.mjs";

const EVIDENCE = new URL("../../docs/demos/pycon-2026/evidence/", import.meta.url);
const profile = JSON.parse(await readFile(new URL("repo-profile.json", EVIDENCE), "utf8"));
const report = JSON.parse(await readFile(new URL("report.json", EVIDENCE), "utf8"));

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
  assert.equal(chapters[1].id, "repositorio", "the repository chapter comes first after the cover");
  assert.ok(chapters.findIndex((c) => c.id === "repositorio") < chapters.findIndex((c) => c.id === "impacto"));
  assert.ok(chapters.findIndex((c) => c.id === "impacto") < chapters.findIndex((c) => c.id === "metodo"));
  for (const [index, chapter] of chapters.entries()) {
    assert.deepEqual(model.parseHash(model.hashFor(chapter.id), chapters), { chapter: index, beat: 0 });
    assert.deepEqual(model.parseHash(model.hashFor(chapter.id, 2), chapters), { chapter: index, beat: 2 });
  }
  assert.equal(model.hashFor("repositorio"), "#cap-repositorio");
  assert.equal(model.hashFor("repositorio", 1), "#cap-repositorio.1");
  assert.equal(model.parseHash("#repositorio", chapters).chapter, 1);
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

test("the journey has the step chapters between the method and the live model", () => {
  const ids = model.CHAPTERS.map((chapter) => chapter.id);
  assert.deepEqual(ids, ["portada", "repositorio", "impacto", "metodo", ...STEP_IDS, "demostracion", "cierre"]);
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
