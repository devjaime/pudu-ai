// Pure logic for the PyCon journey: formatting, deterministic layout, navigation and hash routing.
// This module never touches the DOM, the network or randomness without a fixed seed.

import { presentStage } from "./run-state.mjs";

export const DISCLAIMER = "Reproducción de una corrida registrada — no se ejecuta en vivo";

// `minutes` is the approximate time budget as [30-minute talk, 60-minute talk]. Optional chapters
// have no budget in the short talk and are hidden there.
export const CHAPTERS = [
  { id: "portada", domId: "inicio", title: "Portada", short: "Portada", anchors: ["titulo"], minutes: [1, 1] },
  { id: "maquina", domId: "maquina", title: "IA local en su máquina", short: "Su máquina", anchors: ["machine-title"], minutes: [3, 3] },
  { id: "estimar", domId: "estimar", title: "Estimar antes de medir", short: "Estimar", anchors: ["estimate-title"], minutes: [2, 3] },
  { id: "medir", domId: "medir", title: "Medir de verdad", short: "Medir", anchors: ["measure-title"], minutes: [3, 4] },
  { id: "variacion", domId: "variacion", title: "Variación entre corridas y presets", short: "Variación", anchors: ["variation-title"], minutes: [0, 2], optional: true },
  { id: "contraste", domId: "contraste", title: "Estimado frente a medido", short: "Estimado/medido", anchors: ["contrast-title"], minutes: [3, 4] },
  { id: "puntaje", domId: "puntaje", title: "Cómo se calcula el puntaje", short: "Puntaje", anchors: ["score-title"], minutes: [0, 2], optional: true },
  { id: "elegir", domId: "elegir", title: "Elegir un modelo para una tarea", short: "Elegir", anchors: ["choose-title"], minutes: [2, 3] },
  { id: "lanzamiento", domId: "lanzamiento", title: "Agentes y lanzamiento", short: "Agentes", anchors: ["launch-title"], minutes: [0, 2], optional: true },
  { id: "gemma", domId: "gemma", title: "Un modelo local, varios sentidos", short: "Gemma 4", anchors: ["gemma-title"], minutes: [0, 2], optional: true },
  { id: "clasificar", domId: "clasificar", title: "Clasificar y evaluar: ¿cuándo confiar en un modelo local?", short: "Clasificar", anchors: ["clasificar-title"], minutes: [0, 3], optional: true },
  { id: "revisar", domId: "revisar", title: "Un revisor local 24/7: primero reglas, después el modelo", short: "Revisor 24/7", anchors: ["revisar-title"], minutes: [0, 3], optional: true },
  { id: "buscar", domId: "buscar", title: "El modelo al volante: buscar en un repositorio gigante", short: "Buscar", anchors: ["buscar-title"], minutes: [0, 3], optional: true },
  { id: "agentlab", domId: "agentlab", title: "De modelos a repositorios", short: "Agent Lab", anchors: ["agentlab-title"], minutes: [3, 4] },
  { id: "trabajador", domId: "trabajador", title: "Trabajador local de tareas", short: "Trabajador", anchors: ["worker-title"], minutes: [0, 2], optional: true },
  { id: "hibrido", domId: "hibrido", title: "Local y nube, sin perder el control", short: "Local + cloud", anchors: ["hibrido-title"], minutes: [0, 2], optional: true },
  { id: "repositorio", domId: "repositorio", title: "El repositorio", short: "Repositorio", anchors: ["repository-title"], minutes: [3, 1] },
  { id: "impacto", domId: "impacto", title: "La pregunta de cambio", short: "Pregunta", anchors: ["impact-title"], minutes: [1, 1] },
  { id: "metodo", domId: "metodo", title: "Método", short: "Método", anchors: ["method-title"], minutes: [1, 1] },
  { id: "identidad", domId: "identidad", title: "Identidad del fixture", short: "Identidad", anchors: [], minutes: [1, 1] },
  { id: "ast", domId: "recoleccion", title: "Recolección acotada con AST", short: "AST", anchors: [], minutes: [1, 1] },
  { id: "ubicaciones", domId: "ubicaciones", title: "Ubicaciones candidatas", short: "Ubicaciones", anchors: [], minutes: [1, 1] },
  { id: "medicion", domId: "medicion", title: "Medición del contexto", short: "Medición", anchors: [], minutes: [1, 1] },
  { id: "estados", domId: "estados", title: "Estados y límites", short: "Límites", anchors: ["evidencia", "evidence-title"], minutes: [1, 1] },
  { id: "demostracion", domId: "demostracion", title: "Modelo local en vivo", short: "Modelo local", anchors: ["demo-title"], minutes: [0, 2], optional: true },
  { id: "casa", domId: "casa", title: "Una casa completa, controlada por un modelo local", short: "Casa", anchors: ["casa-title"], minutes: [2, 5] },
  { id: "cierre", domId: "artifacts", title: "Cierre y material", short: "Cierre", anchors: ["artifact-title"], minutes: [1, 2] },
];

// ---------------------------------------------------------------- talk length

export const TALK_MODES = ["30", "60"];
export const DEFAULT_TALK_MODE = "30";

export function normalizeTalkMode(value) {
  return TALK_MODES.includes(String(value)) ? String(value) : DEFAULT_TALK_MODE;
}

export function visibleChapterIndices(mode, chapters = CHAPTERS) {
  const short = normalizeTalkMode(mode) === "30";
  const result = [];
  chapters.forEach((chapter, index) => {
    if (!(short && chapter.optional)) result.push(index);
  });
  return result;
}

export function talkPlan(mode, chapters = CHAPTERS) {
  const key = normalizeTalkMode(mode);
  const slot = key === "30" ? 0 : 1;
  let cumulative = 0;
  const items = visibleChapterIndices(key, chapters).map((index, position) => {
    const chapter = chapters[index];
    const minutes = chapter.minutes[slot];
    cumulative += minutes;
    return { index, id: chapter.id, title: chapter.title, optional: Boolean(chapter.optional), minutes, number: position + 1, cumulative };
  });
  return { mode: key, items, total: cumulative };
}

// A hidden chapter resolves to the next visible one (or to the last visible one at the end).
export function chapterPosition(chapterIndex, visible) {
  const exact = visible.indexOf(chapterIndex);
  if (exact >= 0) return exact;
  const next = visible.findIndex((index) => index > chapterIndex);
  return next >= 0 ? next : visible.length - 1;
}

export function navigateIn(state, action, beatCounts, visible) {
  const counts = visible.map((index) => beatCounts[index]);
  const position = chapterPosition(state.chapter, visible);
  const snapped = visible.indexOf(state.chapter) >= 0 ? state.beat : 0;
  let mapped = action;
  if (action?.type === "goto" && Number.isFinite(action.chapter)) {
    mapped = { ...action, chapter: chapterPosition(Math.trunc(action.chapter), visible) };
  } else if (action?.type === "nth") {
    mapped = { type: "goto", chapter: Number(action.position), beat: 0 };
  }
  const next = navigate({ chapter: position, beat: snapped }, mapped, counts);
  return { chapter: visible[next.chapter], beat: next.beat };
}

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

// ---------------------------------------------------------------- code panel helpers

export function dedent(code) {
  const lines = String(code ?? "").replace(/\s+$/, "").split("\n");
  const indents = lines.filter((line) => line.trim()).map((line) => /^[ \t]*/.exec(line)[0]);
  if (!indents.length) return lines.join("\n");
  let common = indents[0];
  for (const indent of indents) {
    let length = 0;
    while (length < common.length && length < indent.length && common[length] === indent[length]) length += 1;
    common = common.slice(0, length);
  }
  return lines.map((line) => (line.trim() ? line.slice(common.length) : "")).join("\n");
}

const PY_KEYWORDS = new Set(("and as assert async await break class continue def del elif else except finally for from global " +
  "if import in is lambda nonlocal not or pass raise return try while with yield match case").split(" "));
const PY_CONSTANTS = new Set(["True", "False", "None"]);
const PY_BUILTINS = new Set(("len sorted list dict set tuple str int float bool isinstance any all min max sum range enumerate " +
  "zip map filter print open round super type getattr hasattr").split(" "));

function pushToken(tokens, type, text) {
  if (!text) return;
  const last = tokens[tokens.length - 1];
  if (last && last.type === type && type !== "string") last.text += text;
  else tokens.push({ type, text });
}

