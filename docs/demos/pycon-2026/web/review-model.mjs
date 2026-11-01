// Pure logic for the "revisar" chapter (a local reviewer that runs unattended): facts derived from the recorded run,
// the "pipeline" scene specs and the chapter transcript. It builds on journey-model.mjs and, like it, never touches the
// DOM, the network, the clock or unseeded randomness. Every number comes from review-watch-run.json.

import {
  DISCLAIMER, formatInt, formatNum, out, ok, warn, dim, pbeat, sceneBeat, solid, outline, tag, pct, ofText,
} from "./journey-model.mjs";

export const REVIEW_SCHEMA = "pudu.review-watch-run/v1";
export const REVIEW_LABEL = "medido en este equipo; una corrida sobre commits de este mismo repositorio";
export const PROJECTION_LABEL = "proyección aritmética, no medida 24 h";
export const EXAMPLE_LABEL = "ejemplo documentado, no instalado";
export const LABEL_DETERMINISTIC = "determinista";
export const LABEL_VERIFIED = "verificado contra el diff";
export const LABEL_OUTSIDE = "fuera del diff";
export const LABEL_CORROBORATED = "corroborado por la regla determinista";

const CROSS_LABELS = [LABEL_VERIFIED, LABEL_OUTSIDE, LABEL_CORROBORATED];
const RISK_ES = { low: "bajo", medium: "medio", high: "alto" };
const RISK_RANK = { low: 0, medium: 1, high: 2 };
const KIND_ES = {
  complexity: "complejidad", eval_exec: "eval/exec", shell_true: "shell=True", pickle_load: "pickle", yaml_unsafe_load: "yaml sin SafeLoader",
  bare_except: "except sin tipo", assert_validation: "assert como validación", parse_error: "no se puede analizar",
};
const SECURITY_RULES = ["eval_exec", "shell_true", "pickle_load", "yaml_unsafe_load"];
// The interval of the documented launchd example (com.pudu.review-watch.plist.example), a documented default and not a measurement.
const EXAMPLE_INTERVAL = 300;

const RULES_COLOR = "#ffd18b";
const MODEL_COLOR = "#d6a6ff";
const VERIFIED_COLOR = "#7fe0a8";
const OUTSIDE_COLOR = "#ff7a59";
const CORROBORATED_COLOR = "#56b4e9";
const COMMIT_COLOR = "#e9f0eb";
const GATE_DIFF_COLOR = "#9de0bd";
const BELT_COLOR = "#8aa39b";

const finite = Number.isFinite;
const round2 = (value) => Math.round(value * 100) / 100;
const plural = (count, one, many) => `${formatInt(count)} ${count === 1 ? one : many}`;
const sum = (values) => values.reduce((total, value) => total + value, 0);
const base = (path) => String(path).split("/").pop();
const listText = (names) => (names.length > 1 ? `${names.slice(0, -1).join(", ")} y ${names[names.length - 1]}` : names[0] || "");

// ---------------------------------------------------------------- facts

function usableFinding(found) {
  return found && typeof found.file === "string" && finite(found.line) && typeof found.kind === "string" && typeof found.message === "string"
    && CROSS_LABELS.includes(found.label) && found.checks && typeof found.checks === "object";
}

function usableCommit(item) {
  if (!item || typeof item.sha !== "string" || typeof item.short !== "string" || typeof item.subject !== "string" || item.status !== "reviewed") return false;
  const { diff, deterministic, model, cross_check: check, timing } = item;
  if (!diff || ![diff.files_total, diff.files_reviewed, diff.added_lines].every(finite) || !Array.isArray(diff.files_skipped)) return false;
  if (!deterministic || !Array.isArray(deterministic.findings) || ![deterministic.files_parsed, deterministic.parse_errors, deterministic.functions_checked].every(finite)) return false;
  if (!model || !["ok", "invalid"].includes(model.status) || !Array.isArray(model.findings) || !model.findings.every(usableFinding)) return false;
  if (!finite(model.timing?.wall_seconds) || !model.tokens || typeof model.tokens !== "object") return false;
  if (model.status === "ok" && !(model.risk in RISK_RANK)) return false;
  if (!check || ![check.total, check.verified, check.outside_diff, check.corroborated].every(finite) || !finite(timing?.wall_seconds)) return false;
  return true;
}

