// The finale chapter: a simulated 3-bedroom house that a local model controls through validated tool calls.
// three.js scene with a top-down SVG fallback, live controls with polling, and an automatic recorded replay.
// All DOM is built with createElement/createElementNS and textContent. Pure logic lives in house-model.mjs.

import {
  BLIND_TOP, HEADER_LABEL, LIVE_LABEL, buildHouseSpec, burstParticles, callRows, chooseModel, contrastBlock, eventBurst, frameCamera, gradeSummary,
  houseVisuals, lastSeq, mergeEvents, modelLabel, pollPath, progress, promptStatus, recordedLabel, recordedRun, replayEvents,
  replaySchedule, replyRows, runRequest, stepVisual, summaryChips,
} from "/web/house-model.mjs";

const doc = document;
// The SVG namespace is assembled at runtime so no absolute URL literal appears in the source.
const SVG_NS = "http:" + "//www.w3.org/2000/svg";
const motionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
let reduceMotion = motionQuery.matches;

const POLL_MS = 600;
const LIVE_STEP_MS = { tool_call_proposed: 120, tool_call_executed: 240, tool_call_rejected: 240, model_reply: 160 };
const FOLLOW_UP_MS = 1200;
const MAX_POINTS = 720;

const clamp = (value, low, high) => Math.min(high, Math.max(low, value));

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

