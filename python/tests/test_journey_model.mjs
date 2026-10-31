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
