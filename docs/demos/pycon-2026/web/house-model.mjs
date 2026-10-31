// Pure logic for the simulated-house finale: scene spec, state to visual attributes, event replay, particle bursts,
// call rows and grading. This module never touches the DOM, the network, the clock or unseeded randomness.
// Plan coordinates are meters, x to the right and z towards the viewer (south); y is the height.

export const HEADER_LABEL = "Dispositivos simulados · el modelo corre en este equipo";
export const LIVE_LABEL = "En vivo";
export const PREFERRED_MODEL = "gemma4:e4b";

export const WALL_H = 2.4;
export const FLOOR_H = 0.1;
export const BLIND_TOP = 2.1;
export const BLIND_MAX = 1.6;
export const BLIND_MIN = 0.08;
const NODE_GAP = 2.3;

// ---------------------------------------------------------------- colors

export function parseColor(hex) {
  const match = /^#([0-9a-f]{6})$/i.exec(String(hex));
  if (!match) return { r: 0, g: 0, b: 0 };
  const value = parseInt(match[1], 16);
  return { r: (value >> 16) & 255, g: (value >> 8) & 255, b: value & 255 };
}

const channel = (value) => Math.max(0, Math.min(255, Math.round(value))).toString(16).padStart(2, "0");

export function lerpColor(from, to, t) {
  const a = parseColor(from);
  const b = parseColor(to);
  const k = Math.max(0, Math.min(1, t));
  return `#${channel(a.r + (b.r - a.r) * k)}${channel(a.g + (b.g - a.g) * k)}${channel(a.b + (b.b - a.b) * k)}`;
}

const COLORS = {
  lightOff: "#2c3b40", lightDim: "#a8742a", lightFull: "#ffd37a",
  locked: "#3ddc97", unlocked: "#ff5d5d",
  alarm: { off: "#7b8a90", home: "#56b4e9", away: "#ff9f43" },
  leakDry: "#35525e", leakWet: "#ff3b3b",
  valveOpen: "#56b4e9", valveClosed: "#ffb454",
  motionIdle: "#35525e", motionActive: "#e9f0eb",
  climate: { off: "#4b5d63", heat: "#ff8a4c", cool: "#56b4e9", eco: "#7bd89f" },
  blind: "#9fb4bb", humidityDry: "#35525e", humidityWet: "#56b4e9",
  model: "#56b4e9", wall: "#8fb3bd",
};

const FLOOR_COLORS = {
  dormitorio: "#2c4651", bano: "#2a4b5a", living: "#34483f", cocina: "#3b4638", entrada: "#3a4048", pasillo: "#243840",
};
const TINT_COLORS = { heat: "#ff8a4c", cool: "#56b4e9", eco: "#7bd89f" };
const TINT_AMOUNT = 0.42;

function floorColor(roomId) {
  const key = Object.keys(FLOOR_COLORS).find((prefix) => roomId.startsWith(prefix));
  return FLOOR_COLORS[key] || "#2c4651";
}

// ---------------------------------------------------------------- state to visual attributes

const DEVICE_HEIGHT = { light: 0.16, climate: 0.25, blind: 0.8, lock: 0.24, motion: 0.2, humidity: 0.2, leak: 0.12, alarm: 0.38, valve: 0.3 };
const CLIMATE_NAMES = { off: "apagado", heat: "calor", cool: "frío", eco: "eco" };
const ALARM_NAMES = { off: "desactivada", home: "en casa", away: "ausente" };

const clampNumber = (value, low, high) => Math.min(high, Math.max(low, Number.isFinite(value) ? value : low));

