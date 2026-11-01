// Pure logic for the "buscar" chapter (a local model searches a giant repository through read-only tools): facts derived
// from the recorded run and the repository profile, the "repomap" scene specs and the chapter transcript. It builds on
// journey-model.mjs and, like it, never touches the DOM, the network, the clock or unseeded randomness. Every number
// comes from repo-agent-run.json or repo-profile.json.

import {
  DISCLAIMER, formatInt, formatNum, out, ok, warn, dim, pbeat, sceneBeat, solid, outline, tag, pct, spanishList,
} from "./journey-model.mjs";

export const SEARCH_SCHEMA = "pudu.repo-agent-run/v1";
export const PROFILE_SCHEMA = "pudu.transformers-repo-profile/v1";
export const SEARCH_LABEL = "medido en este equipo; fixture transformers v5.20.2; una corrida por pregunta; seed fijo";
export const OTHER_NAME = "fuera de src";

const TOP_LEVEL = "(top-level)";
const PACKAGE_PREFIX = "src/transformers/";
const VERDICT_ES = { pass: "correcta", partial: "parcial", fail: "incorrecta", no_citations: "sin citas" };
const REASON_ES = {
  "expected location": "coincide con la ubicación esperada",
  "expected file": "es el archivo esperado",
  "not an expected location": "existe, pero no es una ubicación esperada",
  "line outside the expected range": "el archivo es el esperado, pero la línea queda fuera del rango",
  "path does not exist": "la ruta no existe",
  "line out of range": "la línea no existe en ese archivo",
  "file without a line": "sin línea: no se puede comprobar",
};
const TOOL_COLORS = {
  search_text: "#ffd18b", find_symbol: "#d6a6ff", who_calls: "#56b4e9", who_imports: "#9de0bd", read_lines: "#ff9ecf",
};
const FALLBACK_COLOR = "#e9f0eb";
const BASE_COLOR = "#6f958a";
const OK_COLOR = "#7fe0a8";
const BAD_COLOR = "#ff7a59";
const MISS_COLOR = "#f2e6a0";
const DIM_OPACITY = 0.22;
const LIT_OPACITY = 0.92;
const OVERVIEW_OPACITY = 0.6;
const MAX_ROWS = 12;
const MAX_CITATION_LINES = 8;
const MAX_ANSWER_LINES = 4;

const finite = Number.isFinite;
const plural = (count, one, many) => `${formatInt(count)} ${count === 1 ? one : many}`;
const shortName = (name) => (name === TOP_LEVEL ? "raíz" : name);
const secondsText = (value) => `${formatNum(value, 1)} s`;
const rangeText = (item) => (item.ranges.length ? item.ranges.map(([from, to]) => (from === to ? String(from) : `${from}-${to}`)).join(", ") : "");
const placeText = (item) => (item.ranges.length ? `${item.file}:${rangeText(item)}` : item.file);

// ---------------------------------------------------------------- facts

function usableStep(step) {
  return step && typeof step.name === "string" && finite(step.index) && Array.isArray(step.touched) && typeof step.summary === "string"
    && step.arguments && typeof step.arguments === "object" && typeof step.state === "string";
}

function usableCitation(item) {
  return item && typeof item.path === "string" && typeof item.verdict === "string" && typeof item.reason === "string";
}

function usableQuestion(item) {
  if (!item || typeof item.id !== "string" || typeof item.text !== "string" || typeof item.answer !== "string") return false;
  if (!Array.isArray(item.trace) || !item.trace.every(usableStep)) return false;
  const { grade, truth, timing, tokens, tool_calls: calls } = item;
  if (!grade || !grade.counts || !(grade.verdict in VERDICT_ES) || !Array.isArray(grade.citations) || !grade.citations.every(usableCitation)) return false;
  if (![grade.expected, grade.covered, grade.counts.citations, grade.counts.correct, grade.counts.wrong, grade.counts.hallucinated, grade.counts.file_only].every(finite)) return false;
  if (!truth || !Array.isArray(truth.expected) || !truth.expected.every((entry) => typeof entry.file === "string" && Array.isArray(entry.ranges))) return false;
  return finite(timing?.wall_seconds) && finite(tokens?.tokens_per_second) && finite(calls?.executed) && finite(calls?.rejected);
}

