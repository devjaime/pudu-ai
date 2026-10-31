// Pure logic for the PyCon journey: formatting, deterministic layout, navigation and hash routing.
// This module never touches the DOM, the network or randomness without a fixed seed.

export const CHAPTERS = [
  { id: "portada", domId: "inicio", title: "Portada", short: "Portada", anchors: ["titulo"] },
  { id: "repositorio", domId: "repositorio", title: "El repositorio", short: "Repositorio", anchors: ["repository-title"] },
  { id: "impacto", domId: "impacto", title: "La pregunta de cambio", short: "Pregunta", anchors: ["impact-title"] },
  { id: "metodo", domId: "metodo", title: "Método y registro", short: "Método", anchors: ["evidencia", "method-title"] },
  { id: "demostracion", domId: "demostracion", title: "Modelo local en vivo", short: "Modelo local", anchors: ["demo-title"] },
  { id: "cierre", domId: "artifacts", title: "Cierre y material", short: "Cierre", anchors: ["artifact-title"] },
];

// ---------------------------------------------------------------- number formatting (es)

export function formatInt(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  const digits = String(Math.abs(Math.trunc(number)));
  const grouped = digits.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  return number < 0 ? `-${grouped}` : grouped;
}

export function formatDecimal(value, digits = 2) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  const [whole, fraction] = Math.abs(number).toFixed(digits).split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  const sign = number < 0 ? "-" : "";
  return fraction ? `${sign}${grouped},${fraction}` : `${sign}${grouped}`;
}

export function formatPercent(value, digits = 1) {
  return `${formatDecimal(value, digits)} %`;
}

// ---------------------------------------------------------------- color ramp (cool -> warm)

const RAMP_STOPS = [
  [0, [86, 180, 233]],
  [0.35, [157, 224, 189]],
  [0.7, [255, 209, 139]],
  [1, [255, 122, 89]],
];

const clamp01 = (value) => (Number.isFinite(value) ? Math.min(1, Math.max(0, value)) : 0);
const hex2 = (value) => Math.round(value).toString(16).padStart(2, "0");

export function rampColor(t) {
  const x = clamp01(t);
  let index = 0;
  while (index < RAMP_STOPS.length - 2 && x > RAMP_STOPS[index + 1][0]) index += 1;
  const [t0, c0] = RAMP_STOPS[index];
  const [t1, c1] = RAMP_STOPS[index + 1];
  const local = (x - t0) / (t1 - t0);
  const [r, g, b] = c0.map((channel, i) => channel + (c1[i] - channel) * local);
  return { r: Math.round(r), g: Math.round(g), b: Math.round(b), hex: `#${hex2(r)}${hex2(g)}${hex2(b)}` };
}

export function complexityT(value, min, max) {
  if (!(max > min)) return 0;
  return clamp01((value - min) / (max - min));
}

// ---------------------------------------------------------------- deterministic layout

function hashSeed(text) {
  let hash = 2166136261;
  for (let index = 0; index < text.length; index += 1) {
    hash ^= text.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return hash >>> 0;
}

function mulberry32(seed) {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));
const round4 = (value) => Math.round(value * 10000) / 10000;

export function displayName(name) {
  return name === "(top-level)" ? "(nivel superior)" : name;
}

export function nodeRadius(lines, minLines, maxLines, rMin = 0.35, rMax = 1.5) {
  if (!(maxLines > minLines) || !(lines > 0)) return rMin;
  const span = Math.log(maxLines) - Math.log(minLines);
  const local = (Math.log(Math.max(lines, minLines)) - Math.log(minLines)) / span;
  return rMin + (rMax - rMin) * clamp01(local);
}