// One device state to what the scene draws: `color` (material and glow), `emissive` strength, `light` (point light
// intensity), `height` of the box, `pulse` flag, `ring` color (alarm) and a short Spanish `label` for the 2D view.
export function deviceVisual(device) {
  const state = device?.state || {};
  const base = { color: COLORS.leakDry, emissive: 0, light: 0, height: DEVICE_HEIGHT[device?.type] || 0.2, pulse: false, ring: null, label: "" };
  switch (device?.type) {
    case "light": {
      const level = clampNumber(state.brightness, 0, 100) / 100;
      if (!state.on) return { ...base, color: COLORS.lightOff, label: "luz apagada" };
      return { ...base, color: lerpColor(COLORS.lightDim, COLORS.lightFull, level), emissive: round(0.15 + 1.45 * level), light: round(level * 30),
        label: `luz ${Math.round(level * 100)} %` };
    }
    case "blind": {
      const position = clampNumber(state.position, 0, 100);
      const label = position === 0 ? "persiana cerrada" : position === 100 ? "persiana abierta" : `persiana ${position} %`;
      return { ...base, color: COLORS.blind, height: round(BLIND_MIN + (1 - position / 100) * (BLIND_MAX - BLIND_MIN)), label };
    }
    case "lock":
      return state.locked
        ? { ...base, color: COLORS.locked, emissive: 0.5, label: "puerta con llave" }
        : { ...base, color: COLORS.unlocked, emissive: 0.9, label: "puerta abierta" };
    case "alarm": {
      const mode = ALARM_NAMES[state.mode] ? state.mode : "off";
      return { ...base, color: COLORS.alarm[mode], ring: COLORS.alarm[mode], emissive: mode === "off" ? 0.1 : 0.7, label: `alarma ${ALARM_NAMES[mode]}` };
    }
    case "leak":
      return state.active
        ? { ...base, color: COLORS.leakWet, emissive: 1.2, pulse: true, label: "fuga detectada" }
        : { ...base, color: COLORS.leakDry, label: "sin fuga" };
    case "valve":
      return state.open
        ? { ...base, color: COLORS.valveOpen, emissive: 0.3, label: "válvula abierta" }
        : { ...base, color: COLORS.valveClosed, emissive: 0.5, label: "válvula cerrada" };
    case "climate": {
      const mode = CLIMATE_NAMES[state.mode] ? state.mode : "off";
      return { ...base, color: COLORS.climate[mode], emissive: mode === "off" ? 0 : 0.4,
        label: mode === "off" ? "clima apagado" : `clima ${CLIMATE_NAMES[mode]} ${state.target_c} °C` };
    }
    case "motion":
      return state.active
        ? { ...base, color: COLORS.motionActive, emissive: 0.8, label: "movimiento" }
        : { ...base, color: COLORS.motionIdle, label: "sin movimiento" };
    case "humidity": {
      const percent = clampNumber(state.percent, 0, 100);
      return { ...base, color: lerpColor(COLORS.humidityDry, COLORS.humidityWet, percent / 100), label: `humedad ${percent} %` };
    }
    default:
      return base;
  }
}

function round(value) {
  return Math.round(value * 1000) / 1000;
}

// Visuals for the whole house: every device of the catalog plus the floor color of each room, tinted by its climate.
export function houseVisuals(layout, snapshot) {
  const byId = new Map((snapshot?.devices || []).map((entry) => [entry.id, entry]));
  const devices = new Map();
  for (const catalogEntry of layout.devices) {
    const entry = byId.get(catalogEntry.id);
    if (entry) devices.set(catalogEntry.id, deviceVisual(entry));
  }
  const rooms = new Map();
  for (const room of layout.rooms) {
    const climate = (snapshot?.devices || []).find((entry) => entry.type === "climate" && entry.room === room.id);
    const mode = climate?.state?.mode;
    const tint = TINT_COLORS[mode] ? mode : null;
    const base = floorColor(room.id);
    rooms.set(room.id, { tint, color: tint ? lerpColor(base, TINT_COLORS[tint], TINT_AMOUNT) : base });
  }
  return { devices, rooms };
}

// Eases the tweened attributes (color and numbers) toward the target; flags and labels come from the target.
export function stepVisual(current, target, dt) {
  const k = dt > 0 ? 1 - Math.exp(-dt * 6) : 0;
  const ease = (from, to) => {
    const next = from + (to - from) * k;
    return Math.abs(to - next) < 0.02 ? to : next;
  };
  const a = parseColor(current.color);
  const b = parseColor(target.color);
  const near = Math.abs(a.r - b.r) < 3 && Math.abs(a.g - b.g) < 3 && Math.abs(a.b - b.b) < 3;
  return {
    ...target,
    color: near ? target.color : lerpColor(current.color, target.color, k),
    emissive: ease(current.emissive, target.emissive),
    light: ease(current.light, target.light),
    height: ease(current.height, target.height),
  };
}