// Everything the chapter shows, derived once from the two documents; null when either is unusable.
export function searchFacts(run, profile) {
  if (run?.schema !== SEARCH_SCHEMA || !Array.isArray(run.questions) || run.questions.length < 2) return null;
  if (profile?.schema !== PROFILE_SCHEMA || !Array.isArray(profile.subpackages) || !profile.subpackages.length || !finite(profile.totals?.source_files)) return null;
  if (!profile.subpackages.every((item) => typeof item.name === "string" && finite(item.files))) return null;
  const { totals, settings, tools } = run;
  if (!totals || !settings || !Array.isArray(tools) || !tools.length || !tools.every((tool) => typeof tool.name === "string" && typeof tool.description === "string")) return null;
  if (![totals.questions, totals.citations, totals.correct, totals.wrong, totals.hallucinated, totals.tool_calls_executed, totals.tool_calls_rejected,
    totals.wall_seconds_mean, totals.wall_seconds_total, totals.tokens_per_second, settings.num_ctx, settings.seed, settings.max_iterations,
    settings.max_list, settings.max_result_chars].every(finite)) return null;
  if (totals.hallucinated_rate !== null && !finite(totals.hallucinated_rate)) return null;
  if (!run.questions.every(usableQuestion) || typeof run.model?.tag !== "string") return null;
  const names = profile.subpackages.map((item) => item.name);
  return { run, profile, questions: run.questions, totals, settings, tools, model: run.model, names, subpackages: profile.subpackages, fixture: run.fixture };
}

// The subpackage of src/transformers a repository path belongs to, or the part outside it (docs, tests, benchmarks).
export function mapSubpackage(path, names) {
  if (typeof path !== "string" || !path.startsWith(PACKAGE_PREFIX)) return OTHER_NAME;
  const rest = path.slice(PACKAGE_PREFIX.length);
  const slash = rest.indexOf("/");
  if (slash < 0) return TOP_LEVEL;
  const first = rest.slice(0, slash);
  return names.includes(first) ? first : OTHER_NAME;
}

// What each call touched: the subpackages in order of first contact, the one with most paths (the anchor of the trail) and the
// call numbers per subpackage.
function touchesOf(question, names) {
  const bySub = new Map();
  const anchors = [];
  for (const step of question.trace) {
    if (!step.touched.length) continue;
    const counts = new Map();
    for (const path of step.touched) {
      const name = mapSubpackage(path, names);
      counts.set(name, (counts.get(name) || 0) + 1);
      if (!bySub.has(name)) bySub.set(name, { firstTool: step.name, calls: [] });
      const entry = bySub.get(name);
      if (!entry.calls.some((call) => call.index === step.index)) entry.calls.push({ index: step.index, name: step.name });
    }
    anchors.push({ sub: [...counts].sort((a, b) => b[1] - a[1])[0][0], tool: step.name });
  }
  return { bySub, anchors };
}

// Citations the code verified, counted per subpackage: correct, wrong, and expected locations nobody cited.
function verdictsOf(question, names) {
  const tally = { ok: new Map(), bad: new Map(), miss: new Map() };
  const bump = (map, name) => map.set(name, (map.get(name) || 0) + 1);
  for (const citation of question.grade.citations) {
    if (citation.verdict === "correct") bump(tally.ok, mapSubpackage(citation.path, names));
    else if (citation.verdict === "wrong") bump(tally.bad, mapSubpackage(citation.path, names));
  }
  const covered = new Set(question.grade.citations.filter((citation) => citation.verdict === "correct").map((citation) => citation.matched));
  question.truth.expected.forEach((entry, index) => { if (!covered.has(index)) bump(tally.miss, mapSubpackage(entry.file, names)); });
  const hallucinated = question.grade.citations.filter((citation) => citation.verdict === "hallucinated").length;
  return { ...tally, hallucinated };
}