// Everything the chapter shows, derived once from the run document; null when it is unusable.
export function reviewFacts(review) {
  if (review?.schema !== REVIEW_SCHEMA || !Array.isArray(review.commits) || review.commits.length < 2) return null;
  const { totals, projection, settings, model } = review;
  if (!totals || !projection || !settings || typeof model?.tag !== "string") return null;
  if (![totals.commits, totals.model_calls, totals.model_valid, totals.model_invalid, totals.deterministic_findings, totals.model_findings,
    totals.wall_seconds_mean, totals.tokens_per_second, totals.risk?.low, totals.risk?.medium, totals.risk?.high,
    settings.num_ctx, settings.seed, settings.complexity_limit, settings.max_findings].every(finite)) return null;
  if (totals.hallucinated_location_rate !== null && !finite(totals.hallucinated_location_rate)) return null;
  if (![projection.seconds_per_commit, projection.commits_per_hour, projection.commits_per_day, projection.seconds_per_commit_excluding_load,
    projection.commits_per_hour_excluding_load].every(finite) || projection.label !== PROJECTION_LABEL) return null;
  if (!review.commits.every(usableCommit)) return null;
  const commits = review.commits;
  const counts = {
    rules: sum(commits.map((item) => item.deterministic.findings.length)),
    model: sum(commits.map((item) => item.model.findings.length)),
    verified: sum(commits.map((item) => item.cross_check.verified)),
    outside: sum(commits.map((item) => item.cross_check.outside_diff)),
    corroborated: sum(commits.map((item) => item.cross_check.corroborated)),
  };
  const all = commits.flatMap((item) => item.model.findings.map((found) => ({ item, found })));
  const coinciding = all.filter(({ item, found }) => item.deterministic.findings.some((rule) => rule.file === found.file && rule.line === found.line)).length;
  const unseen = all.filter(({ found }) => found.checks.in_prompt === false).length;
  const kinds = {};
  for (const item of commits) for (const rule of item.deterministic.findings) kinds[rule.kind] = (kinds[rule.kind] || 0) + 1;
  return {
    review, commits, count: commits.length, totals, projection, settings, model, counts, coinciding, unseen, kinds,
    parseErrors: sum(commits.map((item) => item.deterministic.parse_errors)),
    security: all.filter(({ found }) => found.kind === "security").length,
    featured: featuredIndex(commits),
  };
}

// The commit the single-commit view follows: the first one with a location outside the diff, otherwise the riskiest
// one (most model findings on a tie).
function featuredIndex(commits) {
  const outside = commits.findIndex((item) => item.cross_check.outside_diff > 0);
  if (outside >= 0) return outside;
  const rank = (item) => RISK_RANK[item.model.risk] ?? -1;
  let best = 0;
  commits.forEach((item, index) => {
    const current = commits[best];
    if (rank(item) > rank(current) || (rank(item) === rank(current) && item.model.findings.length > current.model.findings.length)) best = index;
  });
  return best;
}

// ---------------------------------------------------------------- the pipeline scene

const X = { queue: -16, rules: -9, model: -1.5, diff: 6.5, log: 14.5 };
const FLOOR = -0.8;
const stand = (height) => FLOOR + height / 2;

// Particle density follows the count (the largest count in a view is 8 particles per second); an empty label has no stream.
const rateFor = (count, max) => (count > 0 ? round2(Math.max(0.9, (count / max) * 8)) : 0);

function legendFor(facts, counts) {
  return [
    { color: RULES_COLOR, label: `${LABEL_DETERMINISTIC} · ${counts.rules}` },
    { color: VERIFIED_COLOR, label: `${LABEL_VERIFIED} · ${counts.verified}` },
    { color: OUTSIDE_COLOR, label: `${LABEL_OUTSIDE} · ${counts.outside}` },
    { color: CORROBORATED_COLOR, label: `${LABEL_CORROBORATED} · ${counts.corroborated}` },
    { color: MODEL_COLOR, label: `${facts.model.tag} · hallazgo aún sin verificar` },
    { color: COMMIT_COLOR, label: "commit" },
  ];
}