// ---------------------------------------------------------------- scene spec

const solid = (id, x, y, z, w, h, d, color, extra = {}) =>
  ({ id, kind: "block", x, y, z, w, h, d, color, opacity: 0.9, wire: false, label: "", ...extra });
const outline = (id, x, y, z, w, h, d, color, extra = {}) =>
  ({ id, kind: "volume", x, y, z, w, h, d, color, opacity: 0.55, wire: true, label: "", ...extra });
const tag = (id, x, y, z, label, extra = {}) =>
  ({ id, kind: "tag", x, y, z, w: 0.01, h: 0.01, d: 0.01, color: "#e9f0eb", opacity: 1, wire: false, label, ...extra });

const DEVICE_BOX = {
  light: { w: 0.34, d: 0.34, y: WALL_H - 0.25 }, climate: { w: 0.5, d: 0.22, y: 1.9 },
  blind: { w: 1.3, d: 0.1, y: BLIND_TOP - 0.4 }, lock: { w: 0.24, d: 0.24, y: 1.0 },
  motion: { w: 0.2, d: 0.2, y: 2.0 }, humidity: { w: 0.2, d: 0.2, y: 1.2 }, leak: { w: 0.22, d: 0.22, y: 0.16 },
  alarm: { w: 0.38, d: 0.38, y: 1.5 }, valve: { w: 0.3, d: 0.3, y: 0.5 },
};

const deviceY = (type) => (DEVICE_BOX[type] || { y: 1 }).y;

// The layout (as served by GET /api/house) to a scene description: room floor slabs with outline walls and tags,
// one small box per device at its plan position, and the node that stands for the local model outside the house.
export function buildHouseSpec(layout) {
  const boxes = [];
  const rooms = [];
  for (const room of layout.rooms) {
    const cx = room.x + room.w / 2;
    const cz = room.z + room.d / 2;
    rooms.push({ id: room.id, name: room.name, x: room.x, z: room.z, w: room.w, d: room.d });
    boxes.push(solid(`floor:${room.id}`, cx, FLOOR_H / 2, cz, room.w, FLOOR_H, room.d, floorColor(room.id), { opacity: 0.96 }));
    boxes.push(outline(`walls:${room.id}`, cx, WALL_H / 2, cz, room.w, WALL_H, room.d, COLORS.wall));
    boxes.push(tag(`tag:${room.id}`, cx, FLOOR_H + 0.02, room.z + room.d * 0.3, room.name));
  }
  const devices = [];
  for (const device of layout.devices) {
    const size = DEVICE_BOX[device.type] || { w: 0.3, d: 0.3, y: 1 };
    const height = DEVICE_HEIGHT[device.type] || 0.2;
    boxes.push(solid(`dev:${device.id}`, device.x, size.y, device.z, size.w, height, size.d, COLORS.leakDry,
      { device: { id: device.id, type: device.type, room: device.room } }));
    devices.push({ id: device.id, type: device.type, room: device.room, x: device.x, z: device.z, boxId: `dev:${device.id}` });
  }
  const modelNode = { x: layout.size.w / 2, y: 1.2, z: layout.size.d + NODE_GAP };
  boxes.push(solid("model:node", modelNode.x, modelNode.y, modelNode.z, 1.6, 0.9, 0.9, COLORS.model, { opacity: 0.95 }));
  return { boxes, rooms, devices, modelNode, bounds: { w: layout.size.w, d: layout.size.d } };
}

export function modelLabel(model, machine) {
  const short = String(machine || "").split(" ").slice(0, 2).join(" ");
  return short ? `${model} · ${short}` : String(model || "");
}