// ---------------------------------------------------------------- the repository map scene

const COLUMNS = 5;
const SPACING_X = 4.6;
const SPACING_Z = 5.4;
const BLOCK = 2.2;
const CAMERA = { yaw: -0.22, pitch: 1.0, span: 28, center: [0, 1.5, 5] };

function layout(facts) {
  const maxFiles = Math.max(...facts.subpackages.map((item) => item.files), 1);
  const entries = [...facts.subpackages.map((item) => ({ name: item.name, files: item.files })), { name: OTHER_NAME, files: null }];
  return entries.map((entry, index) => ({
    ...entry,
    x: ((index % COLUMNS) - (COLUMNS - 1) / 2) * SPACING_X,
    z: Math.floor(index / COLUMNS) * SPACING_Z,
    h: entry.files === null ? 1.4 : Math.round((0.9 + 3.6 * (Math.log10(entry.files + 1) / Math.log10(maxFiles + 1))) * 100) / 100,
  }));
}

function blocksFor(places, lit, opacityOf) {
  return places.map((place) => {
    const color = lit.get(place.name) || BASE_COLOR;
    const common = { label: shortName(place.name), opacity: opacityOf(place.name) };
    return place.files === null
      ? outline(`sub:${place.name}`, place.x, place.h / 2, place.z, BLOCK, place.h, BLOCK, color, common)
      : solid(`sub:${place.name}`, place.x, place.h / 2, place.z, BLOCK, place.h, BLOCK, color, common);
  });
}

function legendForTools(used) {
  return [...used].map((name) => ({ color: TOOL_COLORS[name] || FALLBACK_COLOR, label: name }));
}

function overviewSpec(facts) {
  const places = layout(facts);
  const { profile } = facts;
  return {
    camera: CAMERA,
    legend: [{ color: BASE_COLOR, label: "subpaquete de src/transformers (la altura sigue el número de archivos)" },
      { color: BASE_COLOR, label: `${OTHER_NAME}: documentación, pruebas y otros` }],
    boxes: blocksFor(places, new Map(), () => OVERVIEW_OPACITY),
    streams: [],
    caption: `El repositorio que recorre el modelo: ${formatInt(profile.totals.source_files)} archivos de código en ${profile.subpackages.length} subpaquetes de Transformers ${facts.fixture.tag}, `
      + `más lo que queda fuera de src. El modelo no ve este mapa: solo recibe lo que devuelven sus ${facts.tools.length} herramientas (${SEARCH_LABEL}).`,
  };
}