export function highlightPython(code) {
  const result = [];
  let triple = null;
  for (const line of String(code ?? "").split("\n")) {
    const tokens = [];
    let index = 0;
    let expectName = false;
    if (triple) {
      const end = line.indexOf(triple);
      if (end < 0) {
        pushToken(tokens, "string", line);
        result.push(tokens);
        continue;
      }
      pushToken(tokens, "string", line.slice(0, end + 3));
      index = end + 3;
      triple = null;
    }
    while (index < line.length) {
      const char = line[index];
      const rest = line.slice(index);
      if (char === "#") {
        pushToken(tokens, "comment", rest);
        break;
      }
      const prefix = /^[rRbBuUfF]{1,2}(?=["'])/.exec(rest);
      const quoteAt = prefix ? index + prefix[0].length : index;
      if (prefix || char === '"' || char === "'") {
        const quote = line[quoteAt];
        const isTriple = line.startsWith(quote.repeat(3), quoteAt);
        if (isTriple) {
          const end = line.indexOf(quote.repeat(3), quoteAt + 3);
          if (end < 0) {
            pushToken(tokens, "string", line.slice(index));
            triple = quote.repeat(3);
            index = line.length;
          } else {
            pushToken(tokens, "string", line.slice(index, end + 3));
            index = end + 3;
          }
          continue;
        }
        let cursor = quoteAt + 1;
        while (cursor < line.length && line[cursor] !== quote) cursor += line[cursor] === "\\" ? 2 : 1;
        pushToken(tokens, "string", line.slice(index, Math.min(cursor + 1, line.length)));
        index = Math.min(cursor + 1, line.length);
        continue;
      }
      const number = /^(?:0[xX][0-9a-fA-F_]+|\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?)/.exec(rest);
      if (number && !/[A-Za-z_]/.test(line[index - 1] || "")) {
        pushToken(tokens, "number", number[0]);
        index += number[0].length;
        continue;
      }
      const word = /^[A-Za-z_][A-Za-z0-9_]*/.exec(rest);
      if (word) {
        const text = word[0];
        let type = "plain";
        if (expectName) type = "def";
        else if (PY_KEYWORDS.has(text)) type = "keyword";
        else if (PY_CONSTANTS.has(text)) type = "const";
        else if (PY_BUILTINS.has(text)) type = "builtin";
        expectName = !expectName && (text === "def" || text === "class");
        pushToken(tokens, type, text);
        index += text.length;
        continue;
      }
      if (!/\s/.test(char)) expectName = false;
      pushToken(tokens, "plain", char);
      index += 1;
    }
    result.push(tokens);
  }
  return result;
}

export function matchLines(lines, needles) {
  if (!needles?.length) return [];
  const matches = [];
  lines.forEach((line, index) => {
    if (needles.some((needle) => line.includes(needle))) matches.push(index);
  });
  return matches;
}

// ---------------------------------------------------------------- recorded playback (transcripts)

const FIXTURE = '"$DEMO_ROOT/transformers"';
const REPORT_JSON = "docs/demos/pycon-2026/evidence/report.json";

function range(source) {
  const end = source.line_end !== source.line_start ? `–${source.line_end}` : "";
  return `${source.path}:${source.line_start}${end}`;
}

function beat(partial) {
  return { command: null, lines: [], snippet: null, find: [], status: null, visual: null, ...partial };
}

export const out = (text) => ({ kind: "out", text });
export const ok = (text) => ({ kind: "ok", text });
export const warn = (text) => ({ kind: "warn", text });
export const dim = (text) => ({ kind: "dim", text });

export function buildTranscripts(report, profile) {
  const repository = report.repository;
  const totals = profile.totals;
  const claim = (id) => report.claims.find((item) => item.id === id);
  const sourcesOf = (id) => claim(id)?.sources || [];
  const claimQuery = (id) => `jq -r '.claims[] | select(.id=="${id}") | .sources[] | "\\(.path):\\(.line_start)-\\(.line_end)"' ${REPORT_JSON}`;
  const maxFiles = /max (\d+) files/.exec((report.collector_commands || []).join("\n"))?.[1] || "";
  const models = profile.subpackages.find((item) => item.name === "models");
  const reduction = report.context_reduction;
  const subclasses = profile.focus.generation_mixin.direct_subclasses_in_src;
  const stages = report.stages.map((stage) => ({ name: stage.name, ...presentStage(stage) }));
  const stageLine = (stage) => `${stage.name.padEnd(30)} ${stage.status}`;

  const identidad = {
    id: "identidad",
    title: "Identidad del fixture",
    concept: {
      title: "Identidad antes que análisis",
      text: `Un resultado solo es atribuible a Transformers ${repository.tag} si el commit y la etiqueta coinciden. Por eso se verifica primero la identidad y el fixture se trata como de solo lectura.`,
    },
    snippets: ["fixture-identity"],
    beats: [
      beat({
        command: `git -C ${FIXTURE} rev-parse --show-toplevel`,
        lines: [out("$DEMO_ROOT/transformers")],
        snippet: "fixture-identity", find: ["repository_root"],
        status: { state: "ok", text: "raíz del repositorio confirmada" },
        note: "El colector exige la raíz exacta del repositorio; no acepta subdirectorios.",
      }),
      beat({
        command: `test "$(git -C ${FIXTURE} rev-parse HEAD)" = "${repository.revision}"`,
        lines: [ok(`exit 0 · commit ${repository.revision}`)],
        snippet: "fixture-identity", find: ["actual_revision", "EXPECTED_COMMIT"],
        status: { state: "ok", text: "commit coincide con el fijado" },
        note: "El commit completo identifica el árbol de archivos exacto que se analiza.",
      }),
      beat({
        command: `test "$(git -C ${FIXTURE} describe --tags --exact-match HEAD)" = "${repository.tag}"`,
        lines: [ok(`exit 0 · etiqueta ${repository.tag}`)],
        snippet: "fixture-identity", find: ["tag", "EXPECTED_TAG"],
        status: { state: "ok", text: "etiqueta coincide con la fijada" },
        note: "La etiqueta hace legible el commit: es la versión que se nombra en la charla.",
      }),
      beat({
        command: `test -z "$(git -C ${FIXTURE} status --porcelain)"`,
        lines: [ok("exit 0 · árbol de trabajo sin cambios")],
        snippet: "fixture-identity", find: [],
        status: { state: "ok", text: "fixture sin modificaciones" },
        note: "Esta comprobación vive en el runbook: confirma que el fixture de solo lectura no fue modificado.",
      }),
      beat({
        lines: [stageLine(stages[0]) ].map((text) => ({ kind: "stage", text })),
        snippet: "fixture-identity", find: ["raise ValueError"],
        status: { state: "ok", text: `${stages[0].name} · ${stages[0].status}` },
        note: "Si cualquiera de las comprobaciones falla, no se ejecuta el recolector ni se atribuyen resultados a la versión fijada.",
      }),
    ],
  };

  const ast = {
    id: "ast",
    title: "Recolección acotada con AST",
    concept: {
      title: "Búsqueda literal frente a AST",
      text: "Una búsqueda literal encuentra texto: comentarios, cadenas y nombres parecidos. El AST entiende la estructura: solo reconoce una clase cuando su declaración nombra al mixin en las bases.",
    },
    snippets: ["python-files", "ast-parse"],
    beats: [
      beat({
        command: `PYTHONPATH=python python3 -m pudu_agent.transformers_evidence ${FIXTURE} > /tmp/pycon-transformers-evidence.json`,
        lines: [dim("colector determinista: valida identidad y luego recorre rutas concretas"),
          ...(report.collector_commands || []).map((text) => out(`▸ ${text}`))],
        snippet: "python-files", find: ["sorted", "MAX_FILES"],
        status: { state: "run", text: "recolección en curso" },
        note: "Cada orden del colector es explícita: rutas concretas y árboles de modelos y pruebas con límites.",
      }),
      beat({
        lines: [warn(`models: ${formatInt(models.files)} archivos .py → se leen los primeros ${maxFiles}, ordenados por ruta`),
          dim(`perfil completo: ${formatInt(totals.source_files)} archivos Python de producto`)],
        snippet: "python-files", find: ["[:MAX_FILES]", "MAX_FILES"],
        status: { state: "warn", text: "tope deliberado de archivos" },
        note: "El tope vuelve la recolección repetible y barata, pero no garantiza cobertura completa: por eso los resultados se llaman candidatos.",
      }),
      beat({
        lines: [out("ast.parse(texto) → árbol de sintaxis por archivo"),
          ok(`perfil completo: ${formatInt(totals.parse_failures)} archivos con error de sintaxis`)],
        snippet: "ast-parse", find: ["ast.parse", "except"],
        status: { state: "ok", text: "análisis sintáctico sin ejecutar código" },
        note: "Si un archivo no puede leerse o analizarse, la función devuelve None y se omite; el análisis nunca ejecuta código de Transformers.",
        visual: { type: "ast-tree", revealed: 4 },
      }),
      beat({
        lines: [dim("# búsqueda literal: coincide con comentarios, cadenas y nombres parecidos"),
          dim("# AST: solo clases cuyas bases (ClassDef.bases) nombran GenerationMixin")],
        snippet: "ast-parse", find: ["ast.parse"],
        status: { state: "ok", text: "estructura en lugar de texto" },
        note: "Ese es el motivo para usar AST: permite preguntar por definiciones y herencia, no por apariciones de texto.",
        visual: { type: "ast-tree", revealed: 4 },
      }),
    ],
  };

  const claimsList = report.claims.map((item) => out(`${item.status.padEnd(10)} ${item.title}`));
  const ubicaciones = {
    id: "ubicaciones",
    title: "Ubicaciones candidatas",
    concept: {
      title: "Candidatos, no certezas",
      text: "Cada ubicación es un candidato trazable con ruta y líneas. Que una clase herede del mixin no prueba que el flujo de ejecución la use: el estado INFERRED lo deja explícito.",
    },
    snippets: ["targeted-scan", "inheritance-scan"],
    beats: [
      beat({
        command: `jq -r '.claims[] | "\\(.status)\\t\\(.title)"' ${REPORT_JSON}`,
        lines: claimsList,
        snippet: "targeted-scan", find: ["paths = {"],
        status: { state: "ok", text: "seis afirmaciones con estado explícito" },
        note: "El informe separa lo confirmado, lo inferido y lo no resuelto; cada afirmación cita sus fuentes.",
      }),
      beat({
        command: claimQuery("definition"),
        lines: sourcesOf("definition").map((source) => ok(`${range(source)}  ${source.relationship}`)),
        snippet: "targeted-scan", find: ["definition.append"],
        status: { state: "ok", text: "definición CONFIRMED" },
        note: "La definición se encuentra por nombre dentro del árbol: clase y método, con su rango de líneas.",
      }),
      beat({
        command: claimQuery("pipeline"),
        lines: sourcesOf("pipeline").map((source) => ok(`${range(source)}  ${source.relationship}`)),
        snippet: "targeted-scan", find: ["caller.append", "child.func.attr"],
        status: { state: "ok", text: "caller CONFIRMED" },
        note: "El caller es una llamada léxica a generate dentro de la tubería de generación de texto.",
      }),
      beat({
        command: claimQuery("configuration"),
        lines: sourcesOf("configuration").map((source) => ok(`${range(source)}  ${source.relationship}`)),
        snippet: "targeted-scan", find: ["configuration.append"],
        status: { state: "ok", text: "configuración CONFIRMED" },
        note: "La clase de configuración pública acompaña a generate: forma parte de la superficie a revisar.",
      }),
      beat({
        command: claimQuery("inheritance"),
        lines: [...sourcesOf("inheritance").map((source) => out(range(source))),
          warn(`perfil completo: ${formatInt(subclasses)} subclases directas · evidencia acotada: ${sourcesOf("inheritance").length} candidatos`)],
        snippet: "inheritance-scan", find: ["GenerationMixin", "MAX_RESULTS_PER_KIND"],
        status: { state: "warn", text: "herencia INFERRED" },
        note: "La evidencia es acotada a propósito: una muestra pequeña que una persona puede inspeccionar, no el universo completo.",
      }),
      beat({
        command: claimQuery("tests"),
        lines: sourcesOf("tests").map((source) => out(range(source))),
        snippet: "inheritance-scan", find: [],
        status: { state: "ok", text: "referencias de pruebas CONFIRMED" },
        note: "Son llamadas léxicas a generate en pruebas; el colector no las ejecutó, solo las localizó.",
      }),
    ],
  };

  const medicion = {
    id: "medicion",
    title: "Medición del contexto",
    concept: {
      title: "Bytes, no tokens",
      text: "La medición compara el tamaño en bytes de los metadatos con el de los archivos completos citados. Es una reducción de tamaño, no una medida de comprensión ni de tokens.",
    },
    snippets: ["context-measurement"],
    beats: [
      beat({
        command: `PYTHONPATH=python python3 -m pudu_agent.transformers_report ${FIXTURE} --output-dir /tmp/pycon-transformers-report`,
        lines: [ok("informe JSON y Markdown generados desde un único objeto de evidencia"),
          out(`archivos citados: ${formatInt(reduction.cited_source_files)}`)],
        snippet: "context-measurement", find: ["paths = sorted"],
        status: { state: "run", text: "midiendo archivos citados" },
        note: "Primero se reúnen las rutas únicas que cita la evidencia.",
      }),
      beat({
        lines: [out(`metadatos de evidencia:     ${formatInt(reduction.evidence_metadata_bytes)} bytes`),
          out(`archivos completos citados: ${formatInt(reduction.cited_source_file_bytes)} bytes`)],
        snippet: "context-measurement", find: ["source_bytes +=", "compact_evidence"],
        status: { state: "ok", text: "dos tamaños comparables" },
        note: "Se suma el tamaño de cada archivo citado y se compara con el JSON compacto de la evidencia.",
        visual: { type: "bytes", metadata: reduction.evidence_metadata_bytes, source: reduction.cited_source_file_bytes,
          files: reduction.cited_source_files, percent: reduction.byte_reduction_percent },
      }),
      beat({
        lines: [ok(`reducción: ${formatDecimal(reduction.byte_reduction_percent, 2)} %`),
          warn("bytes, no tokens; no equivalencia semántica")],
        snippet: "context-measurement", find: ["reduction"],
        status: { state: "warn", text: "medición con salvedad explícita" },
        note: "El número es real y determinista, pero solo describe tamaño: no afirma que los metadatos valgan lo mismo que el código.",
        visual: { type: "bytes", metadata: reduction.evidence_metadata_bytes, source: reduction.cited_source_file_bytes,
          files: reduction.cited_source_files, percent: reduction.byte_reduction_percent },
      }),
      beat({
        command: `cmp /tmp/pycon-transformers-report/report.json ${REPORT_JSON}`,
        lines: [ok("sin diferencias")],
        snippet: "context-measurement", find: [],
        status: { state: "ok", text: "informe reproducible byte a byte" },
        note: "La misma entrada produce el mismo informe: la evidencia es reproducible, no una captura irrepetible.",
      }),
    ],
  };

  const stageBeats = stages.map((stage, index) => beat({
    command: index === 0 ? `jq -r '.stages[] | "\\(.name)\\t\\(.status)"' ${REPORT_JSON}` : null,
    lines: [{ kind: "stage", text: stageLine(stage) }],
    snippet: "report-stages", find: [stage.name],
    status: { state: stage.status === "NOT_RUN" ? "warn" : "ok", text: `${stage.label} · ${stage.status}` },
    note: stage.status === "NOT_RUN"
      ? "NOT_RUN no es un fallo: es la declaración explícita de lo que esta ejecución no hizo."
      : "Cada etapa conserva su estado real; completar una etapa no equivale a verificar la siguiente.",
    visual: { type: "stages", stages, revealed: index + 1 },
  }));
  const estados = {
    id: "estados",
    title: "Estados y límites",
    concept: {
      title: "Estados explícitos",
      text: "El informe distingue VERIFIED, COMPLETED y NOT_RUN. Lo que no se ejecutó se declara; así nadie confunde un análisis estático con una prueba de comportamiento.",
    },
    snippets: ["report-stages"],
    beats: [
      ...stageBeats,
      beat({
        lines: [warn("pruebas de runtime y análisis de modelo: NOT_RUN"),
          dim("El análisis estático no demuestra el impacto completo en tiempo de ejecución.")],
        snippet: "report-stages", find: ["NOT_RUN"],
        status: { state: "warn", text: "límites visibles" },
        note: "El runtime sigue abierto: despacho dinámico, registros y extensiones nativas requieren pruebas y trazas adicionales.",
        visual: { type: "stages", stages, revealed: stages.length },
      }),
    ],
  };

  for (const item of [identidad, ast, ubicaciones, medicion, estados]) item.disclaimer = DISCLAIMER;
  return { identidad, ast, ubicaciones, medicion, estados };
}

// ================================================================ PJ-007: local models with pudu-ai

// ---------------------------------------------------------------- number helpers

// Spanish number with at most `maxDigits` decimals and no trailing zeros (19,2 / 100 / 0,815).
export function formatNum(value, maxDigits = 2) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  const [whole, fraction = ""] = Math.abs(number).toFixed(maxDigits).split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  const decimals = fraction.replace(/0+$/, "");
  return `${number < 0 ? "-" : ""}${grouped}${decimals ? `,${decimals}` : ""}`;
}

const round2 = (value) => Math.round(value * 100) / 100;
const mean = (values) => values.reduce((sum, value) => sum + value, 0) / values.length;
const gbText = (value) => `${formatNum(value, 3)} GB`;

// ---------------------------------------------------------------- TypeScript highlighting

const TS_KEYWORDS = new Set(("const let var function return export import from type interface async await new if else for while of in as " +
  "extends implements class throw try catch finally default switch case break continue typeof instanceof void enum readonly " +
  "static public private protected this satisfies keyof").split(" "));
const TS_CONSTANTS = new Set(["true", "false", "null", "undefined", "NaN", "Infinity"]);
const TS_BUILTINS = new Set(("Record Promise Array Map Set Number String Boolean Math Date Error JSON Object number string boolean " +
  "unknown never any").split(" "));

export function highlightTypeScript(code) {
  const result = [];
  let inBlock = false;
  let inTemplate = false;
  let expectName = false;
  for (const line of String(code ?? "").split("\n")) {
    const tokens = [];
    let index = 0;
    if (inBlock) {
      const end = line.indexOf("*/");
      if (end < 0) { pushToken(tokens, "comment", line); result.push(tokens); continue; }
      pushToken(tokens, "comment", line.slice(0, end + 2));
      index = end + 2;
      inBlock = false;
    } else if (inTemplate) {
      const end = templateEnd(line, 0);
      if (end < 0) { pushToken(tokens, "string", line); result.push(tokens); continue; }
      pushToken(tokens, "string", line.slice(0, end + 1));
      index = end + 1;
      inTemplate = false;
    }
    while (index < line.length) {
      const char = line[index];
      const rest = line.slice(index);
      if (rest.startsWith("//")) { pushToken(tokens, "comment", rest); break; }
      if (rest.startsWith("/*")) {
        const end = line.indexOf("*/", index + 2);
        if (end < 0) { pushToken(tokens, "comment", rest); inBlock = true; index = line.length; }
        else { pushToken(tokens, "comment", line.slice(index, end + 2)); index = end + 2; }
        continue;
      }
      if (char === '"' || char === "'") {
        let cursor = index + 1;
        while (cursor < line.length && line[cursor] !== char) cursor += line[cursor] === "\\" ? 2 : 1;
        const stop = Math.min(cursor + 1, line.length);
        pushToken(tokens, "string", line.slice(index, stop));
        index = stop;
        continue;
      }
      if (char === "`") {
        const end = templateEnd(line, index + 1);
        if (end < 0) { pushToken(tokens, "string", rest); inTemplate = true; index = line.length; }
        else { pushToken(tokens, "string", line.slice(index, end + 1)); index = end + 1; }
        continue;
      }
      const number = /^(?:0[xX][0-9a-fA-F_]+|\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?)/.exec(rest);
      if (number && !/[A-Za-z_$]/.test(line[index - 1] || "")) {
        pushToken(tokens, "number", number[0]);
        index += number[0].length;
        continue;
      }
      const word = /^[A-Za-z_$][A-Za-z0-9_$]*/.exec(rest);
      if (word) {
        const text = word[0];
        let type = "plain";
        if (expectName) type = "def";
        else if (TS_KEYWORDS.has(text)) type = "keyword";
        else if (TS_CONSTANTS.has(text)) type = "const";
        else if (TS_BUILTINS.has(text)) type = "builtin";
        expectName = !expectName && (text === "function" || text === "class" || text === "interface");
        pushToken(tokens, type, text);
        index += text.length;
        continue;
      }
      if (!/\s/.test(char)) expectName = false;
      pushToken(tokens, "plain", char);
      index += 1;
    }
    result.push(tokens);
  }
  return result;
}

function templateEnd(line, from) {
  let cursor = from;
  while (cursor < line.length) {
    if (line[cursor] === "\\") cursor += 2;
    else if (line[cursor] === "`") return cursor;
    else cursor += 1;
  }
  return -1;
}

export function highlightCode(code, language = "python") {
  return language === "typescript" ? highlightTypeScript(code) : highlightPython(code);
}

// ---------------------------------------------------------------- estimates, memory and grades

export function gradeFromRatio(ratio, bands) {
  for (const band of bands) {
    if (band.max_ratio !== undefined && ratio <= band.max_ratio) return band.grade;
  }
  return bands.find((band) => band.max_ratio === undefined)?.grade ?? "F";
}

export function gradeFromThresholds(value, thresholds) {
  const ordered = Object.entries(thresholds).sort((a, b) => b[1] - a[1]);
  for (const [grade, limit] of ordered) {
    if (value >= limit) return grade;
  }
  return ordered[ordered.length - 1][0];
}

export function memoryVolume(snapshot) {
  const totalGb = snapshot.machine.memoryGb;
  let cursor = 0;
  const blocks = snapshot.models.map((entry) => {
    const gb = entry.size_bytes / 1e9;
    const block = { tag: entry.tag, gb, params: entry.catalog_params_billions, quantization: entry.quantization, x0: cursor, x1: cursor + gb };
    cursor += gb;
    return block;
  });
  return { totalGb, blocks, usedGb: cursor, freeGb: totalGb - cursor };
}

export function quantMorph(snapshot, tag, quants = ["F16", "Q8_0", "Q4_K_M"]) {
  const entry = snapshot.models.find((item) => item.tag === tag);
  if (!entry) return [];
  const { quantization_gb_per_billion: factors, grade_bands: bands } = snapshot.formulas.fit;
  const total = snapshot.machine.memoryGb;
  return quants.map((quant) => {
    const gb = round2(entry.catalog_params_billions * factors[quant]);
    const ratio = Math.round((gb / total) * 10000) / 10000;
    return { quant, factor: factors[quant], gb, ratio, grade: gradeFromRatio(ratio, bands) };
  });
}

export function scoreBreakdown(snapshot, run) {
  const { dimensions, grade_points: points } = snapshot.formulas.score;
  const rows = dimensions.map((item) => {
    const grade = run.grades?.[item.dimension];
    const measured = grade !== undefined;
    return {
      dimension: item.dimension,
      weight: item.weight,
      measured,
      grade: measured ? grade : null,
      points: measured ? points[grade] : null,
      contribution: measured ? points[grade] * item.weight : 0,
    };
  });
  const measuredWeight = rows.filter((row) => row.measured).reduce((sum, row) => sum + row.weight, 0);
  const weightedSum = rows.reduce((sum, row) => sum + row.contribution, 0);
  return { rows, measuredWeight, weightedSum, total: measuredWeight ? Math.round(weightedSum / measuredWeight) : null };
}

// ---------------------------------------------------------------- measured series

function runsOf(snapshot, tag) {
  return snapshot.benchmarks.filter((run) => run.model === tag);
}

export function estimateVsMeasured(snapshot) {
  return snapshot.models.map((entry) => {
    const runs = runsOf(snapshot, entry.tag);
    const measured = entry.measured && runs.length ? {
      tgMean: round2(mean(runs.map((run) => run.tg_tps))),
      tgMin: Math.min(...runs.map((run) => run.tg_tps)),
      tgMax: Math.max(...runs.map((run) => run.tg_tps)),
      ppMean: round2(mean(runs.map((run) => run.pp_tps))),
      peakMemoryMax: entry.measured.peak_memory_gb.max,
      peakRssMax: entry.measured.peak_rss_gb.max,
      peakSwapMax: entry.measured.peak_swap_gb.max,
      score: entry.measured.latest.score,
      grades: entry.measured.latest.grades,
      runs: runs.length,
      dates: entry.measured.measured_on,
    } : null;
    return {
      tag: entry.tag,
      estimated: { tps: entry.estimate.est_tokens_per_second, requiredGb: entry.estimate.required_gb, grade: entry.estimate.grade },
      measured,
    };
  });
}

// ---------------------------------------------------------------- particle streams

export function particleRate(tps, scale = 0.5) {
  return tps > 0 ? round2(tps * scale) : 0;
}

export function streamRates(snapshot) {
  return estimateVsMeasured(snapshot)
    .filter((row) => row.measured)
    .map((row) => ({ tag: row.tag, tg: row.measured.tgMean, pp: row.measured.ppMean, rate: particleRate(row.measured.tgMean) }));
}

const fract = (value) => value - Math.floor(value);

export function streamParticles(stream, time, max = 240) {
  const rate = Number(stream.rate);
  if (!(rate > 0)) return [];
  const travel = stream.travel ?? 1.8;
  const spread = stream.spread ?? 0.4;
  const seed = hashSeed(String(stream.id)) % 997;
  const place = (t, i) => {
    const jy = (fract(Math.sin((i + 1) * 12.9898 + seed) * 43758.5453) - 0.5) * 2 * spread;
    const jz = (fract(Math.sin((i + 1) * 78.233 + seed) * 12543.1357) - 0.5) * 2 * spread;
    return {
      t,
      position: [stream.from[0] + (stream.to[0] - stream.from[0]) * t, stream.from[1] + (stream.to[1] - stream.from[1]) * t + jy,
        stream.from[2] + (stream.to[2] - stream.from[2]) * t + jz],
    };
  };
  const particles = [];
  if (stream.burst) {
    const { on, period } = stream.burst;
    const count = Math.min(max, Math.max(1, Math.round(rate * on)));
    const local = time - Math.floor(time / period) * period;
    for (let i = 0; i < count; i += 1) {
      const age = local - (i / count) * on;
      const t = age / travel;
      if (age >= 0 && t <= 1) particles.push(place(t, i));
    }
    return particles;
  }
  const count = Math.min(max, Math.round(rate * travel));
  for (let i = 0; i < count; i += 1) {
    const phase = time / travel + i / count;
    particles.push(place(phase - Math.floor(phase), i));
  }
  return particles;
}

// ---------------------------------------------------------------- spec state (tweened scene description)

const BOX_KEYS = ["x", "y", "z", "w", "h", "d", "opacity"];
const SPEC_EPS = 1e-3;

export function createSpecState() {
  return { boxes: new Map(), camera: null, cameraTarget: null, streams: [], caption: "" };
}

const pickBox = (box) => Object.fromEntries(BOX_KEYS.map((key) => [key, box[key]]));

export function applySpec(state, spec, { instant = false } = {}) {
  const incoming = new Set(spec.boxes.map((box) => box.id));
  for (const box of spec.boxes) {
    const target = pickBox(box);
    const entry = state.boxes.get(box.id);
    if (!entry) {
      state.boxes.set(box.id, { meta: box, current: instant ? { ...target } : { ...target, opacity: 0 }, target, leaving: false });
    } else {
      entry.meta = box;
      entry.target = target;
      entry.leaving = false;
      if (instant) entry.current = { ...target };
    }
  }
  for (const [id, entry] of state.boxes) {
    if (incoming.has(id)) continue;
    if (instant) state.boxes.delete(id);
    else { entry.target = { ...entry.target, opacity: 0 }; entry.leaving = true; }
  }
  state.cameraTarget = { ...spec.camera, center: [...spec.camera.center] };
  if (!state.camera || instant) state.camera = { ...spec.camera, center: [...spec.camera.center] };
  state.streams = spec.streams;
  state.caption = spec.caption || "";
}

export function stepSpec(state, dt) {
  const k = dt > 0 ? 1 - Math.exp(-dt * 5) : 0;
  let animating = false;
  const ease = (from, to) => {
    const next = from + (to - from) * k;
    if (Math.abs(to - next) < SPEC_EPS) return to;
    animating = true;
    return next;
  };
  const boxes = [];
  for (const [id, entry] of [...state.boxes]) {
    for (const key of BOX_KEYS) entry.current[key] = ease(entry.current[key], entry.target[key]);
    if (entry.leaving && entry.current.opacity < 0.01) {
      state.boxes.delete(id);
      continue;
    }
    boxes.push({ ...entry.meta, ...entry.current });
  }
  if (state.camera && state.cameraTarget) {
    const from = state.camera;
    const to = state.cameraTarget;
    state.camera = {
      yaw: ease(from.yaw, to.yaw), pitch: ease(from.pitch, to.pitch), span: ease(from.span, to.span),
      center: from.center.map((value, i) => ease(value, to.center[i])),
    };
    if (Number.isFinite(to.distance)) {
      state.camera.distance = ease(Number.isFinite(from.distance) ? from.distance : to.distance, to.distance);
    }
  }
  return { boxes, camera: state.camera, streams: state.streams, animating };
}

export function cameraDistance(span, aspect, fovDegrees = 42) {
  const wide = Math.min(Math.max(Number(aspect) || 1, 0.3), 2.2);
  return (span / 2) / (Math.tan((fovDegrees * Math.PI) / 360) * wide) * 1.12;
}

// Where a box label is pinned (spec space) and how the text hangs from that point: centered above the box, or from
// its right edge growing to the left ("end") or to the right ("start"). The 3D view and the framing share this rule.
export function labelAnchor(box) {
  const x = box.anchor === "start" || box.anchor === "end" ? box.x + box.w / 2 : box.x;
  const y = box.y + (box.kind === "tag" ? 0 : box.h / 2);
  return { point: [x, y, box.z], align: box.anchor === "start" || box.anchor === "end" ? box.anchor : "center" };
}

const FIT_MARGIN = { left: 16, right: 16, top: 16, bottom: 28 };
const LABEL_GAP_PX = 6;
const LABEL_NUDGE_PX = 6;

// Camera that frames the whole content of one scene beat (every visible box corner plus the pixel footprint of its
// labels) inside a width x height canvas. Yaw and pitch stay as authored; the distance is bisected on the real
// perspective projection and the look-at point is re-centered on the content, so no row or label is clipped on any
// aspect ratio. Returns a camera ready for applySpec: { yaw, pitch, span, center (spec space), distance }.
export function fitCamera(spec, viewport = {}) {
  const width = Math.max(1, Number(viewport.width) || 600);
  const height = Math.max(1, Number(viewport.height) || 400);
  const fov = Number(viewport.fov) || 30;
  const charPx = Number(viewport.charPx) || 8.4;
  const linePx = Number(viewport.linePx) || 18;
  const margin = { ...FIT_MARGIN, ...(viewport.margin || {}) };
  const base = spec.camera;
  const fallback = () => ({ ...base, center: [...base.center], distance: cameraDistance(base.span, width / height, fov) });
  const boxes = spec.boxes.filter((box) => box.opacity > 0.05);
  if (!boxes.length) return fallback();

  const corners = [];
  const labels = [];
  for (const box of boxes) {
    for (const dx of [-1, 1]) for (const dy of [-1, 1]) for (const dz of [-1, 1]) {
      corners.push([box.x + (dx * box.w) / 2, box.y + (dy * box.h) / 2, -(box.z + (dz * box.d) / 2)]);
    }
    if (box.label) {
      const anchor = labelAnchor(box);
      labels.push({ point: [anchor.point[0], anchor.point[1], -anchor.point[2]], align: anchor.align, width: box.label.length * charPx });
    }
  }
  const lo = [0, 1, 2].map((axis) => Math.min(...corners.map((point) => point[axis])));
  const hi = [0, 1, 2].map((axis) => Math.max(...corners.map((point) => point[axis])));
  let target = lo.map((value, axis) => (value + hi[axis]) / 2);

  const cosPitch = Math.cos(base.pitch);
  const dir = [Math.sin(base.yaw) * cosPitch, Math.sin(base.pitch), Math.cos(base.yaw) * cosPitch];
  const forward = dir.map((value) => -value);
  const rightRaw = [-forward[2], 0, forward[0]];
  const rightLen = Math.hypot(...rightRaw) || 1;
  const right = rightRaw.map((value) => value / rightLen);
  const up = [
    right[1] * forward[2] - right[2] * forward[1],
    right[2] * forward[0] - right[0] * forward[2],
    right[0] * forward[1] - right[1] * forward[0],
  ];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const tanV = Math.tan((fov * Math.PI) / 360);
  const tanH = tanV * (width / height);
  const limits = { left: margin.left, right: width - margin.right, top: margin.top, bottom: height - margin.bottom };

  // Pixel bounding box of everything at a given look-at point and distance; null when something is behind the camera.
  const extents = (at, distance) => {
    const position = at.map((value, axis) => value + dir[axis] * distance);
    const project = (point) => {
      const rel = [point[0] - position[0], point[1] - position[1], point[2] - position[2]];
      const depth = dot(rel, forward);
      if (depth < 0.1) return null;
      return { x: (dot(rel, right) / (depth * tanH) * 0.5 + 0.5) * width, y: (-dot(rel, up) / (depth * tanV) * 0.5 + 0.5) * height };
    };
    const box = { minX: Infinity, maxX: -Infinity, minY: Infinity, maxY: -Infinity };
    const take = (x, y) => {
      box.minX = Math.min(box.minX, x); box.maxX = Math.max(box.maxX, x);
      box.minY = Math.min(box.minY, y); box.maxY = Math.max(box.maxY, y);
    };
    for (const point of corners) {
      const pixel = project(point);
      if (!pixel) return null;
      take(pixel.x, pixel.y);
    }
    for (const label of labels) {
      const pixel = project(label.point);
      if (!pixel) return null;
      const [left, rightEdge] = label.align === "end" ? [pixel.x - label.width, pixel.x]
        : label.align === "start" ? [pixel.x + LABEL_NUDGE_PX, pixel.x + LABEL_NUDGE_PX + label.width]
          : [pixel.x - label.width / 2, pixel.x + label.width / 2];
      take(left, pixel.y - LABEL_GAP_PX - linePx);
      take(rightEdge, pixel.y - LABEL_GAP_PX);
    }
    return box;
  };
  const fits = (found) => Boolean(found) && found.minX >= limits.left && found.maxX <= limits.right && found.minY >= limits.top && found.maxY <= limits.bottom;
  // Labels hang to one side of their anchor, so the box center is not the footprint center: at every candidate
  // distance the look-at point is re-centered on the pixel footprint (a few passes converge) before testing the fit.
  const centered = (distance) => {
    let at = target;
    for (let pass = 0; pass < 3; pass += 1) {
      const found = extents(at, distance);
      if (!found) return null;
      const shiftX = ((found.minX + found.maxX) / 2 - (limits.left + limits.right) / 2) / (width / 2) * tanH * distance;
      const shiftY = ((found.minY + found.maxY) / 2 - (limits.top + limits.bottom) / 2) / (height / 2) * tanV * distance;
      at = at.map((value, axis) => value + right[axis] * shiftX - up[axis] * shiftY);
    }
    const found = extents(at, distance);
    return found && fits(found) ? at : null;
  };
  let near = 1;
  let far = 400;
  if (!centered(far)) return fallback();
  for (let step = 0; step < 40; step += 1) {
    const middle = (near + far) / 2;
    if (centered(middle)) far = middle; else near = middle;
  }
  const distance = far;
  target = centered(distance);
  return { yaw: base.yaw, pitch: base.pitch, span: base.span, center: [target[0], target[1], -target[2]], distance };
}

// ---------------------------------------------------------------- scene specs (what the 3D and SVG views draw)

const MODEL_COLORS = ["#56b4e9", "#9de0bd", "#ffd18b", "#ff9f8a"];
const EST_COLOR = "#56b4e9";
const MEAS_COLOR = "#ffd18b";
const SWAP_COLOR = "#ff7a59";
const VOLUME_COLOR = "#9de0bd";

export const solid = (id, x, y, z, w, h, d, color, extra = {}) =>
  ({ id, kind: "block", x, y, z, w, h, d, color, opacity: 0.88, wire: false, label: "", ...extra });
export const outline = (id, x, y, z, w, h, d, color, extra = {}) =>
  ({ id, kind: "volume", x, y, z, w, h, d, color, opacity: 0.12, wire: true, label: "", ...extra });
export const tag = (id, x, y, z, label, extra = {}) =>
  ({ id, kind: "tag", x, y, z, w: 0.01, h: 0.01, d: 0.01, color: "#e9f0eb", opacity: 1, wire: false, label, ...extra });

function memorySpecs(snapshot) {
  const volume = memoryVolume(snapshot);
  const half = volume.totalGb / 2;
  const bar = 3;
  const colorOf = (index) => MODEL_COLORS[index % MODEL_COLORS.length];
  const camera = { yaw: -0.4, pitch: 0.34, span: 19, center: [0, 0, 0] };
  const frame = outline("volume", 0, 0, 0, volume.totalGb, 3.3, 3.3, VOLUME_COLOR,
    { label: `Memoria unificada · ${formatNum(volume.totalGb)} GB` });
  const focusTag = "qwen3:8b";
  const morph = quantMorph(snapshot, focusTag);
  const blocksAt = (override = {}) => volume.blocks.map((block, index) => {
    const base = solid(`block:${block.tag}`, -half + (block.x0 + block.x1) / 2, 0, 0, block.gb, bar, bar, colorOf(index),
      { label: `${block.tag} · ${gbText(block.gb)}` });
    return { ...base, ...(override[block.tag] || {}) };
  });
  const legend = [{ color: VOLUME_COLOR, label: "memoria unificada" },
    ...volume.blocks.map((block, index) => ({ color: colorOf(index), label: block.tag }))];
  const inventory = {
    camera,
    legend,
    boxes: [frame, ...blocksAt()],
    streams: [],
    caption: `Los ${formatNum(volume.blocks.length)} modelos instalados ocupan ${gbText(volume.usedGb)} de los ${formatNum(volume.totalGb)} GB de memoria unificada; quedan ${gbText(volume.freeGb)} libres para el sistema y todo lo demás.`,
  };
  const morphStep = (step) => {
    const dim = Object.fromEntries(volume.blocks.filter((block) => block.tag !== focusTag)
      .map((block) => [block.tag, { opacity: 0.16, label: "" }]));
    const detail = morph[step];
    const model = snapshot.models.find((item) => item.tag === focusTag);
    return {
      camera,
      legend,
      boxes: [frame, ...blocksAt({
        ...dim,
        [focusTag]: {
          x: -half + detail.gb / 2, w: detail.gb, opacity: 0.92,
          label: `${focusTag} en ${detail.quant} · ${formatNum(model.catalog_params_billions)} × ${formatNum(detail.factor)} = ${formatNum(detail.gb)} GB`,
        },
      })],
      streams: [],
      caption: `${focusTag} en ${detail.quant}: ${formatNum(model.catalog_params_billions)} mil millones de parámetros × ${formatNum(detail.factor)} GB por mil millones = ${formatNum(detail.gb)} GB, un ${formatNum(detail.ratio * 100, 1)} % de la memoria.`,
    };
  };
  const ratio = {
    camera: { ...camera, span: 20 },
    legend: [...legend, { color: "#ffffff", label: "contorno = estimado" }],
    boxes: [
      frame,
      ...blocksAt(Object.fromEntries(volume.blocks.map((block) => [block.tag, { label: "", opacity: 0.55 }]))),
      ...snapshot.models.map((entry, index) => outline(`est:${entry.tag}`, -half + entry.estimate.required_gb / 2, 0, 0, entry.estimate.required_gb, 3.5 + index * 1.2, 3.9, colorOf(index), {
        opacity: 0.2,
        label: `${entry.tag}: ${formatNum(entry.estimate.required_gb)} ÷ ${formatNum(volume.totalGb)} = ${formatNum(entry.estimate.required_gb / volume.totalGb, 2)} · ${entry.estimate.grade}`,
      })),
    ],
    streams: [],
    caption: `El estimado usa ratio = tamaño requerido ÷ memoria total. Con ${formatNum(volume.totalGb)} GB, ${focusTag} da ${formatNum(morph[2].gb)} ÷ ${formatNum(volume.totalGb)} = ${formatNum(morph[2].ratio, 2)}, grado ${morph[2].grade}.`,
  };
  return [inventory, morphStep(0), morphStep(1), morphStep(2), ratio];
}

function streamSpecs(snapshot) {
  const rates = streamRates(snapshot);
  const volume = memoryVolume(snapshot);
  const lane = (tagName, z, color) => {
    const rate = rates.find((item) => item.tag === tagName);
    const block = volume.blocks.find((item) => item.tag === tagName);
    const width = Math.max(0.8, block.gb * 0.8);
    const right = -10 + width;
    return { rate, color, z, width, right, name: tagName, gb: block.gb };
  };
  const qwen = lane("qwen3:8b", -3.2, MEAS_COLOR);
  const gemma = lane("gemma3:1b", 3.2, EST_COLOR);
  const gpuLeft = 5;
  const sources = (lanes, opacityByTag = {}) => lanes.map((entry) => solid(`src:${entry.name}`, -10 + entry.width / 2, 0, entry.z, entry.width, 2.4, 2.4, entry.color,
    { opacity: opacityByTag[entry.name] ?? 0.88, label: `Pesos de ${entry.name} · ${gbText(entry.gb)}` }));
  const gpu = solid("gpu", gpuLeft + 2, 0, 0, 4, 3.2, 10.4, "#c8a8ff", { opacity: 0.55, label: "GPU · Apple M4 (Metal)" });
  const camera = (cz) => ({ yaw: -0.22, pitch: 0.5, span: 23, center: [-1, 0, cz] });
  const tgStream = (entry) => ({ id: `tg:${entry.name}`, from: [entry.right, 0, entry.z], to: [gpuLeft, 0, entry.z], rate: particleRate(entry.rate.tg), travel: 1.8, color: entry.color, spread: 0.45 });
  const streamLegend = [{ color: qwen.color, label: "qwen3:8b" }, { color: gemma.color, label: "gemma3:1b" },
    { color: "#c8a8ff", label: "GPU" }, { color: "#ffffff", label: "una partícula = un token" }];
  const ppRate = particleRate(qwen.rate.pp, 0.12);
  const ppStream = { id: "pp:qwen3:8b", from: [qwen.right, 0, qwen.z], to: [gpuLeft, 0, qwen.z], rate: ppRate, travel: 0.7, color: "#fff3d6", spread: 0.6, burst: { on: 0.9, period: 3.2 } };
  return [
    {
      camera: camera(qwen.z),
      legend: streamLegend,
      boxes: [gpu, ...sources([qwen]),
        tag("rate:qwen3:8b", 0, 2.6, qwen.z, `pp · ${formatNum(qwen.rate.pp, 1)} t/s (ráfaga)`)],
      streams: [ppStream],
      caption: `Prompt (pp): ${qwen.name} procesa el prompt en paralelo, como una ráfaga de ${formatNum(qwen.rate.pp, 1)} t/s medidos.`,
    },
    {
      camera: camera(qwen.z),
      legend: streamLegend,
      boxes: [gpu, ...sources([qwen]),
        tag("rate:qwen3:8b", 0, 2.6, qwen.z, `tg · ${formatNum(qwen.rate.tg, 1)} t/s`)],
      streams: [tgStream(qwen)],
      caption: `Generación (tg): ${qwen.name} produce un token por vez a ${formatNum(qwen.rate.tg, 1)} t/s; cada token vuelve a leer sus ${gbText(qwen.gb)} de pesos.`,
    },
    {
      camera: camera(0),
      legend: streamLegend,
      boxes: [gpu, ...sources([qwen, gemma]),
        tag("rate:qwen3:8b", 0, 2.6, qwen.z, `${qwen.name} · tg ${formatNum(qwen.rate.tg, 1)} t/s`),
        tag("rate:gemma3:1b", 0, 2.6, gemma.z, `${gemma.name} · tg ${formatNum(gemma.rate.tg, 1)} t/s`)],
      streams: [tgStream(qwen), tgStream(gemma)],
      caption: `${gemma.name} pesa ${gbText(gemma.gb)} y genera a ${formatNum(gemma.rate.tg, 1)} t/s; ${qwen.name} pesa ${gbText(qwen.gb)} y genera a ${formatNum(qwen.rate.tg, 1)} t/s. Menos bytes por token, más tokens por segundo.`,
    },
  ];
}

function compareSpecs(snapshot) {
  const series = estimateVsMeasured(snapshot);
  const total = snapshot.machine.memoryGb;
  const half = total / 2;
  const scale = 0.06;
  const groupX = (index) => (index - (series.length - 1) / 2) * 7;
  const tgBoxes = [solid("floor", 0, -0.08, 0, 22, 0.16, 3, "#35504d", { opacity: 0.5 })];
  series.forEach((row, index) => {
    const x = groupX(index);
    const est = row.estimated.tps * scale;
    tgBoxes.push(solid(`est:${row.tag}`, x - 1.15, est / 2, 0, 1.8, est, 1.8, EST_COLOR, { label: formatNum(row.estimated.tps, 1) }));
    if (row.measured) {
      const meas = row.measured.tgMean * scale;
      tgBoxes.push(solid(`meas:${row.tag}`, x + 1.15, meas / 2, 0, 1.8, meas, 1.8, MEAS_COLOR, { label: formatNum(row.measured.tgMean, 1) }));
    } else {
      tgBoxes.push(outline(`meas:${row.tag}`, x + 1.15, 0.35, 0, 1.8, 0.7, 1.8, MEAS_COLOR, { opacity: 0.35, label: "sin medición" }));
    }
    tgBoxes.push(tag(`name:${row.tag}`, x, -0.9, -1.8, row.tag));
  });
  tgBoxes.push(tag("unit", 0, 7.2, 0, "valores en tokens por segundo"));
  const tgView = {
    camera: { yaw: -0.12, pitch: 0.2, span: 23, center: [0, 3, 0] },
    legend: [{ color: EST_COLOR, label: "estimado" }, { color: MEAS_COLOR, label: "medido (promedio de corridas)" }],
    boxes: tgBoxes,
    streams: [],
    caption: "Barras gemelas por modelo: a la izquierda lo que pudu-ai estima, a la derecha lo medido (promedio de las corridas registradas) en tokens por segundo. qwen3.5:4b no tiene barra medida.",
  };
  const rowZ = (index) => ((series.length - 1) / 2 - index) * 4.5;
  const memBoxes = [];
  series.forEach((row, index) => {
    const z = rowZ(index);
    memBoxes.push(outline(`vol:${row.tag}`, 0, 0, z, total, 1.2, 4.0, VOLUME_COLOR, { opacity: 0.1 }));
    memBoxes.push(tag(`name:${row.tag}`, -half - 0.6, 0.4, z - 1.4, row.tag, { anchor: "end" }));
    memBoxes.push(solid(`mem-est:${row.tag}`, -half + row.estimated.requiredGb / 2, 0, z - 1.4, row.estimated.requiredGb, 0.7, 0.9, EST_COLOR,
      { label: `estimado ${formatNum(row.estimated.requiredGb)} GB`, anchor: "start" }));
    if (row.measured) {
      memBoxes.push(solid(`rss:${row.tag}`, -half + row.measured.peakRssMax / 2, 0, z, row.measured.peakRssMax, 0.7, 0.9, MEAS_COLOR,
        { label: `proceso ${formatNum(row.measured.peakRssMax)} GB`, anchor: "start" }));
      memBoxes.push(solid(`sys:${row.tag}`, -half + row.measured.peakMemoryMax / 2, 0, z + 1.4, row.measured.peakMemoryMax, 0.7, 0.9, "#ff9f8a",
        { label: `sistema ${formatNum(row.measured.peakMemoryMax)} GB`, anchor: "end" }));
      memBoxes.push(solid(`swap:${row.tag}`, half + row.measured.peakSwapMax / 2, 0, z + 1.4, row.measured.peakSwapMax, 0.7, 0.9, SWAP_COLOR,
        { label: `swap ${formatNum(row.measured.peakSwapMax)} GB`, opacity: 0.95, anchor: "start" }));
    } else {
      memBoxes.push(tag(`none:${row.tag}`, 0, 0.9, z + 0.6, "solo estimado (sin medición)"));
    }
  });
  const memView = {
    camera: { yaw: -0.12, pitch: 0.95, span: 25, center: [1.5, 0, 0] },
    legend: [{ color: EST_COLOR, label: "estimado" }, { color: MEAS_COLOR, label: "proceso medido" },
      { color: "#ff9f8a", label: "sistema (pico)" }, { color: SWAP_COLOR, label: "swap, fuera del volumen" }],
    boxes: memBoxes,
    streams: [],
    caption: `Memoria frente al volumen de ${formatNum(total)} GB: lo estimado, lo que ocupó el proceso, el pico de memoria del sistema durante la corrida y el swap, dibujado fuera del volumen porque ya no cabía en memoria.`,
  };
  return [tgView, memView];
}


// ---------------------------------------------------------------- Gemma 4 smoke evidence (scene "senses" and the gemma chapter)

export const GEMMA_SMOKE_SCHEMA = "pudu.gemma4-smoke/v1";
const GEMMA_COLOR = "#d6a6ff";
const GEMMA_SENSES = [
  { probe: "text", label: "texto", color: "#56b4e9" },
  { probe: "vision", label: "imagen", color: "#9de0bd" },
  { probe: "tools", label: "tools", color: "#ffd18b" },
  { probe: "thinking", label: "thinking", color: "#ff9f8a" },
];

// Slips of the recorded vision answer that the chapter calls out. A slip is shown only while the committed evidence
// still contains its claim, so the callout can never describe an answer that is no longer in the data.
export const GEMMA_VISION_SLIPS = [
  { claim: "validación de axiomas", truth: "El código que muestra la captura (_validate_fixture) comprueba la identidad del fixture, no axiomas: si el repositorio no coincide con lo esperado, lanza «fixture identity mismatch»." },
  { claim: "valida_fixture", truth: "La función real se llama _validate_fixture, con guion bajo inicial y en inglés; el modelo escribió otro nombre." },
];

// Everything the Gemma 4 chapter shows, derived once from the smoke document; null when the document is unusable.
export function gemmaFacts(snapshot, smoke) {
  if (smoke?.schema !== GEMMA_SMOKE_SCHEMA || !smoke.model || !smoke.probes) return null;
  const params = Number.parseFloat(smoke.model.parameter_size);
  const factor = snapshot?.formulas?.fit?.quantization_gb_per_billion?.[smoke.model.quantization];
  const probes = smoke.probes;
  const generated = GEMMA_SENSES.reduce((sum, sense) => sum + (probes[sense.probe]?.eval_count ?? Number.NaN), 0);
  const gb = round2(params * factor);
  if (![params, factor, gb, generated, smoke.model.context_length].every(Number.isFinite)) return null;
  if (GEMMA_SENSES.some((sense) => !Number.isFinite(probes[sense.probe]?.tokens_per_second))) return null;
  return { model: smoke.model, probes, params, factor, gb, generated, context: smoke.model.context_length, totalGb: snapshot.machine.memoryGb };
}

function sensesSpecs(snapshot, smoke) {
  const facts = gemmaFacts(snapshot, smoke);
  if (!facts) return null;
  const { model: info, probes, params, factor, gb, generated, context, totalGb } = facts;
  const half = totalGb / 2;
  const tagName = info.tag;
  const rateOf = (probe) => probes[probe].tokens_per_second;

  const memoryCamera = { yaw: -0.4, pitch: 0.34, span: 19, center: [0, 0, 0] };
  const memoryLegend = [{ color: VOLUME_COLOR, label: "memoria unificada" }, { color: GEMMA_COLOR, label: `${tagName} (peso estimado)` }];
  const weights = {
    camera: memoryCamera,
    legend: memoryLegend,
    boxes: [
      outline("volume", 0, 0, 0, totalGb, 3.3, 3.3, VOLUME_COLOR, { label: `Memoria unificada · ${formatNum(totalGb)} GB` }),
      solid(`block:${tagName}`, -half + gb / 2, 0, 0, gb, 3, 3, GEMMA_COLOR,
        { label: `${tagName} · ${formatNum(params)} × ${formatNum(factor)} = ${formatNum(gb)} GB · estimado` }),
    ],
    streams: [],
    caption: `${tagName}: ${formatNum(params)} mil millones de parámetros en ${info.quantization} × ${formatNum(factor)} GB por mil millones = ${formatNum(gb)} GB estimados, un ${formatNum((gb / totalGb) * 100, 1)} % de los ${formatNum(totalGb)} GB. Es el mismo cálculo del capítulo de estimación, no un tamaño medido en disco.`,
  };

  const laneZ = [-6.4, -3.2, 0, 3.2, 6.4];
  const sourceX = -10;
  const gpuLeft = 4;
  const streams = [];
  const lanes = [];
  GEMMA_SENSES.forEach((sense, index) => {
    const z = laneZ[index];
    const tps = rateOf(sense.probe);
    lanes.push(solid(`in:${sense.probe}`, sourceX, 0, z, 1.6, 1.6, 1.6, sense.color, { opacity: 0.9 }),
      tag(`rate:${sense.probe}`, -3.2, 1.5, z, `${sense.label} · ${formatNum(tps, 1)} t/s`));
    streams.push({ id: `sense:${sense.probe}`, from: [sourceX + 0.8, 0, z], to: [gpuLeft, 0, z], rate: particleRate(tps), travel: 1.8, color: sense.color, spread: 0.4 });
  });
  lanes.push(
    outline("in:audio", sourceX, 0, laneZ[4], 1.6, 1.6, 1.6, "#ffffff", { opacity: 0.4 }),
    outline("lane:audio", (sourceX + 0.8 + gpuLeft) / 2, 0, laneZ[4], gpuLeft - sourceX - 0.8, 0.9, 0.9, "#ffffff", { opacity: 0.25 }),
    tag("rate:audio", -3.2, 1.5, laneZ[4], "audio · declarado, no probado"),
  );
  const flows = {
    camera: { yaw: -0.15, pitch: 0.9, span: 24, center: [-2, 0, 0] },
    legend: [...GEMMA_SENSES.map((sense) => ({ color: sense.color, label: sense.label })), { color: GEMMA_COLOR, label: tagName },
      { color: "#ffffff", label: "contorno = declarado, no probado" }],
    boxes: [
      solid(`block:${tagName}`, gpuLeft + 2, 0, 0, 4, 3.2, 14.4, GEMMA_COLOR, { opacity: 0.6, label: `${tagName} · ${formatNum(gb)} GB estimado` }),
      ...lanes,
    ],
    streams,
    caption: `Cuatro sentidos medidos en este equipo, en una corrida de humo, hacia el mismo modelo: texto ${formatNum(rateOf("text"), 1)}, imagen ${formatNum(rateOf("vision"), 1)}, tools ${formatNum(rateOf("tools"), 1)} y thinking ${formatNum(rateOf("thinking"), 1)} t/s de generación. El audio figura en las capacidades declaradas, pero no se probó.`,
  };

  const unit = 24 / Math.max(context, ...snapshot.models.map((entry) => entry.context_length));
  const rows = [{ tag: tagName, ctx: context, color: GEMMA_COLOR, declared: true }, ...snapshot.models.map((entry) => ({ tag: entry.tag, ctx: entry.context_length, color: EST_COLOR }))];
  const contextBoxes = [];
  rows.forEach((row, index) => {
    const z = ((rows.length - 1) / 2 - index) * 3.4;
    const width = row.ctx * unit;
    contextBoxes.push(
      outline(`ctx:${row.tag}`, -12 + width / 2, 0, z, width, 1.2, 1.2, row.color, { opacity: row.declared ? 0.35 : 0.2 }),
      tag(`name:${row.tag}`, -12.6, 0.2, z, row.tag, { anchor: "end" }),
      tag(`size:${row.tag}`, -12 + width + 0.6, 0.2, z, `${formatInt(row.ctx)} tokens`, { anchor: "start" }),
    );
    if (row.declared) {
      contextBoxes.push(solid("used", -12 + (generated * unit) / 2, 0, z, generated * unit, 1.2, 1.2, MEAS_COLOR, { opacity: 1 }),
        tag("used-tag", -12 + generated * unit, 1.3, z, `${formatInt(generated)} tokens generados (a escala)`, { anchor: "start" }));
    }
  });
  const contextView = {
    camera: { yaw: -0.12, pitch: 0.95, span: 27, center: [2, 0, 0] },
    legend: [{ color: GEMMA_COLOR, label: `${tagName} (declarado)` }, { color: EST_COLOR, label: "modelos instalados (declarado)" },
      { color: MEAS_COLOR, label: "tokens generados en la corrida" }],
    boxes: contextBoxes,
    streams: [],
    caption: `Contexto declarado por el modelo (no medido): ${formatInt(context)} tokens, dibujado junto al de los modelos instalados. Las cuatro pruebas generaron ${formatInt(generated)} tokens, un ${formatNum((generated / context) * 100, 2)} % de la ventana; esa cifra no incluye los tokens del prompt ni de la imagen.`,
  };
  return [weights, flows, contextView];
}

// ---------------------------------------------------------------- local + cloud design (scene "hybrid" and the hibrido chapter)

// Everything in this chapter is an illustrative design: nothing crosses a network and no cloud model runs. The only
// figures are the measured local ones from the Gemma 4 smoke evidence, so the scene is built from that evidence too.
export const HYBRID_LABEL = "diseño ilustrativo · no se ejecuta en esta charla";
const FRONTIER_COLOR = "#ff7a59";
const CLOUD_COLOR = "#8fb4ff";
const REDACT_COLOR = "#ffd18b";
const CHECK_COLOR = "#7fe0a8";
const REPO_COLOR = "#56b4e9";
const LOGS_COLOR = "#ff9f8a";
const SHOTS_COLOR = "#e8e3a0";

// Geometry shared by the four views: the machine volume ends at x = 4, the frontier plane sits at x = 4.6 and the
// cloud model is an outline beyond it. Lane z values line up with the rows of the local model block.
const HYBRID = { frontierX: 4.6, filterX: 2.6, modelX: -3, sourceX: -13, laneFrom: -12.2, laneTo: -4.5, cloudX: 11.5, cloudW: 5 };

function hybridBase(modelTag, { inputs = "labeled", filter = null, modelLabel = modelTag, dim = false } = {}) {
  const sourceOpacity = dim ? 0.3 : 0.9;
  const labelOf = (text) => (inputs === "labeled" ? text : "");
  const boxes = [
    outline("volume", -5.5, 0, 0, 19, 3.3, 15, VOLUME_COLOR),
    tag("tag:machine", -12, 1.9, -7.8, "Su equipo · todo local", { anchor: "start" }),
    solid("frontier", HYBRID.frontierX, 0, 0, 0.4, 4.4, 15, FRONTIER_COLOR, { opacity: 0.4 }),
    tag("tag:frontier", HYBRID.frontierX, 2.5, -7.8, "frontera"),
    outline("cloud", HYBRID.cloudX, 0, 0, HYBRID.cloudW, 3.2, 6, CLOUD_COLOR, { opacity: 0.35, label: "modelo en la nube" }),
    solid(`block:${modelTag}`, HYBRID.modelX, 0, 0, 3, 3, 12.6, GEMMA_COLOR, { opacity: dim ? 0.2 : 0.6, label: dim ? "" : modelLabel }),
    solid("input:repo", HYBRID.sourceX, 0, -3, 1.6, 1.6, 4.8, REPO_COLOR, { opacity: sourceOpacity, label: labelOf(dim ? "repositorio: se queda" : "código (repo)") }),
    solid("input:logs", HYBRID.sourceX, 0, 1.5, 1.6, 1.6, 1.8, LOGS_COLOR, { opacity: sourceOpacity, label: labelOf(dim ? "" : "logs") }),
    solid("input:screenshots", HYBRID.sourceX, 0, 4.5, 1.6, 1.6, 1.8, SHOTS_COLOR, { opacity: sourceOpacity, label: labelOf(dim ? "" : "capturas") }),
  ];
  if (filter) {
    boxes.push(solid("redaction-filter", HYBRID.filterX, 0, 0, 0.8, 3.4, 12.6, REDACT_COLOR, { opacity: filter === "dim" ? 0.18 : 0.55, label: filter === "dim" ? "" : "redacción" }));
  }
  return boxes;
}

function hybridSpecs(snapshot, smoke) {
  const facts = gemmaFacts(snapshot, smoke);
  if (!facts || !Number.isFinite(facts.probes.tools.wall_seconds)) return null;
  const { model: info, probes } = facts;
  const modelTag = info.tag;
  const rateOf = (probe) => probes[probe].tokens_per_second;
  const measured = (name, probe) => `${name} · ${formatNum(rateOf(probe), 1)} t/s medido`;
  const toolsSeconds = formatNum(probes.tools.wall_seconds, 1);
  const camera = { yaw: -0.15, pitch: 0.9, span: 30, center: [-1.5, 0, 0] };
  const key = [
    { color: VOLUME_COLOR, label: "su equipo (todo local)" }, { color: GEMMA_COLOR, label: `${modelTag} (local)` },
    { color: FRONTIER_COLOR, label: "frontera" }, { color: CLOUD_COLOR, label: "contorno = modelo en la nube, no se ejecuta" },
  ];
  const redactKey = { color: REDACT_COLOR, label: "filtro de redacción" };

  const lane = (id, z, probe, color) => ({ id: `local:${id}`, from: [HYBRID.laneFrom, 0, z], to: [HYBRID.laneTo, 0, z], rate: particleRate(rateOf(probe)), travel: 1.8, color, spread: 0.3 });
  const laneTag = (id, z, text) => tag(`rate:${id}`, -11.6, 1.2, z, text, { anchor: "start" });

  const anchor = {
    camera, legend: key,
    boxes: hybridBase(modelTag),
    streams: [],
    caption: `Su equipo guarda lo privado de la tarea (código del repositorio, logs y capturas) y corre ${modelTag}. La frontera marca lo que puede salir; el modelo en la nube queda fuera, dibujado solo como contorno porque no se ejecuta. ${HYBRID_LABEL}.`,
  };
  const triage = {
    camera, legend: [...key, redactKey, { color: "#ffffff", label: "flujo local a ritmo medido" }],
    boxes: [
      ...hybridBase(modelTag, { inputs: "plain", filter: "on", modelLabel: "" }),
      laneTag("extract", -4.5, measured("extraer", "text")),
      laneTag("tools", -1.5, `tools · ${formatNum(rateOf("tools"), 1)} t/s · ${toolsSeconds} s medido`),
      laneTag("classify", 1.5, measured("clasificar", "text")),
      laneTag("screenshots", 4.5, measured("capturas", "vision")),
    ],
    streams: [lane("extract", -4.5, "text", REPO_COLOR), lane("tools", -1.5, "tools", REPO_COLOR),
      lane("classify", 1.5, "text", LOGS_COLOR), lane("vision", 4.5, "vision", SHOTS_COLOR)],
    caption: `El trabajo barato o frecuente se queda dentro: extraer, clasificar, proponer llamadas a tools y revisar capturas. Los ritmos son los medidos con ${modelTag} en la corrida de humo (medido en este equipo); la llamada a tools tardó ${toolsSeconds} s a ${formatNum(rateOf("tools"), 1)} t/s. Un filtro de redacción vigila la frontera. ${HYBRID_LABEL}.`,
  };
  const escalation = {
    camera, legend: [...key, redactKey, { color: REDACT_COLOR, label: "paquete de evidencia (trazo ilustrativo)" }],
    boxes: [
      ...hybridBase(modelTag, { filter: "on", dim: true }),
      tag("tag:packet-a", 7, 1.5, -2.4, "solo evidencia redactada,"),
      tag("tag:packet-b", 7, 1.5, -4, "nunca el repositorio completo"),
    ],
    // The packet is a thin, sparse stream on purpose: the rate is a drawing choice, not a measurement.
    streams: [{ id: "packet", from: [3.2, 0, 0], to: [HYBRID.cloudX - HYBRID.cloudW / 2, 0, 0], rate: 1.2, travel: 2.4, color: REDACT_COLOR, spread: 0.12 }],
    caption: `Para razonamiento largo o síntesis amplia, un paquete pequeño cruza la frontera hacia el modelo en la nube: solo evidencia redactada, nunca el repositorio completo. El trazo es fino a propósito. ${HYBRID_LABEL}.`,
  };
  const verification = {
    camera, legend: [...key, { color: CHECK_COLOR, label: "comprobaciones locales" }, { color: "#ffffff", label: "persona que decide" }],
    boxes: [
      ...hybridBase(modelTag, { filter: "dim", dim: true, inputs: "plain" }),
      solid("checks", 0.3, 0, 0, 2.4, 2.4, 3, CHECK_COLOR, { opacity: 0.85, label: "AST · rg · pruebas" }),
      solid("human", 0.3, 0, 5.4, 1.8, 1.8, 1.8, "#ffffff", { opacity: 0.85, label: "decisión humana" }),
      tag("tag:answer", 8, 1.5, -3.6, "respuesta sin verificar"),
    ],
    streams: [
      { id: "answer", from: [HYBRID.cloudX - HYBRID.cloudW / 2, 0, 0], to: [1.6, 0, 0], rate: 1.2, travel: 2.4, color: CLOUD_COLOR, spread: 0.12 },
      { id: "decision", from: [0.3, 0, 1.2], to: [0.3, 0, 4.4], rate: 1.2, travel: 1.4, color: CHECK_COLOR, spread: 0.12 },
    ],
    caption: `La respuesta de la nube vuelve sin verificar. Validez estructural ≠ veracidad: comprobaciones deterministas locales (AST, rg, pruebas) la contrastan con el repositorio antes de que una persona decida. ${HYBRID_LABEL}.`,
  };
  return [anchor, triage, escalation, verification];
}

// ---------------------------------------------------------------- classification evaluation (scene "confusion" and the clasificar chapter)

export const CLASSIFY_DATASET_SCHEMA = "pudu.classify-dataset/v1";
export const CLASSIFY_EVAL_SCHEMA = "pudu.classify-eval/v1";
export const CLASSIFY_LABEL = "medido en este equipo · conjunto pequeño etiquetado a mano";
const CONFUSION_OK_COLOR = "#7fe0a8";
const CONFUSION_ERROR_COLOR = "#ff7a59";
const CONFUSION = { pitch: 2.2, bar: 1.5, unit: 0.9, gap: 4 };
const CLASSIFY_CONDITIONS = ["greedy", "same_seed", "different_seed"];

// "7.5B" and "999.89M" as billions of parameters, so the chapter can tell the bigger model from the smaller one.
function sizeInBillions(text) {
  const match = /^([\d.]+)\s*([MB])$/i.exec(String(text ?? ""));
  return match ? Number(match[1]) / (match[2].toUpperCase() === "M" ? 1000 : 1) : Number.NaN;
}

const usableEvaluation = (entry, labels, items) => {
  if (!entry || typeof entry.tag !== "string" || !Array.isArray(entry.predictions) || entry.predictions.length !== items.length) return false;
  const confusion = entry.confusion;
  const square = Array.isArray(confusion?.matrix) && confusion.matrix.length === labels.length
    && confusion.matrix.every((row) => Array.isArray(row) && row.length === labels.length && row.every(Number.isFinite));
  if (!square || confusion.labels?.join("|") !== labels.join("|") || !Array.isArray(entry.per_class) || entry.per_class.length !== labels.length) return false;
  if (!entry.predictions.every((item, index) => item.id === items[index].id && item.gold === items[index].gold && Array.isArray(item.greedy) && typeof item.raw === "string")) return false;
  const numbers = [entry.valid?.count, entry.valid?.total, entry.valid?.rate, entry.accuracy?.valid, entry.accuracy?.all, entry.latency?.p50, entry.latency?.p95,
    entry.throughput?.tokens_per_second, entry.warmup_seconds, entry.wall_seconds_total, entry.calls, sizeInBillions(entry.parameter_size),
    ...CLASSIFY_CONDITIONS.flatMap((key) => [entry.repeatability?.[key]?.identical, entry.repeatability?.[key]?.total, entry.repeatability?.[key]?.share])];
  return numbers.every(Number.isFinite);
};

// Everything the classification chapter shows, derived once from the two evidence documents; null when they are unusable.
export function classifyFacts(classify) {
  const dataset = classify?.dataset;
  const evaluation = classify?.evaluation;
  if (dataset?.schema !== CLASSIFY_DATASET_SCHEMA || evaluation?.schema !== CLASSIFY_EVAL_SCHEMA) return null;
  const { labels, items } = dataset;
  if (!Array.isArray(labels) || labels.length < 2 || !Array.isArray(items) || !items.length || !Array.isArray(evaluation.models)) return null;
  if (!Number.isFinite(evaluation.settings?.repeats) || !Number.isFinite(evaluation.settings?.temperature_sampling) || !Number.isFinite(evaluation.settings?.seed)) return null;
  const models = evaluation.models.filter((entry) => usableEvaluation(entry, labels, items));
  if (models.length < 2) return null;
  const bySize = [...models].sort((a, b) => sizeInBillions(b.parameter_size) - sizeInBillions(a.parameter_size));
  const [big, small] = [bySize[0], bySize[bySize.length - 1]];
  if (!(sizeInBillions(big.parameter_size) > sizeInBillions(small.parameter_size))) return null;
  const correctOf = (entry) => labels.reduce((sum, _, index) => sum + entry.confusion.matrix[index][index], 0);
  return { dataset, evaluation, labels, items, count: items.length, settings: evaluation.settings, big, small, correctOf };
}

export const spanishList = (names) => (names.length > 1 ? `${names.slice(0, -1).join(", ")} y ${names[names.length - 1]}` : names[0] || "");
const sizeText = (text) => String(text).replace(".", ",");

// Row labels (gold) run away from the viewer, column labels (what the model answered) run across the front edge.
function confusionGrid(entry, labels, centerX, { rowLabels, count, correct }) {
  const { pitch, bar, unit } = CONFUSION;
  const n = labels.length;
  const half = (n - 1) / 2;
  const front = -(n / 2) * pitch - 0.9;
  const boxes = [solid(`floor:${entry.tag}`, centerX, -0.1, 0, n * pitch, 0.2, n * pitch, "#35504d", { opacity: 0.5 })];
  labels.forEach((gold, row) => labels.forEach((predicted, column) => {
    const total = entry.confusion.matrix[row][column];
    if (!total) return;
    const height = total * unit;
    boxes.push(solid(`cell:${entry.tag}:${gold}:${predicted}`, centerX + (column - half) * pitch, height / 2, (half - row) * pitch, bar, height, bar,
      row === column ? CONFUSION_OK_COLOR : CONFUSION_ERROR_COLOR, { label: String(total) }));
  }));
  labels.forEach((name, column) => boxes.push(tag(`col:${entry.tag}:${name}`, centerX + (column - half) * pitch, 0, front - (column % 2) * 1.3, name)));
  if (rowLabels) {
    labels.forEach((name, row) => boxes.push(tag(`row:${entry.tag}:${name}`, centerX - (n / 2) * pitch - 0.5, 0, (half - row) * pitch, name, { anchor: "end" })));
    boxes.push(tag(`axis-rows:${entry.tag}`, centerX - (n / 2) * pitch - 0.5, 0, (n / 2) * pitch + 0.9, "etiqueta de referencia ↓", { anchor: "end" }));
  }
  boxes.push(tag(`axis-columns:${entry.tag}`, centerX, 0, front - 3.2, "respuesta del modelo →"));
  boxes.push(tag(`title:${entry.tag}`, centerX, 0, (n / 2) * pitch + 3.2, `${entry.tag} · ${correct} de ${count}`));
  return boxes;
}

function confusionSummary(entry, labels, count, correct) {
  const matrix = entry.confusion.matrix;
  const errors = count - correct;
  const never = entry.per_class.filter((item) => item.predicted === 0).map((item) => item.label);
  const top = entry.per_class.reduce((best, item) => (item.predicted > best.predicted ? item : best), entry.per_class[0]);
  const neverText = never.length ? ` Nunca respondió ${spanishList(never)}.` : "";
  return `${entry.tag}: ${correct} de ${count} títulos caen en la diagonal (acierto, verde); ${errors === 1 ? "el otro es una confusión" : `los otros ${errors} son confusiones`} (naranja).${neverText} La categoría más respondida fue ${top.label} (${top.predicted} respuestas) (${CLASSIFY_LABEL}).`;
}

function confusionSpecs(classify) {
  const facts = classifyFacts(classify);
  if (!facts) return null;
  const { labels, count, big, small, correctOf } = facts;
  const legend = [{ color: CONFUSION_OK_COLOR, label: "acierto (diagonal)" }, { color: CONFUSION_ERROR_COLOR, label: "confusión (fuera de la diagonal)" }];
  const camera = { yaw: -0.18, pitch: 0.95, span: 20, center: [0, 0, 0] };
  const single = (entry) => ({
    camera, legend,
    boxes: confusionGrid(entry, labels, 0, { rowLabels: true, count, correct: correctOf(entry) }),
    streams: [], caption: confusionSummary(entry, labels, count, correctOf(entry)),
  });
  const side = (labels.length * CONFUSION.pitch) / 2 + CONFUSION.gap / 2;
  const both = {
    camera: { yaw: -0.15, pitch: 1.0, span: 34, center: [0, 0, 0] }, legend,
    boxes: [...confusionGrid(big, labels, -side, { rowLabels: true, count, correct: correctOf(big) }),
      ...confusionGrid(small, labels, side, { rowLabels: false, count, correct: correctOf(small) })],
    streams: [],
    caption: `Mismas filas y misma escala: ${big.tag} acierta ${correctOf(big)} de ${count} y ${small.tag}, ${correctOf(small)} de ${count}. Compare cuánto verde hay en la diagonal (${CLASSIFY_LABEL}).`,
  };
  return [single(big), single(small), both];
}

export function buildSceneSpecs(snapshot, smoke = null, classify = null) {
  const specs = { memory: memorySpecs(snapshot), stream: streamSpecs(snapshot), compare: compareSpecs(snapshot) };
  const senses = smoke ? sensesSpecs(snapshot, smoke) : null;
  const hybrid = smoke ? hybridSpecs(snapshot, smoke) : null;
  const confusion = classify ? confusionSpecs(classify) : null;
  return { ...specs, ...(senses ? { senses } : {}), ...(hybrid ? { hybrid } : {}), ...(confusion ? { confusion } : {}) };
}

// amount in [-1, 1]: negative darkens toward black, positive lightens toward white.
export function shadeColor(hex, amount) {
  const match = /^#([0-9a-f]{6})$/i.exec(hex);
  if (!match) return hex;
  const value = Number.parseInt(match[1], 16);
  const target = amount < 0 ? 0 : 255;
  const weight = Math.min(1, Math.abs(amount));
  const channel = (shift) => {
    const base = (value >> shift) & 255;
    return Math.round(base + (target - base) * weight);
  };
  return `#${hex2(channel(16))}${hex2(channel(8))}${hex2(channel(0))}`;
}

// 2D oblique projection shared by the SVG fallback: +z recedes up and to the right.
export function projectOblique(point) {
  return { x: point[0] + point[2] * 0.3, y: -(point[1] + point[2] * 0.45) };
}

// ---------------------------------------------------------------- recorded fixtures drawn by the Agent Lab chapter

// Recorded output of `pudu-ai repo graph` on tests/fixtures/repos/python-small (8 nodes, 9 edges).
export const FIXTURE_GRAPH = {
  nodes: [
    { id: "auth.py", kind: "file", x: 280, y: 34 },
    { id: "auth", kind: "module", x: 60, y: 124 },
    { id: "authenticate", kind: "function", x: 190, y: 124 },
    { id: "check", kind: "function", x: 390, y: 124 },
    { id: "UserService", kind: "class", x: 520, y: 124 },
    { id: "validate_user", kind: "function", x: 290, y: 212 },
    { id: "bool", kind: "name", x: 210, y: 284 },
    { id: "strip", kind: "name", x: 370, y: 284 },
  ],
  edges: [
    { source: "auth.py", target: "auth", type: "definitions" },
    { source: "auth.py", target: "validate_user", type: "definitions" },
    { source: "auth.py", target: "authenticate", type: "definitions" },
    { source: "auth.py", target: "UserService", type: "definitions" },
    { source: "auth.py", target: "check", type: "definitions" },
    { source: "validate_user", target: "bool", type: "calls" },
    { source: "validate_user", target: "strip", type: "calls" },
    { source: "authenticate", target: "validate_user", type: "calls" },
    { source: "check", target: "validate_user", type: "calls" },
  ],
};

// Mirrors docs/diagrams/local-task-worker-flow.json (the HTML diagram itself is not served by the demo).
export const WORKER_FLOW = {
  lanes: ["cli", "runtime", "evidence"],
  laneLabels: { cli: "Interfaz local", runtime: "Runtime local", evidence: "Evidencia" },
  nodes: [
    { id: "cli", lane: "cli", col: 0, label: "Pudu CLI", sublabel: "task run", tag: "5 tipos" },
    { id: "analyze", lane: "runtime", col: 1, label: "Analizar", sublabel: "tipo → esfuerzo", tag: "reglas fijas" },
    { id: "context", lane: "runtime", col: 2, label: "Contexto", sublabel: "8 arch. · 12 KB · 48 KB", tag: "solo lectura" },
    { id: "router", lane: "runtime", col: 3, label: "Ruteo local", sublabel: "explícito o historial", tag: "sin cloud" },
    { id: "worker", lane: "runtime", col: 4, label: "Ollama local", sublabel: "HTTP · 127.0.0.1", tag: "sin shell / edición" },
    { id: "verify", lane: "evidence", col: 4, label: "Verificación", sublabel: "JSON / campos pedidos", tag: "no valida hechos" },
    { id: "telemetry", lane: "evidence", col: 5, label: "Telemetría", sublabel: "repo local · agregados", tag: "sin cuerpos" },
    { id: "result", lane: "cli", col: 5, label: "Respuesta JSON", sublabel: "contenido o error", tag: "schema v1" },
  ],
  edges: [
    { from: "cli", to: "analyze", label: "TaskRequest" },
    { from: "analyze", to: "context", label: "tarea + repo" },
    { from: "context", to: "router", label: "fragmentos acotados" },
    { from: "router", to: "worker", label: "modelo instalado" },
    { from: "worker", to: "verify", label: "salida del modelo" },
    { from: "verify", to: "telemetry", label: "resultado y métricas" },
    { from: "telemetry", to: "result", label: "JSON éxito / fallo" },
  ],
};

// ---------------------------------------------------------------- recorded playback for the pudu-ai chapters

const DIMENSION_ES = { speed: "velocidad", memory: "memoria", energy: "energía", thermal: "térmico", swap: "swap" };
const dimensionEs = (key) => DIMENSION_ES[key] || key;
const PUDU = "npm run pudu-ai -- ";
const NO_NET = "--json --no-network";

export function pbeat(partial) {
  return beat({ view: "terminal", scene: null, ...partial });
}

export const sceneBeat = (kind, step, note) =>
  pbeat({ view: "scene", scene: { kind, step }, note, status: null });

// ---------------------------------------------------------------- measured RAM table (gemma chapter, "¿Entra en mi máquina?")

export const MEMORY_SCHEMA = "pudu.model-memory/v1";
const MEMORY_LABEL = "medido en este equipo · RSS de llama-server";
const PRESSURE_NAMES = { 1: "normal", 2: "advertencia", 4: "crítica" };
const contextLabel = (tokens) => (tokens % 1024 === 0 ? `${tokens / 1024}K` : formatInt(tokens));
const memoryOk = (run) => run?.status === "ok" && Number.isFinite(run.rss_gb);
const roundGb = (value) => Math.round(value * 100) / 100;

// Everything the memory beat shows, derived once from the memory document; null when it is unusable.
export function memoryFacts(memory) {
  if (memory?.schema !== MEMORY_SCHEMA || !Array.isArray(memory.models) || !Array.isArray(memory.contexts)) return null;
  const contexts = memory.contexts.filter(Number.isFinite);
  const total = memory.system?.before?.total_ram_gb;
  const models = memory.models.filter((item) => typeof item?.tag === "string" && Array.isArray(item.runs));
  if (contexts.length < 2 || !Number.isFinite(total) || !models.some((item) => item.runs.some(memoryOk))) return null;
  return { memory, models, low: contexts[0], high: contexts[contexts.length - 1], total };
}

function buildMemoryBeat(memory, focusTag) {
  const facts = memoryFacts(memory);
  if (!facts) return null;
  const { models, low, high, total } = facts;
  const runAt = (item, context) => item.runs.find((run) => run.requested_context === context);
  const cell = (item, context) => {
    const run = runAt(item, context);
    if (!run) return "—";
    if (!memoryOk(run)) return "falló";
    return `${formatNum(run.rss_gb, 2)} GB${run.capped ? ` (tope ${contextLabel(run.num_ctx)})` : ""}`;
  };
  const processor = (item) => [...new Set(item.runs.filter(memoryOk).map((run) => run.processor).filter(Boolean))].join(" / ") || "—";
  const rows = models.map((item) => [item.tag, cell(item, low), cell(item, high), processor(item)]);

  // 1. The declared window of the chapter's model is not a tested one.
  const focus = models.find((item) => item.tag === focusTag)
    || models.reduce((best, item) => ((item.context_length || 0) > (best.context_length || 0) ? item : best), models[0]);
  const declared = `La ventana de ${formatInt(focus.context_length)} tokens de ${focus.tag} es un dato declarado, no probado en este equipo: aquí solo se midió con ${contextLabel(low)} y ${contextLabel(high)}.`;

  // 2. Two large models do not fit together: compare the two biggest measured figures with the machine RAM.
  const pairSum = (context) => {
    const sizes = models.map((item) => runAt(item, context)).filter(memoryOk).map((run) => run.rss_gb).sort((a, b) => b - a);
    return sizes.length >= 2 ? roundGb(sizes[0] + sizes[1]) : null;
  };
  const sums = [pairSum(low), pairSum(high)];
  const together = sums.every(Number.isFinite)
    ? `Mantenga un modelo cargado a la vez: los dos modelos más grandes suman ${formatNum(sums[0], 2)} GB a ${contextLabel(low)} y ${formatNum(sums[1], 2)} GB a ${contextLabel(high)}, frente a ${formatNum(total)} GB de RAM que además usa el sistema.`
    : `Mantenga un modelo cargado a la vez: la RAM de la máquina es de ${formatNum(total)} GB y el sistema también la usa.`;

  // 3. Pre-warm, with the load seconds measured for the chapter's model.
  const loads = focus.runs.filter(memoryOk).map((run) => run.load_seconds).filter(Number.isFinite);
  const range = loads.length ? (Math.min(...loads) === Math.max(...loads) ? `${formatNum(loads[0], 1)} s` : `entre ${formatNum(Math.min(...loads), 1)} y ${formatNum(Math.max(...loads), 1)} s`) : null;
  const prewarm = range
    ? `Precaliente ${focus.tag} antes de mostrarlo: en esta medición la carga tardó ${range}, según el contexto.`
    : `Precaliente ${focus.tag} antes de mostrarlo: la primera carga tarda.`;

  // 4. Swap and memory pressure at capture time, and the advice to measure again.
  const { before, after } = memory.system;
  const runs = models.flatMap((item) => item.runs.filter(memoryOk).map((run) => ({ item, run })));
  const levels = [...runs.map(({ run }) => run.pressure_level), before.pressure_level, after.pressure_level].filter(Number.isFinite);
  const peak = Math.max(...levels, 1);
  const peakRun = runs.find(({ run }) => run.pressure_level === peak);
  const peakName = PRESSURE_NAMES[peak] || "desconocida";
  const swapText = Number.isFinite(before.swap_used_gb) && Number.isFinite(after.swap_used_gb) && Number.isFinite(before.swap_total_gb)
    ? `Al medir, el swap usado pasó de ${formatNum(before.swap_used_gb)} a ${formatNum(after.swap_used_gb)} GB de ${formatNum(before.swap_total_gb)} GB; `
    : "Al medir, el swap no se pudo leer; ";
  const pressureText = peak > 1
    ? `la presión de memoria llegó a «${peakName}»${peakRun ? ` con ${peakRun.item.tag} a ${contextLabel(peakRun.run.requested_context)}` : ""}.`
    : "la presión de memoria se mantuvo en «normal».";
  const swap = `${swapText}${pressureText} Vuelva a medir el día de la charla, con las aplicaciones pesadas cerradas.`;

  const columns = ["Modelo", `RAM a ${contextLabel(low)}`, `RAM a ${contextLabel(high)}`, "Procesador"];
  return pbeat({
    command: "PYTHONPATH=python python3 -m pudu_agent.model_memory_probe",
    lines: [
      dim(`captura del ${memory.captured} · ${memory.machine} · Ollama ${memory.ollama_version}`),
      ...rows.map((row) => out(`${row[0].padEnd(11)} ${contextLabel(low)} ${row[1]} · ${contextLabel(high)} ${row[2]} · ${row[3]}`)),
      dim(MEMORY_LABEL),
      warn(declared),
      warn(together),
      warn(prewarm),
      warn(swap),
    ],
    visual: {
      type: "table",
      title: "¿Entra en mi máquina?",
      columns,
      rows,
      caption: MEMORY_LABEL,
    },
    status: { state: "warn", text: "¿Entra en mi máquina? Un modelo a la vez" },
    note: `La tabla muestra la memoria que el proceso llama-server tenía residente con cada modelo instalado, uno por vez, ${MEMORY_LABEL}. La cifra de «ollama ps» no sirve para esto: es el tamaño de los pesos, no la memoria que el modelo ocupa en ejecución.`,
  });
}

// ---------------------------------------------------------------- recorded playback for the Gemma 4 chapter

const answerLines = (answer) => String(answer).split("\n").filter((line) => line.trim()).map((line) => out(line));
const SMOKE_LABEL = "medido en este equipo · una corrida de humo";

function buildGemmaTranscript(snapshot, smoke, memory = null) {
  const facts = gemmaFacts(snapshot, smoke);
  if (!facts) return null;
  const { model: info, probes, params, factor, gb, generated, context, totalGb } = facts;
  const tps = (probe) => formatNum(probes[probe].tokens_per_second, 1);
  const seconds = (probe) => `${formatNum(probes[probe].wall_seconds, 1)} s`;
  const stats = (probe) => `${tps(probe)} t/s · ${formatInt(probes[probe].eval_count)} tokens · ${seconds(probe)} de pared`;
  const slips = GEMMA_VISION_SLIPS.filter((slip) => String(probes.vision.answer).includes(slip.claim));
  const call = probes.tools.tool_calls?.[0] || null;
  const callJson = call ? JSON.stringify({ name: call.name, arguments: { pattern: call.arguments.pattern, path: call.arguments.path } }) : "";
  const image = smoke.image || {};
  const capabilities = (info.capabilities || []).join(", ");

  const transcript = {
    id: "gemma",
    title: "Un modelo local, varios sentidos",
    concept: {
      title: "Un solo modelo, varias entradas",
      text: `${info.tag} es multimodal: además de texto, sus capacidades declaradas incluyen imagen, llamadas a herramientas, thinking y audio. Aquí se prueban cuatro, en una corrida de humo en este equipo; el audio no se probó.`,
    },
    snippets: ["gemma-probe-payload", "gemma-tokens-per-second"],
    beats: [
      sceneBeat("senses", 0,
        `El peso de ${info.tag} se estima como en el capítulo de estimación: ${formatNum(params)} mil millones de parámetros en ${info.quantization} × ${formatNum(factor)} GB por mil millones = ${formatNum(gb)} GB, un ${formatNum((gb / totalGb) * 100, 1)} % de la memoria. Es un estimado, no un tamaño medido en disco.`),
      sceneBeat("senses", 1,
        `Texto, imagen, tools y thinking entran al mismo modelo; cada flujo se anima a su velocidad de generación (${SMOKE_LABEL}). El audio aparece como contorno: declarado, no probado (las capacidades lo listan, pero no se ejercitó).`),
      sceneBeat("senses", 2,
        `La ventana de contexto declarada es de ${formatInt(context)} tokens. Las cuatro pruebas generaron ${formatInt(generated)} tokens, un ${formatNum((generated / context) * 100, 2)} % de la ventana, sin contar los tokens del prompt ni de la imagen. Es un dato declarado y un conteo de esta corrida, no una prueba de contexto largo.`),
      pbeat({
        command: `PYTHONPATH=python python3 -m pudu_agent.gemma4_smoke --model ${info.tag}`,
        lines: [
          dim(`captura del ${smoke.captured} · ${smoke.machine} · Ollama ${smoke.ollama_version}`),
          dim(`capacidades declaradas: ${capabilities}`),
          out(`prompt (texto): ${probes.text.prompt}`),
          ...answerLines(probes.text.answer),
          ok(stats("text")),
          dim(SMOKE_LABEL),
        ],
        snippet: "gemma-tokens-per-second", find: ["eval_count", "eval_duration"],
        status: { state: "ok", text: "texto: una respuesta local" },
        note: `Texto: ${formatNum(probes.text.tokens_per_second, 1)} t/s y ${seconds("text")} de pared, ${SMOKE_LABEL}. La velocidad sale de eval_count entre eval_duration, que Ollama devuelve con cada respuesta. Es una sola corrida, no un benchmark.`,
      }),
      pbeat({
        lines: [
          out(`prompt (imagen ${formatInt(image.width)} × ${formatInt(image.height)} px): ${probes.vision.prompt}`),
          ...answerLines(probes.vision.answer),
          ok(stats("vision")),
          ...slips.map((slip) => warn(`lo que inventó: «${slip.claim}»`)),
          dim(SMOKE_LABEL),
        ],
        visual: {
          type: "vision",
          title: "La captura que recibió el modelo",
          src: `/api/presentation/${image.file}`,
          alt: "Captura de pantalla de esta misma presentación: el capítulo del modelo local en vivo, con un panel de código a la derecha.",
          width: image.width,
          height: image.height,
          slips,
          caption: "A la izquierda, la captura que recibió el modelo; a la derecha, lo que inventó al describirla.",
        },
        status: { state: "warn", text: "visión: describe, pero inventa" },
        note: `Visión: ${formatNum(probes.vision.tokens_per_second, 1)} t/s y ${seconds("vision")}, ${SMOKE_LABEL}. La descripción es razonable en conjunto, pero el modelo inventó detalles que la captura contradice. Es la misma idea de Validez estructural ≠ veracidad: una respuesta bien formada no es una respuesta correcta.`,
      }),
      pbeat({
        lines: [
          out(`prompt (tools): ${probes.tools.prompt}`),
          dim("herramienta ofrecida: search_code(pattern, path), definida por el programa"),
          ...(call
            ? [ok(probes.tools.answer ? "respuesta de texto y una llamada a herramienta" : "respuesta de texto: vacía; el modelo respondió con una llamada a herramienta"),
              out(callJson),
              ok("el modelo propone, el código ejecuta"),
              out(`el programa ejecutaría: rg -n "${call.arguments.pattern}" ${call.arguments.path}`),
              warn("no se ejecutó nada en esta corrida: el modelo nunca ejecuta comandos")]
            : [warn("el modelo no propuso ninguna llamada a herramienta en esta corrida")]),
          dim(`${stats("tools")} · ${SMOKE_LABEL}`),
        ],
        snippet: "gemma-probe-payload", find: ['payload["tools"]'],
        status: { state: "ok", text: "tools: propone, no ejecuta" },
        note: `Tools: ${formatNum(probes.tools.tokens_per_second, 1)} t/s y ${seconds("tools")}, ${SMOKE_LABEL}. El modelo devuelve el nombre de la herramienta y sus argumentos; es el programa el que decide si ejecuta algo, como la búsqueda con ripgrep del capítulo de Agent Lab.`,
      }),
      pbeat({
        lines: [
          out(`prompt (thinking): ${probes.thinking.prompt}`),
          ...answerLines(probes.thinking.answer),
          dim(`pensamiento previo: ${formatInt(probes.thinking.thinking_chars)} caracteres (el texto no se guarda ni se muestra, solo su longitud)`),
          ok(stats("thinking")),
          warn(`costo: ${seconds("thinking")} frente a ${seconds("text")} de la prueba de texto; otro prompt y más tokens generados (${formatInt(probes.thinking.eval_count)} frente a ${formatInt(probes.text.eval_count)}), así que no es una comparación controlada`),
          dim(SMOKE_LABEL),
        ],
        status: { state: "warn", text: "thinking: más lento a cambio de razonar" },
        note: `Thinking: el modelo razona antes de responder y esa espera se paga en tiempo: ${seconds("thinking")} en esta corrida. La velocidad por token (${formatNum(probes.thinking.tokens_per_second, 1)} frente a ${formatNum(probes.text.tokens_per_second, 1)} t/s) es parecida; el tiempo extra viene de generar más tokens.`,
      }),
      pbeat({
        lines: [
          ok("usos que se desprenden de lo mostrado (no se midieron aquí):"),
          out("· capturas de error: describir lo que se ve en pantalla (imagen)"),
          out("· agente local: proponer llamadas a herramientas con argumentos válidos (tools)"),
          out("· documentos privados: resumir texto sin que salga del equipo (texto)"),
          out("· listas de revisión: enumerar riesgos de un cambio (thinking)"),
          warn("límites: la visión puede equivocarse al leer texto (OCR) y alucinar detalles; esto es una sola corrida de humo, no es un benchmark; el audio no se probó"),
        ],
        visual: {
          type: "cards",
          title: "Para qué sirve en la práctica",
          cards: [
            { title: "Capturas de error", badge: "imagen", text: "Describir una pantalla o un error visible antes de buscar el código. Nombres y cifras exactas se verifican a mano: la descripción de esta captura inventó detalles." },
            { title: "Agente local", badge: "tools", text: "Proponer una llamada a herramientas con argumentos válidos; el programa decide si la ejecuta, sin enviar el repositorio fuera del equipo." },
            { title: "Documentos privados", badge: "texto", text: "Resumir o explicar texto que no debe salir del equipo. Una respuesta fluida no prueba que sea correcta." },
            { title: "Listas de revisión", badge: "thinking", text: "Enumerar riesgos de un cambio razonando antes de responder, a cambio de más tiempo de espera." },
            { title: "Límites de esta evidencia", badge: "límite", text: "La visión puede fallar al leer texto (OCR) y alucinar detalles. Es una sola corrida de humo en un equipo, no un benchmark, y el audio no se probó." },
          ],
        },
        status: { state: "warn", text: "usos plausibles, con límites" },
        note: "Cada uso sale de una capacidad que se vio funcionar una vez; ninguno se midió como tarea completa. Antes de confiar en un modelo para una tarea concreta, esa tarea se mide, como en el capítulo de elección.",
      }),
    ],
    concepts: [
      { title: "Medido y declarado", text: "Texto, imagen, tools y thinking se probaron en esta máquina, una vez cada uno. El audio y la ventana de contexto vienen de las capacidades declaradas por el modelo y no se probaron." },
      { title: "Validez estructural ≠ veracidad", text: "Una llamada a herramienta con JSON válido o una descripción bien escrita muestran que la forma es correcta. La corrección se verifica con el código y con revisión humana." },
    ],
  };
  // "¿Entra en mi máquina?" sits right before the practical uses; without usable memory evidence only this beat is dropped.
  const memoryBeat = buildMemoryBeat(memory, info.tag);
  if (memoryBeat) transcript.beats.splice(transcript.beats.length - 1, 0, memoryBeat);
  return transcript;
}

// ---------------------------------------------------------------- recorded playback for the local + cloud chapter

const policyRow = (criterion, target) => `${criterion.padEnd(38)}→ ${target}`;
// The redaction example is pinned against the real scrub() of pudu_agent.gemma4_smoke in the Python suite.
const REDACTION_BEFORE = "error en /Users/ana/proyecto/src/auth.py (blob sha256-cafebabedeadbeef) de ana";
const REDACTION_AFTER = "error en [path] (blob [blob]) de [user]";

function buildHybridTranscript(snapshot, smoke) {
  const facts = gemmaFacts(snapshot, smoke);
  if (!facts || !Number.isFinite(facts.probes.tools.wall_seconds)) return null;
  const { model: info, probes } = facts;
  const tools = `${formatNum(probes.tools.tokens_per_second, 1)} t/s y ${formatNum(probes.tools.wall_seconds, 1)} s`;
  const label = (text) => `${text} ${HYBRID_LABEL}.`;
  const tagged = (lines) => [dim(HYBRID_LABEL), ...lines];

  return {
    id: "hibrido",
    title: "Local y nube, sin perder el control",
    concept: {
      title: "Datos, costo y verificación",
      text: "Un modelo local y uno en la nube no compiten: se reparten el trabajo. Lo privado, lo frecuente y lo que debe funcionar sin red se queda en el equipo; solo el razonamiento difícil sale, como evidencia redactada, y todo lo que vuelve pasa por comprobaciones locales.",
    },
    snippets: ["redaction-scrub", "cloud-tag-guard"],
    beats: [
      sceneBeat("hybrid", 0, label(`El equipo guarda los insumos privados de la tarea (código del repositorio, logs y capturas) y corre ${info.tag}. La frontera separa lo que puede salir; el modelo en la nube queda fuera, dibujado solo como contorno porque en esta charla no se ejecuta.`)),
      pbeat({
        lines: tagged([
          dim(policyRow("criterio", "destino")),
          ok(policyRow("privacidad / código propietario", "local")),
          ok(policyRow("alta frecuencia / bajo costo", "local")),
          ok(policyRow("sin red en el escenario", "local")),
          warn(policyRow("razonamiento largo multi-documento", "nube con evidencia redactada")),
          ok(policyRow("verificación", "siempre local + humano")),
        ]),
        status: { state: "ok", text: "política de ruteo" },
        note: label("La política decide por criterios, no por costumbre. Privacidad, alta frecuencia y falta de red mantienen el trabajo en el equipo; solo el razonamiento largo sobre varios documentos sale, y como evidencia redactada. La verificación nunca sale."),
      }),
      sceneBeat("hybrid", 1, label(`El trabajo barato o frecuente se queda dentro: extraer, clasificar, proponer llamadas a tools y revisar capturas. Los ritmos son los medidos con ${info.tag} en la corrida de humo (${SMOKE_LABEL}); la llamada a tools fue de ${tools}. Un filtro de redacción vigila la frontera.`)),
      pbeat({
        lines: tagged([
          out(`antes:   ${REDACTION_BEFORE}`),
          ok(`después: ${REDACTION_AFTER}`),
          dim('scrub(texto, extra_terms=("ana",)) de pudu_agent.gemma4_smoke: rutas locales, digests de blobs y nombres de usuario'),
          warn("lo que el filtro no reconoce no se redacta: reduce el riesgo, no lo elimina, y una persona revisa el paquete antes de enviarlo"),
        ]),
        snippet: "redaction-scrub", find: ["PATH_RE", "BLOB_RE", '"[user]"'],
        status: { state: "warn", text: "redacción: reduce, no elimina" },
        note: label("El filtro de la frontera aplica la misma idea que la corrida de humo antes de guardar su evidencia: reemplaza rutas locales, digests de blobs y nombres de usuario por marcas. Es una función real del repositorio; el envío a la nube no existe."),
      }),
      sceneBeat("hybrid", 2, label("Solo el razonamiento difícil sale. Un paquete pequeño de evidencia redactada cruza la frontera como un trazo fino: solo evidencia redactada, nunca el repositorio completo.")),
      pbeat({
        lines: tagged([
          ok("sale: hallazgos redactados y referencias archivo:línea, relativas al repositorio"),
          ok("sale: la pregunta concreta y el formato de respuesta esperado"),
          warn("nunca sale: el repositorio completo"),
          warn("nunca sale: credenciales ni secretos"),
          warn("nunca sale: logs en bruto"),
        ]),
        status: { state: "warn", text: "paquete mínimo" },
        note: label("El paquete se arma en local con lo que ya encontró el modelo local y el código determinista: hallazgos y referencias, no archivos. Lo demás se queda en el equipo."),
      }),
      sceneBeat("hybrid", 3, label("La respuesta de la nube vuelve como texto sin verificar. Comprobaciones deterministas locales la contrastan con el repositorio, y una persona decide.")),
      pbeat({
        lines: tagged([
          out("respuesta de la nube: texto sin verificar"),
          ok("AST: las funciones y los archivos que cita existen en el repositorio"),
          ok("rg: cada referencia archivo:línea apunta a texto que aparece de verdad"),
          ok("pruebas: lo que afirma sobre el comportamiento se comprueba en local"),
          warn("Validez estructural ≠ veracidad: pasar estas comprobaciones no prueba que la conclusión sea correcta"),
          ok("conclusiones bajo control humano: una persona decide"),
        ]),
        status: { state: "ok", text: "verificación local + humano" },
        note: label("Es la misma regla de toda la charla: una respuesta bien formada no es una respuesta verdadera. Las comprobaciones descartan lo inventado que se puede comprobar; la decisión final es humana."),
      }),
      pbeat({
        lines: tagged([
          ok("cómo empezar:"),
          out("· modelo local para clasificar, extraer y proponer llamadas a tools"),
          out("· modelo en la nube solo para los casos de la política, con evidencia redactada"),
          out("· registre qué cruzó la frontera: qué, cuándo y hacia dónde"),
          out("· verifique cada respuesta con código local y revisión humana"),
          warn("hoy el cliente de esta herramienta rechaza etiquetas de nube (cloud): nada de esto se ejecuta en esta charla"),
        ]),
        snippet: "cloud-tag-guard", find: ["_is_cloud_tag", "cloud model tags are not supported"],
        status: { state: "warn", text: "diseño, no ejecución" },
        note: label("Empiece por lo local y agregue la nube solo donde la política lo pida, dejando registro de lo que cruzó. El cliente de pudu-ai rechaza hoy las etiquetas de nube, así que este capítulo describe un diseño y no una función."),
      }),
    ],
    concepts: [
      { title: "Qué cruza la frontera", text: "Solo evidencia redactada y referencias, nunca el repositorio completo, las credenciales ni los logs en bruto. Lo que sale se registra." },
      { title: "Validez estructural ≠ veracidad", text: "La respuesta de un modelo, local o en la nube, pasa por código determinista y por revisión humana antes de actuar." },
    ],
  };
}

// ---------------------------------------------------------------- recorded playback for the classification chapter

export const pct = (rate) => `${formatNum(rate * 100, 1)} %`;
export const secondsText = (value) => `${formatNum(value, 2)} s`;
export const ofText = (count, total) => `${formatInt(count)} de ${formatInt(total)}`;

// The item the playback shows: one that the bigger model got right and the smaller one got wrong, so the same valid JSON
// reads as right in one reply and wrong in the other. Unambiguous items go first.
function playbackIndex(facts) {
  const { items, big, small } = facts;
  const differs = (item, index) => big.predictions[index].greedy[0] === item.gold && small.predictions[index].greedy[0] !== item.gold;
  const index = items.findIndex((item, at) => !item.ambiguous && differs(item, at));
  const fallback = items.findIndex(differs);
  return index >= 0 ? index : Math.max(fallback, 0);
}

function buildClassifyTranscript(classify) {
  const facts = classifyFacts(classify);
  if (!facts) return null;
  const { dataset, evaluation, labels, items, count, settings, big, small, correctOf } = facts;
  const pair = [big, small];
  const repeats = settings.repeats;
  const perClass = Math.round(count / labels.length);
  const ambiguous = items.filter((item) => item.ambiguous);
  const model = (entry) => `${entry.tag} (${sizeText(entry.parameter_size)})`;
  const accuracy = (entry) => `${ofText(correctOf(entry), count)} correctas (${pct(correctOf(entry) / count)})`;
  const validity = (entry) => `${ofText(entry.valid.count, entry.valid.total)} con JSON válido`;
  const index = playbackIndex(facts);
  const item = items[index];
  const schemaText = JSON.stringify({ type: "object", properties: { label: { type: "string", enum: labels } }, required: ["label"] });
  const verdict = (entry) => {
    const guess = entry.predictions[index].greedy[0];
    const right = guess === item.gold;
    return { guess, right, text: guess === null ? "JSON inválido" : right ? "JSON válido ✓ · respuesta correcta ✓" : `JSON válido ✓ · respuesta incorrecta ✗ (respondió ${guess}; la referencia es ${item.gold})` };
  };
  const never = (entry) => entry.per_class.filter((row) => row.predicted === 0).map((row) => row.label);
  const lowest = small.per_class.filter((row) => row.recall !== null).reduce((a, b) => (b.recall < a.recall ? b : a));
  const misses = big.predictions.filter((entry) => entry.greedy[0] !== entry.gold);
  const missText = (entry) => {
    const source = items.find((candidate) => candidate.id === entry.id);
    return `${entry.id} «${source.text}»: la referencia es ${entry.gold} y ${big.tag} respondió ${entry.greedy[0]}${source.ambiguous ? " (ítem marcado como ambiguo)" : ""}`;
  };
  const cell = (value) => (value === null ? "sin respuestas" : pct(value));
  const shareText = (entry, key) => `${ofText(entry.repeatability[key].identical, entry.repeatability[key].total)} (${pct(entry.repeatability[key].share)})`;
  const changed = (entry, key) => entry.repeatability[key].total - entry.repeatability[key].identical;

  const transcript = {
    id: "clasificar",
    title: "Clasificar y evaluar: ¿cuándo confiar en un modelo local?",
    concept: {
      title: "Medir antes de confiar",
      text: `Un modelo local puede clasificar texto, pero cuánto confiar en él se mide: se compara cada respuesta con una etiqueta de referencia escrita por una persona. Aquí se mide con ${count} títulos, ${repeats} repeticiones y dos modelos de este equipo.`,
    },
    snippets: ["json-enum-validation", "classify-accuracy-confusion"],
    beats: [
      pbeat({
        command: `PYTHONPATH=python python3 -m pudu_agent.classify_eval --models ${evaluation.models.map((entry) => entry.tag).join(",")} --repeats ${repeats} --seed ${settings.seed}`,
        lines: [
          dim(`captura del ${evaluation.captured} · ${evaluation.machine} · Ollama ${evaluation.ollama_version}`),
          out(`tarea: clasificar el título de un cambio de Transformers en una de ${labels.length} categorías`),
          out(labels.join(" · ")),
          out(`${count} títulos, ${perClass} por categoría, con la etiqueta de referencia escrita a mano`),
          out(`modelos: ${pair.map(model).join(" · ")}`),
          warn(`${ofText(ambiguous.length, count)} títulos son ambiguos: admiten otra lectura y la etiqueta es la que decidió una persona`),
          dim(CLASSIFY_LABEL),
        ],
        visual: {
          type: "table",
          title: "Las categorías y su definición",
          columns: ["Categoría", "Definición", "Títulos"],
          rows: labels.map((name) => [name, dataset.label_definitions[name], String(items.filter((entry) => entry.gold === name).length)]),
          caption: CLASSIFY_LABEL,
        },
        status: { state: "ok", text: "tarea y conjunto etiquetado" },
        note: `La tarea es pequeña a propósito: ${count} títulos de cambios, redactados para esta charla a partir de módulos reales de Transformers, con ${perClass} por categoría. Es un conjunto etiquetado a mano; no es un benchmark público y las etiquetas no las generó un modelo.`,
      }),
      pbeat({
        lines: [
          out(`format (esquema JSON): ${schemaText}`),
          ok("el esquema permite una sola clave, label, con uno de los seis valores"),
          out(`num_ctx ${settings.num_ctx} · seed ${settings.seed} · un solo prompt genérico para ambos modelos`),
          warn("aun así el código vuelve a comprobar la respuesta: que parsee, que tenga exactamente las claves esperadas, el tipo y que el valor esté dentro del enum"),
          dim("sin esquema, una respuesta bien formada podría usar otra clave o un valor fuera del enum"),
        ],
        snippet: "json-enum-validation", find: ["enum_violation", '"enum"'],
        status: { state: "ok", text: "esquema con enum, validado en código" },
        note: "El esquema le dice al modelo la forma y los valores permitidos, y Ollama restringe la generación a esa forma. El código no se apoya en eso: comprueba claves, tipo, enum y largo. El verificador estructural del repositorio solo miraba tipos; el enum es lo que añade esta comprobación.",
      }),
      pbeat({
        lines: [
          dim(`ítem ${item.id} · ${item.module}`),
          out(`título: ${item.text}`),
          out(`referencia (escrita por una persona): ${item.gold}`),
          ...pair.map((entry) => out(`${entry.tag} → ${entry.predictions[index].raw}`)),
          ...pair.map((entry) => (verdict(entry).right ? ok : warn)(`${entry.tag}: ${verdict(entry).text}`)),
          warn(pair.every((entry) => verdict(entry).guess !== null)
            ? "los dos devolvieron JSON válido; la validez no dice cuál tiene razón"
            : "al menos una respuesta no fue JSON válido"),
          dim(CLASSIFY_LABEL),
        ],
        status: { state: "warn", text: "mismo formato, distinta respuesta" },
        note: `Una corrida real de un ítem, tomada de la evidencia (${CLASSIFY_LABEL}). Las dos respuestas tienen la misma forma y pasan la validación; la diferencia solo aparece al compararlas con la etiqueta de referencia.`,
      }),
      pbeat({
        lines: [
          ...pair.map((entry) => out(`${model(entry)}: ${validity(entry)} · ${accuracy(entry)}`)),
          warn(`exactitud sobre las válidas: ${pair.map((entry) => `${entry.tag} ${pct(entry.accuracy.valid)}`).join(" · ")}`),
          warn(`exactitud sobre todas (un inválido cuenta como error): ${pair.map((entry) => `${entry.tag} ${pct(entry.accuracy.all)}`).join(" · ")}`),
          warn("Validez estructural ≠ veracidad: un JSON válido no es una respuesta correcta"),
          dim(CLASSIFY_LABEL),
        ],
        visual: {
          type: "table",
          title: "JSON válido frente a respuesta correcta",
          columns: ["Modelo", "JSON válido", "Correctas", "Exactitud sobre válidas", "Exactitud sobre todas"],
          rows: pair.map((entry) => [entry.tag, ofText(entry.valid.count, entry.valid.total), ofText(correctOf(entry), count), pct(entry.accuracy.valid), pct(entry.accuracy.all)]),
          caption: CLASSIFY_LABEL,
        },
        snippet: "classify-accuracy-confusion", find: ["valid_count", "correct"],
        status: { state: "warn", text: "válido no es lo mismo que correcto" },
        note: `${small.tag} devolvió ${validity(small)} y aun así acertó ${accuracy(small)}. Con ${big.tag} fueron ${validity(big)} y ${accuracy(big)}. La validez estructural mide la forma; la exactitud se mide contra etiquetas de referencia. Si hubiera respuestas inválidas, la exactitud sobre todas las contaría como error.`,
      }),
      sceneBeat("confusion", 0,
        `Cada barra es un conteo de la matriz de confusión de ${big.tag}: las filas son la etiqueta de referencia y las columnas, lo que respondió el modelo. Verde: acierto, en la diagonal. Naranja: confusión (${CLASSIFY_LABEL}).`),
      sceneBeat("confusion", 1,
        `La misma matriz para ${small.tag}. ${never(small).length ? `Las columnas ${spanishList(never(small))} quedan vacías: nunca respondió esas categorías, por eso sus filas se reparten en otras. ` : ""}(${CLASSIFY_LABEL}).`),
      sceneBeat("confusion", 2,
        `Los dos modelos lado a lado, con la misma escala: ${big.tag} concentra ${correctOf(big)} de ${count} en la diagonal y ${small.tag}, ${correctOf(small)} de ${count} (${CLASSIFY_LABEL}).`),
      pbeat({
        lines: [
          ...pair.map((entry) => out(`${entry.tag}: peor recall ${entry.per_class.filter((row) => row.recall !== null).reduce((a, b) => (b.recall < a.recall ? b : a)).label}`)),
          ...(never(small).length ? [warn(`${small.tag} nunca respondió ${spanishList(never(small))}: recall 0 y precisión sin definir`)] : []),
          ...(misses.length
            ? misses.map((entry) => warn(`${misses.length === 1 ? "único error de" : "error de"} ${big.tag}: ${missText(entry)}`))
            : [ok(`${big.tag} no falló ningún título`)]),
          dim("precisión: de lo que respondió con esa categoría, cuánto era correcto · recall: de los títulos de esa categoría, cuántos encontró"),
        ],
        visual: {
          type: "table",
          title: "Precisión y recall por categoría",
          columns: ["Categoría", `${big.tag} precisión`, `${big.tag} recall`, `${small.tag} precisión`, `${small.tag} recall`],
          rows: labels.map((name, at) => [name, cell(big.per_class[at].precision), cell(big.per_class[at].recall), cell(small.per_class[at].precision), cell(small.per_class[at].recall)]),
          caption: CLASSIFY_LABEL,
        },
        status: { state: "warn", text: "dónde se equivoca cada modelo" },
        note: `El promedio esconde dónde falla cada modelo. ${small.tag} encuentra ${pct(lowest.recall)} o menos en ${spanishList(small.per_class.filter((row) => row.recall <= lowest.recall).map((row) => row.label))}. ${misses.length === 1 ? `El único fallo de ${big.tag} es un ítem ${items.find((entry) => entry.id === misses[0].id).ambiguous ? "que se marcó como ambiguo" : "no ambiguo"}.` : ""}`,
      }),
      pbeat({
        lines: [
          dim(`temperatura ${formatNum(settings.temperature_sampling)} en las dos condiciones con muestreo · ${repeats} repeticiones por ítem · semilla ${settings.seed}`),
          ...pair.map((entry) => out(`${entry.tag}: misma semilla ${shareText(entry, "same_seed")} · semilla distinta ${shareText(entry, "different_seed")}`)),
          ...pair.map((entry) => (changed(entry, "different_seed") ? warn : ok)(
            changed(entry, "different_seed")
              ? `${entry.tag}: con otra semilla, ${changed(entry, "different_seed")} ítems cambiaron de etiqueta entre repeticiones`
              : `${entry.tag}: con otra semilla, ningún ítem cambió de etiqueta`)),
          dim(`temperatura 0: ${pair.map((entry) => `${entry.tag} ${ofText(entry.repeatability.greedy.identical, entry.repeatability.greedy.total)}`).join(" · ")} ítems idénticos`),
          warn(`repetible no es correcto: ${small.tag} repitió su etiqueta en ${shareText(small, "same_seed")} con la misma semilla y acertó ${accuracy(small)}`),
        ],
        visual: {
          type: "table",
          title: "Ítems con la misma etiqueta en todas las repeticiones",
          columns: ["Modelo", "Misma semilla", "Semilla distinta", "Temperatura 0"],
          rows: pair.map((entry) => [entry.tag, shareText(entry, "same_seed"), shareText(entry, "different_seed"), shareText(entry, "greedy")]),
          caption: CLASSIFY_LABEL,
        },
        status: { state: "warn", text: "misma semilla, otra semilla" },
        note: `Con la misma semilla las respuestas se repiten; con una semilla distinta por repetición, la estabilidad depende del modelo (${CLASSIFY_LABEL}). Repetir una respuesta no la hace correcta: la repetibilidad y la exactitud son dos medidas distintas.`,
      }),
      pbeat({
        lines: [
          ...pair.map((entry) => out(`${entry.tag}: p50 ${secondsText(entry.latency.p50)} · p95 ${secondsText(entry.latency.p95)} · ${formatNum(entry.throughput.tokens_per_second, 1)} t/s`)),
          ...pair.map((entry) => dim(`${entry.tag}: ${formatInt(entry.calls)} llamadas medidas en ${formatNum(entry.wall_seconds_total, 0)} s, con la carga del modelo (${secondsText(entry.warmup_seconds)}) aparte`)),
          warn("la latencia de una etiqueta incluye leer el prompt; los t/s miden solo la generación"),
          dim(CLASSIFY_LABEL),
        ],
        visual: {
          type: "table",
          title: "Latencia por clasificación y velocidad de generación",
          columns: ["Modelo", "Latencia p50", "Latencia p95", "Tokens por segundo", "Tiempo total"],
          rows: pair.map((entry) => [entry.tag, secondsText(entry.latency.p50), secondsText(entry.latency.p95), `${formatNum(entry.throughput.tokens_per_second, 1)} t/s`, `${formatNum(entry.wall_seconds_total, 0)} s`]),
          caption: CLASSIFY_LABEL,
        },
        status: { state: "ok", text: "latencia y t/s medidos" },
        note: `Tiempos de pared por llamada, medidos en este equipo: ${small.tag} responde en ${secondsText(small.latency.p50)} (p50) y ${big.tag} en ${secondsText(big.latency.p50)}. Una etiqueta son pocos tokens, así que el costo de cada llamada lo domina leer el prompt; los t/s son la velocidad de generación.`,
      }),
      pbeat({
        lines: [
          ok(`${small.tag}: ${secondsText(small.latency.p50)} por respuesta, pero ${accuracy(small)} → borrador o filtro rápido, con revisión humana`),
          ok(`${big.tag}: ${accuracy(big)} y ${secondsText(big.latency.p50)} por respuesta → cuando la etiqueta importa`),
          ok("regla determinista: cuando la categoría sale de datos exactos (ruta, extensión, prefijo), el código basta"),
          warn(`${count} títulos son una muestra pequeña: mida con su propio conjunto etiquetado antes de confiar`),
        ],
        visual: {
          type: "cards",
          title: "Cuándo confiar en cada opción",
          cards: [
            { title: "Modelo pequeño", badge: small.tag, text: `Responde en ${secondsText(small.latency.p50)} (p50) y genera a ${formatNum(small.throughput.tokens_per_second, 1)} t/s, pero acertó ${accuracy(small)} y nunca respondió ${spanishList(never(small)) || "una categoría"}. Útil como borrador o filtro rápido con revisión humana, no para decidir.` },
            { title: "Modelo local más grande", badge: big.tag, text: `Acertó ${accuracy(big)} y mantuvo sus etiquetas con otra semilla (${shareText(big, "different_seed")}), a ${secondsText(big.latency.p50)} (p50). Es la opción cuando la etiqueta importa y existe un conjunto propio con el que volver a medir.` },
            { title: "Regla determinista", badge: "código", text: "Si la categoría sale de datos exactos, como la ruta de un archivo o un prefijo, una regla es reproducible y no necesita modelo. Es un criterio, no una medición de esta charla: aquí no se midió ninguna regla." },
            { title: "Antes de confiar", badge: "evaluar", text: `Mida con sus propios títulos y etiquetas: ${count} ítems son una muestra pequeña hecha para esta charla, no un benchmark. Revise también las confusiones, no solo el promedio.` },
          ],
        },
        status: { state: "warn", text: "criterio respaldado por estas cifras" },
        note: `La regla práctica se apoya solo en estas cifras (${CLASSIFY_LABEL}): ${small.tag} es más rápido pero falla, ${big.tag} acierta casi todo a mayor costo de tiempo, y cuando la categoría sale de datos exactos el código no necesita ningún modelo.`,
      }),
    ],
    concepts: [
      { title: "Validez estructural ≠ veracidad", text: "Que la respuesta sea un JSON bien formado, con las claves y el enum correctos, no significa que sea la etiqueta correcta. Eso solo se sabe comparando con etiquetas de referencia." },
      { title: "Qué mide esta evaluación", text: `${count} títulos etiquetados a mano, ${repeats} repeticiones por ítem y condición, un solo prompt genérico para ambos modelos. Es una medición de este equipo con un conjunto pequeño, no un benchmark público.` },
    ],
  };
  return transcript;
}

export function buildPuduTranscripts(snapshot, profile = null, smoke = null, memory = null, classify = null) {
  const machine = snapshot.machine;
  const totalGb = machine.memoryGb;
  const volume = memoryVolume(snapshot);
  const series = estimateVsMeasured(snapshot);
  const of = (tagName) => series.find((row) => row.tag === tagName);
  const morph = quantMorph(snapshot, "qwen3:8b");
  const rates = streamRates(snapshot);
  const qwen = rates.find((item) => item.tag === "qwen3:8b");
  const gemma = rates.find((item) => item.tag === "gemma3:1b");
  const qwenRow = of("qwen3:8b");
  const gemmaRow = of("gemma3:1b");
  const { fit, presets, score } = snapshot.formulas;
  const bands = fit.grade_bands;
  const date = snapshot.benchmarks[0].measured_on;
  const tg = (value) => formatNum(value, 2);
  const padTag = (text) => String(text).padEnd(12);
  const recorded = (run) => `${padTag(run.model)} pp ${tg(run.pp_tps)} · tg ${tg(run.tg_tps)} t/s · memoria máx. ${tg(run.peak_memory_gb)} GB · swap ${tg(run.peak_swap_gb)} GB · puntaje ${run.score} · medido el ${run.measured_on}`;
  const rangeText = (min, max) => `${tg(min)}–${tg(max)}`;
  const spread = (row) => formatNum(((row.measured.tgMax - row.measured.tgMin) / row.measured.tgMean) * 100, 1);

  // ------------------------------------------------ IA local en su máquina
  const maquina = {
    id: "maquina",
    title: "IA local en su máquina",
    concept: {
      title: "Memoria unificada",
      text: `En este equipo la CPU y la GPU comparten ${formatNum(totalGb)} GB de memoria. Un modelo local ocupa parte de esa memoria: su tamaño decide qué cabe y cuánto queda para todo lo demás.`,
    },
    snippets: [],
    beats: [
      pbeat({
        command: `${PUDU}hardware ${NO_NET}`,
        lines: [
          out(`${machine.cpu.name} · ${machine.machineModel} · ${machine.arch} · macOS`),
          out(`CPU: ${machine.cpu.physicalCores} núcleos (${machine.cpu.performanceCores} de rendimiento y ${machine.cpu.efficiencyCores} de eficiencia) · GPU ${machine.gpu} · ${machine.metal ? "Metal" : "sin Metal"}`),
          out(`Memoria: ${formatNum(totalGb)} GB unificada, compartida por CPU y GPU`),
          dim(`Al capturar (${snapshot.captured_on}): memoria disponible ${formatNum(snapshot.capture_conditions.memory_available_gb)} GB · swap en uso ${formatNum(snapshot.capture_conditions.swap_used_gb)} GB · presión ${snapshot.capture_conditions.memory_pressure}`),
        ],
        status: { state: "ok", text: "equipo identificado" },
        note: "Lo primero que importa no es la CPU: es la memoria unificada. Estas cifras describen el momento de la captura, no una propiedad fija del equipo.",
      }),
      pbeat({
        command: `${PUDU}doctor ${NO_NET}`,
        lines: Object.entries(snapshot.runtimes).map(([name, info]) => (info.detected
          ? ok(`${name.padEnd(12)} detectado${info.version ? ` · versión ${info.version}` : ""}`)
          : dim(`${name.padEnd(12)} no detectado`))),
        status: { state: "ok", text: "runtimes detectados" },
        note: "Un runtime es el programa que carga el modelo. Ollama está disponible aquí; llama-bench, de llama.cpp, es la herramienta con la que pudu-ai mide.",
      }),
      pbeat({
        command: `${PUDU}models ${NO_NET}`,
        lines: [
          ...snapshot.models.map((entry) => out(`${padTag(entry.tag)} ${String(entry.parameters).padStart(8)}  ${entry.quantization}  contexto ${formatInt(entry.context_length)}  ${gbText(entry.size_bytes / 1e9)}`)),
          dim("source: installed (ollama)"),
        ],
        status: { state: "ok", text: `${snapshot.models.length} modelos instalados` },
        note: "Tres modelos instalados, los tres con cuantización Q4_K_M: guardar cada peso con menos bits reduce el tamaño a cambio de algo de precisión.",
      }),
      sceneBeat("memory", 0,
        `Cada bloque es un modelo con su tamaño real. Juntos ocupan ${formatNum(volume.usedGb, 3)} GB de los ${formatNum(totalGb)} GB: el resto queda para el sistema y para todo lo demás.`),
      sceneBeat("memory", 1,
        `Si qwen3:8b se guardara en F16, 8 mil millones de parámetros × ${formatNum(morph[0].factor)} GB por mil millones ocuparían ${formatNum(morph[0].gb)} GB: toda la memoria del equipo.`),
      sceneBeat("memory", 2,
        `En Q8_0 el mismo modelo pasa a ${formatNum(morph[1].gb)} GB (8 × ${formatNum(morph[1].factor)}): menos bits por peso, proporcionalmente menos memoria.`),
      sceneBeat("memory", 3,
        `En Q4_K_M son ${formatNum(morph[2].gb)} GB (8 × ${formatNum(morph[2].factor)}): el valor que pudu-ai estima y el tamaño del modelo instalado.`),
      sceneBeat("memory", 4,
        `Por eso el estimado usa ratio = tamaño requerido ÷ memoria total: ${formatNum(morph[2].gb)} ÷ ${formatNum(totalGb)} = ${formatNum(morph[2].ratio, 2)} para qwen3:8b. Los contornos son estimados; los bloques, tamaños reales.`),
    ],
    concepts: [
      { title: "Memoria unificada", text: `CPU y GPU comparten los ${formatNum(totalGb)} GB: no hay una memoria de video aparte. Lo que ocupa el modelo no lo puede usar el resto del sistema.` },
      { title: "Cuantización", text: "Cuantizar es guardar cada peso del modelo con menos bits. F16 usa 16 bits por peso, Q8_0 usa 8 y Q4_K_M alrededor de 4: menos memoria, algo menos de precisión." },
    ],
  };

  // ------------------------------------------------ Estimar antes de medir
  const estimar = {
    id: "estimar",
    title: "Estimar antes de medir",
    concept: {
      title: "Un estimado no es una medición",
      text: "pudu-ai puede responder cuánto cabe sin ejecutar nada: multiplica parámetros por un factor de tamaño y compara con la memoria. Es rápido y útil, pero sigue siendo una estimación.",
    },
    snippets: ["fit-formula"],
    beats: [
      pbeat({
        command: `${PUDU}models ${NO_NET}`,
        lines: [
          ...snapshot.models.map((entry) => out(`${padTag(entry.tag)} grado ${entry.estimate.grade}  requiere ${gbText(entry.estimate.required_gb)}  ≈ ${formatNum(entry.estimate.est_tokens_per_second, 1)} t/s  source: ${entry.estimate.source}`)),
          dim("source: estimated significa calculado con una fórmula, no medido"),
        ],
        snippet: "fit-formula", find: ["export function estimateModelRamGb"],
        status: { state: "warn", text: "estimado, no medido" },
        note: "Esta salida no ejecuta ningún modelo: pudu-ai calcula un estimado a partir del tamaño del modelo y de la memoria del equipo. Cada fila lo declara con source: estimated.",
      }),
      pbeat({
        lines: [
          out(`qwen3:8b: 8 mil millones de parámetros × ${formatNum(fit.quantization_gb_per_billion.Q4_K_M)} GB por mil millones = ${formatNum(morph[2].gb)} GB`),
          dim(`factores: ${Object.entries(fit.quantization_gb_per_billion).sort((a, b) => b[1] - a[1]).map(([quant, factor]) => `${quant} ${formatNum(factor)}`).join(" · ")}`),
        ],
        snippet: "fit-formula", find: ["const params", "quantFactor", "return params"],
        status: { state: "warn", text: "tamaño requerido estimado" },
        note: "El tamaño requerido es parámetros por un factor que depende de la cuantización. La tabla de factores está en el código y el estimado de Q4_K_M coincide con lo que ocupa el modelo instalado.",
      }),
      pbeat({
        lines: [
          ...snapshot.models.map((entry) => out(`${padTag(entry.tag)} ratio = ${formatNum(entry.estimate.required_gb)} ÷ ${formatNum(totalGb)} = ${formatNum(entry.estimate.required_gb / totalGb, 2)} → ${entry.estimate.grade}`)),
          dim("S ≤ 0,35 · A ≤ 0,5 · B ≤ 0,7 · C ≤ 0,9 · D ≤ 1,15 · F > 1,15"),
        ],
        snippet: "fit-formula", find: ["const ratio", "ratio <="],
        status: { state: "warn", text: "grado estimado" },
        note: "El grado sale de ratio = requerido ÷ memoria total. Un modelo que ocupa un tercio de la memoria o menos recibe S; por encima de 1,15 recibe F.",
        visual: {
          type: "bands", title: "Bandas de grado por ratio (estimado)",
          bands: bands.map((band) => ({
            grade: band.grade,
            label: band.max_ratio !== undefined ? `≤ ${formatNum(band.max_ratio)}` : `> ${formatNum(band.min_ratio_exclusive)}`,
            upper: band.max_ratio ?? null,
          })),
          markers: snapshot.models.map((entry) => ({ label: entry.tag, ratio: entry.estimate.required_gb / totalGb, grade: entry.estimate.grade })),
          caption: "Los tres modelos instalados caen en la banda S según el estimado.",
        },
      }),
      pbeat({
        lines: [
          out(`bandwidthGuess = ${formatNum(fit.tokens_per_second.bandwidth_guess_apple_silicon)} en Apple Silicon (${formatNum(fit.tokens_per_second.bandwidth_guess_other)} en otros equipos)`),
          out(`qwen3:8b: max(${formatNum(fit.tokens_per_second.minimum)}, ${formatNum(fit.tokens_per_second.bandwidth_guess_apple_silicon)} ÷ max(${formatNum(qwenRow.estimated.requiredGb)}, ${formatNum(fit.tokens_per_second.required_gb_floor)})) = ${formatNum(qwenRow.estimated.tps, 1)} t/s`),
          warn("source: estimated · supuesto, no medición"),
        ],
        snippet: "fit-formula", find: ["bandwidthGuess", "estimatedTokensPerSecond"],
        status: { state: "warn", text: "velocidad estimada" },
        note: "La velocidad estimada supone un ancho de banda fijo de 100 GB/s dividido por el tamaño del modelo. Es un supuesto de la fórmula; medirlo con llama-bench es lo que lo comprueba.",
      }),
    ],
    concepts: [
      { title: "Qué responde un estimado", text: "Responde si un modelo cabe y a qué velocidad aproximada podría correr. No sabe nada de lo que hay abierto en el equipo ni de cómo se comporta el sistema bajo carga." },
      { title: "Por qué se declara su origen", text: "Cada resultado de pudu-ai lleva su origen: estimated, measured o installed. Mezclarlos sin decirlo es la forma más fácil de engañarse con un benchmark." },
    ],
  };

  // ------------------------------------------------ Medir de verdad
  const quick = presets.quick;
  const medir = {
    id: "medir",
    title: "Medir de verdad",
    concept: {
      title: "pp y tg miden cosas distintas",
      text: "pp (prompt processing) es la velocidad al leer el prompt: se hace en paralelo, como una ráfaga. tg (token generation) es la velocidad al generar: un token por vez, y cada token vuelve a leer los pesos desde memoria.",
    },
    snippets: ["llama-bench-invocation", "bench-presets", "measured-origin"],
    beats: [
      pbeat({
        command: `llama-bench -m <ruta del modelo> -p ${quick.prompt_tokens} -n ${quick.generation_tokens} -r ${quick.repetitions} -o json`,
        lines: [
          dim("# invocación que construye pudu-ai; llama-bench mide, pudu-ai solo lee su JSON"),
          ok(`pp: ${quick.prompt_tokens} tokens de prompt · tg: ${quick.generation_tokens} tokens generados · ${quick.repetitions} repeticiones`),
        ],
        snippet: "llama-bench-invocation", find: ['"-p"', '"-n"', '"-r"', '"-o"'],
        status: { state: "ok", text: "invocación de llama-bench" },
        note: "pudu-ai no inventa la medición: invoca llama-bench con los tokens y repeticiones del preset y registra lo que devuelve, junto con los recursos usados.",
      }),
      pbeat({
        lines: [
          out(`quick     ${quick.prompt_tokens} de prompt · ${quick.generation_tokens} generados · ${quick.repetitions} repeticiones`),
          dim("standard y stress existen, pero no hay corridas registradas con ellos en este equipo"),
        ],
        snippet: "bench-presets", find: ["quick:"],
        status: { state: "ok", text: "preset quick" },
        note: "Todas las corridas registradas usan el preset quick. Es una medición corta: sirve para comparar modelos, no para certificar rendimiento.",
      }),
      sceneBeat("stream", 0,
        `pp: qwen3:8b procesó el prompt a ${formatNum(qwen.pp, 1)} t/s, una ráfaga: los tokens del prompt se procesan juntos y la GPU trabaja a pleno.`),
      sceneBeat("stream", 1,
        `tg: qwen3:8b generó a ${formatNum(qwen.tg, 1)} t/s. Cada partícula es un token; el ritmo del chorro es proporcional a esa cifra medida.`),
      sceneBeat("stream", 2,
        `gemma3:1b generó a ${formatNum(gemma.tg, 1)} t/s con ${gbText(snapshot.models.find((m) => m.tag === "gemma3:1b").size_bytes / 1e9)} de pesos. Generar está limitado por el ancho de banda de memoria: menos bytes por token, más tokens por segundo.`),
      pbeat({
        command: `${PUDU}history ${NO_NET}`,
        lines: [
          ...snapshot.benchmarks.map((run) => out(recorded(run))),
          dim(`${snapshot.benchmarks.length} corridas registradas, todas con origin: measured`),
        ],
        status: { state: "ok", text: `medido el ${date}` },
        note: `Cada línea lleva su fecha: medido el ${date}, no durante la charla. El historial es lo que permite comparar sin volver a medir.`,
      }),
      pbeat({
        lines: [
          ok("origin: measured"),
          dim("# una estimación nunca se guarda como medición: el esquema solo admite origin = measured"),
        ],
        snippet: "measured-origin", find: ['origin: z.enum(["measured"])'],
        status: { state: "ok", text: "origen explícito" },
        note: "El esquema del historial solo acepta corridas medidas. Los estimados se calculan al vuelo y nunca se mezclan con lo medido.",
      }),
    ],
    concepts: [
      { title: "Por qué generar es lento", text: "Para producir cada token la GPU debe leer los pesos del modelo desde memoria. Con pesos más pequeños hay menos bytes que leer por token, y por eso un modelo chico genera más rápido." },
      { title: "Qué queda registrado", text: `Velocidad de prompt y de generación, pico de memoria, swap y puntaje, siempre con la fecha de la corrida (medido el ${date}).` },
    ],
  };

  // ------------------------------------------------ Variación entre corridas y presets (opcional)
  const qwenRuns = snapshot.benchmarks.filter((run) => run.model === "qwen3:8b");
  const gemmaRuns = snapshot.benchmarks.filter((run) => run.model === "gemma3:1b");
  const qwenMeasured = snapshot.models.find((item) => item.tag === "qwen3:8b").measured;
  const variacion = {
    id: "variacion",
    title: "Variación entre corridas y presets",
    concept: {
      title: "Un número solo esconde la variación",
      text: "Repetir la misma medición no da exactamente el mismo resultado. Por eso llama-bench repite cada prueba y pudu-ai conserva todas las corridas, no solo un promedio.",
    },
    snippets: ["bench-presets"],
    beats: [
      pbeat({
        command: `${PUDU}history ${NO_NET}`,
        lines: [
          ...qwenRuns.map((run) => out(`qwen3:8b   tg ${tg(run.tg_tps)} t/s · pp ${tg(run.pp_tps)} t/s · medido el ${run.measured_on}`)),
          ...gemmaRuns.map((run) => out(`gemma3:1b  tg ${tg(run.tg_tps)} t/s · pp ${tg(run.pp_tps)} t/s · medido el ${run.measured_on}`)),
        ],
        status: { state: "ok", text: "mismas condiciones, resultados distintos" },
        note: "Tres corridas de qwen3:8b con el mismo preset en el mismo equipo dan tres velocidades distintas.",
      }),
      pbeat({
        lines: [
          out(`qwen3:8b   tg ${rangeText(qwenRow.measured.tgMin, qwenRow.measured.tgMax)} t/s · diferencia ${spread(qwenRow)} % del promedio`),
          out(`gemma3:1b  tg ${rangeText(gemmaRow.measured.tgMin, gemmaRow.measured.tgMax)} t/s · diferencia ${spread(gemmaRow)} % del promedio`),
        ],
        status: { state: "ok", text: "rango entre corridas" },
        note: "La variación entre corridas existe, pero es mucho menor que la diferencia entre modelos. Aun así, una sola corrida no basta para afirmar un número exacto.",
        visual: {
          type: "range", title: "Velocidad de generación por corrida (t/s)", unit: "t/s", scaleMax: 110,
          rows: [
            { label: "qwen3:8b", values: qwenRuns.map((run) => run.tg_tps), min: qwenRow.measured.tgMin, max: qwenRow.measured.tgMax, color: "amber" },
            { label: "gemma3:1b", values: gemmaRuns.map((run) => run.tg_tps), min: gemmaRow.measured.tgMin, max: gemmaRow.measured.tgMax, color: "blue" },
          ],
          caption: `Cada punto es una corrida real medida el ${date}.`,
        },
      }),
      pbeat({
        lines: Object.entries(presets).map(([name, preset]) => out(`${name.padEnd(9)} ${formatInt(preset.prompt_tokens)} de prompt · ${formatInt(preset.generation_tokens)} generados · ${preset.repetitions} repeticiones`)),
        snippet: "bench-presets", find: ["quick:", "standard:", "stress:"],
        status: { state: "ok", text: "tres presets" },
        note: "Un preset fija cuántos tokens de prompt y de generación se miden y cuántas veces se repite. Más repeticiones reducen el ruido; stress mide con prompts largos y muchas repeticiones.",
        visual: {
          type: "table", title: "Presets de llama-bench", columns: ["Preset", "Prompt", "Generación", "Repeticiones", "Corridas registradas"],
          rows: Object.entries(presets).map(([name, preset]) => [name, formatInt(preset.prompt_tokens), formatInt(preset.generation_tokens), String(preset.repetitions),
            String(snapshot.benchmarks.filter((run) => run.preset === name).length)]),
          caption: "Solo quick tiene corridas registradas en este equipo.",
        },
      }),
      pbeat({
        lines: [
          out(`qwen3:8b   memoria máx. ${rangeText(qwenMeasured.peak_memory_gb.min, qwenMeasured.peak_memory_gb.max)} GB · swap ${rangeText(qwenMeasured.peak_swap_gb.min, qwenMeasured.peak_swap_gb.max)} GB`),
          dim("el pico de memoria y el swap dependen también de lo que el sistema tuviera abierto"),
        ],
        status: { state: "warn", text: "recursos también varían" },
        note: "No solo varía la velocidad: el pico de memoria y el swap cambian de una corrida a otra porque el resto del sistema también usa la memoria.",
      }),
    ],
    concepts: [
      { title: "Repeticiones", text: "Cada preset repite la prueba varias veces y llama-bench informa su resultado; pudu-ai guarda cada corrida con su fecha." },
      { title: "Cuánto confiar en un número", text: "Una diferencia pequeña entre dos modelos puede caer dentro de la variación entre corridas. Una diferencia grande, como la de estos dos modelos, no." },
    ],
  };

  // ------------------------------------------------ Estimado frente a medido
  const contraste = {
    id: "contraste",
    title: "Estimado frente a medido",
    concept: {
      title: "El estimado acertó en velocidad, no en recursos",
      text: "La velocidad estimada y la medida de qwen3:8b casi coinciden. Lo que el estimado no ve es el sistema: durante la corrida la memoria llegó cerca del límite y apareció swap.",
    },
    snippets: ["score-weights"],
    beats: [
      sceneBeat("compare", 0,
        `Velocidad: qwen3:8b estimado ${formatNum(qwenRow.estimated.tps, 1)} t/s frente a ${formatNum(qwenRow.measured.tgMean, 1)} t/s medidos; gemma3:1b ${formatNum(gemmaRow.estimated.tps, 1)} frente a ${formatNum(gemmaRow.measured.tgMean, 1)}. qwen3.5:4b está solo estimado (sin medición).`),
      sceneBeat("compare", 1,
        `Memoria: durante la corrida de qwen3:8b el sistema llegó a ${tg(qwenRow.measured.peakMemoryMax)} GB de ${formatNum(totalGb)} y el swap a ${tg(qwenRow.measured.peakSwapMax)} GB, fuera del volumen. El proceso del modelo ocupó ${tg(qwenRow.measured.peakRssMax)} GB.`),
      pbeat({
        command: `${PUDU}models ${NO_NET}`,
        lines: [
          ...[qwenRow, gemmaRow].map((row) => out(`${padTag(row.tag)} estimado: grado ${row.estimated.grade} · ${formatNum(row.estimated.tps, 1)} t/s · ${formatNum(row.estimated.requiredGb)} GB   medido el ${row.measured.dates[0]}: velocidad ${row.measured.grades.speed} · memoria ${row.measured.grades.memory} · swap ${row.measured.grades.swap}`)),
          warn(`${padTag("qwen3.5:4b")} estimado: grado ${of("qwen3.5:4b").estimated.grade} · ${formatNum(of("qwen3.5:4b").estimated.tps, 1)} t/s · ${formatNum(of("qwen3.5:4b").estimated.requiredGb)} GB   solo estimado (sin medición)`),
        ],
        status: { state: "warn", text: "estimado y medido por separado" },
        note: "El grado S estimado solo dice que el modelo cabe. Las corridas reales miden velocidad, memoria y swap, y por eso el grado medido puede ser peor que el estimado.",
      }),
      pbeat({
        lines: [
          ok(`qwen3:8b: puntaje ${qwenRow.measured.score} · gemma3:1b: puntaje ${gemmaRow.measured.score}`),
          dim(`pesos: ${score.dimensions.map((item) => `${dimensionEs(item.dimension)} ${item.weight}`).join(" · ")}`),
        ],
        snippet: "score-weights", find: ["weight: 35", "weight: 25", "weight: 10"],
        status: { state: "ok", text: "puntaje ponderado" },
        note: "El puntaje combina dimensiones con pesos fijos, y solo cuentan las que se midieron. La velocidad pesa 35, la memoria 25 y el swap 10 en estas corridas.",
      }),
    ],
    concepts: [
      { title: "Tres modelos, dos situaciones", text: "Dos modelos tienen estimado y medición; qwen3.5:4b solo tiene estimado. Mostrarlo así evita presentar un cálculo como si fuera un resultado." },
      { title: "El swap como señal", text: "Cuando la memoria no alcanza, el sistema usa disco como memoria adicional (swap). Es mucho más lento, y por eso aparece como una dimensión del puntaje." },
    ],
  };

  // ------------------------------------------------ Cómo se calcula el puntaje (opcional)
  const runOf = (tagName) => snapshot.benchmarks.find((run) => run.model === tagName);
  const breakdownLines = (run) => {
    const breakdown = scoreBreakdown(snapshot, run);
    return {
      breakdown,
      lines: [
        ...breakdown.rows.filter((row) => row.measured).map((row) => out(`${dimensionEs(row.dimension).padEnd(10)} ${row.grade} = ${row.points} × ${row.weight} = ${formatInt(row.contribution)}`)),
        dim(`${breakdown.rows.filter((row) => !row.measured).map((row) => dimensionEs(row.dimension)).join(" y ")}: no medidos en esta corrida, no cuentan`),
        ok(`(${formatInt(breakdown.weightedSum)}) ÷ ${breakdown.measuredWeight} = ${formatNum(breakdown.weightedSum / breakdown.measuredWeight, 2)} → ${breakdown.total}`),
      ],
    };
  };
  const qwenScore = breakdownLines(runOf("qwen3:8b"));
  const gemmaScore = breakdownLines(runOf("gemma3:1b"));
  const scoreTable = (breakdown, model) => ({
    type: "table", title: `Puntaje de ${model}`,
    columns: ["Dimensión", "Grado", "Puntos", "Peso", "Aporte"],
    rows: breakdown.rows.map((row) => [dimensionEs(row.dimension), row.measured ? row.grade : "—", row.measured ? String(row.points) : "—", String(row.weight), row.measured ? formatInt(row.contribution) : "no medido"]),
    caption: `Total = suma de aportes ÷ suma de pesos medidos (${breakdown.measuredWeight}) = ${breakdown.total}.`,
  });
  const puntaje = {
    id: "puntaje",
    title: "Cómo se calcula el puntaje",
    concept: {
      title: "Del grado al puntaje",
      text: "Cada dimensión medida recibe un grado (S a F) según umbrales fijos; cada grado vale unos puntos; el puntaje es el promedio ponderado de los puntos, contando solo las dimensiones medidas.",
    },
    snippets: ["score-weights"],
    beats: [
      pbeat({
        lines: score.dimensions.map((item) => out(`${dimensionEs(item.dimension).padEnd(10)} peso ${item.weight}   entrada: ${item.input}`)),
        snippet: "score-weights", find: ["weight: 35", "weight: 25", "weight: 20", "weight: 10"],
        status: { state: "ok", text: "cinco dimensiones" },
        note: "Cinco dimensiones con pesos fijos: velocidad, memoria, energía, térmico y swap. Energía y térmico solo cuentan si el equipo informa esas mediciones.",
      }),
      pbeat({
        lines: [out(Object.entries(score.grade_points).sort((a, b) => b[1] - a[1]).map(([grade, points]) => `${grade} = ${points}`).join(" · ")),
          dim(`umbral de velocidad (t/s): ${Object.entries(score.dimensions[0].thresholds).filter(([grade]) => grade !== "F").sort((a, b) => b[1] - a[1]).map(([grade, limit]) => `${grade} ${limit}`).join(" · ")}`)],
        snippet: "score-weights", find: ["gradeFromThresholds"],
        status: { state: "ok", text: "grados y puntos" },
        note: "Cada grado equivale a unos puntos fijos. Los umbrales convierten la medición en grado: 19,93 t/s cae en C porque supera 12 y no llega a 25.",
        visual: {
          type: "table", title: "Puntos por grado", columns: ["Grado", "Puntos"],
          rows: Object.entries(score.grade_points).sort((a, b) => b[1] - a[1]).map(([grade, points]) => [grade, String(points)]),
          caption: "Los puntos salen de src/compatibility/grades.ts.",
        },
      }),
      pbeat({
        lines: qwenScore.lines,
        snippet: "score-weights", find: ["weight: 35", "weight: 25", "weight: 10"],
        status: { state: "ok", text: `qwen3:8b → ${qwenScore.breakdown.total}` },
        note: `Reproducción del puntaje registrado de qwen3:8b: la cuenta da ${qwenScore.breakdown.total}, el mismo valor que guardó pudu-ai.`,
        visual: scoreTable(qwenScore.breakdown, "qwen3:8b"),
      }),
      pbeat({
        lines: gemmaScore.lines,
        snippet: "score-weights", find: ["weight: 35", "weight: 25", "weight: 10"],
        status: { state: "ok", text: `gemma3:1b → ${gemmaScore.breakdown.total}` },
        note: `El mismo cálculo para gemma3:1b da ${gemmaScore.breakdown.total}: más velocidad (grado S) compensa que su swap también sea D.`,
        visual: scoreTable(gemmaScore.breakdown, "gemma3:1b"),
      }),
    ],
    concepts: [
      { title: "Promedio ponderado", text: "El puntaje no es una nota de calidad del modelo: resume velocidad, memoria y swap en esta máquina, con estos pesos." },
      { title: "Lo no medido no cuenta", text: "Si una dimensión no se midió, no entra ni suma ni resta: el divisor son solo los pesos medidos." },
    ],
  };

  // ------------------------------------------------ Elegir un modelo para una tarea
  const plan = snapshot.task_plans.plans[0];
  const elegir = {
    id: "elegir",
    title: "Elegir un modelo para una tarea",
    concept: {
      title: "Elegir es cruzar tarea, memoria y evidencia",
      text: "Recomendar un modelo es fácil con un catálogo; elegir uno confiable exige saber si cabe, si ya está instalado y si alguien lo midió en esta máquina.",
    },
    snippets: [],
    beats: [
      pbeat({
        command: `${PUDU}recommend ${NO_NET}`,
        lines: [
          ...snapshot.recommendations.map((rec) => out(`${rec.use_case.padEnd(12)} ${rec.model_name.padEnd(16)} grado ${rec.grade}  ≈ ${formatNum(rec.est_tokens_per_second, 1)} t/s  source: ${rec.source}`)),
          warn("todas las recomendaciones son estimadas"),
        ],
        status: { state: "warn", text: "recomendaciones estimadas" },
        note: "Para cada caso de uso, pudu-ai propone un modelo del catálogo que cabe según la fórmula. Todo es estimado: ninguno de estos modelos tiene una corrida en este equipo.",
        visual: {
          type: "cards", title: "Recomendaciones por caso de uso (estimadas)",
          cards: snapshot.recommendations.map((rec) => ({ title: rec.use_case, badge: `grado ${rec.grade}`, text: `${rec.model_name} · ≈ ${formatNum(rec.est_tokens_per_second, 1)} t/s · ${rec.source}` })),
        },
      }),
      pbeat({
        command: `${PUDU}tasks --for code ${NO_NET}`,
        lines: [
          out(`modelo: ${plan.model} · ${plan.installed ? "instalado" : "no instalado"} · grado ${plan.grade} · origin: ${plan.origin}`),
          ...plan.tasks.map((task) => ok(`${task.harness_id.padEnd(14)} ${task.title}`)),
        ],
        status: { state: "ok", text: "plan de tareas de código" },
        note: "Para tareas de código, pudu-ai prefiere un modelo instalado y medido: aquí qwen3:8b. Cada tarea trae un arnés (H-CODE-REVIEW, H-CODE-TESTS) y un prompt acotado.",
      }),
      pbeat({
        lines: plan.tasks.map((task) => out(`${task.harness_id}: ${task.prompt}`)),
        status: { state: "ok", text: "prompts acotados" },
        note: "Los prompts son pequeños y verificables: revisar un diff, escribir una sola prueba que falle. Tareas acotadas son las que un modelo local puede resolver con evidencia.",
      }),
      pbeat({
        lines: [
          ok(`elegido: ${plan.model} · instalado · medido el ${date}`),
          warn(`puntaje medido ${qwenRow.measured.score}: velocidad ${qwenRow.measured.grades.speed}, memoria ${qwenRow.measured.grades.memory}, swap ${qwenRow.measured.grades.swap}`),
        ],
        status: { state: "warn", text: "elegido con salvedades" },
        note: "La elección es razonable, pero no gratis: qwen3:8b funciona en esta máquina con memoria al límite y swap. Elegir con datos incluye conocer esas salvedades.",
      }),
    ],
    concepts: [
      { title: "Estimado frente a medido otra vez", text: "Las recomendaciones del catálogo son estimadas. El plan de tareas se apoya en un modelo instalado que sí tiene mediciones." },
      { title: "Tareas acotadas", text: "Un modelo local rinde mejor con tareas pequeñas y verificables que con preguntas abiertas sobre un repositorio entero." },
    ],
  };

  // ------------------------------------------------ Agentes y lanzamiento (opcional)
  const lanzamiento = {
    id: "lanzamiento",
    title: "Agentes y lanzamiento",
    concept: {
      title: "El modelo no trabaja solo",
      text: "Para tareas de código, el modelo local se usa desde un agente. pudu-ai detecta qué agentes hay instalados para poder proponer una combinación de modelo y agente.",
    },
    snippets: [],
    beats: [
      pbeat({
        command: `${PUDU}doctor ${NO_NET}`,
        lines: [ok(`agentes detectados: ${snapshot.agents_detected.join(", ")}`), dim("solo se muestran los nombres")],
        status: { state: "ok", text: `${snapshot.agents_detected.length} agentes detectados` },
        note: "pudu-ai reconoce los agentes instalados en el equipo. Aquí solo se muestran sus nombres.",
      }),
      pbeat({
        lines: [warn("el lanzamiento de un agente con un modelo local no se ejecuta en esta presentación"), dim("solo se explica el flujo; no se abre ningún agente")],
        status: { state: "warn", text: "lanzamiento no ejecutado" },
        note: "Lanzar un agente cambia el estado del equipo, así que esta presentación no lo hace. Lo que sí se puede mostrar es la elección previa: qué modelo y para qué tarea.",
      }),
      pbeat({
        lines: [out(`tarea de código → ${plan.model} (${plan.origin}) → agente a elección: ${snapshot.agents_detected.join(" · ")}`), dim("la combinación se decide con la evidencia de los capítulos anteriores")],
        status: { state: "ok", text: "de la medición a la herramienta" },
        note: "El cierre del recorrido de modelos: la tarea elige el modelo, la evidencia lo respalda y el agente es solo la herramienta con la que se usa.",
      }),
    ],
    concepts: [
      { title: "Detectar no es lanzar", text: "Detectar un agente es una consulta de solo lectura. Lanzarlo abre procesos y puede escribir archivos: por eso es una decisión explícita de la persona." },
      { title: "Qué falta medir", text: "Un agente añade contexto y herramientas al modelo. Esa combinación no está medida en estas corridas." },
    ],
  };


  // ------------------------------------------------ Gemma 4: un modelo local, varios sentidos (opcional)
  const gemma4 = buildGemmaTranscript(snapshot, smoke, memory);
  const hibrido = buildHybridTranscript(snapshot, smoke);
  const clasificar = classify ? buildClassifyTranscript(classify) : null;

  // ------------------------------------------------ De modelos a repositorios (Agent Lab)
  const lab = snapshot.agent_lab;
  const search = lab.search;
  const graph = lab.graph;
  const transformers = profile
    ? `¿Y si el repositorio tiene ${formatInt(profile.totals.source_files)} archivos? Ese es el caso de Transformers, y es lo que sigue.`
    : "¿Y si el repositorio es mucho más grande? Ese es el caso de Transformers, y es lo que sigue.";
  const agentlab = {
    id: "agentlab",
    title: "De modelos a repositorios",
    concept: {
      title: "Del modelo al repositorio",
      text: "Un modelo local no ve un repositorio: hay que darle contexto. Agent Lab ofrece tres herramientas para conseguirlo: búsqueda literal, búsqueda estructural y un grafo de código.",
    },
    snippets: ["intent-router", "rg-search", "code-graph"],
    beats: [
      pbeat({
        lines: [
          dim("hasta aquí: medir modelos"),
          out("ahora: darles contexto de un repositorio con herramientas locales"),
        ],
        snippet: "intent-router", find: ["def classify_intent"],
        status: { state: "ok", text: "Agent Lab" },
        note: "Los modelos ya están medidos. El siguiente paso es el contexto: qué parte del repositorio ve el modelo y cómo se la encuentra.",
      }),
      pbeat({
        lines: [
          out(`consulta: ${search.query} → intent: ${search.intent}`),
          dim("STRUCTURAL: patrón con $ o $$$ · IMPACT: palabras de impacto · RELATIONSHIP · SEMANTIC · TEXT: el resto"),
        ],
        snippet: "intent-router", find: ['return "TEXT"', 'return "IMPACT"', 'return "RELATIONSHIP"'],
        status: { state: "ok", text: `intent ${search.intent}` },
        note: "El router decide la herramienta sin llamar a un modelo: reglas fijas sobre la consulta. Una consulta sin pistas, como validate_user, se trata como texto.",
      }),
      pbeat({
        command: `${PUDU}repo search ${search.query} --repo tests/fixtures/repos/python-small --json`,
        lines: [
          out(`intent: ${search.intent} · engine: ${search.engine} · query: ${search.query}`),
          ...search.matches.map((match) => ok(match)),
          dim(`${search.match_count} coincidencias`),
        ],
        snippet: "rg-search", find: ['"-F"', '"--json"'],
        status: { state: "ok", text: `${search.match_count} coincidencias literales` },
        note: "rg busca texto literal en todo el fixture: encuentra la definición y las llamadas, pero también una mención en notes.txt, que no es código.",
      }),
      pbeat({
        lines: [
          warn("ast-grep: no disponible en este equipo"),
          dim("la búsqueda estructural se muestra como no disponible; no se simula su resultado"),
        ],
        snippet: "intent-router", find: ['return "STRUCTURAL"'],
        status: { state: "warn", text: "estructural no disponible" },
        note: "La búsqueda estructural entiende la forma del código, pero necesita ast-grep. En esta máquina no está instalado, y se muestra así en lugar de inventar un resultado.",
      }),
      pbeat({
        command: `${PUDU}repo graph --repo <copia temporal de python-small> --json`,
        lines: [
          out(`backend: ${graph.backend}`),
          out(`${graph.node_count} nodos · ${graph.edge_count} aristas (${graph.edge_kinds.definitions} definitions · ${graph.edge_kinds.calls} calls)`),
          out(`esfuerzo: ${graph.effort.label} (${graph.effort.origin}, puntaje ${graph.effort.score})`),
          warn(`estimación de tokens: ${graph.token_estimate.value} (${graph.token_estimate.origin})`),
        ],
        snippet: "code-graph", find: ["visit_Call", '"calls"'],
        status: { state: "ok", text: "grafo AST generado" },
        note: "El grafo se construye con ast, sin ejecutar el código. Los nodos son archivo, módulo, funciones, clase y nombres llamados; las aristas son definiciones y llamadas.",
        visual: { type: "graph", title: "Grafo AST de python-small", highlight: "all" },
      }),
      pbeat({
        lines: [
          ok(`llamadas a validate_user: ${graph.calls_into_validate_user.map((call) => `${call.from} (${call.file}:${call.line})`).join(" · ")}`),
          dim("la búsqueda de texto no distingue una llamada de una mención; el grafo sí"),
        ],
        snippet: "code-graph", find: ["visit_Call", "RESOLVED"],
        status: { state: "ok", text: "llamadas resueltas" },
        note: "Con el grafo se puede preguntar quién llama a validate_user: dos funciones, authenticate y check. Es la pregunta de impacto que la búsqueda de texto no responde.",
        visual: { type: "graph", title: "Quién llama a validate_user", highlight: "calls" },
      }),
      pbeat({
        lines: [
          out(`python-small: ${graph.node_count} nodos y ${graph.edge_count} aristas caben en una pantalla`),
          warn(profile ? `Transformers: ${formatInt(profile.totals.source_files)} archivos Python de producto` : "Transformers: miles de archivos Python"),
        ],
        status: { state: "warn", text: "cambio de escala" },
        note: transformers,
      }),
    ],
    concepts: [
      { title: "Texto, estructura y relaciones", text: "La búsqueda literal encuentra texto; la estructural entiende la forma del código; el grafo conecta definiciones y llamadas. Cada herramienta responde una pregunta distinta." },
      { title: "Local y declarado", text: "Las estimaciones de esfuerzo y de tokens se marcan DERIVED o ESTIMATED. Las herramientas que no están instaladas se declaran no disponibles." },
    ],
  };

  // ------------------------------------------------ Trabajador local de tareas (opcional)
  const contextNode = WORKER_FLOW.nodes.find((node) => node.id === "context");
  const [filesLimit, perFile, totalLimit] = contextNode.sublabel.split(" · ");
  const trabajador = {
    id: "trabajador",
    title: "Trabajador local de tareas",
    concept: {
      title: "Del repositorio a una tarea acotada",
      text: "El trabajador local junta lo anterior: toma una tarea y un repositorio, arma un contexto pequeño y de solo lectura, elige un modelo instalado, lo ejecuta en Ollama y comprueba la forma de la respuesta.",
    },
    snippets: [],
    beats: [
      pbeat({
        command: 'npx pudu-ai task run --task "Summarize the authentication flow" --repo . --model auto --json --no-network',
        lines: [dim("tarea → esfuerzo → contexto acotado → modelo local → verificación → respuesta JSON"), warn("no se ejecuta en vivo: solo se explica el flujo")],
        status: { state: "warn", text: "flujo documentado" },
        note: "Una sola orden recibe la tarea y el repositorio. Esta presentación no la ejecuta; describe el flujo documentado del trabajador.",
        visual: { type: "worker", title: "Flujo del trabajador local", revealed: 2 },
      }),
      pbeat({
        lines: [
          out(`contexto: hasta ${filesLimit.replace("arch.", "archivos")}, ${perFile.replace("KB", "KB por archivo")} y ${totalLimit.replace("KB", "KB en total")}`),
          out("solo lectura: omite secretos, enlaces simbólicos y directorios excluidos"),
          out("ruteo local: modelo explícito instalado, o el historial verificado; sin nube"),
        ],
        status: { state: "ok", text: "contexto y ruteo" },
        note: "El contexto es pequeño a propósito y se arma sin escribir nada. El modelo se elige entre los instalados, igual que en el capítulo de elección.",
        visual: { type: "worker", title: "Flujo del trabajador local", revealed: 4 },
      }),
      pbeat({
        lines: [
          out("Ollama local por HTTP en 127.0.0.1: sin shell ni edición de archivos"),
          out("verificación: JSON válido y campos pedidos; no valida hechos"),
          out("telemetría local: agregados por repositorio, sin cuerpos de texto"),
        ],
        status: { state: "ok", text: "ejecución y evidencia" },
        note: "La forma de la respuesta se comprueba, la veracidad no. Esa distinción es la misma del capítulo del modelo en vivo: validez estructural no es veracidad.",
        visual: { type: "worker", title: "Flujo del trabajador local", revealed: 8 },
      }),
    ],
    concepts: [
      { title: "Límites visibles", text: "El trabajador no ejecuta comandos ni edita archivos: lee un contexto acotado y devuelve texto verificable en su forma." },
      { title: "Origen del diagrama", text: "Este diagrama replica el flujo documentado en docs/diagrams del repositorio de pudu-ai; esa página no se sirve en esta demostración." },
    ],
  };

  const all = { maquina, estimar, medir, variacion, contraste, puntaje, elegir, lanzamiento, ...(gemma4 ? { gemma: gemma4 } : {}), ...(clasificar ? { clasificar } : {}), agentlab, trabajador, ...(hibrido ? { hibrido } : {}) };
  for (const item of Object.values(all)) {
    item.disclaimer = DISCLAIMER;
    item.concepts = item.concepts || [item.concept];
  }
  return all;
}