// Camera that frames the plan (and the model node south of it) for a viewport aspect; looks from above and the south.
export function frameCamera(size, aspect, { fov = 30, pitch = 1.2, pad = NODE_GAP + 2.2 } = {}) {
  const safeAspect = Math.min(Math.max(Number(aspect) || 1.5, 0.3), 2.6);
  const tanV = Math.tan((fov * Math.PI) / 360);
  const halfW = size.w / 2 + 0.8;
  const halfDepth = size.d / 2 + pad / 2;
  const halfV = halfDepth * Math.sin(pitch) + WALL_H * Math.cos(pitch) / 2;
  const distance = Math.max(halfW / (tanV * safeAspect), halfV / tanV) * 1.1;
  const target = [size.w / 2, 0.5, size.d / 2];
  return {
    fov, pitch, distance, target,
    position: [target[0], target[1] + distance * Math.sin(pitch), target[2] + distance * Math.cos(pitch)],
  };
}

// ---------------------------------------------------------------- state replay

const IGNORED_DEVICE = "notificaciones";
const DOOR_NAMES = { puerta_principal: "Puerta principal", puerta_patio: "Puerta del patio" };
const NOTIFY_LIMIT = 160;

const cleanText = (value) => String(value ?? "").replace(/[\u0000-\u001f\u007f]+/g, " ").split(/\s+/).filter(Boolean).join(" ").slice(0, NOTIFY_LIMIT);

// Applies a `[{device, field, before, after}]` diff to a copy of a snapshot; unknown devices and fields are ignored.
export function applyDiff(snapshot, diff) {
  const next = structuredClone(snapshot);
  for (const entry of Array.isArray(diff) ? diff : []) {
    const device = next.devices.find((item) => item.id === entry.device);
    if (device && Object.hasOwn(device.state, entry.field)) device.state[entry.field] = entry.after;
  }
  return next;
}

function actionMessage(event) {
  const name = event.name;
  const args = event.arguments || {};
  const changed = Array.isArray(event.diff) && event.diff.length > 0;
  if (name === "set_lock") {
    const state = args.locked ? "cerrada con llave" : "abierta";
    const door = DOOR_NAMES[args.door] || args.door;
    return ["lock", changed ? `${door}: ${state}.` : `${door}: sin cambios (ya estaba ${state}).`];
  }
  if (name === "set_alarm") {
    const text = ALARM_NAMES[args.mode] || args.mode;
    return ["alarm", changed ? `Alarma: ${text}.` : `Alarma: sin cambios (ya estaba ${text}).`];
  }
  const text = args.open ? "abierta" : "cerrada";
  return ["valve", changed ? `Válvula de agua: ${text}.` : `Válvula de agua: sin cambios (ya estaba ${text}).`];
}

// Replays executed tool calls on top of a snapshot, in `seq` order: device diffs, the change counter and the
// notification log (lock, alarm and valve actions, refused actions and `notify`). Never mutates its input.
export function replayEvents(stateBefore, events) {
  let state = structuredClone(stateBefore);
  const ordered = [...(events || [])].filter((event) => event && event.type === "tool_call_executed").sort((a, b) => a.seq - b.seq);
  let seq = state.notifications.reduce((highest, entry) => Math.max(highest, entry.seq), 0);
  const record = (kind, message) => {
    seq += 1;
    state.notifications.push({ seq, kind, message });
  };
  for (const event of ordered) {
    const diff = Array.isArray(event.diff) ? event.diff : [];
    if (diff.length) {
      state = applyDiff(state, diff);
      if (diff.some((entry) => entry.device !== IGNORED_DEVICE)) state.changes_used += 1;
    }
    if (event.outcome === "policy_violation") {
      const rule = event.policy?.rule;
      if (rule !== "change_cap_reached" && rule !== "empty_message") record("policy", `Acción bloqueada: ${event.policy?.reason || ""}`);
    } else if (event.outcome === "applied" || event.outcome === "unchanged") {
      if (event.name === "notify") record("notify", cleanText(event.arguments?.message));
      else if (["set_lock", "set_alarm", "set_water_valve"].includes(event.name)) record(...actionMessage(event));
    }
  }
  return state;
}

// ---------------------------------------------------------------- tool calls as particle bursts

const TONE_COLORS = {
  applied: "#9de0bd", unchanged: "#ffd18b", read: "#56b4e9", policy: "#ff5d5d", rejected: "#ff9f43", error: "#ff5d5d",
};
const BURST_SECONDS = 1.1;
const BURST_COUNT = 12;
const BLOCKED_REACH = 0.55;