function questionSpec(facts, question) {
  const places = layout(facts);
  const byName = new Map(places.map((place) => [place.name, place]));
  const { bySub, anchors } = touchesOf(question, facts.names);
  const lit = new Map([...bySub].map(([name, entry]) => [name, TOOL_COLORS[entry.firstTool] || FALLBACK_COLOR]));
  const verdicts = verdictsOf(question, facts.names);
  const boxes = blocksFor(places, lit, (name) => (lit.has(name) ? LIT_OPACITY : DIM_OPACITY));
  for (const [name, entry] of bySub) {
    const place = byName.get(name);
    const calls = entry.calls.map((call) => `${call.index} ${call.name}`);
    boxes.push(tag(`call:${name}`, place.x, place.h + 1.3, place.z, calls.length > 2 ? `${calls.slice(0, 2).join(" · ")} · +${calls.length - 2}` : calls.join(" · ")));
  }
  const beacon = (prefix, map, color, mark, offset, wire) => {
    for (const [name, count] of map) {
      const place = byName.get(name);
      const id = `${prefix}:${name}`;
      const size = 0.75;
      const options = { label: `${mark} ${count}` };
      boxes.push(wire
        ? outline(id, place.x + offset, place.h + 0.4, place.z - 2, size, size, size, color, { ...options, opacity: 0.8 })
        : solid(id, place.x + offset, place.h + 0.4, place.z - 2, size, size, size, color, options));
    }
  };
  beacon("ok", verdicts.ok, OK_COLOR, "✓", -0.9, false);
  beacon("bad", verdicts.bad, BAD_COLOR, "✗", 0.9, false);
  beacon("miss", verdicts.miss, MISS_COLOR, "○", 0, true);
  if (verdicts.hallucinated > 0) {
    boxes.push(tag("tag:hallucinated", 0, 0.2, -3.2, `✗ ${plural(verdicts.hallucinated, "cita inexistente", "citas inexistentes")}`));
  }
  const streams = [];
  const top = (name) => byName.get(name).h + 0.5;
  anchors.slice(1).forEach((anchor, index) => {
    const from = anchors[index];
    if (from.sub === anchor.sub) return;
    const a = byName.get(from.sub);
    const b = byName.get(anchor.sub);
    streams.push({ id: `trail:${index + 1}`, from: [a.x, top(from.sub), a.z], to: [b.x, top(anchor.sub), b.z], rate: 3, travel: 1.6, color: TOOL_COLORS[anchor.tool] || FALLBACK_COLOR, spread: 0.2 });
  });
  const used = new Set(question.trace.filter((step) => step.touched.length).map((step) => step.name));
  const legend = [...legendForTools(used), { color: OK_COLOR, label: "✓ cita correcta" }, { color: BAD_COLOR, label: "✗ cita equivocada" }, { color: MISS_COLOR, label: "○ esperada y sin citar" }];
  const path = anchors.length ? anchors.map((anchor, index) => `${index + 1}. ${shortName(anchor.sub)}`).join(" → ") : "ninguna ubicación";
  return {
    camera: CAMERA, legend, boxes, streams,
    caption: `Pregunta «${question.id}»: el modelo hizo ${plural(question.tool_calls.executed, "llamada", "llamadas")} y recorrió ${path}. `
      + `Verde: citas que el código comprobó; rojo: citas equivocadas; hueco: ubicaciones esperadas que nadie citó (${SEARCH_LABEL}).`,
  };
}

export function buildSearchSpecs(run, profile) {
  const facts = searchFacts(run, profile);
  if (!facts) return null;
  return { repomap: [overviewSpec(facts), ...facts.questions.map((question) => questionSpec(facts, question))] };
}

// ---------------------------------------------------------------- the transcript

function argsText(args) {
  const text = Object.entries(args).map(([key, value]) => `${key}=${typeof value === "string" ? JSON.stringify(value) : value}`).join(", ");
  return text.length > 96 ? `${text.slice(0, 93)}…` : text;
}

function citationPlace(citation) {
  return `${citation.path}${citation.line ? `:${citation.line}${citation.end_line ? `-${citation.end_line}` : ""}` : ""}`;
}

function markOf(citation) {
  return citation.verdict === "correct" ? "✓" : citation.verdict === "file_only" ? "~" : "✗";
}

function verdictCell(citation) {
  return { correct: "✓ correcta", wrong: "✗ equivocada", hallucinated: "✗ alucinada", file_only: "~ solo el archivo" }[citation.verdict] || citation.verdict;
}

function uncited(question) {
  const covered = new Set(question.grade.citations.filter((citation) => citation.verdict === "correct").map((citation) => citation.matched));
  return question.truth.expected.filter((_, index) => !covered.has(index));
}

function answerLines(question) {
  const lines = question.answer.split("\n").map((line) => line.trim()).filter(Boolean);
  const shown = lines.slice(0, MAX_ANSWER_LINES);
  const rest = lines.length - shown.length;
  return [out(`el modelo dijo: ${shown[0] || "(sin respuesta)"}`), ...shown.slice(1).map((line) => out(`  ${line}`)), ...(rest > 0 ? [dim(`  … (${plural(rest, "línea más", "líneas más")})`)] : [])];
}