function stageBoxes(labels) {
  return [
    outline("belt", -0.5, FLOOR - 0.2, 0, 34, 0.4, 3, BELT_COLOR, { opacity: 0.2 }),
    solid("gate:rules", X.rules, stand(4.4), 0, 1, 4.4, 9.5, RULES_COLOR, { opacity: 0.5 }),
    solid("block:model", X.model, stand(3.2), 0, 5.2, 3.2, 7.5, MODEL_COLOR, { opacity: 0.8 }),
    solid("gate:diff", X.diff, stand(4.4), 0, 1, 4.4, 9.5, GATE_DIFF_COLOR, { opacity: 0.5 }),
    solid("block:log", X.log, stand(2.4), 0, 4.6, 2.4, 8, COMMIT_COLOR, { opacity: 0.55 }),
    tag("tag:rules", X.rules, 2.4, 7, labels.rules),
    tag("tag:model", X.model, 2.4, -7, labels.model),
    tag("tag:diff", X.diff, 2.4, 7, labels.diff),
    tag("tag:log", X.log, 2.4, -7, labels.log),
  ];
}

function flowStreams(counts, withQueue) {
  const max = Math.max(counts.rules, counts.model, counts.verified, counts.outside, counts.corroborated, withQueue || 0, 1);
  const stream = (id, from, to, color, count, z = 0) => {
    const rate = rateFor(count, max);
    return rate > 0 ? [{ id, from: [from, 0, z], to: [to, 0, z], rate, travel: 1.8, color, spread: 0.3 }] : [];
  };
  return [
    ...(withQueue ? stream("commits:queue", X.queue + 0.8, X.rules - 0.8, COMMIT_COLOR, withQueue) : []),
    ...stream("findings:rules", X.rules + 0.8, X.model - 2.8, RULES_COLOR, counts.rules),
    ...stream("findings:model", X.model + 2.8, X.diff - 0.8, MODEL_COLOR, counts.model),
    ...stream("findings:verified", X.diff + 0.8, X.log - 2.6, VERIFIED_COLOR, counts.verified, -2.4),
    ...stream("findings:outside", X.diff + 0.8, X.log - 2.6, OUTSIDE_COLOR, counts.outside, 0),
    ...stream("findings:corroborated", X.diff + 0.8, X.log - 2.6, CORROBORATED_COLOR, counts.corroborated, 2.4),
  ];
}

const CAMERA = { yaw: -0.2, pitch: 0.95, span: 36, center: [-1, 0, 0] };

function overviewSpec(facts) {
  const { commits, count, counts, model } = facts;
  const queue = commits.map((item, index) => solid(`commit:${item.short}`, X.queue, stand(1.1), ((count - 1) / 2 - index) * 1.5, 1.1, 1.1, 1.1, COMMIT_COLOR, { opacity: 0.9 }));
  return {
    camera: CAMERA, legend: legendFor(facts, counts),
    boxes: [...stageBoxes({ rules: "reglas deterministas", model: model.tag, diff: "verificación contra el diff", log: "registro (JSONL)" }), ...queue,
      tag("tag:queue", X.queue, 2.4, -7, `${count} commits`)],
    streams: flowStreams(counts, count),
    caption: `${count} commits entran por la izquierda, pasan por las reglas deterministas (sin modelo), por ${model.tag} y por una verificación contra el diff que hace el código, y quedan en el registro. `
      + `Cada partícula es un hallazgo: ámbar, determinista; verde, ${LABEL_VERIFIED}; rojo, ${LABEL_OUTSIDE}; azul, ${LABEL_CORROBORATED}. La densidad sigue el número de hallazgos (${REVIEW_LABEL}).`,
  };
}