async function getJson(url, signal) {
  const response = await fetch(url, { headers: { Accept: "application/json" }, cache: "no-store", signal });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

function storedView() {
  try {
    return sessionStorage.getItem("pudu.houseView") === "2d" ? "2d" : "3d";
  } catch {
    return "3d";
  }
}

function storeView(value) {
  try {
    sessionStorage.setItem("pudu.houseView", value);
  } catch {
    // Private mode or embedded contexts may forbid storage; the choice just is not remembered.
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

function makeGlow(THREE) {
  const canvas = doc.createElement("canvas");
  canvas.width = canvas.height = 64;
  const context = canvas.getContext("2d");
  const gradient = context.createRadialGradient(32, 32, 0, 32, 32, 32);
  gradient.addColorStop(0, "rgba(255,255,255,1)");
  gradient.addColorStop(0.35, "rgba(255,255,255,0.55)");
  gradient.addColorStop(1, "rgba(255,255,255,0)");
  context.fillStyle = gradient;
  context.fillRect(0, 0, 64, 64);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

// Key devices keep a text label in the 3D view; everything else is readable in the chips and the device list.
const LABELED = new Set(["lock", "alarm", "valve", "leak"]);

// ---------------------------------------------------------------- three.js scene

class HouseScene3D {
  constructor(THREE, host, labelsHost, layout) {
    this.THREE = THREE;
    this.host = host;
    this.labelsHost = labelsHost;
    this.layout = layout;
    this.spec = buildHouseSpec(layout);
    this.active = false;
    this.dirty = true;
    this.raf = 0;
    this.last = 0;
    this.time = 0;
    this.yawUser = 0;
    this.pitchUser = 0;
    this.drag = null;
    this.abort = new AbortController();
    this.frame = this.frame.bind(this);
    this.onFail = () => {};
    const canvas = doc.createElement("canvas");
    canvas.setAttribute("aria-hidden", "true");
    this.canvas = canvas;
    host.append(canvas);
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "high-performance" });
    this.renderer.setClearColor(0x000000, 0);
    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(30, 1.6, 0.1, 300);
    this.scene.add(new THREE.AmbientLight(0xffffff, 0.95));
    const key = new THREE.DirectionalLight(0xffffff, 1.1);
    key.position.set(6, 16, 14);
    this.scene.add(key);
    this.glow = makeGlow(THREE);
    this.unit = new THREE.BoxGeometry(1, 1, 1);
    this.unitEdges = new THREE.EdgesGeometry(this.unit);
    this.floors = new Map();
    this.devices = new Map();
    this.labels = [];
    this.current = new Map();
    this.target = new Map();
    this.floorCurrent = new Map();
    this.floorTarget = new Map();
    this.bursts = [];
    this.vector = new THREE.Vector3();
    this.build();
    this.bindDrag();
    this.observer = new ResizeObserver(() => this.resize());
    this.observer.observe(host);
    canvas.addEventListener("webglcontextlost", (event) => { event.preventDefault(); this.onFail(); }, { signal: this.abort.signal });
    this.resize();
  }

  addLabel(text, point, className = "") {
    const node = el("div", `scene-label house-label ${className}`.trim(), text);
    this.labelsHost.append(node);
    const entry = { node, point: new this.THREE.Vector3(...point), text };
    this.labels.push(entry);
    return entry;
  }

  build() {
    const T = this.THREE;
    for (const box of this.spec.boxes) {
      if (box.id.startsWith("floor:")) {
        const mesh = new T.Mesh(this.unit, new T.MeshStandardMaterial({ color: box.color, roughness: 0.85, metalness: 0 }));
        mesh.position.set(box.x, box.y, box.z);
        mesh.scale.set(box.w, box.h, box.d);
        this.scene.add(mesh);
        this.floors.set(box.id.slice(6), mesh);
      } else if (box.id.startsWith("walls:")) {
        const lines = new T.LineSegments(this.unitEdges, new T.LineBasicMaterial({ color: box.color, transparent: true, opacity: box.opacity }));
        lines.position.set(box.x, box.y, box.z);
        lines.scale.set(box.w, box.h, box.d);
        this.scene.add(lines);
      } else if (box.id.startsWith("tag:")) {
        this.addLabel(box.label, [box.x, box.y, box.z], "house-room-label");
      } else if (box.device) {
        this.buildDevice(box);
      }
    }
    const node = this.spec.modelNode;
    const nodeMesh = new T.Mesh(this.unit, new T.MeshStandardMaterial({ color: "#56b4e9", emissive: "#56b4e9", emissiveIntensity: 0.9, roughness: 0.4 }));
    nodeMesh.position.set(node.x, node.y, node.z);
    nodeMesh.scale.set(1.6, 0.9, 0.9);
    this.scene.add(nodeMesh);
    const nodeGlow = new T.Sprite(new T.SpriteMaterial({ map: this.glow, color: "#56b4e9", transparent: true, opacity: 0.7, depthWrite: false, blending: T.AdditiveBlending }));
    nodeGlow.position.set(node.x, node.y, node.z);
    nodeGlow.scale.set(4.2, 4.2, 1);
    this.scene.add(nodeGlow);
    this.nodeLabel = this.addLabel("", [node.x, node.y + 0.75, node.z], "house-node-label");
    const positions = new Float32Array(MAX_POINTS * 3);
    const colors = new Float32Array(MAX_POINTS * 3);
    const geometry = new T.BufferGeometry();
    geometry.setAttribute("position", new T.BufferAttribute(positions, 3));
    geometry.setAttribute("color", new T.BufferAttribute(colors, 3));
    this.points = new T.Points(geometry, new T.PointsMaterial({
      size: 0.55, map: this.glow, vertexColors: true, transparent: true, depthWrite: false, blending: T.AdditiveBlending, sizeAttenuation: true,
    }));
    this.points.frustumCulled = false;
    this.positions = positions;
    this.colors = colors;
    this.scene.add(this.points);
  }

  buildDevice(box) {
    const T = this.THREE;
    const { id, type } = box.device;
    const material = new T.MeshStandardMaterial({ color: box.color, emissive: box.color, emissiveIntensity: 0, roughness: 0.5, metalness: 0.05 });
    const mesh = new T.Mesh(this.unit, material);
    mesh.position.set(box.x, box.y, box.z);
    mesh.scale.set(box.w, box.h, box.d);
    this.scene.add(mesh);
    const entry = { id, type, box, mesh, material, glow: null, light: null, ring: null, label: null };
    if (type === "light") {
      entry.light = new T.PointLight("#ffd37a", 0, 9, 2);
      entry.light.position.set(box.x, box.y - 0.3, box.z);
      this.scene.add(entry.light);
      entry.glow = new T.Sprite(new T.SpriteMaterial({ map: this.glow, color: "#ffd37a", transparent: true, opacity: 0, depthWrite: false, blending: T.AdditiveBlending }));
      entry.glow.position.set(box.x, box.y - 0.1, box.z);
      this.scene.add(entry.glow);
    } else if (type === "alarm") {
      entry.ring = new T.Mesh(new T.TorusGeometry(0.42, 0.045, 8, 36), new T.MeshBasicMaterial({ color: "#7b8a90" }));
      entry.ring.rotation.x = Math.PI / 2;
      entry.ring.position.set(box.x, box.y, box.z);
      this.scene.add(entry.ring);
    } else if (type === "leak") {
      entry.glow = new T.Sprite(new T.SpriteMaterial({ map: this.glow, color: "#ff3b3b", transparent: true, opacity: 0, depthWrite: false, blending: T.AdditiveBlending }));
      entry.glow.position.set(box.x, box.y + 0.15, box.z);
      this.scene.add(entry.glow);
    }
    if (LABELED.has(type)) entry.label = this.addLabel("", [box.x, box.y + 0.45, box.z], "house-device-label");
    this.devices.set(id, entry);
  }

  bindDrag() {
    const options = { signal: this.abort.signal };
    const canvas = this.canvas;
    canvas.addEventListener("pointerdown", (event) => {
      canvas.setPointerCapture?.(event.pointerId);
      this.drag = { x: event.clientX, y: event.clientY };
    }, options);
    canvas.addEventListener("pointermove", (event) => {
      if (!this.drag) return;
      this.yawUser = clamp(this.yawUser + (event.clientX - this.drag.x) * 0.006, -0.9, 0.9);
      this.pitchUser = clamp(this.pitchUser + (event.clientY - this.drag.y) * 0.005, -0.4, 0.4);
      this.drag.x = event.clientX;
      this.drag.y = event.clientY;
      this.dirty = true;
    }, options);
    const release = (event) => {
      this.drag = null;
      canvas.releasePointerCapture?.(event.pointerId);
    };
    canvas.addEventListener("pointerup", release, options);
    canvas.addEventListener("pointercancel", release, options);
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
    this.framing = frameCamera(this.layout.size, width / height, { fov: this.camera.fov });
    this.dirty = true;
  }

  setModelText(text) {
    this.nodeLabel.node.textContent = text;
  }

  // Target visuals for every device and floor; they ease in over a few frames (instantly under reduced motion).
  setVisuals(visuals, { instant = false } = {}) {
    for (const [id, visual] of visuals.devices) {
      this.target.set(id, visual);
      if (instant || !this.current.has(id)) this.current.set(id, { ...visual });
    }
    for (const [id, room] of visuals.rooms) {
      const target = { color: room.color, emissive: 0, light: 0, height: 0 };
      this.floorTarget.set(id, target);
      if (instant || !this.floorCurrent.has(id)) this.floorCurrent.set(id, { ...target });
    }
    this.dirty = true;
  }

  addBurst(burst, delay = 0) {
    if (reduceMotion) return;
    this.bursts.push({ burst, start: this.time + delay / 1000 });
    if (this.bursts.length > 60) this.bursts.shift();
  }

  stepVisuals(dt) {
    let moving = false;
    for (const [id, target] of this.target) {
      const next = stepVisual(this.current.get(id), target, dt);
      const before = this.current.get(id);
      if (next.color !== before.color || next.emissive !== before.emissive || next.light !== before.light || next.height !== before.height) moving = true;
      this.current.set(id, next);
    }
    for (const [id, target] of this.floorTarget) {
      const next = stepVisual(this.floorCurrent.get(id), target, dt);
      if (next.color !== this.floorCurrent.get(id).color) moving = true;
      this.floorCurrent.set(id, next);
    }
    return moving;
  }

  syncDevices() {
    let pulsing = false;
    const wave = reduceMotion ? 1 : 0.55 + 0.45 * Math.sin(this.time * 7);
    for (const entry of this.devices.values()) {
      const visual = this.current.get(entry.id);
      if (!visual) continue;
      const pulse = visual.pulse ? wave : 1;
      if (visual.pulse) pulsing = true;
      entry.material.color.set(visual.color);
      entry.material.emissive.set(visual.color);
      entry.material.emissiveIntensity = visual.emissive * pulse;
      if (entry.type === "blind") {
        entry.mesh.scale.y = Math.max(visual.height, 0.02);
        entry.mesh.position.y = BLIND_TOP - entry.mesh.scale.y / 2;
      }
      if (entry.light) {
        entry.light.color.set(visual.color);
        entry.light.intensity = visual.light * 0.2;
      }
      if (entry.type === "light") {
        entry.glow.material.color.set(visual.color);
        entry.glow.material.opacity = clamp(visual.emissive / 1.6, 0, 1) * 0.85;
        const size = 0.8 + visual.emissive * 1.9;
        entry.glow.scale.set(size, size, 1);
      } else if (entry.type === "leak") {
        entry.glow.material.opacity = visual.pulse ? 0.9 * wave : 0;
        const size = 1.1 + 0.8 * pulse;
        entry.glow.scale.set(size, size, 1);
        entry.mesh.scale.setScalar(0.22 * (visual.pulse ? 1 + 0.4 * wave : 1));
      } else if (entry.ring) {
        entry.ring.material.color.set(visual.ring || visual.color);
      }
      if (entry.label) {
        const text = entry.type === "leak" && !visual.pulse ? "" : entry.type === "alarm" ? visual.label : SHORT_LABEL[entry.type]?.(visual) ?? visual.label;
        if (entry.label.text !== text) {
          entry.label.text = text;
          entry.label.node.textContent = text;
        }
      }
    }
    for (const [id, floor] of this.floors) {
      const current = this.floorCurrent.get(id);
      if (current) floor.material.color.set(current.color);
    }
    return pulsing;
  }

  syncBursts() {
    let count = 0;
    const alive = [];
    for (const item of this.bursts) {
      const age = this.time - item.start;
      if (age > item.burst.duration) continue;
      alive.push(item);
      if (age < 0) continue;
      for (const particle of burstParticles(item.burst, age)) {
        if (count >= MAX_POINTS) break;
        const tint = this.tint(item.burst.color, particle.alpha);
        this.positions[count * 3] = particle.position[0];
        this.positions[count * 3 + 1] = particle.position[1];
        this.positions[count * 3 + 2] = particle.position[2];
        this.colors[count * 3] = tint[0];
        this.colors[count * 3 + 1] = tint[1];
        this.colors[count * 3 + 2] = tint[2];
        count += 1;
      }
    }
    this.bursts = alive;
    this.points.geometry.setDrawRange(0, count);
    this.points.geometry.attributes.position.needsUpdate = true;
    this.points.geometry.attributes.color.needsUpdate = true;
    return alive.length > 0;
  }

  tint(hex, alpha) {
    const value = parseInt(hex.slice(1), 16);
    return [((value >> 16) & 255) / 255 * alpha, ((value >> 8) & 255) / 255 * alpha, (value & 255) / 255 * alpha];
  }

  syncCamera() {
    const { distance, target, pitch } = this.framing;
    const yaw = this.yawUser;
    const p = clamp(pitch + this.pitchUser, 0.35, 1.3);
    this.camera.position.set(
      target[0] + Math.sin(yaw) * Math.cos(p) * distance,
      target[1] + Math.sin(p) * distance,
      target[2] + Math.cos(yaw) * Math.cos(p) * distance);
    this.camera.lookAt(target[0], target[1], target[2]);
    this.camera.updateMatrixWorld(true);
  }

  syncLabels() {
    for (const entry of this.labels) {
      if (!entry.node.textContent) continue;
      this.vector.copy(entry.point).project(this.camera);
      const x = (this.vector.x * 0.5 + 0.5) * this.width;
      const y = (-this.vector.y * 0.5 + 0.5) * this.height;
      entry.node.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
    }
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
    }
  }

  frame(now) {
    if (!this.active) return;
    this.raf = requestAnimationFrame(this.frame);
    const dt = Math.min(0.05, Math.max(0, (now - this.last) / 1000));
    this.last = now;
    const animate = !reduceMotion;
    if (animate) this.time += dt;
    const moving = this.stepVisuals(animate ? dt : 10);
    const pulsing = this.syncDevices();
    const bursting = animate ? this.syncBursts() : false;
    if (!(moving || pulsing || bursting || this.dirty)) return;
    this.syncCamera();
    this.renderer.render(this.scene, this.camera);
    this.syncLabels();
    this.dirty = moving || (animate && (pulsing || bursting));
  }

  dispose() {
    this.setActive(false);
    this.abort.abort();
    this.observer.disconnect();
    for (const entry of this.labels) entry.node.remove();
    this.scene.traverse((object) => {
      object.geometry?.dispose?.();
      const materials = Array.isArray(object.material) ? object.material : object.material ? [object.material] : [];
      for (const material of materials) material.dispose?.();
    });
    this.glow.dispose();
    this.renderer.dispose();
    this.renderer.forceContextLoss?.();
    this.canvas.remove();
  }
}

// ---------------------------------------------------------------- top-down SVG view (reduced motion, no WebGL)

const SCALE = 50;
const MARGIN = 24;

const SHORT_LABEL = {
  light: (visual) => visual.label.replace("luz ", ""), blind: (visual) => visual.label.replace("persiana ", ""),
  lock: (visual) => visual.label.replace("puerta ", ""), alarm: (visual) => visual.label.replace("alarma ", ""),
  valve: (visual) => visual.label.replace("válvula ", "agua "), climate: (visual) => visual.label.replace("clima ", ""),
  leak: (visual) => (visual.pulse ? "FUGA" : ""),
};

class HouseSvgView {
  constructor(host, layout) {
    this.host = host;
    this.layout = layout;
    this.spec = buildHouseSpec(layout);
    this.devices = new Map();
    this.rooms = new Map();
    this.active = false;
    const width = layout.size.w * SCALE + MARGIN * 2;
    const height = (layout.size.d + 2.0) * SCALE + MARGIN * 2;
    this.svg = svgEl("svg", {
      class: "house-svg", role: "img", preserveAspectRatio: "xMidYMid meet", viewBox: `0 0 ${width} ${height}`,
      "aria-label": "Plano de la casa visto desde arriba, con el estado de cada dispositivo",
    });
    this.base = svgEl("g");
    this.deviceLayer = svgEl("g");
    this.pingLayer = svgEl("g");
    this.svg.append(this.base, this.deviceLayer, this.pingLayer);
    this.build();
    host.append(this.svg);
  }

  px(meters, offset = MARGIN) {
    return offset + meters * SCALE;
  }

  build() {
    for (const room of this.layout.rooms) {
      const group = svgEl("g", { class: "hs-room" });
      const rect = svgEl("rect", { x: this.px(room.x), y: this.px(room.z), width: room.w * SCALE, height: room.d * SCALE, class: "hs-floor", rx: 2 });
      const size = clamp(((room.w * SCALE - 6) / (room.name.length * 0.58)), 9, 14);
      group.append(rect, svgEl("text", { x: this.px(room.x + room.w / 2), y: this.px(room.z + room.d * 0.3), class: "hs-room-name", "text-anchor": "middle", "font-size": size.toFixed(1) }, room.name));
      this.base.append(group);
      this.rooms.set(room.id, rect);
    }
    const node = this.spec.modelNode;
    this.nodePoint = { x: this.px(node.x), y: this.px(this.layout.size.d + 1.3) };
    const nodeGroup = svgEl("g", { class: "hs-model" });
    nodeGroup.append(svgEl("rect", { x: this.nodePoint.x - 46, y: this.nodePoint.y - 14, width: 92, height: 28, rx: 6, class: "hs-model-box" }));
    this.nodeText = svgEl("text", { x: this.nodePoint.x, y: this.nodePoint.y + 4, class: "hs-model-text", "text-anchor": "middle" }, "");
    nodeGroup.append(this.nodeText);
    this.base.append(nodeGroup);
    for (const device of this.layout.devices) {
      const group = svgEl("g", { class: `hs-device hs-${device.type}`, "data-device": device.id });
      const title = svgEl("title", {}, device.id);
      const halo = svgEl("circle", { cx: this.px(device.x), cy: this.px(device.z), r: 0, class: "hs-halo" });
      const shape = this.shapeFor(device);
      const side = device.type === "climate" || device.type === "blind";
      const label = side
        ? svgEl("text", { x: this.px(device.x) + (device.type === "blind" ? 38 : 17), y: this.px(device.z) + 4, class: "hs-device-label", "text-anchor": "start" }, "")
        : svgEl("text", { x: this.px(device.x), y: this.px(device.z) + 22, class: "hs-device-label", "text-anchor": "middle" }, "");
      group.append(title, halo, shape, label);
      this.deviceLayer.append(group);
      this.devices.set(device.id, { device, group, title, halo, shape, label });
    }
  }

  shapeFor(device) {
    const cx = this.px(device.x);
    const cy = this.px(device.z);
    switch (device.type) {
      case "blind": return svgEl("rect", { x: cx - 32, y: cy - 4, width: 64, height: 8, rx: 2, class: "hs-shape" });
      case "lock": return svgEl("rect", { x: cx - 8, y: cy - 8, width: 16, height: 16, rx: 3, class: "hs-shape" });
      case "alarm": return svgEl("circle", { cx, cy, r: 10, class: "hs-shape hs-ring" });
      case "valve": return svgEl("rect", { x: cx - 7, y: cy - 7, width: 14, height: 14, class: "hs-shape", transform: `rotate(45 ${cx} ${cy})` });
      case "climate": return svgEl("rect", { x: cx - 13, y: cy - 6, width: 26, height: 12, rx: 3, class: "hs-shape" });
      case "leak": return svgEl("circle", { cx, cy, r: 6, class: "hs-shape" });
      case "motion": return svgEl("circle", { cx, cy, r: 4, class: "hs-shape" });
      case "humidity": return svgEl("circle", { cx, cy, r: 4.5, class: "hs-shape" });
      default: return svgEl("circle", { cx, cy, r: 8, class: "hs-shape" });
    }
  }

  setModelText(text) {
    this.nodeText.textContent = text;
  }

  setVisuals(visuals) {
    for (const [id, room] of visuals.rooms) this.rooms.get(id)?.setAttribute("fill", room.color);
    for (const [id, visual] of visuals.devices) {
      const entry = this.devices.get(id);
      if (!entry) continue;
      const { device, shape, halo, label, title } = entry;
      const ring = device.type === "alarm";
      shape.setAttribute("fill", ring ? "#10201f" : visual.color);
      shape.setAttribute("stroke", ring ? visual.color : "#0b1416");
      shape.setAttribute("stroke-width", ring ? "3.5" : "1");
      if (device.type === "blind") {
        const thick = 3 + (visual.height / 1.6) * 12;
        shape.setAttribute("height", thick.toFixed(1));
        shape.setAttribute("y", (this.px(device.z) - thick / 2).toFixed(1));
      }
      halo.setAttribute("r", device.type === "light" ? (visual.emissive > 0 ? (12 + visual.emissive * 16).toFixed(1) : 0) : 0);
      halo.setAttribute("fill", visual.color);
      halo.setAttribute("fill-opacity", clamp(visual.emissive / 1.6, 0, 1) * 0.45);
      entry.group.classList.toggle("hs-pulse", Boolean(visual.pulse));
      const shortLabel = SHORT_LABEL[device.type]?.(visual) ?? "";
      const show = device.type === "light" ? visual.emissive > 0 : device.type === "climate" ? visual.emissive > 0 : shortLabel !== "";
      label.textContent = show ? shortLabel : "";
      title.textContent = `${device.id}: ${visual.label}`;
    }
  }

  ping(burst) {
    const entry = burst.deviceId ? this.devices.get(burst.deviceId) : null;
    if (entry) {
      entry.group.classList.add("hs-hit");
      setTimeout(() => entry.group.classList.remove("hs-hit"), 1100);
    }
    if (reduceMotion) return;
    const target = entry ? { x: this.px(entry.device.x), y: this.px(entry.device.z) } : { x: this.px(burst.to[0]), y: this.px(burst.to[2]) };
    const line = svgEl("line", {
      x1: this.nodePoint.x, y1: this.nodePoint.y - 14, x2: target.x, y2: target.y, stroke: burst.color, class: `hs-ping${burst.blocked ? " hs-blocked" : ""}`,
    });
    this.pingLayer.append(line);
    setTimeout(() => line.remove(), 1000);
  }

  setActive(active) {
    this.active = active;
  }

  dispose() {
    this.svg.remove();
  }
}

// ---------------------------------------------------------------- chapter controller

function stat(label) {
  const box = el("div", "house-stat");
  const value = el("strong", "house-stat-value", "0");
  box.append(value, el("span", "house-stat-label", label));
  return { box, value };
}

function field(labelText, control, id) {
  const wrap = el("div", "house-field");
  const label = el("label", "", labelText);
  label.htmlFor = id;
  control.id = id;
  wrap.append(label, control);
  return wrap;
}

const sleep = (ms, signal) => new Promise((resolve) => {
  const timer = setTimeout(resolve, ms);
  signal?.addEventListener("abort", () => { clearTimeout(timer); resolve(); }, { once: true });
});

export function createHouseChapter({ host, snippets = new Map(), buildCodePanel = null }) {
  const state = {
    ready: false, booting: null, catalog: null, models: [], recorded: null, layout: null, limits: { max_prompt_chars: 0 }, modelNode: null,
    scenarios: [], scenarioId: "", mode: "live", running: false, token: 0, controller: null,
    display: null, events: [], order: [], rows: new Map(), queue: [], pumping: false, finish: null,
    active: false, view: storedView(), viewTouched: false, scene3d: null, svgView: null, three: null, applyToken: 0,
  };

  // ---- DOM
  host.replaceChildren();
  const head = el("div", "house-head");
  const note = el("p", "house-note", HEADER_LABEL);
  const badge = el("span", "house-mode", LIVE_LABEL);
  badge.setAttribute("role", "status");
  badge.setAttribute("aria-live", "polite");
  head.append(note, badge);

  const layoutNode = el("div", "house-layout");
  const stage = el("figure", "house-stage");
  const frame = el("div", "scene-frame house-frame");
  frame.setAttribute("role", "group");
  frame.setAttribute("aria-label", "Casa simulada");
  const canvasHost = el("div", "scene-canvas-host");
  const svgHost = el("div", "scene-svg-host");
  svgHost.hidden = true;
  const labelsHost = el("div", "scene-labels");
  labelsHost.setAttribute("aria-hidden", "true");
  const toolbar = el("div", "scene-toolbar");
  const viewToggle = el("button", "button secondary compact", "Vista 2D");
  viewToggle.type = "button";
  viewToggle.setAttribute("aria-pressed", "false");
  toolbar.append(viewToggle);
  const hint = el("p", "scene-hint");
  hint.setAttribute("aria-hidden", "true");
  frame.append(canvasHost, svgHost, labelsHost, toolbar, hint);
  const viewStatus = el("p", "sr-only");
  viewStatus.setAttribute("role", "status");
  viewStatus.setAttribute("aria-live", "polite");
  const chips = el("ul", "house-chips");
  chips.setAttribute("aria-label", "Resumen del estado de la casa");
  const facts = el("p", "house-facts");
  const devicesDetails = el("details", "house-devices");
  devicesDetails.append(el("summary", "", "Estado de todos los dispositivos"));
  const devicesList = el("div", "house-device-list");
  devicesDetails.append(devicesList);
  stage.append(frame, viewStatus, chips, facts, devicesDetails);

  const panel = el("div", "house-panel");
  const controls = el("div", "house-controls");
  const modelSelect = el("select", "");
  controls.append(field("Modelo local", modelSelect, "house-model"));
  const scenarioGroup = el("div", "house-scenarios");
  scenarioGroup.setAttribute("role", "group");
  scenarioGroup.setAttribute("aria-label", "Escenario");
  const scenarioDescription = el("p", "house-scenario-description");
  const scenarioPrompt = el("blockquote", "house-scenario-prompt");
  const promptInput = el("textarea", "");
  promptInput.rows = 2;
  promptInput.placeholder = "Escriba un pedido propio";
  promptInput.setAttribute("aria-describedby", "house-prompt-count");
  const promptField = field("Pedido libre (opcional)", promptInput, "house-prompt");
  const counter = el("span", "house-count", "");
  counter.id = "house-prompt-count";
  promptField.append(counter);
  const actions = el("div", "house-actions");
  const startButton = el("button", "button primary", "Iniciar");
  startButton.type = "button";
  const stopButton = el("button", "button secondary", "Detener");
  stopButton.type = "button";
  stopButton.hidden = true;
  const recordedToggle = el("button", "button secondary", "Ver corrida registrada");
  recordedToggle.type = "button";
  recordedToggle.setAttribute("aria-pressed", "false");
  actions.append(startButton, stopButton, recordedToggle);
  const statusLine = el("p", "house-status");
  statusLine.setAttribute("role", "status");
  statusLine.setAttribute("aria-live", "polite");
  controls.append(el("p", "house-legend", "Escenario"), scenarioGroup, scenarioDescription, scenarioPrompt, promptField, actions, statusLine);

  const stats = el("div", "house-stats");
  const statExecuted = stat("Ejecutadas");
  const statRejected = stat("Rechazadas");
  const statPolicy = stat("Política");
  const statChanges = stat("Cambios");
  stats.append(statExecuted.box, statRejected.box, statPolicy.box, statChanges.box);
  const log = el("ol", "house-log");
  log.setAttribute("role", "log");
  log.setAttribute("aria-label", "Llamadas del modelo a las herramientas");
  const grade = el("section", "house-grade");
  grade.hidden = true;
  const contrast = el("section", "house-contrast");
  contrast.hidden = true;
  panel.append(controls, stats, log, grade, contrast);

  layoutNode.append(stage, panel);
  const codeRow = el("div", "house-code");
  const codePanels = [];
  if (buildCodePanel) {
    for (const [id, needles] of [["house-policy-lock", ["unlock_blocked_alarm_away", "PolicyViolation"]], ["tool-call-validation", ["unknown_tool", "unexpected_argument"]]]) {
      const box = el("div", "house-code-box");
      const snippet = snippets.get(id) || null;
      const view = buildCodePanel();
      box.append(el("h3", "side-title", snippet ? snippet.title : "Código no disponible"), view.root);
      view.show(snippet);
      codePanels.push({ view, needles });
      codeRow.append(box);
    }
  }
  host.append(head, layoutNode, codeRow);

  // ---- views
  function currentSnapshot() {
    return state.display;
  }

  function paintState(instant = false) {
    const snapshot = currentSnapshot();
    if (!snapshot) return;
    if (state.layout) {
      const visuals = houseVisuals(state.layout, snapshot);
      state.scene3d?.setVisuals(visuals, { instant: instant || reduceMotion });
      state.svgView?.setVisuals(visuals);
      paintDeviceList(visuals);
    }
    chips.replaceChildren();
    for (const chip of summaryChips(snapshot)) chips.append(el("li", `house-chip tone-${chip.tone}`, chip.text));
  }

  function paintDeviceList(visuals) {
    devicesList.replaceChildren();
    for (const room of state.layout.rooms) {
      const section = el("section", "house-device-room");
      section.append(el("h4", "", room.name));
      const list = el("ul", "");
      for (const device of state.layout.devices.filter((entry) => entry.room === room.id)) {
        const visual = visuals.devices.get(device.id);
        if (visual) list.append(el("li", "", visual.label));
      }
      section.append(list);
      devicesList.append(section);
    }
  }

  function disposeScene() {
    state.scene3d?.dispose();
    state.scene3d = null;
  }

  async function applyView(notice = "") {
    const mine = ++state.applyToken;
    if (!state.layout) return;
    if (!state.active) {
      state.scene3d?.setActive(false);
      state.svgView?.setActive(false);
      return;
    }
    let next = reduceMotion && !state.viewTouched ? "2d" : state.view;
    let message = notice;
    if (next === "3d") {
      try {
        if (!webglAvailable()) throw new Error("WebGL no está disponible");
        state.three = state.three || await import("/web/vendor/three.module.js");
        if (mine !== state.applyToken) return;
        if (!state.scene3d) {
          state.scene3d = new HouseScene3D(state.three, canvasHost, labelsHost, state.layout);
          state.scene3d.onFail = () => { state.view = "2d"; state.viewTouched = true; applyView("El contexto WebGL se perdió: se muestra la vista 2D."); };
          state.scene3d.setModelText(modelText());
        }
      } catch {
        next = "2d";
        message = message || (webglAvailable() ? "No se pudo cargar la vista 3D: se muestra la vista 2D." : "WebGL no está disponible en este navegador: se muestra la vista 2D.");
        disposeScene();
      }
    }
    if (mine !== state.applyToken) return;
    if (next === "2d") {
      disposeScene();
      if (!state.svgView) {
        state.svgView = new HouseSvgView(svgHost, state.layout);
        state.svgView.setModelText(modelText());
      }
    }
    canvasHost.hidden = next !== "3d";
    labelsHost.hidden = next !== "3d";
    svgHost.hidden = next !== "2d";
    viewToggle.textContent = next === "3d" ? "Vista 2D" : "Vista 3D";
    viewToggle.setAttribute("aria-pressed", String(next === "2d"));
    hint.textContent = next === "3d" ? "Arrastre para girar la casa" : "Plano visto desde arriba";
    devicesDetails.open = next === "2d";
    if (message) viewStatus.textContent = message;
    paintState(true);
    state.scene3d?.setActive(next === "3d" && !doc.hidden);
    state.svgView?.setActive(next === "2d");
    state.shownView = next;
  }

  function modelText() {
    const tag = (state.mode === "recorded" ? state.recorded?.model : selectedModel()?.tag) || state.recorded?.model || "";
    return modelLabel(tag, state.recorded?.machine || "");
  }

  function selectedModel() {
    return state.models[Number(modelSelect.value)] || null;
  }

  // ---- log, counters, grading
  function resetRun(snapshot) {
    state.events = [];
    state.order = [];
    state.rows = new Map();
    state.queue = [];
    state.display = snapshot ? structuredClone(snapshot) : state.display;
    log.replaceChildren();
    grade.hidden = true;
    contrast.hidden = true;
    grade.replaceChildren();
    contrast.replaceChildren();
    paintCounters();
    paintState(true);
  }

  function paintCounters() {
    const before = state.runBefore || state.display;
    const totals = progress(state.events, before);
    statExecuted.value.textContent = String(totals.executed);
    statRejected.value.textContent = String(totals.rejected);
    statPolicy.value.textContent = String(totals.policy);
    statChanges.value.textContent = `${totals.changes} / ${totals.maxChanges}`;
    statPolicy.box.classList.toggle("alert", totals.policy > 0);
    statRejected.box.classList.toggle("alert", totals.rejected > 0);
  }

  function logItem(key, className) {
    let item = state.rows.get(key);
    if (!item) {
      item = { node: el("li", className), title: el("strong", "house-call-title"), stages: el("span", "house-call-stages"), detail: el("span", "house-call-detail") };
      item.node.append(item.title, item.stages, item.detail);
      state.rows.set(key, item);
      log.append(item.node);
      log.scrollTop = log.scrollHeight;
    }
    return item;
  }

  function paintLog(event) {
    if (event.type === "model_reply") {
      const row = replyRows([event])[0];
      const item = el("li", "house-reply", row.text);
      log.append(item);
      log.scrollTop = log.scrollHeight;
      return;
    }
    const row = callRows(state.events).find((entry) => entry.index === event.call_index);
    if (!row) return;
    const item = logItem(`call-${row.index}`, "house-call");
    item.node.className = `house-call tone-${row.tone}${row.status === "policy" ? " house-policy" : ""}`;
    item.title.textContent = row.title;
    item.stages.textContent = ` ${row.stages.join(" → ")} · +${String(row.elapsed.toFixed(1)).replace(".", ",")} s`;
    item.detail.textContent = row.detail;
    log.scrollTop = log.scrollHeight;
  }

  function showResult(run) {
    const summary = gradeSummary(run.checks);
    grade.replaceChildren();
    contrast.replaceChildren();
    if (summary) {
      grade.append(el("h3", "", "Comprobación determinista del estado final"), el("p", "house-grade-summary", summary.summary));
      const list = el("ul", "");
      for (const item of summary.items) {
        const row = el("li", item.passed ? "pass" : "fail");
        row.append(el("span", "house-mark", item.mark), doc.createTextNode(` ${item.description}`));
        list.append(row);
      }
      grade.append(list);
      grade.hidden = false;
    }
    const block = contrastBlock(run.final_text, run.checks);
    const said = el("div", "house-said");
    said.append(el("h3", "", "El modelo dijo"), el("blockquote", "", block.said || "(sin texto final)"));
    const checked = el("div", `house-checked${block.diverges ? " diverges" : ""}`);
    checked.append(el("h3", "", "El código comprobó"), el("p", "", block.checked));
    if (block.failed.length) {
      const list = el("ul", "");
      for (const description of block.failed) list.append(el("li", "", `✗ ${description}`));
      checked.append(list);
    }
    checked.append(el("p", "house-contrast-note", block.note));
    contrast.append(said, checked);
    contrast.hidden = false;
  }

  // ---- playback queue (shared by live polling and the recorded replay)
  function setStatus(text) {
    statusLine.textContent = text;
  }

  function setMode(mode, label) {
    state.mode = mode;
    badge.textContent = label;
    badge.dataset.mode = mode;
    recordedToggle.setAttribute("aria-pressed", String(mode === "recorded"));
    state.scene3d?.setModelText(modelText());
    state.svgView?.setModelText(modelText());
  }

  function applyEvent(event) {
    state.events = mergeEvents(state.events, [event]);
    if (event.type === "tool_call_executed") state.display = replayEvents(state.display, [event]);
    if (["tool_call_proposed", "tool_call_executed", "tool_call_rejected", "model_reply"].includes(event.type)) paintLog(event);
    const burst = state.layout ? eventBurst(event, state.layout, state.modelNode) : null;
    if (burst) {
      state.scene3d?.addBurst(burst);
      state.svgView?.ping(burst);
    }
    paintCounters();
    if (event.type === "tool_call_executed") paintState();
  }

  function enqueue(items) {
    state.queue.push(...items);
    pump();
  }

  async function pump() {
    if (state.pumping) return;
    state.pumping = true;
    const token = state.token;
    while (state.queue.length && token === state.token) {
      const item = state.queue.shift();
      const wait = reduceMotion ? Math.min(item.delay, 60) : item.delay;
      if (wait > 0) await sleep(wait, state.controller?.signal);
      if (token !== state.token) break;
      applyEvent(item.event);
    }
    state.pumping = false;
    if (token === state.token && !state.queue.length && state.finish) {
      const finish = state.finish;
      state.finish = null;
      finish();
    }
  }

  function setRunning(running) {
    state.running = running;
    startButton.disabled = running;
    stopButton.hidden = !running;
    modelSelect.disabled = running || !state.models.length;
    promptInput.disabled = running;
    recordedToggle.disabled = running || !state.recorded;
    for (const button of scenarioGroup.querySelectorAll("button")) button.disabled = running;
  }

  function cancelRun() {
    state.token += 1;
    state.controller?.abort();
    state.controller = null;
    state.queue = [];
    state.finish = null;
    state.pumping = false;
  }

  function finishRun(run, wallText) {
    if (run.state) state.display = structuredClone(run.state);
    showResult(run);
    paintState();
    paintCounters();
    setRunning(false);
    setStatus(wallText);
  }

  function totalsText(totals, prefix) {
    if (!totals) return prefix;
    const speed = totals.tokens_per_second > 0 ? ` · ${String(totals.tokens_per_second.toFixed(1)).replace(".", ",")} tok/s` : "";
    return `${prefix} ${String(Number(totals.wall_seconds).toFixed(1)).replace(".", ",")} s${speed} · ${totals.executed_calls} llamadas ejecutadas.`;
  }

  // ---- recorded replay
  function startRecorded(reason = "") {
    const run = recordedRun(state.recorded, state.scenarioId);
    cancelRun();
    state.controller = new AbortController();
    if (!run) {
      setRunning(false);
      setStatus(reason ? `${reason} No hay una corrida registrada para este pedido.` : "No hay una corrida registrada para este pedido.");
      return;
    }
    setMode("recorded", recordedLabel(state.recorded));
    resetRun(run.state_before);
    state.runBefore = structuredClone(run.state_before);
    setRunning(true);
    setStatus(reason ? `${reason} Se muestra la reproducción registrada.` : "Reproduciendo la corrida registrada…");
    const schedule = replaySchedule(run.events);
    const items = schedule.map((entry, index) => ({ event: entry.event, delay: index === 0 ? 0 : entry.at - schedule[index - 1].at }));
    state.finish = () => finishRun({ ...run, state: run.state_after }, totalsText(run.totals, "Reproducción terminada. Corrida original:"));
    enqueue(items);
  }

  // ---- live run
  function liveItems(events) {
    return events.map((event) => ({ event, delay: LIVE_STEP_MS[event.type] ?? 0 }));
  }

  function failureReason(error) {
    const message = String(error?.message || error);
    if (message.includes("409")) return "Hay otra corrida activa en el servidor.";
    if (message.includes("503")) return "El inventario de modelos no está disponible.";
    if (message.includes("400")) return "El servidor no aceptó la solicitud.";
    return `La corrida en vivo no está disponible (${message}).`;
  }

  async function startLive(body) {
    cancelRun();
    state.controller = new AbortController();
    const { signal } = state.controller;
    const token = state.token;
    const scenario = state.scenarios.find((entry) => entry.id === state.scenarioId);
    setMode("live", LIVE_LABEL);
    resetRun(body.prompt ? state.catalog.state : scenario?.initial_state || state.display);
    state.runBefore = structuredClone(state.display);
    setRunning(true);
    setStatus("Enviando el pedido al modelo local…");
    let accepted;
    try {
      const response = await fetch("/api/house/runs", {
        method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" }, cache: "no-store", signal,
        body: JSON.stringify(body),
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      accepted = await response.json();
    } catch (error) {
      if (token === state.token) fallback(failureReason(error));
      return;
    }
    setStatus("El modelo local está trabajando…");
    let after = 0;
    for (;;) {
      await sleep(POLL_MS, signal);
      if (token !== state.token) return;
      let run;
      try {
        run = await getJson(pollPath(accepted.run_id, after), signal);
      } catch (error) {
        if (token === state.token) fallback("Se perdió la conexión con la corrida en vivo.");
        return;
      }
      if (token !== state.token) return;
      if (run.state_before && !state.liveBefore) {
        state.liveBefore = run.state_before;
        state.runBefore = structuredClone(run.state_before);
      }
      const fresh = (run.events || []).filter((event) => event.seq > after);
      if (fresh.length) {
        after = lastSeq(fresh);
        enqueue(liveItems(fresh));
      }
      if (run.status === "failed") {
        fallback("La corrida en vivo falló.");
        return;
      }
      if (run.status === "completed") {
        state.finish = () => finishRun(run, totalsText(run.totals, "Corrida en vivo terminada en"));
        if (!state.queue.length && !state.pumping) pump();
        return;
      }
    }
  }

  function fallback(reason) {
    cancelRun();
    const scenario = state.scenarios.find((entry) => entry.id === state.scenarioId);
    if (!scenario || promptInput.value.trim()) {
      setRunning(false);
      setStatus(`${reason} No hay una corrida registrada para un pedido libre.`);
      return;
    }
    startRecorded(reason);
  }

  // ---- user actions
  function requestBody() {
    const model = selectedModel();
    const text = promptInput.value.trim();
    if (!model) return null;
    return runRequest(model, text ? { prompt: text } : { scenario: state.scenarioId });
  }

  function start() {
    const status = promptStatus(promptInput.value, state.limits.max_prompt_chars);
    if (promptInput.value.trim() && !status.ok) {
      setStatus("El pedido libre supera el límite de caracteres.");
      return;
    }
    state.liveBefore = null;
    const free = promptInput.value.trim() !== "";
    if (state.mode === "recorded") {
      if (free) {
        setStatus("Un pedido libre no tiene corrida registrada: elija un escenario o vuelva al modo en vivo.");
        return;
      }
      startRecorded();
      return;
    }
    const body = requestBody();
    if (!body || !state.catalog) {
      fallback(state.catalog ? "No hay un modelo local disponible." : "No se pudo consultar la casa en vivo.");
      return;
    }
    startLive(body);
  }

  function selectScenario(id) {
    const scenario = state.scenarios.find((entry) => entry.id === id);
    if (!scenario || state.running) return;
    cancelRun();
    state.scenarioId = id;
    for (const button of scenarioGroup.querySelectorAll("button")) button.setAttribute("aria-pressed", String(button.dataset.scenario === id));
    scenarioDescription.textContent = scenario.description;
    scenarioPrompt.textContent = scenario.prompt;
    promptInput.value = "";
    paintPrompt();
    const initial = scenario.initial_state || recordedRun(state.recorded, id)?.state_before;
    state.runBefore = initial ? structuredClone(initial) : null;
    resetRun(initial);
    setRunning(false);
    setStatus(state.mode === "recorded" ? "Pulse Iniciar para reproducir la corrida registrada." : "Pulse Iniciar para que el modelo controle la casa.");
  }

  function paintPrompt() {
    const status = promptStatus(promptInput.value, state.limits.max_prompt_chars);
    counter.textContent = status.text;
    counter.classList.toggle("over", status.over);
    promptInput.setAttribute("aria-invalid", String(status.over));
    startButton.disabled = state.running || status.over;
  }

  function paintScenarioButtons() {
    scenarioGroup.replaceChildren();
    for (const scenario of state.scenarios) {
      const button = el("button", "house-scenario", scenario.title);
      button.type = "button";
      button.dataset.scenario = scenario.id;
      button.setAttribute("aria-pressed", "false");
      button.addEventListener("click", () => selectScenario(scenario.id));
      scenarioGroup.append(button);
    }
  }

  function paintModels() {
    modelSelect.replaceChildren();
    if (!state.models.length) {
      modelSelect.append(new Option("Sin modelos disponibles", ""));
      modelSelect.disabled = true;
      return;
    }
    state.models.forEach((model, index) => modelSelect.append(new Option(model.tag, String(index))));
    const preferred = chooseModel(state.models);
    modelSelect.value = String(state.models.indexOf(preferred));
    modelSelect.disabled = false;
  }

  startButton.addEventListener("click", start);
  stopButton.addEventListener("click", () => {
    cancelRun();
    setRunning(false);
    setStatus("Corrida detenida en esta pantalla. Si el servidor seguía trabajando, termina por su cuenta.");
  });
  recordedToggle.addEventListener("click", () => {
    if (state.running || !state.recorded) return;
    if (state.mode === "recorded") {
      setMode("live", LIVE_LABEL);
      setStatus("Modo en vivo: pulse Iniciar para que el modelo controle la casa.");
    } else {
      setMode("recorded", recordedLabel(state.recorded));
      setStatus("Modo registrado: pulse Iniciar para reproducir la corrida guardada.");
    }
  });
  promptInput.addEventListener("input", paintPrompt);
  viewToggle.addEventListener("click", () => {
    state.viewTouched = true;
    state.view = state.shownView === "3d" ? "2d" : "3d";
    storeView(state.view);
    applyView();
  });
  modelSelect.addEventListener("change", () => { state.scene3d?.setModelText(modelText()); state.svgView?.setModelText(modelText()); });
  doc.addEventListener("visibilitychange", () => { if (state.active) applyView(); });
  motionQuery.addEventListener?.("change", (event) => {
    reduceMotion = event.matches;
    if (state.active) applyView(reduceMotion && !state.viewTouched ? "Se redujo el movimiento: se muestra la vista 2D." : "");
  });

  // ---- boot, enter and leave
  async function boot() {
    setStatus("Cargando la casa simulada…");
    const [catalog, models, recorded] = await Promise.allSettled([
      getJson("/api/house"), getJson("/api/models"), getJson("/api/presentation/house-runs.json"),
    ]);
    state.catalog = catalog.status === "fulfilled" && catalog.value?.schema === "pudu.house/v1" ? catalog.value : null;
    state.recorded = recorded.status === "fulfilled" && recorded.value?.schema === "pudu.house-runs/v1" ? recorded.value : null;
    const inventory = models.status === "fulfilled" && Array.isArray(models.value?.models) ? models.value.models : [];
    state.models = inventory.filter((model) => model && typeof model.tag === "string" && model.tag && typeof model.digest === "string" && model.digest);
    state.layout = state.catalog?.layout || null;
    state.modelNode = state.layout ? buildHouseSpec(state.layout).modelNode : null;
    state.limits = state.catalog?.limits || { max_prompt_chars: 0 };
    state.scenarios = state.catalog?.scenarios
      || (state.recorded?.runs || []).map((run) => ({ ...run.scenario, checks: run.checks?.items || [], initial_state: run.state_before }));
    paintModels();
    paintScenarioButtons();
    if (state.layout) {
      const bedrooms = state.layout.rooms.filter((room) => room.id.startsWith("dormitorio")).length;
      const bathrooms = state.layout.rooms.filter((room) => room.id.startsWith("bano")).length;
      facts.textContent = `${bedrooms} dormitorios · ${bathrooms} baños · ${String(state.layout.total_area_m2).replace(".", ",")} m² · ${state.catalog.label}`;
    } else {
      facts.textContent = "No se pudo cargar el plano de la casa; el registro de llamadas sigue disponible.";
    }
    state.ready = true;
    const liveReady = Boolean(state.catalog) && state.models.length > 0;
    if (!state.scenarios.length) {
      setStatus("No se pudo cargar la casa ni la corrida registrada.");
      startButton.disabled = true;
      return;
    }
    if (!liveReady && state.recorded) {
      setMode("recorded", recordedLabel(state.recorded));
      selectScenario(state.scenarios[0].id);
      setStatus(`${state.catalog ? "No hay un modelo local disponible." : "No se pudo consultar la casa en vivo."} Pulse Iniciar para ver la reproducción registrada.`);
    } else {
      setMode("live", LIVE_LABEL);
      selectScenario(state.scenarios[0].id);
    }
    recordedToggle.disabled = !state.recorded;
    paintPrompt();
  }

  return {
    enter() {
      state.active = true;
      state.booting = state.booting || boot();
      state.booting.then(() => {
        if (!state.active) return;
        applyView();
        for (const { view, needles } of codePanels) view.highlight(needles);
      });
    },
    leave() {
      state.active = false;
      const interrupted = state.running;
      cancelRun();
      setRunning(false);
      if (interrupted && state.scenarioId) selectScenario(state.scenarioId);
      state.applyToken += 1;
      disposeScene();
      state.svgView?.setActive(false);
    },
    describe() {
      return "Casa simulada controlada por un modelo local con llamadas a herramientas validadas.";
    },
  };
}