function questionBeat(facts, question, first) {
  const { grade } = question;
  const missing = uncited(question);
  const lines = [out(`pregunta: ${question.text}`)];
  for (const step of question.trace) {
    lines.push(out(`▶ ${step.name}(${argsText(step.arguments)})`));
    lines.push((step.ok ? ok : warn)(`  ${step.summary}`));
  }
  lines.push(...answerLines(question));
  lines.push(dim("el código comprobó (verdad de referencia calculada con ripgrep y ast, no escrita a mano):"));
  for (const citation of grade.citations.slice(0, MAX_CITATION_LINES)) {
    lines.push((citation.verdict === "correct" ? ok : warn)(`${markOf(citation)} ${citationPlace(citation)} — ${REASON_ES[citation.reason] || citation.reason}`));
  }
  if (grade.citations.length > MAX_CITATION_LINES) lines.push(dim(`  … (${plural(grade.citations.length - MAX_CITATION_LINES, "cita más", "citas más")})`));
  for (const entry of missing.slice(0, 4)) lines.push(warn(`○ esperada y sin citar: ${placeText(entry)}`));
  const { counts } = grade;
  lines.push((grade.verdict === "pass" ? ok : warn)(`veredicto: ${VERDICT_ES[grade.verdict]} — ${grade.covered} de ${grade.expected} esperadas · ${plural(counts.correct, "correcta", "correctas")}, ${plural(counts.wrong, "equivocada", "equivocadas")}, alucinadas: ${counts.hallucinated}`));
  lines.push(dim(SEARCH_LABEL));
  const rows = [
    ...grade.citations.map((citation) => [citationPlace(citation), verdictCell(citation), REASON_ES[citation.reason] || citation.reason]),
    ...missing.map((entry) => ["(sin cita)", "○ esperada", placeText(entry)]),
  ].slice(0, MAX_ROWS);
  return pbeat({
    lines,
    snippet: first ? "repo-citation-grader" : null,
    find: first ? ["file_only", "hallucinated"] : [],
    visual: { type: "table", title: `«${question.id}»: lo que dijo el modelo y lo que comprobó el código`, columns: ["El modelo dijo", "El código comprobó", "Detalle"], rows, caption: SEARCH_LABEL },
    status: { state: grade.verdict === "pass" ? "ok" : "warn", text: `veredicto: ${VERDICT_ES[grade.verdict]}` },
    note: `${plural(question.tool_calls.executed, "llamada", "llamadas")} a herramientas en ${secondsText(question.timing.wall_seconds)} a ${formatNum(question.tokens.tokens_per_second, 1)} t/s. `
      + `El modelo decidió qué buscar; el código ejecutó la búsqueda y después comprobó cada cita, no el modelo (${SEARCH_LABEL}).`,
  });
}

function toolsBeat(facts) {
  const { settings, tools, model } = facts;
  return pbeat({
    command: "PYTHONPATH=python python3 -m pudu_agent.repo_agent_record",
    lines: [
      dim(`${model.tag} · num_ctx ${settings.num_ctx} · seed ${settings.seed} · temperatura 0 · como máximo ${settings.max_iterations} vueltas por pregunta`),
      out(`el modelo decide qué buscar y llama a ${plural(tools.length, "herramienta", "herramientas")}: ${spanishList(tools.map((tool) => tool.name))}`),
      ok(`todas son de solo lectura: ninguna escribe, ejecuta ni sale del repositorio`),
      ok(`cada resultado es acotado: como máximo ${settings.max_list} elementos y ${formatInt(settings.max_result_chars)} caracteres, con rutas relativas`),
      warn("cada llamada se valida contra un esquema antes de ejecutarse; si no es válida, el modelo recibe el error y no se ejecuta nada"),
      dim(SEARCH_LABEL),
    ],
    visual: {
      type: "cards",
      title: "Las herramientas que recibe el modelo",
      cards: tools.map((tool) => ({ title: tool.name, badge: tool.name === "read_lines" ? "confinada" : "solo lectura", text: tool.description })),
    },
    snippet: "repo-read-lines", find: ["..", "resolve", "relative_to"],
    status: { state: "ok", text: "herramientas de solo lectura, acotadas" },
    note: `Aquí el modelo está al volante: decide qué buscar y en qué orden, pero solo puede llamar a estas ${tools.length} herramientas. Ninguna sale del repositorio: read_lines rechaza «..», rutas absolutas y enlaces simbólicos hacia afuera (${SEARCH_LABEL}).`,
  });
}