function commitSpec(facts) {
  const item = facts.commits[facts.featured];
  const counts = { rules: item.deterministic.findings.length, model: item.model.findings.length, verified: item.cross_check.verified,
    outside: item.cross_check.outside_diff, corroborated: item.cross_check.corroborated };
  const risk = RISK_ES[item.model.risk] || "sin respuesta válida";
  const labels = {
    rules: `reglas · ${plural(counts.rules, "hallazgo", "hallazgos")}`,
    model: `${facts.model.tag} · ${plural(counts.model, "hallazgo", "hallazgos")} · ${formatNum(item.model.timing.wall_seconds, 1)} s`,
    diff: `contra el diff · ${plural(counts.verified, "verificado", "verificados")} · ${counts.outside} fuera`,
    log: "registro · 1 línea",
  };
  return {
    camera: CAMERA, legend: legendFor(facts, counts),
    boxes: [...stageBoxes(labels), solid(`commit:${item.short}`, (X.model + X.diff) / 2 + 0.2, stand(1.1), 0, 1.1, 1.1, 1.1, COMMIT_COLOR, { opacity: 0.95 }),
      tag("tag:commit", (X.model + X.diff) / 2 + 0.2, 1.2, -3.2, `${item.short} · riesgo ${risk}`)],
    streams: flowStreams(counts, 0),
    caption: `Un commit, ${item.short} «${item.subject}»: las reglas encontraron ${counts.rules}; ${facts.model.tag} propuso ${counts.model} y la verificación dejó ${counts.verified} verificados, `
      + `${counts.outside} fuera del diff y ${counts.corroborated} corroborados. El commit tardó ${formatNum(item.timing.wall_seconds, 1)} s de punta a punta (${REVIEW_LABEL}).`,
  };
}

function totalsSpec(facts) {
  const { counts, totals, count } = facts;
  const max = Math.max(counts.rules, counts.verified, counts.outside, counts.corroborated, 1);
  const unit = 6 / max;
  const bars = [["rules", "determinista", RULES_COLOR], ["verified", "verificado", VERIFIED_COLOR], ["outside", "fuera del diff", OUTSIDE_COLOR],
    ["corroborated", "corroborado", CORROBORATED_COLOR]];
  const boxes = [solid("block:log", 14, -0.15, 0, 14, 0.3, 5.5, COMMIT_COLOR, { opacity: 0.5 }), tag("tag:log", 14, 0, -4.4, `registro · ${count} commits`)];
  bars.forEach(([key, name, color], index) => {
    const x = 9.5 + index * 3;
    const height = counts[key] > 0 ? counts[key] * unit : 0.12;
    boxes.push(solid(`bar:${key}`, x, height / 2, 0, 2, height, 2, color, { label: String(counts[key]) }));
    boxes.push(tag(`name:${key}`, x, 0, 3 + (index % 2) * 1.6, name));
  });
  const rate = totals.hallucinated_location_rate;
  boxes.push(tag("tag:rate", 14, 0, -6.2, rate === null ? "sin hallazgos del modelo" : `${LABEL_OUTSIDE}: ${counts.outside} de ${counts.model} (${pct(rate)})`));
  boxes.push(tag("tag:speed", 14, 0, -8, `${formatNum(totals.wall_seconds_mean, 1)} s por commit · ${formatNum(totals.tokens_per_second, 1)} t/s`));
  return {
    camera: { yaw: -0.18, pitch: 0.95, span: 24, center: [14, 0, 0] }, legend: legendFor(facts, counts), boxes, streams: [],
    caption: `Totales de ${count} commits: ${counts.rules} hallazgos deterministas y ${counts.model} del modelo (${counts.verified} verificados, ${counts.outside} fuera del diff, ${counts.corroborated} corroborados). `
      + `${rate === null ? "El modelo no propuso hallazgos." : `Tasa de ubicaciones fuera del diff: ${pct(rate)}.`} Promedio ${formatNum(totals.wall_seconds_mean, 1)} s por commit a ${formatNum(totals.tokens_per_second, 1)} t/s (${REVIEW_LABEL}).`,
  };
}

export function buildReviewSpecs(review) {
  const facts = reviewFacts(review);
  if (!facts) return null;
  return { pipeline: [overviewSpec(facts), commitSpec(facts), totalsSpec(facts)] };
}

// ---------------------------------------------------------------- the transcript

function kindsText(kinds) {
  return Object.entries(kinds).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([kind, count]) => `${KIND_ES[kind] || kind} ${count}`).join(" · ");
}