export function layoutNodes(subpackages, { shellRadius = 7.6 } = {}) {
  const items = [...subpackages].sort((a, b) => b.lines - a.lines || a.name.localeCompare(b.name));
  const lines = items.map((item) => item.lines);
  const means = items.map((item) => item.mean_complexity);
  const [minLines, maxLines] = [Math.min(...lines), Math.max(...lines)];
  const [minMean, maxMean] = [Math.min(...means), Math.max(...means)];
  const center = items[0];
  const outer = items.slice(1);
  const nodes = [{
    ...center, x: 0, y: 0, z: 0,
    radius: round4(nodeRadius(center.lines, minLines, maxLines)),
    t: round4(complexityT(center.mean_complexity, minMean, maxMean)),
  }];
  outer.forEach((item, index) => {
    const y = (1 - (2 * (index + 0.5)) / outer.length) * 0.78;
    const ring = Math.sqrt(Math.max(0, 1 - y * y));
    const angle = index * GOLDEN_ANGLE;
    const jitter = (mulberry32(hashSeed(item.name))() - 0.5) * 0.9;
    const distance = shellRadius + (index % 3) * 0.45 + jitter;
    nodes.push({
      ...item,
      x: round4(Math.cos(angle) * ring * distance),
      y: round4(y * distance),
      z: round4(Math.sin(angle) * ring * distance),
      radius: round4(nodeRadius(item.lines, minLines, maxLines)),
      t: round4(complexityT(item.mean_complexity, minMean, maxMean)),
    });
  });
  return nodes;
}

export function layoutHalo(count, { inner = 2.5, outer = 4.3, seed = 531 } = {}) {
  const random = mulberry32(seed);
  const points = [];
  for (let index = 0; index < count; index += 1) {
    const y = 1 - (2 * (index + 0.5)) / count;
    const ring = Math.sqrt(Math.max(0, 1 - y * y));
    const angle = index * GOLDEN_ANGLE;
    const distance = inner + (outer - inner) * Math.cbrt(random());
    points.push([round4(Math.cos(angle) * ring * distance), round4(y * distance), round4(Math.sin(angle) * ring * distance)]);
  }
  return points;
}

export function pickLargestIndices(count, wanted) {
  if (!(count > 0) || !(wanted > 0)) return [];
  const step = Math.max(1, Math.floor(count / wanted));
  return Array.from({ length: Math.min(wanted, count) }, (_, index) => (index * step + Math.floor(step / 2)) % count);
}

export function quadBezier(a, control, b, t) {
  if (t <= 0) return [...a];
  if (t >= 1) return [...b];
  const u = 1 - t;
  return a.map((value, i) => u * u * value + 2 * u * t * control[i] + t * t * b[i]);
}

export function buildEdges(importEdges, nodes) {
  const byName = new Map(nodes.map((node) => [node.name, node]));
  const maxCount = Math.max(1, ...importEdges.map((edge) => edge.count));
  const scale = Math.log(maxCount + 1);
  const result = [];
  for (const edge of importEdges) {
    const from = byName.get(edge.source);
    const to = byName.get(edge.target);
    if (!from || !to || from === to) continue;
    const a = [from.x, from.y, from.z];
    const b = [to.x, to.y, to.z];
    const mid = a.map((value, i) => (value + b[i]) / 2);
    const distance = Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]);
    const length = Math.hypot(...mid);
    const out = length > 1e-6 ? mid.map((value) => value / length) : [0, 1, 0];
    const control = mid.map((value, i) => round4(value + out[i] * distance * 0.2));
    result.push({
      source: edge.source,
      target: edge.target,
      count: edge.count,
      weight: round4(Math.log(edge.count + 1) / scale),
      from: a,
      to: b,
      control,
    });
  }
  return result;
}

export function projectIso(node, yaw, pitch) {
  const cosY = Math.cos(yaw);
  const sinY = Math.sin(yaw);
  const cosX = Math.cos(pitch);
  const sinX = Math.sin(pitch);
  const x1 = node.x * cosY + node.z * sinY;
  const z1 = node.z * cosY - node.x * sinY;
  const y1 = node.y * cosX - z1 * sinX;
  const depth = node.y * sinX + z1 * cosX;
  return { x: round4(x1), y: round4(0 - y1), depth: round4(depth) };
}