function totalsBeat(facts) {
  const { totals, questions } = facts;
  const counts = totals.verdicts;
  const rate = totals.hallucinated_rate;
  return pbeat({
    lines: [
      out(`preguntas: ${totals.questions} · correctas ${counts.pass} · parciales ${counts.partial} · incorrectas ${counts.fail} · sin citas ${counts.no_citations}`),
      out(`llamadas a herramientas: ${totals.tool_calls_executed} ejecutadas · ${totals.tool_calls_rejected} rechazadas`),
      out(`citas: ${totals.citations} · correctas ${totals.correct} · equivocadas ${totals.wrong} · alucinadas: ${totals.hallucinated}`),
      (totals.hallucinated ? warn : ok)(rate === null ? "tasa de citas alucinadas: sin citas" : `tasa de citas alucinadas: ${pct(rate)}`),
      ok(`medido: ${secondsText(totals.wall_seconds_mean)} por pregunta · ${formatNum(totals.tokens_per_second, 1)} t/s`),
      dim(SEARCH_LABEL),
    ],
    visual: {
      type: "table",
      title: "Las cuatro preguntas de la corrida registrada",
      columns: ["Pregunta", "Llamadas", "Correctas", "Equivocadas", "Alucinadas", "Veredicto", "Tiempo", "t/s"],
      rows: questions.map((question) => [question.id, String(question.tool_calls.executed), String(question.grade.counts.correct), String(question.grade.counts.wrong),
        String(question.grade.counts.hallucinated), VERDICT_ES[question.grade.verdict], secondsText(question.timing.wall_seconds), formatNum(question.tokens.tokens_per_second, 1)]),
      caption: SEARCH_LABEL,
    },
    status: { state: totals.hallucinated ? "warn" : "ok", text: totals.hallucinated ? "hay citas alucinadas" : "ninguna cita alucinada en esta corrida" },
    note: `Resultado de las ${totals.questions} preguntas (${SEARCH_LABEL}): ${counts.pass} correctas de punta a punta. `
      + (totals.hallucinated ? `${plural(totals.hallucinated, "cita apuntaba", "citas apuntaban")} a una ruta o línea inexistente.` : "Ninguna cita apuntó a una ruta o línea inexistente, y aun así no todas las respuestas fueron correctas."),
  });
}