function deterministicBeat(facts) {
  const { review, commits, counts, settings, kinds } = facts;
  const securityHits = SECURITY_RULES.reduce((total, kind) => total + (kinds[kind] || 0), 0);
  return pbeat({
    command: "PYTHONPATH=python python3 -m pudu_agent.review_record",
    lines: [
      dim(`captura del ${review.captured} · ${review.machine} · Ollama ${review.ollama_version}`),
      out(`${facts.count} commits de este repositorio, del más antiguo al más reciente; en cada uno, ast.parse y reglas sobre los archivos Python cambiados`),
      ...commits.map((item) => (item.deterministic.findings.length ? warn : ok)(`${item.short} · ${item.subject} · ${plural(item.deterministic.findings.length, "hallazgo", "hallazgos")}`)),
      warn(`${plural(counts.rules, "hallazgo determinista", "hallazgos deterministas")} en total: ${kindsText(kinds) || "ninguno"}`),
      (securityHits ? warn : ok)(securityHits
        ? `${plural(securityHits, "hallazgo", "hallazgos")} de las reglas de seguridad (eval/exec, shell=True, pickle, yaml)`
        : "ninguna regla de seguridad (eval/exec, shell=True, pickle, yaml sin SafeLoader) se activó en estos commits"),
      dim(`umbral ${settings.complexity_limit}: una función nueva con más ramas que eso se marca; las reglas no usan ningún modelo`),
      dim(REVIEW_LABEL),
    ],
    visual: {
      type: "table",
      title: "Qué midieron y qué encontraron las reglas, commit por commit",
      columns: ["Commit", "Archivos Python", "Funciones nuevas", "Complejidad máx.", "Hallazgos deterministas"],
      rows: commits.map((item) => [item.short, `${item.deterministic.files_parsed} de ${item.diff.files_reviewed}`, String(item.deterministic.functions_checked),
        item.deterministic.max_complexity === null ? "—" : String(item.deterministic.max_complexity), String(item.deterministic.findings.length)]),
      caption: REVIEW_LABEL,
    },
    snippet: "review-ast-rules", find: ["eval_exec", "shell_true"],
    status: { state: "ok", text: "reglas deterministas, sin modelo" },
    note: `Primero las reglas: son código, tardan milisegundos y dan siempre el mismo resultado (${REVIEW_LABEL}). Solo se marcan las líneas que el commit añadió; en estos commits las reglas encontraron ${counts.rules} hallazgos, todos de complejidad por encima de ${settings.complexity_limit}.`,
  });
}

function crossCheckBeat(facts) {
  const { commits, counts, totals, model, settings } = facts;
  const risk = totals.risk;
  return pbeat({
    lines: [
      out(`${model.tag} (${String(model.parameter_size).replace(".", ",")}, ${model.quantization}) · num_ctx ${settings.num_ctx} · seed ${settings.seed} · temperatura 0`),
      ok(`JSON válido: ${ofText(totals.model_valid, totals.model_calls)} respuestas con las claves, los tipos y el enum del esquema`),
      out(`riesgo según el modelo: bajo ${risk.low} · medio ${risk.medium} · alto ${risk.high}`),
      out(`hallazgos del modelo: ${counts.model} → ${counts.verified} ${LABEL_VERIFIED}, ${counts.outside} ${LABEL_OUTSIDE}, ${counts.corroborated} ${LABEL_CORROBORATED}`),
      warn("Validez estructural ≠ veracidad: el JSON puede ser válido y citar un archivo o una línea que el commit no tocó; por eso el código lo comprueba"),
      dim(REVIEW_LABEL),
    ],
    visual: {
      type: "table",
      title: "Cada hallazgo del modelo, contrastado con el diff por código",
      columns: ["Commit", "Riesgo", "Hallazgos del modelo", "Verificados", "Fuera del diff", "Corroborados", "Tiempo"],
      rows: commits.map((item) => [item.short, RISK_ES[item.model.risk] || "—", String(item.cross_check.total), String(item.cross_check.verified),
        String(item.cross_check.outside_diff), String(item.cross_check.corroborated), `${formatNum(item.timing.wall_seconds, 1)} s`]),
      caption: REVIEW_LABEL,
    },
    snippet: "review-cross-check", find: ["file_in_diff", "line_in_hunk"],
    status: { state: "warn", text: "válido no es lo mismo que cierto" },
    note: `El modelo devuelve JSON válido ${ofText(totals.model_valid, totals.model_calls)} veces. La verificación es código, no otro modelo: ¿el archivo está en el diff?, ¿la línea cae dentro de un bloque cambiado?, y, si afirma seguridad, ¿una regla determinista lo corrobora? (${REVIEW_LABEL}).`,
  });
}