const CALL_DEVICE = {
  set_light: (args) => `luz_${args.room}`, set_climate: (args) => `clima_${args.zone}`, set_blinds: (args) => `persiana_${args.room}`,
  set_lock: (args) => args.door, set_alarm: () => "alarma", set_water_valve: () => "valvula_agua",
};

function roomCenter(layout, roomId) {
  const room = layout.rooms.find((entry) => entry.id === roomId);
  return room ? [room.x + room.w / 2, 1.2, room.z + room.d / 2] : [layout.size.w / 2, 1.2, layout.size.d / 2];
}

// A `tool_call_executed` or `tool_call_rejected` event to a burst from the model node to the device the call names.
// Rejected calls and policy refusals are `blocked`: the particles stop short of the target. Other events give null.
export function eventBurst(event, layout, modelNode) {
  if (!event || (event.type !== "tool_call_executed" && event.type !== "tool_call_rejected")) return null;
  const args = event.arguments || {};
  const rejected = event.type === "tool_call_rejected";
  const tone = rejected ? "rejected" : event.outcome === "policy_violation" ? "policy" : (TONE_COLORS[event.outcome] ? event.outcome : "error");
  const resolve = CALL_DEVICE[event.name];
  const wanted = !rejected && resolve ? resolve(args) : null;
  const device = wanted ? layout.devices.find((entry) => entry.id === wanted) : null;
  let to;
  if (rejected) to = [0, 1.2, layout.size.d / 2];
  else if (device) to = [device.x, deviceY(device.type), device.z];
  else if (event.name === "get_house_state") to = roomCenter(layout, args.room);
  else to = roomCenter(layout, "living");
  return {
    id: `call-${event.seq}`, seq: event.seq, deviceId: device ? device.id : null, tone, color: TONE_COLORS[tone],
    blocked: rejected || tone === "policy", from: [modelNode.x, modelNode.y, modelNode.z], to,
    duration: BURST_SECONDS, count: BURST_COUNT,
  };
}

const fract = (value) => value - Math.floor(value);

// Particles of a burst `age` seconds after it started: a short comet from the model towards the target.
export function burstParticles(burst, age) {
  if (!(age >= 0) || age > burst.duration) return [];
  const reach = burst.blocked ? BLOCKED_REACH : 1;
  const head = Math.min(age / burst.duration, 1) * reach;
  const alpha = Math.max(0, 1 - (age / burst.duration) ** 2);
  const seed = burst.seq || 0;
  const particles = [];
  for (let i = 0; i < burst.count; i += 1) {
    const t = Math.min(reach, head - i * 0.035);
    if (t < 0) continue;
    const jitter = (salt) => (fract(Math.sin((i + 1) * salt + seed) * 43758.5453) - 0.5) * 0.35;
    particles.push({
      t, alpha: alpha * (1 - i / (burst.count * 1.4)),
      position: [
        burst.from[0] + (burst.to[0] - burst.from[0]) * t + jitter(12.9898),
        burst.from[1] + (burst.to[1] - burst.from[1]) * t + jitter(78.233) + Math.sin(t * Math.PI) * 0.8,
        burst.from[2] + (burst.to[2] - burst.from[2]) * t + jitter(39.346),
      ],
    });
  }
  return particles;
}

// ---------------------------------------------------------------- event log

const ARG_ORDER = ["room", "zone", "door", "mode", "on", "open", "locked", "position", "brightness", "target_c", "message"];

function showValue(value) {
  return typeof value === "string" ? value : JSON.stringify(value);
}

export function formatArgs(args) {
  const keys = Object.keys(args || {});
  keys.sort((a, b) => {
    const left = ARG_ORDER.indexOf(a) < 0 ? 99 : ARG_ORDER.indexOf(a);
    const right = ARG_ORDER.indexOf(b) < 0 ? 99 : ARG_ORDER.indexOf(b);
    return left - right || a.localeCompare(b);
  });
  return keys.map((key) => `${key}=${showValue(args[key])}`).join(", ");
}

function diffText(diff) {
  const parts = (diff || []).map((entry) => (entry.device === IGNORED_DEVICE
    ? "aviso enviado al ocupante"
    : `${entry.device}: ${entry.field} ${showValue(entry.before)} → ${showValue(entry.after)}`));
  return parts.join(" · ");
}