// ---------------------------------------------------------------- statistics views

export function compositionShares(subpackages, totals) {
  const files = totals.source_files;
  const lines = totals.source_lines;
  return [...subpackages]
    .map((item) => ({
      name: item.name,
      files: item.files,
      lines: item.lines,
      fileShare: item.files / files,
      lineShare: item.lines / lines,
    }))
    .sort((a, b) => b.lines - a.lines || a.name.localeCompare(b.name));
}

export function histogramBars(histogram) {
  const total = histogram.reduce((sum, bucket) => sum + bucket.functions, 0);
  const peak = Math.max(1, ...histogram.map((bucket) => bucket.functions));
  return histogram.map((bucket) => ({
    bucket: bucket.bucket,
    functions: bucket.functions,
    relative: bucket.functions / peak,
    share: total ? bucket.functions / total : 0,
  }));
}

export function tooltipRows(subpackage) {
  return [
    { label: "Archivos", value: formatInt(subpackage.files) },
    { label: "Líneas", value: formatInt(subpackage.lines) },
    { label: "Clases", value: formatInt(subpackage.classes) },
    { label: "Funciones", value: formatInt(subpackage.functions) },
    { label: "Complejidad media", value: formatDecimal(subpackage.mean_complexity, 2) },
    { label: "Complejidad máxima", value: formatInt(subpackage.max_complexity) },
  ];
}

// ---------------------------------------------------------------- navigation

function lastBeat(beatCounts, chapter) {
  return Math.max(0, (beatCounts[chapter] || 1) - 1);
}

export function navigate(state, action, beatCounts) {
  const lastChapter = beatCounts.length - 1;
  const { chapter, beat } = state;
  switch (action?.type) {
    case "next":
      if (beat < lastBeat(beatCounts, chapter)) return { chapter, beat: beat + 1 };
      if (chapter < lastChapter) return { chapter: chapter + 1, beat: 0 };
      return { chapter, beat: Math.min(beat, lastBeat(beatCounts, chapter)) };
    case "prev":
      if (beat > 0) return { chapter, beat: Math.min(beat, lastBeat(beatCounts, chapter)) - 1 };
      if (chapter > 0) return { chapter: chapter - 1, beat: lastBeat(beatCounts, chapter - 1) };
      return { chapter, beat: 0 };
    case "goto": {
      const target = Number.isFinite(action.chapter) ? Math.min(lastChapter, Math.max(0, Math.trunc(action.chapter))) : chapter;
      const wanted = Number.isFinite(action.beat) ? Math.max(0, Math.trunc(action.beat)) : 0;
      return { chapter: target, beat: Math.min(wanted, lastBeat(beatCounts, target)) };
    }
    case "home":
      return { chapter: 0, beat: 0 };
    case "end":
      return { chapter: lastChapter, beat: lastBeat(beatCounts, lastChapter) };
    default:
      return state;
  }
}

export function hashFor(chapterId, beat = 0) {
  return beat > 0 ? `#cap-${chapterId}.${beat}` : `#cap-${chapterId}`;
}

export function parseHash(hash, chapters = CHAPTERS) {
  const text = String(hash || "").replace(/^#/, "");
  if (!text) return null;
  const find = (key) => chapters.findIndex((chapter) =>
    chapter.id === key || chapter.domId === key || (chapter.anchors || []).includes(key));
  if (text.startsWith("cap-")) {
    const [id, rawBeat] = text.slice(4).split(".");
    const index = chapters.findIndex((chapter) => chapter.id === id);
    if (index < 0) return null;
    const beat = Number.parseInt(rawBeat, 10);
    return { chapter: index, beat: Number.isFinite(beat) && beat > 0 ? beat : 0 };
  }
  const index = find(text);
  return index < 0 ? null : { chapter: index, beat: 0 };
}