function findingsBeat(facts) {
  const { commits, featured, counts, coinciding, unseen } = facts;
  const item = commits[featured];
  const pool = item.model.findings;
  const verified = pool.find((found) => found.label !== LABEL_OUTSIDE && found.checks.in_prompt) || pool.find((found) => found.label !== LABEL_OUTSIDE);
  const outside = pool.find((found) => found.label === LABEL_OUTSIDE) || commits.flatMap((entry) => entry.model.findings).find((found) => found.label === LABEL_OUTSIDE);
  const total = counts.model;
  const lines = [dim(`commit ${item.short} · ${item.subject}`)];
  if (verified) {
    lines.push(out(`modelo: [${verified.kind}] ${verified.file}:${verified.line} — ${verified.message}`));
    lines.push(ok(`archivo en el diff ✓ · línea dentro de un bloque cambiado ✓ → ${verified.label}`));
  }
  if (outside) {
    lines.push(out(`modelo: [${outside.kind}] ${outside.file}:${outside.line} — ${outside.message}`));
    lines.push(warn(`${outside.file}:${outside.line} → ${LABEL_OUTSIDE} (${outside.reason || "sin motivo registrado"}): ubicación inventada`));
  }
  lines.push((counts.outside ? warn : ok)(`${LABEL_OUTSIDE}: ${counts.outside} de ${total} hallazgos${counts.outside ? "" : " en esta corrida; no hubo ubicaciones inventadas que mostrar"}`));
  lines.push(warn(`${coinciding} de ${total} hallazgos del modelo coinciden en archivo y línea con una regla determinista: aportaron poco sobre lo que el código ya sabía`));
  lines.push(warn(`${unseen} de ${total} citan líneas que no estaban en la parte del diff que vio el modelo: las tomó de la lista de reglas del prompt`));
  lines.push(warn(`${LABEL_VERIFIED} dice que la ubicación existe, no que la afirmación sea cierta`));
  lines.push(dim(REVIEW_LABEL));
  return pbeat({
    lines,
    visual: {
      type: "table",
      title: `Los hallazgos del modelo en ${item.short}`,
      columns: ["Ubicación", "Tipo", "Etiqueta", "¿La vio el modelo?"],
      rows: pool.map((found) => [`${base(found.file)}:${found.line}`, found.kind, found.label,
        found.checks.in_prompt === true ? "sí" : found.checks.in_prompt === false ? "no, estaba fuera del prompt" : "sin dato"]),
      caption: REVIEW_LABEL,
    },
    status: { state: counts.outside ? "warn" : "ok", text: counts.outside ? "hay ubicaciones inventadas" : "ninguna ubicación inventada" },
    note: counts.outside
      ? `Esto pasó en la corrida: un hallazgo verificado contra el diff y otro que apunta fuera de él (${REVIEW_LABEL}). El segundo se descarta y se cuenta.`
      : `Esto pasó en la corrida (${REVIEW_LABEL}): ninguna ubicación quedó fuera del diff. Eso no convierte las afirmaciones en ciertas: el modelo repitió casi todo lo que las reglas ya habían marcado.`,
  });
}