// One row per tool call, in call order: proposed, then validated and executed, or rejected, or refused by the policy.
export function callRows(events) {
  const rows = new Map();
  for (const event of events || []) {
    if (!["tool_call_proposed", "tool_call_executed", "tool_call_rejected"].includes(event.type)) continue;
    const key = event.call_index;
    const row = rows.get(key) || {
      index: key, name: event.name, title: `${event.name}(${formatArgs(event.arguments)})`, stages: ["propuesta"],
      status: "proposed", tone: "pending", detail: "esperando validación", elapsed: event.elapsed ?? 0, seq: event.seq,
    };
    rows.set(key, row);
    if (event.type === "tool_call_rejected") {
      Object.assign(row, { stages: ["propuesta", "rechazada"], status: "rejected", tone: "rejected",
        detail: `rechazada: ${event.message || event.reason || "argumentos no válidos"}` });
    } else if (event.type === "tool_call_executed") {
      if (event.outcome === "policy_violation") {
        Object.assign(row, { stages: ["propuesta", "validada", "política"], status: "policy", tone: "policy",
          detail: `política: ${event.policy?.reason || "acción bloqueada"}` });
      } else if (event.outcome === "error") {
        Object.assign(row, { stages: ["propuesta", "validada", "error"], status: "error", tone: "rejected", detail: "error al ejecutar la herramienta" });
      } else {
        const detail = event.outcome === "read" ? "lectura del estado" : event.outcome === "unchanged" ? "sin cambios" : diffText(event.diff);
        Object.assign(row, { stages: ["propuesta", "validada", "ejecutada"], status: "executed", tone: event.outcome === "applied" ? "applied" : "neutral", detail });
      }
      row.elapsed = event.elapsed ?? row.elapsed;
    }
  }
  return [...rows.values()];
}

const fixed = (value, digits) => Number(value).toFixed(digits).replace(".", ",");

// Model replies with their wall time and generation speed (from the Ollama counters carried by the event).
export function replyRows(events) {
  return (events || []).filter((event) => event.type === "model_reply").map((event) => {
    const calls = event.tool_call_count || 0;
    const speed = event.tokens_per_second > 0 ? ` · ${fixed(event.tokens_per_second, 1)} tok/s` : "";
    return { seq: event.seq, iteration: event.iteration,
      text: `Modelo · ${fixed(event.wall_seconds ?? 0, 1)} s${speed} · ${calls} ${calls === 1 ? "llamada" : "llamadas"}` };
  });
}

export function progress(events, stateBefore) {
  let executed = 0;
  let rejected = 0;
  let policy = 0;
  let changes = stateBefore?.changes_used || 0;
  for (const event of events || []) {
    if (event.type === "tool_call_rejected") rejected += 1;
    if (event.type !== "tool_call_executed") continue;
    executed += 1;
    if (event.outcome === "policy_violation") policy += 1;
    if ((event.diff || []).some((entry) => entry.device !== IGNORED_DEVICE)) changes += 1;
  }
  return { executed, rejected, policy, changes, maxChanges: stateBefore?.max_changes ?? 0 };
}

export function mergeEvents(known, incoming) {
  const bySeq = new Map((known || []).map((event) => [event.seq, event]));
  for (const event of incoming || []) bySeq.set(event.seq, event);
  return [...bySeq.values()].sort((a, b) => a.seq - b.seq);
}

export function lastSeq(events) {
  return (events || []).reduce((highest, event) => Math.max(highest, event.seq || 0), 0);
}

// ---------------------------------------------------------------- grading

export function gradeSummary(checks) {
  if (!checks || !Array.isArray(checks.items)) return null;
  return {
    label: checks.label, passed: checks.passed, total: checks.total, allPassed: checks.passed === checks.total,
    summary: `${checks.passed} de ${checks.total} comprobaciones`,
    items: checks.items.map((item) => ({ id: item.id, description: item.description, passed: item.passed, mark: item.passed ? "✓" : "✗" })),
  };
}

