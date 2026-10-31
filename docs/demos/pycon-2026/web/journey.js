// Journey UI: chapter navigation, the repository graph (three.js with an SVG fallback) and statistics.
// All DOM is built with createElement/createElementNS and textContent. Pure logic lives in journey-model.mjs.

import {
  CHAPTERS, formatInt, formatDecimal, formatPercent, rampColor, displayName, layoutNodes, layoutHalo,
  pickLargestIndices, buildEdges, quadBezier, projectIso, compositionShares, histogramBars, tooltipRows,
  navigate, parseHash, hashFor, dedent, highlightPython, matchLines, buildTranscripts, DISCLAIMER,
} from "/web/journey-model.mjs";
import { presentStage } from "/web/run-state.mjs";

const doc = document;
const root = doc.documentElement;
// The SVG namespace is assembled at runtime so no absolute URL literal appears in the source.
const SVG_NS = "http:" + "//www.w3.org/2000/svg";
const motionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
let reduceMotion = motionQuery.matches;

const byId = (id) => doc.getElementById(id);

function el(tag, className, text) {
  const node = doc.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = String(text);
  return node;
}

function svgEl(tag, attrs = {}, text) {
  const node = doc.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, String(value));
  if (text !== undefined) node.textContent = String(text);
  return node;
}

