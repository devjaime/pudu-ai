// Pure logic for the PyCon journey: formatting, deterministic layout, navigation and hash routing.
// This module never touches the DOM, the network or randomness without a fixed seed.

import { presentStage } from "./run-state.mjs";

export const DISCLAIMER = "Reproducción de una corrida registrada — no se ejecuta en vivo";

export const CHAPTERS = [
  { id: "portada", domId: "inicio", title: "Portada", short: "Portada", anchors: ["titulo"] },
  { id: "repositorio", domId: "repositorio", title: "El repositorio", short: "Repositorio", anchors: ["repository-title"] },
  { id: "impacto", domId: "impacto", title: "La pregunta de cambio", short: "Pregunta", anchors: ["impact-title"] },
  { id: "metodo", domId: "metodo", title: "Método", short: "Método", anchors: ["method-title"] },
  { id: "identidad", domId: "identidad", title: "Identidad del fixture", short: "Identidad", anchors: [] },
  { id: "ast", domId: "recoleccion", title: "Recolección acotada con AST", short: "AST", anchors: [] },
  { id: "ubicaciones", domId: "ubicaciones", title: "Ubicaciones candidatas", short: "Ubicaciones", anchors: [] },
  { id: "medicion", domId: "medicion", title: "Medición del contexto", short: "Medición", anchors: [] },
  { id: "estados", domId: "estados", title: "Estados y límites", short: "Límites", anchors: ["evidencia", "evidence-title"] },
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

const out = (text) => ({ kind: "out", text });
const ok = (text) => ({ kind: "ok", text });
const warn = (text) => ({ kind: "warn", text });
const dim = (text) => ({ kind: "dim", text });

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