function totalsBeat(facts) {
  const { totals, projection, counts } = facts;
  const mean = formatNum(totals.wall_seconds_mean, 1);
  const rate = totals.hallucinated_location_rate;
  return pbeat({
    lines: [
      out(`commits: ${totals.commits} · hallazgos deterministas ${counts.rules} · hallazgos del modelo ${counts.model}`),
      out(`por etiqueta: ${LABEL_DETERMINISTIC} ${counts.rules} · ${LABEL_VERIFIED} ${counts.verified} · ${LABEL_OUTSIDE} ${counts.outside} · ${LABEL_CORROBORATED} ${counts.corroborated}`),
      out(rate === null ? "tasa de ubicaciones fuera del diff: sin hallazgos del modelo" : `tasa de ubicaciones fuera del diff: ${pct(rate)}`),
      ok(`medido: ${mean} s por commit · ${formatNum(totals.tokens_per_second, 1)} t/s`),
      warn(`${PROJECTION_LABEL}: 3600 s ÷ ${mean} s ≈ ${formatNum(projection.commits_per_hour, 1)} commits por hora`),
      dim(`sin contar la carga del modelo: ${formatNum(projection.seconds_per_commit_excluding_load, 1)} s por commit ≈ ${formatNum(projection.commits_per_hour_excluding_load, 1)} por hora`),
      dim("no se midió ninguna jornada de 24 h: la proyección supone commits parecidos y un modelo ya cargado"),
    ],
    visual: {
      type: "table",
      title: "Qué se midió y qué se proyecta",
      columns: ["Cifra", "Valor", "Origen"],
      rows: [
        ["Segundos por commit", `${mean} s`, "medido en este equipo"],
        ["Tokens por segundo", `${formatNum(totals.tokens_per_second, 1)} t/s`, "medido en este equipo"],
        ["Commits por hora", formatNum(projection.commits_per_hour, 1), PROJECTION_LABEL],
        ["Commits por día", formatInt(projection.commits_per_day), PROJECTION_LABEL],
      ],
      caption: `${REVIEW_LABEL}; ${PROJECTION_LABEL}`,
    },
    status: { state: "warn", text: "proyección, no medida 24 h" },
    note: `Lo medido es lo de arriba: ${mean} s por commit en una corrida de ${totals.commits} commits. «A este ritmo» es aritmética sobre ese promedio (${PROJECTION_LABEL}); un revisor real tendría commits distintos, colas y pausas.`,
  });
}

function escalateBeat(facts) {
  const { totals, counts, security, parseErrors, commits } = facts;
  const risky = commits.filter((item) => item.model.risk !== "low").map((item) => item.short);
  return pbeat({
    lines: [
      ok("riesgo medio o alto, cualquier afirmación de seguridad, un archivo que no se puede analizar o una respuesta inválida: una persona decide"),
      ok(`${LABEL_OUTSIDE}: la ubicación se descarta y se cuenta; si la tasa sube, se revisa el prompt y el modelo, no el commit`),
      warn("este revisor no ejecuta pruebas ni demuestra nada: ordena la cola de revisión, no la reemplaza"),
      dim(REVIEW_LABEL),
    ],
    visual: {
      type: "cards",
      title: "Cuándo pasar el trabajo a una persona",
      cards: [
        { title: "Riesgo medio o alto", badge: "persona", text: `En esta corrida hubo ${plural(totals.risk.medium, "commit", "commits")} con riesgo medio${risky.length ? ` (${listText(risky)})` : ""} y ${totals.risk.high} con riesgo alto. Una persona los revisa aunque no haya hallazgos: el riesgo es la opinión del modelo, no una medición.` },
        { title: "Afirmaciones de seguridad", badge: "persona", text: security ? `El modelo marcó ${plural(security, "afirmación", "afirmaciones")} de seguridad; cada una pasa a una persona, también las que una regla corrobora: la regla confirma la ubicación, no el impacto.` : "En esta corrida el modelo no marcó ninguna afirmación de seguridad. Si lo hace, pasa a una persona aunque una regla determinista la corrobore: la regla confirma la ubicación, no el impacto." },
        { title: "Fuera del diff o inválido", badge: "descartar", text: `Un hallazgo fuera del diff se descarta y se cuenta (aquí, ${counts.outside} de ${counts.model}). Hubo ${totals.model_invalid} respuestas inválidas y ${parseErrors} archivos que no se pudieron analizar; si ocurre, ese commit espera a una persona.` },
        { title: "Lo que nadie comprobó", badge: "límite", text: "El revisor no ejecuta pruebas ni demuestra que un hallazgo sea cierto, y no mide el diseño. Es una cola priorizada para una persona, no un veredicto." },
      ],
    },
    status: { state: "warn", text: "la decisión final es de una persona" },
    note: "La regla práctica: las reglas y las comprobaciones filtran, el modelo prioriza y explica, y una persona decide lo que importa. Validez estructural ≠ veracidad.",
  });
}