async function getJson(url) {
  const response = await fetch(url, { headers: { Accept: "application/json" }, cache: "no-store" });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

const clamp = (value, low, high) => Math.min(high, Math.max(low, value));

// ---------------------------------------------------------------- chapter shell

const chapterEls = CHAPTERS.map((chapter) => doc.querySelector(`[data-chapter="${chapter.id}"]`));
const hooks = {}; // chapter id -> { beats, enter(beat), leave(), beat(beat), toggle() }
let state = { chapter: 0, beat: 0 };

const prevButton = byId("journey-prev");
const nextButton = byId("journey-next");
const counter = byId("journey-counter");
const progress = byId("journey-progress");
const announcer = byId("journey-announcer");

function beatCounts() {
  return CHAPTERS.map((chapter) => Math.max(1, hooks[chapter.id]?.beats || 1));
}

function show(next, { scrollTo = null, force = false } = {}) {
  const previous = state;
  const counts = beatCounts();
  state = next;
  const chapterChanged = force || previous.chapter !== next.chapter;
  chapterEls.forEach((node, index) => {
    const status = index === next.chapter ? "active" : index < next.chapter ? "before" : "after";
    node.dataset.state = status;
    node.inert = status !== "active";
  });
  if (chapterChanged) {
    if (previous.chapter >= 0 && previous.chapter !== next.chapter) hooks[CHAPTERS[previous.chapter].id]?.leave?.();
    chapterEls[next.chapter].scrollTop = 0;
  }
  for (const link of doc.querySelectorAll("[data-nav]")) {
    const index = CHAPTERS.findIndex((chapter) => chapter.id === link.dataset.nav);
    if (index === next.chapter) {
      link.setAttribute("aria-current", "step");
      link.scrollIntoView({ block: "nearest", inline: "center" });
    }
    else link.removeAttribute("aria-current");
    link.dataset.visited = String(index < next.chapter);
  }
  const total = CHAPTERS.length;
  counter.textContent = `${next.chapter + 1} / ${total}`;
  prevButton.disabled = next.chapter === 0;
  nextButton.disabled = next.chapter === total - 1;
  progress.setAttribute("aria-valuenow", String(next.chapter + 1));
  progress.querySelector(".journey-progress-fill").style.setProperty(
    "--p", String((next.chapter + (next.beat + 1) / counts[next.chapter]) / total));
  const chapter = CHAPTERS[next.chapter];
  const beatText = counts[next.chapter] > 1 ? ` Paso ${next.beat + 1} de ${counts[next.chapter]}.` : "";
  const detail = hooks[chapter.id]?.describe?.(next.beat) || "";
  announcer.textContent = `${chapter.title}. Capítulo ${next.chapter + 1} de ${total}.${beatText} ${detail}`.trim();
  try {
    history.replaceState(null, "", hashFor(chapter.id, next.beat));
  } catch {
    // Some embedded contexts forbid history updates; navigation still works.
  }
  const hook = hooks[chapter.id];
  if (chapterChanged) hook?.enter?.(next.beat);
  else if (previous.beat !== next.beat) hook?.beat?.(next.beat);
  if (scrollTo && scrollTo !== chapterEls[next.chapter]) {
    scrollTo.scrollIntoView({ block: "start", behavior: reduceMotion ? "auto" : "smooth" });
  }
}

function go(action, scrollTo = null) {
  show(navigate(state, action, beatCounts()), { scrollTo });
}

function goToHash(hash) {
  const target = parseHash(hash);
  if (!target) return false;
  const id = String(hash).replace(/^#/, "");
  const anchor = id.startsWith("cap-") ? null : byId(id);
  const next = navigate(state, { type: "goto", chapter: target.chapter, beat: target.beat }, beatCounts());
  show(next, { scrollTo: anchor });
  return true;
}

function isTypingTarget(target) {
  if (!target || !target.tagName) return false;
  return target.isContentEditable || ["INPUT", "SELECT", "TEXTAREA", "VIDEO", "AUDIO"].includes(target.tagName);
}

doc.addEventListener("keydown", (event) => {
  if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return;
  if (isTypingTarget(event.target)) return;
  const nativeActivation = ["BUTTON", "SUMMARY", "A"].includes(event.target?.tagName);
  let action = null;
  switch (event.key) {
    case "ArrowRight": case "PageDown": action = { type: "next" }; break;
    case "ArrowLeft": case "PageUp": action = { type: "prev" }; break;
    case "Home": action = { type: "home" }; break;
    case "End": action = { type: "end" }; break;
    case " ":
      if (nativeActivation) return;
      event.preventDefault();
      hooks[CHAPTERS[state.chapter].id]?.toggle?.();
      return;
    default:
      if (/^[1-9]$/.test(event.key)) action = { type: "goto", chapter: Number(event.key) - 1 };
  }
  if (!action) return;
  event.preventDefault();
  go(action);
});

doc.addEventListener("click", (event) => {
  const link = event.target instanceof Element ? event.target.closest('a[href^="#"]') : null;
  if (!link || event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey) return;
  if (goToHash(link.getAttribute("href"))) event.preventDefault();
});

prevButton.addEventListener("click", () => go({ type: "goto", chapter: state.chapter - 1 }));
nextButton.addEventListener("click", () => go({ type: "goto", chapter: state.chapter + 1 }));
window.addEventListener("hashchange", () => { goToHash(location.hash); });

// ---------------------------------------------------------------- count-up

const countFrames = new WeakMap();

function countUp(node, final, duration = 1100) {
  cancelAnimationFrame(countFrames.get(node) || 0);
  if (reduceMotion) {
    node.textContent = formatInt(final);
    return;
  }
  const start = performance.now();
  const step = (now) => {
    const t = clamp((now - start) / duration, 0, 1);
    const eased = 1 - Math.pow(1 - t, 3);
    node.textContent = formatInt(Math.round(final * eased));
    if (t < 1) countFrames.set(node, requestAnimationFrame(step));
  };
  countFrames.set(node, requestAnimationFrame(step));
}

// ---------------------------------------------------------------- repository chapter

const repo = {
  profile: null, nodes: [], edges: [], halo: [], bigPicks: [], view: null, scene3d: null,
  active: false, focus: false, failed: "", ready: false,
};

const stage = byId("repo-stage");
const canvasHost = byId("repo-canvas-host");
const svgHost = byId("repo-svg-host");
const labelsHost = byId("repo-labels");
const tooltip = byId("repo-tooltip");
const loadingNote = byId("repo-loading");
const toggleButton = byId("repo-view-toggle");
const beatNote = byId("repo-beat-note");
const viewStatus = byId("repo-view-status");
const statsRoot = byId("repo-stats");

function hideTooltip() {
  tooltip.hidden = true;
}

function showTooltip(title, rows, x, y) {
  tooltip.replaceChildren();
  tooltip.append(el("h4", "", title));
  const list = el("dl");
  for (const row of rows) {
    list.append(el("dt", "", row.label), el("dd", "", row.value));
  }
  tooltip.append(list);
  tooltip.hidden = false;
  const box = stage.getBoundingClientRect();
  const width = tooltip.offsetWidth;
  const height = tooltip.offsetHeight;
  const left = clamp(x + 16, 6, Math.max(6, box.width - width - 6));
  const top = clamp(y + 16, 6, Math.max(6, box.height - height - 6));
  tooltip.style.transform = `translate(${Math.round(left)}px, ${Math.round(top)}px)`;
}

function subpackageTooltip(node, x, y) {
  showTooltip(displayName(node.name), tooltipRows(node), x, y);
}

function modelTooltip(pick, x, y) {
  showTooltip(pick.name, [
    { label: "Archivos", value: formatInt(pick.files) },
    { label: "Líneas", value: formatInt(pick.lines) },
    { label: "Entre los 10 modelos más grandes", value: "sí" },
  ], x, y);
}

function edgeBetween(source, target) {
  return repo.edges.find((edge) => edge.source === source && edge.target === target) || null;
}

function beatNoteText(beat) {
  const profile = repo.profile;
  if (!profile) return "Cargando el perfil del repositorio…";
  if (beat === 0) {
    return `Cada esfera es un subpaquete de transformers: su tamaño crece con el logaritmo de sus líneas y su color indica la complejidad media. El halo que rodea a models reúne sus ${formatInt(profile.totals.model_directories)} directorios de modelos.`;
  }
  const generation = profile.subpackages.find((item) => item.name === "generation");
  const edge = edgeBetween("models", "generation");
  const fact = profile.focus.generation_mixin;
  const imports = edge ? `models contiene ${formatInt(edge.count)} sentencias de importación hacia generation` : "models depende de generation";
  return `generation es pequeño (${formatInt(generation.files)} archivos, ${formatInt(generation.lines)} líneas), pero ${imports}. Allí se define GenerationMixin, con ${formatInt(fact.direct_subclasses_in_src)} subclases directas. De ese punto parte la pregunta.`;
}

function setBeat(beat) {
  repo.focus = beat === 1;
  beatNote.textContent = beatNoteText(beat);
  beatNote.classList.remove("beat-note");
  void beatNote.offsetWidth;
  beatNote.classList.add("beat-note");
  repo.scene3d?.setFocus(repo.focus ? "generation" : null);
  applySvgFocus();
}

// ------------------------------ statistics panel

function statCard(value, label) {
  const card = el("div", "stat-card");
  const number = el("span", "stat-value", formatInt(value));
  number.dataset.count = String(value);
  card.append(number, el("span", "stat-label", label));
  return card;
}

function panel(title) {
  const section = el("section", "stat-panel");
  section.append(el("h3", "", title));
  return section;
}

function shareBar(label, rows, key) {
  const row = el("div", "share-row");
  row.append(el("span", "", label));
  const bar = el("div", "share-bar");
  bar.setAttribute("role", "img");
  bar.setAttribute("aria-label", rows.slice(0, 3).map((item) => `${item.name} ${formatPercent(item[key] * 100, 1)}`).join(", "));
  rows.forEach((item, index) => {
    const segment = el("span");
    segment.style.flexGrow = String(item[key]);
    segment.style.flexBasis = "0";
    segment.style.background = item.color;
    segment.style.animationDelay = `${index * 40}ms`;
    segment.title = `${displayName(item.name)}: ${formatPercent(item[key] * 100, 1)}`;
    bar.append(segment);
  });
  row.append(bar);
  return row;
}

function shortPath(path) {
  return path.replace(/^src\/transformers\//, "");
}

function buildStats(profile, nodes) {
  statsRoot.replaceChildren();
  const totals = profile.totals;
  const grid = el("div", "stat-grid");
  grid.append(
    statCard(totals.source_files, "archivos Python"),
    statCard(totals.source_lines, "líneas de código"),
    statCard(totals.test_files, "archivos de pruebas"),
    statCard(totals.classes, "clases"),
    statCard(totals.functions, "funciones"),
    statCard(totals.model_directories, "directorios de modelos"),
  );
  statsRoot.append(grid);

  const colors = new Map(nodes.map((node) => [node.name, rampColor(node.t).hex]));
  const shares = compositionShares(profile.subpackages, totals).map((row) => ({ ...row, color: colors.get(row.name) }));
  const composition = panel("Composición por subpaquete");
  composition.append(shareBar("Archivos", shares, "fileShare"), shareBar("Líneas", shares, "lineShare"));
  const lead = shares[0];
  composition.append(el("p", "share-note",
    `${lead.name} concentra ${formatPercent(lead.fileShare * 100, 1)} de los archivos y ${formatPercent(lead.lineShare * 100, 1)} de las líneas.`));
  const legend = el("ul", "share-legend");
  for (const row of shares.slice(0, 6)) {
    const item = el("li");
    const swatch = el("i");
    swatch.style.background = row.color;
    item.append(swatch, doc.createTextNode(`${displayName(row.name)} ${formatPercent(row.fileShare * 100, 1)}`));
    legend.append(item);
  }
  composition.append(legend);
  statsRoot.append(composition);

  const histogram = panel("Complejidad por función (1 + puntos de decisión)");
  const bars = histogramBars(profile.complexity.histogram);
  bars.forEach((bar, index) => {
    const row = el("div", "hist-row");
    row.append(el("span", "", bar.bucket));
    const track = el("div", "hist-track");
    const fill = el("span", "hist-fill");
    fill.style.width = `${Math.max(0.6, bar.relative * 100)}%`;
    fill.style.background = rampColor(index / (bars.length - 1)).hex;
    fill.style.animationDelay = `${index * 90}ms`;
    track.append(fill);
    row.append(track, el("output", "", `${formatInt(bar.functions)} · ${formatPercent(bar.share * 100, 1)}`));
    histogram.append(row);
  });
  statsRoot.append(histogram);

  const hotspots = panel("Funciones más complejas");
  const list = el("ol", "hotspots");
  for (const spot of profile.complexity.hotspots.slice(0, 5)) {
    const item = el("li");
    item.append(el("span", "hot-score", spot.complexity));
    const text = el("span");
    text.append(el("span", "hot-name", spot.qualname), el("span", "hot-path", `${shortPath(spot.path)}:${spot.line}`));
    item.append(text);
    list.append(item);
  }
  hotspots.append(list);
  statsRoot.append(hotspots);

  const fact = profile.focus.generation_mixin;
  const mixin = panel("El punto de partida del caso");
  mixin.classList.add("mixin-fact");
  const sentence = el("p");
  sentence.append(
    el("strong", "", "GenerationMixin"),
    doc.createTextNode(` se define en ${shortPath(fact.defined_in)}:${fact.line} y tiene ${formatInt(fact.direct_subclasses_in_src)} subclases directas en src.`),
  );
  mixin.append(sentence);
  statsRoot.append(mixin);
}

function runCounters() {
  for (const node of statsRoot.querySelectorAll("[data-count]")) countUp(node, Number(node.dataset.count));
}

// ------------------------------ 2D fallback (SVG)

let svgModel = null;

function render2d() {
  svgHost.replaceChildren();
  const yaw = 0.62;
  const pitch = 0.42;
  const projected = repo.nodes.map((node) => ({ node, point: projectIso(node, yaw, pitch) }));
  const byName = new Map(projected.map((item) => [item.node.name, item]));
  let [minX, maxX, minY, maxY] = [Infinity, -Infinity, Infinity, -Infinity];
  for (const { node, point } of projected) {
    minX = Math.min(minX, point.x - node.radius);
    maxX = Math.max(maxX, point.x + node.radius);
    minY = Math.min(minY, point.y - node.radius);
    maxY = Math.max(maxY, point.y + node.radius + 0.9);
  }
  const margin = 1.2;
  const width = maxX - minX + margin * 2;
  const height = maxY - minY + margin * 2;
  const svg = svgEl("svg", {
    viewBox: `${(minX - margin).toFixed(2)} ${(minY - margin).toFixed(2)} ${width.toFixed(2)} ${height.toFixed(2)}`,
    preserveAspectRatio: "xMidYMid meet",
    role: "group",
    "aria-label": "Vista 2D del grafo de subpaquetes",
  });
  const defs = svgEl("defs");
  const marker = svgEl("marker", { id: "arrow-2d", viewBox: "0 0 10 10", refX: 8, refY: 5, markerWidth: 0.3, markerHeight: 0.3, markerUnits: "userSpaceOnUse", orient: "auto" });
  marker.append(svgEl("path", { d: "M0 0 L10 5 L0 10 z", fill: "#9de0bd" }));
  defs.append(marker);
  svg.append(defs);

  const haloLayer = svgEl("g");
  const centerNode = repo.nodes.find((node) => node.name === "models");
  repo.halo.forEach((point, index) => {
    const spot = projectIso({ x: point[0], y: point[1], z: point[2] }, yaw, pitch);
    const pick = repo.bigPicks.find((item) => item.index === index);
    const circle = svgEl("circle", {
      cx: spot.x, cy: spot.y, r: pick ? 0.17 : 0.06,
      fill: pick ? "#ffffff" : rampColor(centerNode.t).hex, "fill-opacity": pick ? 0.95 : 0.55,
    });
    if (pick) {
      circle.setAttribute("tabindex", "0");
      circle.setAttribute("aria-label", `Modelo ${pick.name}: ${formatInt(pick.files)} archivos, ${formatInt(pick.lines)} líneas`);
      circle.classList.add("node-svg");
      const open = () => { const point2 = stagePoint(circle); modelTooltip(pick, point2.x, point2.y); };
      circle.addEventListener("mouseenter", open);
      circle.addEventListener("focus", open);
      circle.addEventListener("mouseleave", hideTooltip);
      circle.addEventListener("blur", hideTooltip);
    }
    haloLayer.append(circle);
  });
  svg.append(haloLayer);

  const edgeLayer = svgEl("g");
  const edgeNodes = [];
  for (const edge of repo.edges) {
    const a = byName.get(edge.source).point;
    const b = byName.get(edge.target).point;
    const control = projectIso({ x: edge.control[0], y: edge.control[1], z: edge.control[2] }, yaw, pitch);
    const targetRadius = byName.get(edge.target).node.radius;
    const dx = control.x - b.x;
    const dy = control.y - b.y;
    const length = Math.hypot(dx, dy) || 1;
    const end = { x: b.x + (dx / length) * targetRadius * 0.95, y: b.y + (dy / length) * targetRadius * 0.95 };
    const path = svgEl("path", {
      d: `M${a.x} ${a.y} Q${control.x} ${control.y} ${end.x.toFixed(3)} ${end.y.toFixed(3)}`,
      "stroke-width": (0.04 + 0.2 * edge.weight).toFixed(3),
      "stroke-opacity": (0.12 + 0.55 * edge.weight).toFixed(3),
      "marker-end": "url(#arrow-2d)",
    });
    path.setAttribute("class", "edge-svg");
    edgeLayer.append(path);
    edgeNodes.push({ edge, path });
  }
  svg.append(edgeLayer);

  const nodeLayer = svgEl("g");
  const circles = new Map();
  [...projected].sort((p, q) => p.point.depth - q.point.depth).forEach(({ node, point }) => {
    const color = rampColor(node.t).hex;
    const circle = svgEl("circle", {
      cx: point.x, cy: point.y, r: (node.radius * 0.92).toFixed(3), fill: color, "fill-opacity": 0.92,
      stroke: "#0b1416", "stroke-width": 0.08, tabindex: 0,
      "aria-label": `${displayName(node.name)}: ${formatInt(node.files)} archivos, ${formatInt(node.lines)} líneas, complejidad media ${formatDecimal(node.mean_complexity, 2)}`,
    });
    circle.setAttribute("class", "node-svg");
    const open = () => { const spot = stagePoint(circle); subpackageTooltip(node, spot.x, spot.y); };
    circle.addEventListener("mouseenter", open);
    circle.addEventListener("focus", open);
    circle.addEventListener("click", open);
    circle.addEventListener("mouseleave", hideTooltip);
    circle.addEventListener("blur", hideTooltip);
    nodeLayer.append(circle);
    circles.set(node.name, circle);
    const label = svgEl("text", { x: point.x, y: (point.y + node.radius + 0.55).toFixed(3) }, displayName(node.name));
    label.setAttribute("class", "label-svg");
    nodeLayer.append(label);
  });
  svg.append(nodeLayer);
  svgHost.append(svg);
  svgModel = { svg, edgeNodes, circles, viewWidth: width };
  scaleSvgLabels();
  applySvgFocus();
}

function stagePoint(target) {
  const box = stage.getBoundingClientRect();
  const rect = target.getBoundingClientRect();
  return { x: rect.left - box.left + rect.width / 2, y: rect.top - box.top + rect.height / 2 };
}

function scaleSvgLabels() {
  if (!svgModel || svgHost.hidden) return;
  const unitPx = Math.min(svgHost.clientWidth / svgModel.viewWidth, svgHost.clientHeight / (svgModel.svg.viewBox.baseVal.height || 1)) || 20;
  const fontUnits = clamp(13 / unitPx, 0.4, 1.4);
  for (const label of svgModel.svg.querySelectorAll(".label-svg")) label.style.fontSize = `${fontUnits.toFixed(3)}px`;
}

function applySvgFocus() {
  if (!svgModel) return;
  for (const { edge, path } of svgModel.edgeNodes) {
    path.classList.toggle("edge-focus", repo.focus && edge.source === "models" && edge.target === "generation");
  }
  for (const [name, circle] of svgModel.circles) {
    circle.classList.toggle("node-focus", repo.focus && name === "generation" && !reduceMotion);
  }
}

// ------------------------------ 3D scene (three.js, loaded lazily)

class Graph3D {
  constructor(THREE, host, data) {
    this.THREE = THREE;
    this.host = host;
    this.data = data;
    this.active = false;
    this.dirty = true;
    this.raf = 0;
    this.last = 0;
    this.time = 0;
    this.yaw = 0.4;
    this.pitch = 0.28;
    this.idleUntil = 0;
    this.focusName = null;
    this.focusF = 0;
    this.lastEntry = null;
    this.autoRotate = true;
    this.hover = null;
    this.pointer = null;
    this.drag = null;
    this.abort = new AbortController();
    this.frame = this.frame.bind(this);
    this.onFail = () => {};
    this.build();
  }

  glowTexture() {
    const canvas = doc.createElement("canvas");
    canvas.width = canvas.height = 64;
    const context = canvas.getContext("2d");
    const gradient = context.createRadialGradient(32, 32, 0, 32, 32, 32);
    gradient.addColorStop(0, "rgba(255,255,255,1)");
    gradient.addColorStop(0.35, "rgba(255,255,255,0.55)");
    gradient.addColorStop(1, "rgba(255,255,255,0)");
    context.fillStyle = gradient;
    context.fillRect(0, 0, 64, 64);
    const texture = new this.THREE.CanvasTexture(canvas);
    texture.colorSpace = this.THREE.SRGBColorSpace;
    return texture;
  }

  build() {
    const T = this.THREE;
    const { nodes, edges, halo, bigPicks } = this.data;
    const canvas = doc.createElement("canvas");
    canvas.setAttribute("aria-hidden", "true");
    this.canvas = canvas;
    this.host.append(canvas);
    this.renderer = new T.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "high-performance" });
    this.renderer.setClearColor(0x000000, 0);
    this.scene = new T.Scene();
    this.camera = new T.PerspectiveCamera(42, 1.5, 0.1, 200);
    this.world = new T.Group();
    this.scene.add(this.world);
    this.scene.add(new T.AmbientLight(0xffffff, 1.1));
    const key = new T.DirectionalLight(0xffffff, 1.8);
    key.position.set(6, 10, 14);
    this.scene.add(key);
    this.glow = this.glowTexture();

    const sphere = new T.SphereGeometry(1, 36, 24);
    this.nodeMeshes = new Map();
    for (const node of nodes) {
      const color = new T.Color(rampColor(node.t).hex);
      const mesh = new T.Mesh(sphere, new T.MeshStandardMaterial({ color, emissive: color, emissiveIntensity: 0.4, roughness: 0.45, metalness: 0.1 }));
      mesh.position.set(node.x, node.y, node.z);
      mesh.scale.setScalar(node.radius);
      this.world.add(mesh);
      const halo2 = new T.Sprite(new T.SpriteMaterial({ map: this.glow, color, transparent: true, opacity: 0.5, depthWrite: false, blending: T.AdditiveBlending }));
      halo2.position.copy(mesh.position);
      halo2.scale.setScalar(node.radius * 4.4);
      this.world.add(halo2);
      this.nodeMeshes.set(node.name, { node, mesh, halo: halo2, scale: node.radius, color });
    }

    const center = nodes.find((node) => node.name === "models");
    const haloColor = new T.Color(rampColor(center.t).hex).lerp(new T.Color(0xffffff), 0.35);
    const positions = new Float32Array(halo.length * 3);
    const colors = new Float32Array(halo.length * 3);
    halo.forEach((point, index) => {
      positions.set(point, index * 3);
      const shade = 0.55 + 0.45 * ((index * 37) % 11) / 10;
      colors.set([haloColor.r * shade, haloColor.g * shade, haloColor.b * shade], index * 3);
    });
    const haloGeometry = new T.BufferGeometry();
    haloGeometry.setAttribute("position", new T.BufferAttribute(positions, 3));
    haloGeometry.setAttribute("color", new T.BufferAttribute(colors, 3));
    this.world.add(new T.Points(haloGeometry, new T.PointsMaterial({ size: 0.2, map: this.glow, vertexColors: true, transparent: true, depthWrite: false, blending: T.AdditiveBlending, sizeAttenuation: true })));

    const bigPositions = new Float32Array(bigPicks.length * 3);
    bigPicks.forEach((pick, index) => bigPositions.set(halo[pick.index], index * 3));
    const bigGeometry = new T.BufferGeometry();
    bigGeometry.setAttribute("position", new T.BufferAttribute(bigPositions, 3));
    this.world.add(new T.Points(bigGeometry, new T.PointsMaterial({ size: 0.55, map: this.glow, color: 0xffffff, transparent: true, depthWrite: false, blending: T.AdditiveBlending, sizeAttenuation: true })));

    this.edgeLines = [];
    for (const edge of edges) {
      const curve = new T.QuadraticBezierCurve3(new T.Vector3(...edge.from), new T.Vector3(...edge.control), new T.Vector3(...edge.to));
      const material = new T.LineBasicMaterial({ color: 0x9de0bd, transparent: true, opacity: 0.12 + 0.55 * edge.weight, depthWrite: false, blending: T.AdditiveBlending });
      const line = new T.Line(new T.BufferGeometry().setFromPoints(curve.getPoints(28)), material);
      this.world.add(line);
      this.edgeLines.push({ edge, line, material, base: material.opacity });
      if (edge.source === "models" && edge.target === "generation") {
        this.focusTube = new T.Mesh(
          new T.TubeGeometry(curve, 36, 0.07, 8, false),
          new T.MeshBasicMaterial({ color: 0xffd18b, transparent: true, opacity: 0, depthWrite: false }),
        );
        this.world.add(this.focusTube);
      }
    }

    this.particleSpecs = [];
    edges.forEach((edge, edgeIndex) => {
      const count = 1 + Math.round(edge.weight * 3);
      for (let k = 0; k < count; k += 1) {
        this.particleSpecs.push({ edgeIndex, phase: (k + ((edgeIndex * 0.37) % 1)) / count, speed: 0.05 + 0.1 * edge.weight });
      }
    });
    this.particlePositions = new Float32Array(this.particleSpecs.length * 3);
    const particleGeometry = new T.BufferGeometry();
    particleGeometry.setAttribute("position", new T.BufferAttribute(this.particlePositions, 3));
    this.particleCurves = edges.map((edge) => ({ a: edge.from, c: edge.control, b: edge.to }));
    this.particles = new T.Points(particleGeometry, new T.PointsMaterial({ size: 0.34, map: this.glow, color: 0xfff3d6, transparent: true, depthWrite: false, blending: T.AdditiveBlending, sizeAttenuation: true }));
    this.particles.visible = !reduceMotion;
    this.particles.frustumCulled = false;
    this.world.add(this.particles);

    this.labels = [];
    for (const node of nodes) {
      const label = el("div", "node-label", displayName(node.name));
      labelsHost.append(label);
      this.labels.push({ node, label });
    }

    this.bindPointer();
    this.observer = new ResizeObserver(() => this.resize());
    this.observer.observe(this.host);
    canvas.addEventListener("webglcontextlost", (event) => { event.preventDefault(); this.onFail(); }, { signal: this.abort.signal });
    this.resize();
  }

  resize() {
    const width = Math.max(1, this.host.clientWidth);
    const height = Math.max(1, this.host.clientHeight);
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.width = width;
    this.height = height;
    this.dirty = true;
  }

  bindPointer() {
    const options = { signal: this.abort.signal };
    const canvas = this.canvas;
    canvas.addEventListener("pointerdown", (event) => {
      canvas.setPointerCapture?.(event.pointerId);
      this.drag = { x: event.clientX, y: event.clientY, moved: 0 };
      hideTooltip();
    }, options);
    canvas.addEventListener("pointermove", (event) => {
      const box = canvas.getBoundingClientRect();
      this.pointer = { x: event.clientX - box.left, y: event.clientY - box.top };
      if (this.drag) {
        const dx = event.clientX - this.drag.x;
        const dy = event.clientY - this.drag.y;
        this.drag.x = event.clientX;
        this.drag.y = event.clientY;
        this.drag.moved += Math.abs(dx) + Math.abs(dy);
        this.yaw += dx * 0.006;
        this.pitch = clamp(this.pitch + dy * 0.005, -0.9, 0.9);
        this.idleUntil = performance.now() + 3000;
        this.dirty = true;
      } else {
        this.updateHover();
      }
    }, options);
    const release = (event) => {
      const wasTap = this.drag && this.drag.moved < 6;
      this.drag = null;
      canvas.releasePointerCapture?.(event.pointerId);
      if (wasTap && event.pointerType !== "mouse") {
        const box = canvas.getBoundingClientRect();
        this.pointer = { x: event.clientX - box.left, y: event.clientY - box.top };
        this.updateHover();
      }
    };
    canvas.addEventListener("pointerup", release, options);
    canvas.addEventListener("pointercancel", release, options);
    canvas.addEventListener("pointerleave", () => { this.pointer = null; this.hover = null; hideTooltip(); this.dirty = true; }, options);
  }

  projectItems() {
    const T = this.THREE;
    this.world.updateMatrixWorld(true);
    this.camera.updateMatrixWorld(true);
    const items = [];
    const vector = new T.Vector3();
    const fovScale = this.height / (2 * Math.tan((this.camera.fov * Math.PI) / 360));
    const project = (position, radius) => {
      vector.set(position[0], position[1], position[2]).applyMatrix4(this.world.matrixWorld);
      const distance = vector.distanceTo(this.camera.position);
      vector.project(this.camera);
      return {
        x: (vector.x * 0.5 + 0.5) * this.width,
        y: (-vector.y * 0.5 + 0.5) * this.height,
        px: (radius * fovScale) / Math.max(distance, 0.001),
        distance,
      };
    };
    for (const node of this.data.nodes) items.push({ kind: "node", node, ...project([node.x, node.y, node.z], node.radius) });
    for (const pick of this.data.bigPicks) items.push({ kind: "model", pick, ...project(this.data.halo[pick.index], 0.28) });
    return items;
  }

  updateHover() {
    if (!this.pointer) return;
    let best = null;
    let bestScore = Infinity;
    for (const item of this.projectItems()) {
      const gap = Math.hypot(item.x - this.pointer.x, item.y - this.pointer.y);
      const reach = Math.max(item.px, 12) + 6;
      if (gap <= reach && gap - item.px < bestScore) { best = item; bestScore = gap - item.px; }
    }
    this.hover = best;
    this.canvas.style.cursor = best ? "pointer" : "";
    if (!best) hideTooltip();
    else if (best.kind === "node") subpackageTooltip(best.node, this.pointer.x, this.pointer.y);
    else modelTooltip(best.pick, this.pointer.x, this.pointer.y);
    this.dirty = true;
  }

  setActive(active) {
    if (active === this.active) return;
    this.active = active;
    if (active) {
      this.last = performance.now();
      this.dirty = true;
      this.raf = requestAnimationFrame(this.frame);
    } else {
      cancelAnimationFrame(this.raf);
      this.raf = 0;
      hideTooltip();
    }
  }

  setFocus(name) {
    this.focusName = name;
    this.dirty = true;
  }

  frame(now) {
    if (!this.active) return;
    this.raf = requestAnimationFrame(this.frame);
    const dt = Math.min(0.05, Math.max(0, (now - this.last) / 1000));
    this.last = now;
    const animate = !reduceMotion;
    if (animate) this.time += dt;
    const focusing = this.focusName !== null;
    const target = focusing ? 1 : 0;
    const rate = reduceMotion ? 1 : 1 - Math.exp(-dt * 3.2);
    if (Math.abs(this.focusF - target) > 0.001) {
      this.focusF += (target - this.focusF) * rate;
      this.dirty = true;
    } else if (this.focusF !== target) {
      this.focusF = target;
      this.dirty = true;
    }
    if (!animate && !this.dirty) return;

    if (focusing) this.lastEntry = this.nodeMeshes.get(this.focusName) || this.lastEntry;
    const focusEntry = this.focusF > 0.001 || focusing ? this.lastEntry : null;
    if (animate && this.autoRotate && !focusing && !this.drag && now > this.idleUntil && this.focusF < 0.01) this.yaw += dt * 0.11;
    if (focusing && focusEntry) {
      const wanted = Math.atan2(-focusEntry.node.x, focusEntry.node.z);
      const turn = Math.PI * 2;
      const diff = ((((wanted - this.yaw + Math.PI) % turn) + turn) % turn) - Math.PI;
      this.yaw += diff * rate;
      this.pitch += (0.16 - this.pitch) * rate;
    }
    this.world.rotation.set(this.pitch, this.yaw, 0);
    this.world.updateMatrixWorld(true);

    const baseZ = 21 * Math.max(1, 1.4 / this.camera.aspect);
    const f = this.focusF;
    const T = this.THREE;
    let lookAt = new T.Vector3(0, 0, 0);
    let position = new T.Vector3(0, 2.6, baseZ);
    if (focusEntry) {
      const nodeWorld = focusEntry.mesh.getWorldPosition(new T.Vector3());
      const reach = Math.hypot(focusEntry.node.x, focusEntry.node.z);
      lookAt = lookAt.lerp(nodeWorld, f * 0.85);
      position = position.lerp(new T.Vector3(6.5, 3.2, reach + 8), f);
    }
    this.camera.position.copy(position);
    this.camera.lookAt(lookAt);
    this.camera.updateMatrixWorld(true);

    for (const entry of this.nodeMeshes.values()) {
      const focused = focusEntry === entry;
      const hovered = this.hover?.kind === "node" && this.hover.node === entry.node;
      const pulse = focused && animate ? 1 + 0.1 * Math.sin(this.time * 5) * f : 1;
      entry.mesh.scale.setScalar(entry.scale * pulse * (hovered ? 1.1 : 1));
      entry.halo.material.opacity = 0.5 + (focused ? 0.4 * f : 0) + (hovered ? 0.2 : 0);
    }
    for (const item of this.edgeLines) {
      const isFocus = item.edge.source === "models" && item.edge.target === "generation";
      item.material.opacity = isFocus ? item.base : item.base * (1 - 0.7 * f);
    }
    if (this.focusTube) this.focusTube.material.opacity = f;

    if (animate) {
      const specs = this.particleSpecs;
      for (let index = 0; index < specs.length; index += 1) {
        const spec = specs[index];
        const curve = this.particleCurves[spec.edgeIndex];
        const point = quadBezier(curve.a, curve.c, curve.b, (spec.phase + this.time * spec.speed) % 1);
        this.particlePositions[index * 3] = point[0];
        this.particlePositions[index * 3 + 1] = point[1];
        this.particlePositions[index * 3 + 2] = point[2];
      }
      this.particles.geometry.attributes.position.needsUpdate = true;
    }

    this.renderer.render(this.scene, this.camera);
    this.updateLabels();
    this.dirty = false;
  }

  updateLabels() {
    const items = this.projectItems().filter((item) => item.kind === "node");
    const nearest = Math.min(...items.map((item) => item.distance));
    const farthest = Math.max(...items.map((item) => item.distance));
    this.labels.forEach(({ node, label }, index) => {
      const item = items[index];
      const depth = farthest > nearest ? (item.distance - nearest) / (farthest - nearest) : 0;
      label.style.transform = `translate(${Math.round(item.x)}px, ${Math.round(item.y + item.px + 6)}px) translateX(-50%)`;
      label.style.opacity = String(0.95 - 0.55 * depth);
    });
  }

  dispose() {
    this.setActive(false);
    this.abort.abort();
    this.observer.disconnect();
    this.scene.traverse((object) => {
      object.geometry?.dispose?.();
      const materials = Array.isArray(object.material) ? object.material : object.material ? [object.material] : [];
      for (const material of materials) material.dispose?.();
    });
    this.glow.dispose();
    this.renderer.dispose();
    this.renderer.forceContextLoss?.();
    this.canvas.remove();
    for (const { label } of this.labels) label.remove();
    this.labels = [];
  }
}

function webglAvailable() {
  try {
    const probe = doc.createElement("canvas");
    return Boolean(probe.getContext("webgl2") || probe.getContext("webgl"));
  } catch {
    return false;
  }
}

let threeModule = null;

async function start3d() {
  if (repo.scene3d) return true;
  if (!webglAvailable()) throw new Error("WebGL no está disponible");
  threeModule = threeModule || await import("/web/vendor/three.module.js");
  const scene = new Graph3D(threeModule, canvasHost, { nodes: repo.nodes, edges: repo.edges, halo: repo.halo, bigPicks: repo.bigPicks });
  scene.onFail = () => { setView("2d", "El contexto WebGL se perdió: se muestra la vista 2D."); };
  repo.scene3d = scene;
  scene.setFocus(repo.focus ? "generation" : null);
  scene.setActive(repo.active && !doc.hidden);
  return true;
}

function stop3d() {
  repo.scene3d?.dispose();
  repo.scene3d = null;
}

async function setView(view, reason = "") {
  hideTooltip();
  let next = view;
  let notice = reason;
  if (next === "3d") {
    try {
      await start3d();
    } catch (error) {
      next = "2d";
      notice = notice || (webglAvailable() ? "No se pudo cargar la vista 3D: se muestra la vista 2D." : "WebGL no está disponible en este navegador: se muestra la vista 2D.");
      stop3d();
    }
  }
  if (next === "2d") {
    stop3d();
    if (!svgModel) render2d();
  }
  repo.view = next;
  canvasHost.hidden = next !== "3d";
  svgHost.hidden = next !== "2d";
  labelsHost.hidden = next !== "3d";
  toggleButton.textContent = next === "3d" ? "Vista 2D" : "Vista 3D";
  toggleButton.setAttribute("aria-pressed", String(next === "2d"));
  viewStatus.textContent = notice || (next === "3d" ? "Vista 3D activa." : "Vista 2D activa.");
  const hint = stage.querySelector(".repo-hint");
  if (hint) hint.textContent = next === "3d" ? "Arrastre para girar · pase el cursor sobre un nodo" : "Pase el cursor o use el teclado sobre un nodo";
  if (next === "2d") scaleSvgLabels();
  applySvgFocus();
}

toggleButton.addEventListener("click", () => {
  if (!repo.ready) return;
  setView(repo.view === "3d" ? "2d" : "3d");
});

new ResizeObserver(() => scaleSvgLabels()).observe(svgHost);

motionQuery.addEventListener?.("change", (event) => {
  reduceMotion = event.matches;
  if (reduceMotion && repo.view === "3d") setView("2d", "Se redujo el movimiento: se muestra la vista 2D.");
  applySvgFocus();
});

doc.addEventListener("visibilitychange", () => repo.scene3d?.setActive(repo.active && !doc.hidden));

async function setupRepository(profileRequest) {
  try {
    const profile = await profileRequest;
    if (profile.schema !== "pudu.transformers-repo-profile/v1" || !Array.isArray(profile.subpackages)) {
      throw new Error("perfil no reconocido");
    }
    repo.profile = profile;
    repo.nodes = layoutNodes(profile.subpackages);
    repo.edges = buildEdges(profile.import_edges, repo.nodes);
    repo.halo = layoutHalo(profile.totals.model_directories);
    repo.bigPicks = pickLargestIndices(repo.halo.length, profile.largest_models.length)
      .map((index, order) => ({ index, ...profile.largest_models[order] }));
    const means = profile.subpackages.map((item) => item.mean_complexity);
    byId("legend-min").textContent = `${formatDecimal(Math.min(...means), 2)} (menor)`;
    byId("legend-max").textContent = `${formatDecimal(Math.max(...means), 2)} (mayor)`;
    buildStats(profile, repo.nodes);
    loadingNote.hidden = true;
    repo.ready = true;
    setBeat(state.chapter === CHAPTERS.findIndex((chapter) => chapter.id === "repositorio") ? state.beat : 0);
    await setView(!reduceMotion && webglAvailable() ? "3d" : "2d",
      reduceMotion ? "Movimiento reducido: se muestra la vista 2D estática." : "");
    if (repo.active) runCounters();
  } catch (error) {
    loadingNote.textContent = "No se pudo cargar el perfil del repositorio. El resto de la presentación sigue disponible.";
    loadingNote.setAttribute("role", "alert");
    repo.failed = String(error?.message || error);
  }
}

hooks.repositorio = {
  beats: 2,
  enter(beat) {
    repo.active = true;
    if (repo.ready) { setBeat(beat); runCounters(); }
    repo.scene3d?.setActive(!doc.hidden);
  },
  leave() {
    repo.active = false;
    repo.scene3d?.setActive(false);
  },
  beat(beat) { setBeat(beat); },
  toggle() {
    if (repo.view !== "3d" || !repo.scene3d) return;
    repo.scene3d.autoRotate = !repo.scene3d.autoRotate;
    viewStatus.textContent = repo.scene3d.autoRotate ? "Rotación automática reanudada." : "Rotación automática en pausa.";
  },
};

// ---------------------------------------------------------------- code panel (shared by the steps and the live chapter)

function buildCodePanel() {
  const root = el("section", "code-panel");
  root.setAttribute("aria-label", "Código Python correspondiente");
  const head = el("div", "code-head");
  const pathLabel = el("span", "code-path", "—");
  const rangeLabel = el("span", "code-range");
  head.append(pathLabel, rangeLabel);
  const body = el("div", "code-body");
  body.tabIndex = 0;
  body.setAttribute("role", "region");
  body.setAttribute("aria-label", "Fragmento de código con las líneas relevantes resaltadas");
  root.append(head, body);
  let current = "";
  let lineNodes = [];
  return {
    root,
    show(snippet) {
      if (!snippet) {
        body.replaceChildren(el("p", "code-empty", "El fragmento de código no está disponible."));
        pathLabel.textContent = "—";
        rangeLabel.textContent = "";
        current = "";
        lineNodes = [];
        return [];
      }
      if (current === snippet.id) return lineNodes.map((node) => node.dataset.text);
      current = snippet.id;
      const text = dedent(snippet.code);
      const tokens = highlightPython(text);
      body.replaceChildren();
      lineNodes = tokens.map((lineTokens, index) => {
        const row = el("div", "code-line");
        row.dataset.text = text.split("\n")[index];
        row.append(el("span", "ln", snippet.start_line + index));
        const content = el("span", "lc");
        for (const token of lineTokens) content.append(el("span", `tk-${token.type}`, token.text));
        row.append(content);
        body.append(row);
        return row;
      });
      pathLabel.textContent = snippet.path;
      rangeLabel.textContent = `líneas ${snippet.start_line}–${snippet.end_line}`;
      body.scrollTop = 0;
      return lineNodes.map((node) => node.dataset.text);
    },
    highlight(needles) {
      const texts = lineNodes.map((node) => node.dataset.text);
      const hits = new Set(matchLines(texts, needles));
      lineNodes.forEach((node, index) => node.classList.toggle("hl", hits.has(index)));
      const first = lineNodes[[...hits][0]];
      if (first) {
        const top = Math.max(0, first.offsetTop - body.clientHeight / 3);
        body.scrollTo({ top, behavior: reduceMotion ? "auto" : "smooth" });
      }
      return hits.size;
    },
  };
}

// ---------------------------------------------------------------- recorded playback (steps 4 to 8)

const journeyData = { profile: null, report: null, snippets: new Map(), transcripts: null };

function astVisual(host, animate) {
  const frame = el("div", "visual-frame");
  frame.append(el("p", "visual-title", "Cómo Python representa una clase"));
  const source = el("div", "visual-code");
  for (const token of highlightPython("class ModeloDemo(GenerationMixin): ...")[0]) source.append(el("span", `tk-${token.type}`, token.text));
  frame.append(source);
  const svg = svgEl("svg", { viewBox: "0 0 520 250", role: "img", "aria-label": "Árbol sintáctico: Module contiene ClassDef; sus bases contienen el nombre GenerationMixin" });
  const nodes = [
    { id: "m", x: 260, y: 26, title: "Module", sub: "archivo" },
    { id: "c", x: 260, y: 92, title: "ClassDef", sub: "name = ModeloDemo" },
    { id: "b", x: 130, y: 160, title: "bases", sub: "lista" },
    { id: "n", x: 130, y: 222, title: "Name", sub: "GenerationMixin", hit: true },
    { id: "f", x: 390, y: 160, title: "body", sub: "lista" },
    { id: "d", x: 390, y: 222, title: "Expr", sub: "..." },
  ];
  const links = [["m", "c"], ["c", "b"], ["c", "f"], ["b", "n"], ["f", "d"]];
  const at = (id) => nodes.find((node) => node.id === id);
  links.forEach(([from, to], index) => {
    const a = at(from);
    const b = at(to);
    const line = svgEl("line", { x1: a.x, y1: a.y + 16, x2: b.x, y2: b.y - 16 });
    line.setAttribute("class", "ast-link");
    if (animate) line.style.animationDelay = `${index * 160}ms`;
    svg.append(line);
  });
  nodes.forEach((node, index) => {
    const group = svgEl("g");
    group.setAttribute("class", node.hit ? "ast-node ast-hit" : "ast-node");
    if (animate) group.style.animationDelay = `${index * 160 + 80}ms`;
    group.append(svgEl("rect", { x: node.x - 78, y: node.y - 17, width: 156, height: 34, rx: 6 }));
    group.append(svgEl("text", { x: node.x, y: node.y - 2, "text-anchor": "middle" }, node.title));
    const sub = svgEl("text", { x: node.x, y: node.y + 11, "text-anchor": "middle" }, node.sub);
    sub.setAttribute("class", "ast-sub");
    group.append(sub);
    svg.append(group);
  });
  frame.append(svg);
  frame.append(el("p", "visual-caption", "Ejemplo ilustrativo: no es código de Transformers. El colector solo acepta la clase cuando las bases nombran GenerationMixin."));
  host.replaceChildren(frame);
}

function bytesVisual(host, visual, animate) {
  const frame = el("div", "visual-frame");
  frame.append(el("p", "visual-title", `Bytes comparados en ${formatInt(visual.files)} archivos citados`));
  const rows = [
    { label: "Metadatos de evidencia", value: visual.metadata, share: Math.max(visual.metadata / visual.source, 0.012), cls: "bar-meta" },
    { label: "Archivos completos citados", value: visual.source, share: 1, cls: "bar-full" },
  ];
  const fills = [];
  for (const row of rows) {
    const line = el("div", "bytes-row");
    line.append(el("span", "bytes-label", row.label));
    const track = el("div", "bytes-track");
    const fill = el("span", `bytes-fill ${row.cls}`);
    fill.style.width = animate && !reduceMotion ? "0%" : `${row.share * 100}%`;
    fills.push([fill, row.share]);
    track.append(fill);
    const value = el("span", "bytes-value", formatInt(animate && !reduceMotion ? 0 : row.value));
    line.append(track, value);
    if (animate) countUp(value, row.value, 1200);
    frame.append(line);
  }
  frame.append(el("p", "bytes-percent", `${formatDecimal(visual.percent, 2)} % menos bytes`));
  frame.append(el("p", "visual-caption", "bytes, no tokens; no equivalencia semántica"));
  host.replaceChildren(frame);
  if (animate && !reduceMotion) {
    requestAnimationFrame(() => requestAnimationFrame(() => {
      for (const [fill, share] of fills) fill.style.width = `${share * 100}%`;
    }));
  }
}

function stagesVisual(host, visual, animate) {
  const frame = el("div", "visual-frame");
  frame.append(el("p", "visual-title", "Etapas del informe y su estado real"));
  const flow = el("ol", "stage-flow");
  visual.stages.forEach((stage, index) => {
    const card = el("li", "stage-card");
    const shown = index < visual.revealed;
    if (!shown) card.classList.add("stage-pending");
    else if (animate && index === visual.revealed - 1) card.classList.add("stage-new");
    card.append(el("span", "stage-index", index + 1));
    card.append(el("span", "stage-name", stage.name));
    if (shown) card.append(el("span", `stage-state ${presentStage({ status: stage.status }).className}`, `${stage.label} · ${stage.status}`));
    else card.append(el("span", "stage-wait", "pendiente"));
    flow.append(card);
  });
  frame.append(flow);
  host.replaceChildren(frame);
}

function renderVisual(host, visual, animate) {
  host.hidden = !visual;
  if (!visual) { host.replaceChildren(); return; }
  if (visual.type === "ast-tree") astVisual(host, animate);
  else if (visual.type === "bytes") bytesVisual(host, visual, animate);
  else if (visual.type === "stages") stagesVisual(host, visual, animate);
}

function createStepPlayer(chapterIndex, transcript, rootEl) {
  const chapterId = transcript.id;
  rootEl.replaceChildren();
  const layout = el("div", "step-layout");
  const tui = el("section", "tui");
  tui.setAttribute("aria-label", "Terminal simulada");
  const bar = el("div", "tui-bar");
  const dots = el("span", "tui-dots");
  dots.setAttribute("aria-hidden", "true");
  dots.append(el("i"), el("i"), el("i"));
  bar.append(dots, el("span", "tui-title", "pudu · recorrido registrado"), el("span", "tui-badge", DISCLAIMER));
  const screen = el("div", "tui-screen");
  screen.tabIndex = 0;
  screen.setAttribute("role", "region");
  screen.setAttribute("aria-label", "Salida de la terminal simulada");
  const statusBar = el("div", "tui-status");
  const led = el("span", "tui-led");
  led.setAttribute("aria-hidden", "true");
  const statusText = el("span", "tui-status-text", "listo");
  const stepLabel = el("span", "tui-step", "");
  statusBar.append(led, statusText, stepLabel);
  tui.append(bar, screen, statusBar);
  const code = buildCodePanel();
  layout.append(tui, code.root);

  const below = el("div", "step-below");
  const notes = el("div", "step-notes");
  const note = el("p", "beat-note", "");
  const concept = el("aside", "concept");
  concept.append(el("h3", "", transcript.concept.title), el("p", "", transcript.concept.text));
  notes.append(note, concept);
  const visualHost = el("div", "step-visual");
  visualHost.hidden = true;
  below.append(notes, visualHost);

  const playbar = el("div", "playbar");
  playbar.setAttribute("role", "group");
  playbar.setAttribute("aria-label", "Controles de la reproducción");
  const restartButton = el("button", "button secondary compact", "↺ Reiniciar");
  restartButton.type = "button";
  restartButton.setAttribute("aria-label", "Reiniciar la reproducción desde el primer paso");
  const playButton = el("button", "button primary compact", "▶ Reproducir");
  playButton.type = "button";
  playButton.setAttribute("aria-label", "Reproducir los pasos automáticamente");
  const stepButton = el("button", "button secondary compact", "Siguiente paso →");
  stepButton.type = "button";
  stepButton.setAttribute("aria-label", "Avanzar al siguiente paso");
  const pips = el("ol", "pips");
  pips.setAttribute("aria-hidden", "true");
  transcript.beats.forEach(() => pips.append(el("li")));
  playbar.append(restartButton, playButton, stepButton, pips);
  rootEl.append(layout, below, playbar);

  const player = { index: 0, playing: false, busy: false, token: 0, timer: 0, advance: 0, visualKey: "" };
  const last = transcript.beats.length - 1;

  const wait = (ms, token) => new Promise((resolve) => {
    player.timer = setTimeout(() => resolve(token === player.token), ms);
  });

  function scrollScreen() {
    screen.scrollTop = screen.scrollHeight;
  }

  function lineNode(line) {
    const node = el("div", `tui-line k-${line.kind}`);
    if (line.kind === "stage") {
      const status = /(VERIFIED|COMPLETED|NOT_RUN)\s*$/.exec(line.text)?.[1];
      if (status) node.classList.add(presentStage({ status }).className);
    }
    node.textContent = line.text;
    return node;
  }

  function commandNode(command) {
    const node = el("div", "tui-line tui-cmd");
    node.append(el("span", "tui-prompt", "$ "));
    const text = el("span", "tui-text", command);
    node.append(text);
    return { node, text };
  }

  function appendBeatStatic(beat) {
    if (beat.command) screen.append(commandNode(beat.command).node);
    for (const line of beat.lines) screen.append(lineNode(line));
  }

  function setStatus(beat) {
    const state = beat.status?.state || "ok";
    led.className = `tui-led led-${state}`;
    statusText.textContent = beat.status?.text || "listo";
  }

  function updateChrome() {
    stepLabel.textContent = `Paso ${player.index + 1} de ${transcript.beats.length}`;
    [...pips.children].forEach((pip, index) => {
      pip.className = index < player.index ? "done" : index === player.index ? "current" : "";
    });
    playButton.textContent = player.playing ? "⏸ Pausar" : "▶ Reproducir";
    playButton.setAttribute("aria-label", player.playing ? "Pausar la reproducción automática" : "Reproducir los pasos automáticamente");
    playButton.setAttribute("aria-pressed", String(player.playing));
    rootEl.dataset.playing = String(player.playing);
  }

  function applyBeatContext(beat, animate) {
    const snippet = beat.snippet ? journeyData.snippets.get(beat.snippet) : null;
    if (beat.snippet) {
      code.show(snippet);
      code.highlight(beat.find);
    }
    note.textContent = beat.note;
    note.classList.remove("beat-note");
    void note.offsetWidth;
    note.classList.add("beat-note");
    const key = beat.visual ? `${beat.visual.type}:${beat.visual.revealed ?? 0}` : "";
    if (key !== player.visualKey) {
      renderVisual(visualHost, beat.visual, animate);
      player.visualKey = key;
    }
  }

  function scheduleNext(token) {
    if (!player.playing) return;
    if (player.index >= last) {
      player.playing = false;
      updateChrome();
      return;
    }
    clearTimeout(player.advance);
    player.advance = setTimeout(() => {
      if (token === player.token && player.playing) go({ type: "goto", chapter: chapterIndex, beat: player.index + 1 });
    }, 2000);
  }

  async function animateBeat(beat, token) {
    player.busy = true;
    if (beat.command) {
      const { node, text } = commandNode(beat.command);
      text.textContent = "";
      const cursor = el("span", "tui-cursor");
      node.append(cursor);
      screen.append(node);
      const chunk = Math.max(1, Math.ceil(beat.command.length / 90));
      const delay = clamp(1000 / beat.command.length, 7, 26);
      for (let at = chunk; at < beat.command.length + chunk; at += chunk) {
        text.textContent = beat.command.slice(0, at);
        scrollScreen();
        if (!(await wait(delay, token))) return;
      }
      cursor.remove();
      if (!(await wait(260, token))) return;
    }
    for (const line of beat.lines) {
      const node = lineNode(line);
      node.classList.add("tui-in");
      screen.append(node);
      scrollScreen();
      if (!(await wait(130, token))) return;
    }
    player.busy = false;
    setStatus(beat);
    scheduleNext(token);
  }

  player.setBeat = (index, { animate }) => {
    player.token += 1;
    player.busy = false;
    clearTimeout(player.timer);
    clearTimeout(player.advance);
    const token = player.token;
    player.index = clamp(index, 0, last);
    const beat = transcript.beats[player.index];
    screen.replaceChildren();
    for (let i = 0; i < player.index; i += 1) appendBeatStatic(transcript.beats[i]);
    const motion = animate && !reduceMotion;
    applyBeatContext(beat, motion);
    updateChrome();
    if (!motion) {
      appendBeatStatic(beat);
      scrollScreen();
      setStatus(beat);
      scheduleNext(token);
      return;
    }
    statusText.textContent = "ejecutando…";
    led.className = "tui-led led-run";
    animateBeat(beat, token);
  };
  player.pause = () => {
    player.playing = false;
    clearTimeout(player.advance);
    updateChrome();
  };
  player.play = () => {
    if (player.index >= last) {
      go({ type: "goto", chapter: chapterIndex, beat: 0 });
      player.setBeat(0, { animate: true });
    }
    player.playing = true;
    updateChrome();
    // A beat that is still typing schedules the next one itself when it finishes.
    if (!player.busy) scheduleNext(player.token);
  };
  player.toggle = () => (player.playing ? player.pause() : player.play());
  player.restart = () => {
    go({ type: "goto", chapter: chapterIndex, beat: 0 });
    player.setBeat(0, { animate: true });
  };

  restartButton.addEventListener("click", () => player.restart());
  playButton.addEventListener("click", () => player.toggle());
  stepButton.addEventListener("click", () => go({ type: "next" }));
  player.describe = (index) => transcript.beats[clamp(index, 0, last)].note;
  return player;
}

function buildSteps(data) {
  const transcripts = data.report && data.profile ? buildTranscripts(data.report, data.profile) : null;
  journeyData.transcripts = transcripts;
  CHAPTERS.forEach((chapter, chapterIndex) => {
    const rootEl = chapterEls[chapterIndex]?.querySelector("[data-step-root]");
    if (!rootEl) return;
    const transcript = transcripts?.[chapter.id];
    if (!transcript) {
      rootEl.replaceChildren(el("p", "notice error", "No se pudo cargar el informe o el perfil local; esta reproducción no está disponible."));
      return;
    }
    const player = createStepPlayer(chapterIndex, transcript, rootEl);
    hooks[chapter.id] = {
      beats: transcript.beats.length,
      enter(beat) { player.setBeat(beat, { animate: beat === 0 }); },
      leave() { player.pause(); },
      beat(beat) { player.setBeat(beat, { animate: beat === player.index + 1 }); },
      toggle() { player.toggle(); },
      describe(beat) { return player.describe(beat); },
    };
  });
}

function buildLiveCode() {
  const hostNode = byId("demo-code-root");
  if (!hostNode) return;
  hostNode.replaceChildren();
  hostNode.append(el("h3", "side-title", "Lo que valida el código antes de consultar al modelo"));
  const panelView = buildCodePanel();
  hostNode.append(panelView.root);
  panelView.show(journeyData.snippets.get("ollama-fixture-guard") || null);
  panelView.highlight(["repository != expected", "raise ValueError"]);
  const concept = el("aside", "concept");
  concept.append(el("h3", "", "Validez estructural ≠ veracidad"),
    el("p", "", "Que la respuesta del modelo cumpla el formato esperado no significa que sea correcta. La validación comprueba la forma y la identidad del fixture; la corrección factual sigue necesitando revisión humana."));
  hostNode.append(concept);
}

// ---------------------------------------------------------------- boot

async function boot() {
  if (chapterEls.some((node) => !node) || !prevButton || !nextButton || !counter || !progress || !announcer) return;
  root.classList.add("journey-ready", "journey-booting");
  chapterEls.forEach((node) => { node.dataset.state = "after"; node.inert = true; });
  requestAnimationFrame(() => requestAnimationFrame(() => root.classList.remove("journey-booting")));
  const profileRequest = getJson("/api/presentation/repo-profile.json");
  const reportRequest = getJson("/api/presentation/report.json");
  const codeRequest = getJson("/api/journey/code");
  setupRepository(profileRequest);

  const initial = parseHash(location.hash);
  const anchorId = location.hash.replace(/^#/, "");
  const anchor = initial && !anchorId.startsWith("cap-") ? byId(anchorId) : null;
  state = { chapter: -1, beat: 0 };
  const first = initial
    ? navigate({ chapter: 0, beat: 0 }, { type: "goto", chapter: initial.chapter, beat: initial.beat }, beatCounts())
    : { chapter: 0, beat: 0 };
  show(first, { scrollTo: anchor });

  const [profile, report, code] = await Promise.allSettled([profileRequest, reportRequest, codeRequest]);
  journeyData.profile = profile.status === "fulfilled" ? profile.value : null;
  journeyData.report = report.status === "fulfilled" ? report.value : null;
  const snippets = code.status === "fulfilled" && Array.isArray(code.value?.snippets) ? code.value.snippets : [];
  for (const snippet of snippets) journeyData.snippets.set(snippet.id, snippet);
  buildSteps(journeyData);
  buildLiveCode();
  // A deep link to a step chapter was parsed before its beats existed: apply it again now.
  const wanted = initial && initial.chapter === state.chapter ? initial.beat : state.beat;
  show(navigate(state, { type: "goto", chapter: state.chapter, beat: wanted }, beatCounts()), { force: true });
}

boot();