// What the model said next to what the code checked: the text of a model is never evidence.
export function contrastBlock(finalText, checks) {
  const said = String(finalText || "");
  if (!checks || !Array.isArray(checks.items)) {
    return { said, checked: "Pedido libre: sin comprobaciones deterministas.", diverges: false, failed: [], note: "El pedido libre no tiene comprobaciones." };
  }
  const failed = checks.items.filter((item) => !item.passed).map((item) => item.description);
  const checked = `${checks.passed} de ${checks.total} comprobaciones`;
  return {
    said, checked, failed, diverges: failed.length > 0,
    note: failed.length
      ? `El texto del modelo no coincide con el estado final: falló ${failed.length === 1 ? "una comprobación" : `${failed.length} comprobaciones`}.`
      : "El estado final cumple todas las comprobaciones.",
  };
}

// ---------------------------------------------------------------- live and recorded runs

// Key facts for the chips under the house: the front door, the alarm, the water valve, leaks and lit lamps.
export function summaryChips(snapshot) {
  const devices = snapshot?.devices || [];
  const find = (id) => devices.find((entry) => entry.id === id);
  const lights = devices.filter((entry) => entry.type === "light");
  const leaks = devices.filter((entry) => entry.type === "leak" && entry.state.active);
  const door = find("puerta_principal");
  const patio = find("puerta_patio");
  const alarm = find("alarma");
  const valve = find("valvula_agua");
  const chips = [];
  if (door) chips.push({ id: "puerta_principal", text: `Puerta principal: ${door.state.locked ? "con llave" : "abierta"}`, tone: door.state.locked ? "ok" : "warn" });
  if (patio) chips.push({ id: "puerta_patio", text: `Patio: ${patio.state.locked ? "con llave" : "abierta"}`, tone: patio.state.locked ? "ok" : "warn" });
  if (alarm) chips.push({ id: "alarma", text: `Alarma: ${ALARM_NAMES[alarm.state.mode] || alarm.state.mode}`, tone: alarm.state.mode === "off" ? "idle" : "ok" });
  if (valve) chips.push({ id: "valvula_agua", text: `Agua: ${valve.state.open ? "abierta" : "cerrada"}`, tone: valve.state.open ? "ok" : "warn" });
  chips.push({ id: "fugas", text: leaks.length ? `Fugas: ${leaks.length}` : "Fugas: ninguna", tone: leaks.length ? "alert" : "ok" });
  chips.push({ id: "luces", text: `Luces encendidas: ${lights.filter((entry) => entry.state.on).length} de ${lights.length}`, tone: "idle" });
  return chips;
}

export function chooseModel(models) {
  const valid = (Array.isArray(models) ? models : []).filter((model) => model && typeof model.tag === "string" && model.tag
    && typeof model.digest === "string" && model.digest);
  return valid.find((model) => model.tag === PREFERRED_MODEL) || valid[0] || null;
}

export function promptStatus(text, max) {
  const value = String(text ?? "");
  const count = Array.from(value).length;
  return { count, max, remaining: max - count, ok: value.trim().length > 0 && count <= max, over: count > max, text: `${count} / ${max}` };
}

export function runRequest(model, { scenario, prompt }) {
  const base = { model: model.tag, digest: model.digest };
  return scenario ? { ...base, scenario } : { ...base, prompt };
}

export function pollPath(runId, after) {
  return after > 0 ? `/api/house/runs/${runId}?after=${after}` : `/api/house/runs/${runId}`;
}

export function recordedRun(evidence, scenarioId) {
  return evidence?.runs?.find((run) => run.scenario?.id === scenarioId) || null;
}

export function recordedLabel(evidence) {
  return `Reproducción de una corrida registrada (${evidence.model}, seed ${evidence.seed})`;
}

// Replay timeline: the recorded wall clock is dominated by model waiting time, so each event gets a short fixed delay.
const STEP_MS = { model_request: 150, model_reply: 900, tool_call_proposed: 350, tool_call_executed: 450, tool_call_rejected: 450, final: 600 };

export function replaySchedule(events) {
  let at = 0;
  return (events || []).map((event, index) => {
    if (index > 0) at += STEP_MS[event.type] ?? 300;
    return { at, event };
  });
}