function loopBeat(facts) {
  const { settings } = facts;
  return pbeat({
    command: `PYTHONPATH=python python3 -m pudu_agent.review_watch --repo . --state-dir ~/review-watch-state --interval ${EXAMPLE_INTERVAL}`,
    lines: [
      dim(EXAMPLE_LABEL),
      out(`cada ${EXAMPLE_INTERVAL} s lee solo git: rev-list → commits nuevos, del más antiguo al más reciente`),
      out("cursor.json recuerda el último commit revisado; records.jsonl guarda una línea JSON por commit"),
      ok("SIGINT y SIGTERM: termina el commit actual y se detiene"),
      warn(`com.pudu.review-watch.plist.example · ${EXAMPLE_LABEL}`),
      dim("nada de esto está instalado en este equipo: para usarlo, instálelo a mano con launchctl (ver el README de la carpeta review-watch)"),
    ],
    visual: {
      type: "cards",
      title: "Qué lo hace seguro de dejar corriendo",
      cards: [
        { title: "Solo lectura", badge: "git", text: "Solo ejecuta git rev-list, rev-parse, show y cat-file. No hace checkout ni ejecuta código del repositorio: los archivos se leen como datos con ast.parse." },
        { title: "Solo loopback", badge: "Ollama", text: "El modelo vive en 127.0.0.1; la dirección debe ser de loopback y las etiquetas de nube se rechazan." },
        { title: "Acotado", badge: "límites", text: `Por commit hay tope de diff y de archivo, un contexto de ${settings.num_ctx} tokens y como máximo ${settings.max_findings} hallazgos. Los binarios y lo que no es Python se registran como omitidos.` },
      ],
    },
    status: { state: "warn", text: EXAMPLE_LABEL },
    note: `Idea: un Mac mini que revisa en silencio cada commit nuevo. launchd lo arrancaría y lo reiniciaría; aquí es un ${EXAMPLE_LABEL}, y todo lo que se muestra después sale de una corrida real sobre commits de este repositorio.`,
  });
}

export function buildReviewTranscript(review) {
  const facts = reviewFacts(review);
  if (!facts) return null;
  const featured = facts.commits[facts.featured];
  return {
    id: "revisar",
    title: "Un revisor local 24/7: primero reglas, después el modelo",
    disclaimer: DISCLAIMER,
    concept: {
      title: "Primero reglas, después el modelo",
      text: `Un modelo local puede revisar commits sin descanso en un equipo propio, pero solo después de las comprobaciones deterministas y con sus hallazgos contrastados por código con el diff. Aquí se muestra una corrida real de ${facts.count} commits de este repositorio.`,
    },
    snippets: ["review-ast-rules", "review-cross-check"],
    beats: [
      loopBeat(facts),
      deterministicBeat(facts),
      sceneBeat("pipeline", 0,
        `Un transportador: los commits llegan como bloques, pasan por las reglas deterministas, por ${facts.model.tag}, por la verificación contra el diff y quedan en el registro. Las partículas son hallazgos, coloreadas por etiqueta (${REVIEW_LABEL}).`),
      sceneBeat("pipeline", 1,
        `Un solo commit, ${featured.short}, atraviesa las etapas con sus propias cifras: reglas ${featured.deterministic.findings.length}, modelo ${featured.model.findings.length}, verificados ${featured.cross_check.verified} (${REVIEW_LABEL}).`),
      crossCheckBeat(facts),
      findingsBeat(facts),
      sceneBeat("pipeline", 2,
        `Los totales del registro: una barra por etiqueta, con la altura proporcional al número de hallazgos, y la tasa de ubicaciones fuera del diff (${REVIEW_LABEL}).`),
      totalsBeat(facts),
      escalateBeat(facts),
    ],
    concepts: [
      { title: "Validez estructural ≠ veracidad", text: "Que la respuesta sea un JSON válido, con las claves y el enum correctos, no significa que apunte a código real ni que lo que afirma sea cierto. El código lo contrasta con el diff, y una persona decide." },
      { title: "Qué mide esta corrida", text: `${facts.count} commits de este repositorio, un solo prompt genérico que no se ajustó después de ver las respuestas y un solo modelo. No es un benchmark ni una jornada de 24 horas: es una corrida en este equipo.` },
    ],
  };
}