function trustBeat(facts) {
  const { questions, totals, settings } = facts;
  const silent = questions.filter((question) => question.grade.verdict === "no_citations" && question.grade.expected > 0);
  const partial = questions.filter((question) => question.grade.verdict === "partial");
  const failing = questions.filter((question) => question.grade.verdict !== "pass");
  const cards = [
    {
      title: "Un «no lo encontré» también se comprueba", badge: "comprobar",
      text: silent.length
        ? silent.map((question) => `En «${question.id}» el modelo no citó nada, aunque el código encontró ${plural(question.grade.expected, "ubicación esperada", "ubicaciones esperadas")}.`).join(" ")
        : "En esta corrida el modelo citó algo en cada pregunta. Si afirma que no hay resultados, compruébelo igual con la herramienta o con rg.",
    },
    {
      title: "Existir no es lo mismo que ser la respuesta", badge: "comprobar",
      text: totals.wrong
        ? `${plural(totals.wrong, "cita existía", "citas existían")} y apuntaba a un lugar real que no era la respuesta${partial.length ? ` (en «${partial.map((question) => question.id).join("», «")}»)` : ""}. Revise cada cita contra el código.`
        : "Ninguna cita equivocada en esta corrida. Aun así, que una ruta exista no prueba que sea la respuesta: revise cada cita.",
    },
    {
      title: "Citas inexistentes", badge: totals.hallucinated ? "descartar" : "medido",
      text: totals.hallucinated
        ? `${plural(totals.hallucinated, "cita", "citas")} de ${totals.citations} (${pct(totals.hallucinated_rate)}) apuntaban a una ruta o línea que no existe: el código las descarta y las cuenta.`
        : `0 de ${totals.citations} citas apuntaron a una ruta o línea inexistente en esta corrida. Con una sola corrida por pregunta eso no garantiza que no vuelva a ocurrir.`,
    },
    {
      title: "Lo que esta corrida no prueba", badge: "límite",
      text: `Una corrida por pregunta, seed ${settings.seed}, temperatura 0 y ${plural(questions.length, "pregunta", "preguntas")} sobre un solo repositorio: no es un benchmark. El contexto fue de ${formatInt(settings.num_ctx)} tokens.`,
    },
  ];
  return pbeat({
    lines: [
      (failing.length ? warn : ok)(failing.length
        ? `no fueron correctas de punta a punta: ${spanishList(failing.map((question) => `«${question.id}» (${VERDICT_ES[question.grade.verdict]})`))}`
        : "todas las preguntas fueron correctas de punta a punta en esta corrida"),
      warn("el modelo propone la búsqueda y la respuesta; el código ejecuta las herramientas y comprueba las citas; una persona decide"),
      dim(SEARCH_LABEL),
    ],
    visual: { type: "cards", title: "Cuándo confiar en un modelo que busca en un repositorio", cards },
    status: { state: "warn", text: "cada cita se comprueba" },
    note: `La regla práctica: deje que el modelo decida qué buscar, pero compruebe cada cita con código antes de usarla (${SEARCH_LABEL}). Un modelo local de 4B acierta cuando la herramienta le da el dato y falla cuando tiene que decidir qué buscar.`,
  });
}

export function buildSearchTranscript(run, profile) {
  const facts = searchFacts(run, profile);
  if (!facts) return null;
  const beats = [toolsBeat(facts), sceneBeat("repomap", 0,
    `El mapa del repositorio: un bloque por subpaquete de Transformers, con la altura según el número de archivos. El modelo no lo ve; la escena sirve para seguir por dónde busca (${SEARCH_LABEL}).`)];
  facts.questions.forEach((question, index) => {
    beats.push(questionBeat(facts, question, index === 0));
    beats.push(sceneBeat("repomap", index + 1,
      `El recorrido de «${question.id}» sobre el mapa: cada llamada ilumina el subpaquete que tocó, la estela une una llamada con la siguiente y las marcas muestran lo que el código comprobó (${SEARCH_LABEL}).`));
  });
  beats.push(totalsBeat(facts), trustBeat(facts));
  return {
    id: "buscar",
    title: "El modelo al volante: buscar en un repositorio gigante",
    disclaimer: DISCLAIMER,
    concept: {
      title: "El modelo decide, el código comprueba",
      text: `Un modelo local de ${facts.model.tag} decide qué buscar y llama a herramientas de solo lectura sobre un repositorio de ${formatInt(facts.profile.totals.source_files)} archivos de código. `
        + "El código ejecuta cada llamada y comprueba cada cita de la respuesta final contra la verdad de referencia.",
    },
    snippets: ["repo-read-lines", "repo-citation-grader"],
    beats,
    concepts: [
      { title: "Qué decide el modelo y qué decide el código", text: "El modelo decide la herramienta, sus argumentos y el orden; el código valida cada llamada, la ejecuta con límites y, al final, comprueba que cada ruta y cada línea citada existan y coincidan con lo esperado." },
      { title: "Qué mide esta corrida", text: `${facts.questions.length} preguntas sobre ${facts.fixture.name} ${facts.fixture.tag}, un solo prompt genérico, una corrida por pregunta y un solo modelo. No es un benchmark: es una corrida en este equipo.` },
    ],
  };
}
