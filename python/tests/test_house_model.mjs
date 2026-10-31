import assert from "node:assert/strict";
import test from "node:test";
import { execFileSync } from "node:child_process";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

import * as house from "../../docs/demos/pycon-2026/web/house-model.mjs";

const ROOT = fileURLToPath(new URL("../../", import.meta.url));
const runs = JSON.parse(await readFile(new URL("../../docs/demos/pycon-2026/evidence/house-runs.json", import.meta.url), "utf8"));
// The catalog is produced by the Python simulator, so the layout the page draws is exactly the served one.
const catalog = JSON.parse(execFileSync("python3", ["-c", "import json; from pudu_agent import house; print(json.dumps(house.catalog()))"],
  { cwd: ROOT, env: { ...process.env, PYTHONPATH: "python" }, encoding: "utf8" }));
const { layout } = catalog;
const deviceMap = (snapshot) => Object.fromEntries(snapshot.devices.map((entry) => [entry.id, entry]));

test("the spec draws every room as a floor slab with outline walls and a tag, and every device as a small box", () => {
  const spec = house.buildHouseSpec(layout);
  const ids = new Set(spec.boxes.map((box) => box.id));
  assert.equal(ids.size, spec.boxes.length, "box ids are unique");
  for (const room of layout.rooms) {
    const floor = spec.boxes.find((box) => box.id === `floor:${room.id}`);
    const walls = spec.boxes.find((box) => box.id === `walls:${room.id}`);
    const label = spec.boxes.find((box) => box.id === `tag:${room.id}`);
    assert.equal(floor.kind, "block");
    assert.equal(walls.kind, "volume");
    assert.equal(walls.wire, true);
    assert.equal(label.kind, "tag");
    assert.equal(label.label, room.name);
    assert.equal(floor.x, room.x + room.w / 2);
    assert.equal(floor.z, room.z + room.d / 2);
    assert.equal(floor.w, room.w);
    assert.equal(floor.d, room.d);
    assert.ok(floor.h < 0.2, "floors are slabs");
    assert.ok(walls.h > 2);
  }
  for (const device of layout.devices) {
    const box = spec.boxes.find((entry) => entry.id === `dev:${device.id}`);
    assert.ok(box, device.id);
    assert.equal(box.x, device.x);
    assert.equal(box.z, device.z);
    assert.equal(box.device.type, device.type);
    assert.ok(box.w <= 1.5 && box.d <= 1.5 && box.h <= 1.5, `${device.id} stays small`);
  }
  assert.equal(spec.rooms.length, 10);
  assert.equal(spec.devices.length, layout.devices.length);
  assert.deepEqual(spec.bounds, { w: layout.size.w, d: layout.size.d });
});

test("the model node sits outside the house footprint and is labelled from the model and machine", () => {
  const spec = house.buildHouseSpec(layout);
  const node = spec.modelNode;
  assert.ok(node.x < 0 || node.x > layout.size.w || node.z < 0 || node.z > layout.size.d, "outside the plan");
  assert.equal(house.modelLabel("gemma4:e4b", "Mac mini M4 16 GB"), "gemma4:e4b · Mac mini");
  assert.equal(house.modelLabel("gemma4:e4b", ""), "gemma4:e4b");
  assert.ok(spec.boxes.some((box) => box.id === "model:node"));
});

test("the camera frames the plan on wide and narrow viewports", () => {
  const wide = house.frameCamera(layout.size, 1.6);
  const narrow = house.frameCamera(layout.size, 0.6);
  assert.ok(narrow.distance > wide.distance, "a narrow viewport needs more distance");
  for (const camera of [wide, narrow]) {
    assert.ok(Number.isFinite(camera.distance) && camera.distance > 0);
    assert.equal(camera.target[0], layout.size.w / 2);
    assert.equal(camera.target[2], layout.size.d / 2);
    assert.ok(camera.position[1] > 0 && camera.position[2] > camera.target[2], "looks from above and the south");
  }
});

test("lights glow warm with an intensity that follows the brightness", () => {
  const off = house.deviceVisual({ id: "luz_living", type: "light", state: { on: false, brightness: 80 } });
  const dim = house.deviceVisual({ id: "luz_living", type: "light", state: { on: true, brightness: 20 } });
  const full = house.deviceVisual({ id: "luz_living", type: "light", state: { on: true, brightness: 100 } });
  assert.equal(off.emissive, 0);
  assert.equal(off.light, 0);
  assert.ok(dim.emissive > 0 && dim.light > 0);
  assert.ok(full.emissive > dim.emissive);
  assert.ok(full.light > dim.light);
  const warm = house.parseColor(full.color);
  assert.ok(warm.r > warm.b, "warm light");
  assert.match(full.label, /100 ?%/);
  assert.match(off.label, /apagada/);
});

test("blinds change the slab height with the position", () => {
  const closed = house.deviceVisual({ id: "persiana_living", type: "blind", state: { position: 0 } });
  const half = house.deviceVisual({ id: "persiana_living", type: "blind", state: { position: 50 } });
  const open = house.deviceVisual({ id: "persiana_living", type: "blind", state: { position: 100 } });
  assert.ok(closed.height > half.height && half.height > open.height);
  assert.ok(open.height > 0, "an open blind keeps a visible rail");
  assert.ok(Math.abs(half.height - (closed.height + open.height) / 2) < 0.05);
  assert.match(closed.label, /cerrada/);
  assert.match(open.label, /abierta/);
  assert.match(half.label, /50 ?%/);
});

test("locks are green when locked and red when unlocked", () => {
  const locked = house.parseColor(house.deviceVisual({ id: "puerta_principal", type: "lock", state: { locked: true } }).color);
  const open = house.parseColor(house.deviceVisual({ id: "puerta_principal", type: "lock", state: { locked: false } }).color);
  assert.ok(locked.g > locked.r && locked.g > locked.b);
  assert.ok(open.r > open.g && open.r > open.b);
  assert.match(house.deviceVisual({ id: "puerta_principal", type: "lock", state: { locked: true } }).label, /con llave/);
  assert.match(house.deviceVisual({ id: "puerta_principal", type: "lock", state: { locked: false } }).label, /abierta/);
});

test("the alarm ring color follows the mode and the three modes differ", () => {
  const colors = ["off", "home", "away"].map((mode) => house.deviceVisual({ id: "alarma", type: "alarm", state: { mode } }));
  assert.equal(new Set(colors.map((entry) => entry.color)).size, 3);
  assert.deepEqual(colors.map((entry) => entry.label), ["alarma desactivada", "alarma en casa", "alarma ausente"]);
  assert.ok(colors.every((entry) => entry.ring));
});

test("an active leak pulses red and the valve differs between open and closed", () => {
  const dry = house.deviceVisual({ id: "fuga_bano_2", type: "leak", state: { active: false } });
  const wet = house.deviceVisual({ id: "fuga_bano_2", type: "leak", state: { active: true } });
  assert.equal(dry.pulse, false);
  assert.equal(wet.pulse, true);
  const red = house.parseColor(wet.color);
  assert.ok(red.r > 200 && red.g < 90);
  assert.match(wet.label, /fuga/i);
  const open = house.deviceVisual({ id: "valvula_agua", type: "valve", state: { open: true } });
  const closed = house.deviceVisual({ id: "valvula_agua", type: "valve", state: { open: false } });
  assert.notEqual(open.color, closed.color);
  assert.match(open.label, /abierta/);
  assert.match(closed.label, /cerrada/);
});

test("climate tints the room floor by mode and leaves it untinted when off", () => {
  const base = house.houseVisuals(layout, catalog.state);
  const living = base.rooms.get("living");
  assert.equal(living.tint, "heat", "the default living room heats");
  const cool = structuredClone(catalog.state);
  deviceMap(cool).clima_living.state.mode = "cool";
  const eco = structuredClone(catalog.state);
  deviceMap(eco).clima_living.state.mode = "eco";
  const off = structuredClone(catalog.state);
  deviceMap(off).clima_living.state.mode = "off";
  const floors = ["heat", "cool", "eco", "off"].map((mode, index) => house.houseVisuals(layout, [catalog.state, cool, eco, off][index]).rooms.get("living").color);
  assert.equal(new Set(floors).size, 4, "each mode has its own floor color");
  assert.equal(house.houseVisuals(layout, off).rooms.get("living").tint, null);
  assert.equal(base.rooms.get("cocina").tint, null, "rooms without climate are never tinted");
});

test("every device in the catalog gets a visual with a readable label", () => {
  const visuals = house.houseVisuals(layout, catalog.state);
  assert.equal(visuals.devices.size, layout.devices.length);
  for (const device of layout.devices) {
    const visual = visuals.devices.get(device.id);
    assert.ok(visual, device.id);
    assert.match(visual.color, /^#[0-9a-f]{6}$/);
    assert.ok(visual.label.length > 0, device.id);
    assert.ok(Number.isFinite(visual.height) && visual.height > 0);
  }
});

test("colors and numbers tween toward the target and settle exactly", () => {
  assert.equal(house.lerpColor("#000000", "#ffffff", 0.5), "#808080");
  assert.equal(house.lerpColor("#102030", "#102030", 0.7), "#102030");
  const from = { color: "#2c3b40", emissive: 0, light: 0, height: 0.5 };
  const to = { color: "#ffcf70", emissive: 1.6, light: 30, height: 0.2 };
  let current = from;
  let previousGap = Infinity;
  for (let frame = 0; frame < 40; frame += 1) {
    current = house.stepVisual(current, to, 1 / 30);
    const gap = Math.abs(current.emissive - to.emissive);
    assert.ok(gap <= previousGap);
    previousGap = gap;
  }
  assert.equal(current.color, to.color);
  assert.equal(current.emissive, to.emissive);
  assert.equal(current.light, to.light);
  assert.equal(current.height, to.height);
  const midway = house.stepVisual(from, to, 0.05);
  assert.notEqual(midway.color, from.color);
  assert.notEqual(midway.color, to.color);
  assert.deepEqual(house.stepVisual(to, to, 0.1), to);
});

test("replaying the recorded events reproduces the recorded final state for every run", () => {
  assert.equal(runs.runs.length, 5);
  for (const run of runs.runs) {
    const replayed = house.replayEvents(run.state_before, run.events);
    assert.deepEqual(replayed.devices, run.state_after.devices, run.scenario.id);
    assert.equal(replayed.changes_used, run.state_after.changes_used, run.scenario.id);
    assert.deepEqual(replayed.flags, run.state_after.flags);
    assert.equal(replayed.max_changes, run.state_after.max_changes);
    assert.deepEqual(replayed.notifications.map((entry) => [entry.seq, entry.kind]),
      run.state_after.notifications.map((entry) => [entry.seq, entry.kind]), run.scenario.id);
    for (const [index, entry] of run.state_after.notifications.entries()) {
      if (entry.kind === "notify") assert.equal(replayed.notifications[index].message, entry.message);
    }
  }
});

test("replay never mutates its input and applies a prefix of the events", () => {
  const run = runs.runs[0];
  const frozen = structuredClone(run.state_before);
  const prefix = house.replayEvents(run.state_before, run.events.slice(0, 6));
  assert.deepEqual(run.state_before, frozen);
  assert.notDeepEqual(prefix.devices, run.state_after.devices);
  assert.equal(house.replayEvents(run.state_before, []).changes_used, run.state_before.changes_used);
});

test("the recorded policy run keeps the door locked and shows the refusal", () => {
  const run = runs.runs.find((entry) => entry.scenario.id === "puerta_con_alarma");
  assert.ok(run, "the policy scenario is recorded");
  const replayed = deviceMap(house.replayEvents(run.state_before, run.events));
  assert.equal(replayed.puerta_principal.state.locked, true);
  assert.equal(replayed.alarma.state.mode, "away");
  const rows = house.callRows(run.events);
  assert.ok(rows.some((row) => row.status === "policy" && /política/i.test(row.detail)), "a policy row is highlighted");
});

test("a diff on a device the page does not know is ignored instead of crashing", () => {
  const run = runs.runs[1];
  const next = house.applyDiff(run.state_before, [{ device: "luz_garaje", field: "on", before: false, after: true }]);
  assert.deepEqual(next.devices, run.state_before.devices);
});

test("a tool call event becomes a particle burst from the model node to the right device", () => {
  const spec = house.buildHouseSpec(layout);
  const position = (id) => {
    const found = layout.devices.find((device) => device.id === id);
    return [found.x, found.z];
  };
  const checks = [
    [{ type: "tool_call_executed", name: "set_light", arguments: { room: "living", on: true }, outcome: "applied", seq: 3 }, "luz_living"],
    [{ type: "tool_call_executed", name: "set_climate", arguments: { zone: "dormitorio_2", mode: "heat" }, outcome: "applied", seq: 4 }, "clima_dormitorio_2"],
    [{ type: "tool_call_executed", name: "set_blinds", arguments: { room: "dormitorio_3", position: 0 }, outcome: "applied", seq: 5 }, "persiana_dormitorio_3"],
    [{ type: "tool_call_executed", name: "set_lock", arguments: { door: "puerta_patio", locked: true }, outcome: "applied", seq: 6 }, "puerta_patio"],
    [{ type: "tool_call_executed", name: "set_alarm", arguments: { mode: "away" }, outcome: "applied", seq: 7 }, "alarma"],
    [{ type: "tool_call_executed", name: "set_water_valve", arguments: { open: false }, outcome: "applied", seq: 8 }, "valvula_agua"],
  ];
  for (const [event, deviceId] of checks) {
    const burst = house.eventBurst(event, layout, spec.modelNode);
    assert.equal(burst.deviceId, deviceId);
    assert.equal(burst.id, `call-${event.seq}`);
    assert.deepEqual([burst.to[0], burst.to[2]], position(deviceId));
    assert.deepEqual(burst.from, [spec.modelNode.x, spec.modelNode.y, spec.modelNode.z]);
    assert.equal(burst.blocked, false);
  }
});

test("rejected calls, policy refusals, reads and notifications get their own particle behavior", () => {
  const spec = house.buildHouseSpec(layout);
  const policy = house.eventBurst({ type: "tool_call_executed", name: "set_lock", arguments: { door: "puerta_principal", locked: false },
    outcome: "policy_violation", seq: 9 }, layout, spec.modelNode);
  assert.equal(policy.deviceId, "puerta_principal");
  assert.equal(policy.blocked, true);
  assert.equal(policy.tone, "policy");
  const rejected = house.eventBurst({ type: "tool_call_rejected", name: "set_light", arguments: { room: "garaje" }, seq: 10 }, layout, spec.modelNode);
  assert.equal(rejected.blocked, true);
  assert.equal(rejected.tone, "rejected");
  assert.equal(rejected.deviceId, null);
  const read = house.eventBurst({ type: "tool_call_executed", name: "get_house_state", arguments: {}, outcome: "read", seq: 11 }, layout, spec.modelNode);
  assert.equal(read.tone, "read");
  assert.equal(read.deviceId, null);
  assert.ok(read.to[0] > 0 && read.to[0] < layout.size.w);
  const notice = house.eventBurst({ type: "tool_call_executed", name: "notify", arguments: { message: "hola" }, outcome: "applied", seq: 12 }, layout, spec.modelNode);
  assert.equal(notice.deviceId, null);
  assert.equal(notice.tone, "applied");
  assert.equal(house.eventBurst({ type: "model_reply", seq: 1 }, layout, spec.modelNode), null);
  assert.equal(house.eventBurst({ type: "tool_call_proposed", name: "set_light", seq: 2, arguments: { room: "living" } }, layout, spec.modelNode), null);
});

test("every executed device call in the recordings points at the device its diff changed", () => {
  const spec = house.buildHouseSpec(layout);
  let checked = 0;
  for (const run of runs.runs) {
    for (const event of run.events) {
      if (event.type !== "tool_call_executed") continue;
      const burst = house.eventBurst(event, layout, spec.modelNode);
      assert.ok(burst, `${run.scenario.id} #${event.seq}`);
      const device = event.diff.find((entry) => entry.device !== "notificaciones")?.device;
      if (device) {
        assert.equal(burst.deviceId, device);
        checked += 1;
      }
    }
  }
  assert.ok(checked > 30, `checked ${checked}`);
});

test("burst particles travel from the model to the device, stop early when blocked and vanish when done", () => {
  const spec = house.buildHouseSpec(layout);
  const burst = house.eventBurst({ type: "tool_call_executed", name: "set_light", arguments: { room: "living", on: true }, outcome: "applied", seq: 3 }, layout, spec.modelNode);
  assert.deepEqual(house.burstParticles(burst, -0.1), []);
  const early = house.burstParticles(burst, 0.2);
  assert.ok(early.length > 0);
  assert.deepEqual(house.burstParticles(burst, 0.2), early, "deterministic");
  assert.deepEqual(house.burstParticles(burst, burst.duration + 1), []);
  const reach = (particles) => Math.max(...particles.map((particle) => particle.t));
  const late = house.burstParticles(burst, burst.duration * 0.9);
  assert.ok(reach(late) > reach(early));
  const stopped = house.burstParticles({ ...burst, blocked: true }, burst.duration * 0.9);
  assert.ok(stopped.every((particle) => particle.t <= 0.6 + 1e-9));
  for (const particle of late) {
    assert.ok(particle.t >= 0 && particle.t <= 1);
    assert.equal(particle.position.length, 3);
  }
});

test("call rows show proposed, validated, executed, rejected and policy states in order", () => {
  const events = [
    { type: "model_request", seq: 1, elapsed: 0, iteration: 1 },
    { type: "model_reply", seq: 2, elapsed: 1.5, iteration: 1, wall_seconds: 1.5, tokens_per_second: 31.2, eval_count: 20, tool_call_count: 3 },
    { type: "tool_call_proposed", seq: 3, elapsed: 1.5, call_index: 1, name: "set_light", arguments: { room: "living", on: true } },
    { type: "tool_call_executed", seq: 4, elapsed: 1.5, call_index: 1, name: "set_light", arguments: { room: "living", on: true }, outcome: "applied",
      diff: [{ device: "luz_living", field: "on", before: false, after: true }] },
    { type: "tool_call_proposed", seq: 5, elapsed: 1.6, call_index: 2, name: "set_light", arguments: { room: "garaje", on: true } },
    { type: "tool_call_rejected", seq: 6, elapsed: 1.6, call_index: 2, name: "set_light", arguments: { room: "garaje", on: true }, reason: "invalid_enum", message: "room: valor no permitido" },
    { type: "tool_call_proposed", seq: 7, elapsed: 1.7, call_index: 3, name: "set_lock", arguments: { door: "puerta_principal", locked: false } },
    { type: "tool_call_executed", seq: 8, elapsed: 1.7, call_index: 3, name: "set_lock", arguments: { door: "puerta_principal", locked: false }, outcome: "policy_violation", diff: [],
      policy: { rule: "unlock_blocked_alarm_away", reason: "No se puede abrir la puerta principal mientras la alarma está en modo ausente (away)." } },
    { type: "tool_call_proposed", seq: 9, elapsed: 1.8, call_index: 4, name: "notify", arguments: { message: "Aviso" } },
  ];
  const rows = house.callRows(events);
  assert.equal(rows.length, 4);
  assert.deepEqual(rows.map((row) => row.status), ["executed", "rejected", "policy", "proposed"]);
  assert.deepEqual(rows[0].stages, ["propuesta", "validada", "ejecutada"]);
  assert.deepEqual(rows[1].stages, ["propuesta", "rechazada"]);
  assert.deepEqual(rows[2].stages, ["propuesta", "validada", "política"]);
  assert.deepEqual(rows[3].stages, ["propuesta"]);
  assert.match(rows[0].title, /set_light\(room=living, on=true\)/);
  assert.match(rows[0].detail, /luz_living: on false → true/);
  assert.match(rows[1].detail, /room: valor no permitido/);
  assert.match(rows[2].detail, /política: No se puede abrir la puerta principal/);
  assert.equal(rows[2].tone, "policy");
  assert.equal(rows[1].tone, "rejected");
  assert.equal(rows[0].elapsed, 1.5);
});

test("model replies expose timing and tokens per second and the changes counter follows applied changes", () => {
  const run = runs.runs[2];
  const replies = house.replyRows(run.events);
  assert.equal(replies.length, 4);
  assert.match(replies[0].text, /2,3 s/);
  assert.match(replies[0].text, /31,2 tok\/s/);
  const progress = house.progress(run.events, run.state_before);
  assert.equal(progress.executed, 3);
  assert.equal(progress.rejected, 0);
  assert.equal(progress.policy, 0);
  assert.equal(progress.changes, 2);
  assert.equal(progress.maxChanges, run.state_before.max_changes);
  assert.equal(house.progress(runs.runs.at(-1).events, runs.runs.at(-1).state_before).policy, 2);
});

test("grading lists each check with a mark and the model's text contrasts with the code's verdict", () => {
  const run = runs.runs[0];
  const grade = house.gradeSummary(run.checks);
  assert.equal(grade.label, "comprobación determinista del estado final");
  assert.equal(grade.passed, 5);
  assert.equal(grade.total, 6);
  assert.equal(grade.allPassed, false);
  assert.equal(grade.summary, "5 de 6 comprobaciones");
  assert.deepEqual(grade.items.map((item) => item.mark), ["✗", "✓", "✓", "✓", "✓", "✓"]);
  const contrast = house.contrastBlock(run.final_text, run.checks);
  assert.equal(contrast.said, run.final_text);
  assert.equal(contrast.diverges, true);
  assert.deepEqual(contrast.failed, ["Todas las luces apagadas, salvo el pasillo"]);
  assert.match(contrast.note, /no lo comprobó|no coincide|falló/i);
  const good = house.contrastBlock("Listo.", runs.runs[2].checks);
  assert.equal(good.diverges, false);
  assert.deepEqual(good.failed, []);
  assert.equal(house.gradeSummary(null), null);
  assert.equal(house.contrastBlock("hola", null).diverges, false);
});

test("the buenas_noches recording is the canonical gap between what the model said and what the code checked", () => {
  const run = runs.runs.find((entry) => entry.scenario.id === "buenas_noches");
  const replayed = deviceMap(house.replayEvents(run.state_before, run.events));
  assert.equal(replayed.luz_entrada.state.on, true, "the entrance light really stayed on");
  assert.match(run.final_text, /apagaron todas las luces/);
});

test("the replay schedule compresses model waiting time but keeps the event order", () => {
  const run = runs.runs[0];
  const schedule = house.replaySchedule(run.events);
  assert.equal(schedule.length, run.events.length);
  let previous = -1;
  for (const [index, entry] of schedule.entries()) {
    assert.equal(entry.event.seq, run.events[index].seq);
    assert.ok(entry.at >= previous);
    previous = entry.at;
  }
  assert.ok(schedule.at(-1).at < 25000, "the replay is much shorter than the 27 s wall clock plus delays");
  assert.ok(schedule.at(-1).at > 2000);
});

test("model choice prefers gemma4:e4b, then the first installed model, and ignores malformed entries", () => {
  const models = [{ tag: "gemma3:1b", digest: "sha256:a" }, { tag: "gemma4:e4b", digest: "sha256:b" }, { tag: "", digest: "x" }, { tag: "bad" }];
  assert.equal(house.chooseModel(models).tag, "gemma4:e4b");
  assert.equal(house.chooseModel([models[0]]).tag, "gemma3:1b");
  assert.equal(house.chooseModel([]), null);
  assert.equal(house.chooseModel(null), null);
});

test("the prompt counter enforces the 280 character limit given by the API", () => {
  assert.deepEqual(house.promptStatus("", catalog.limits.max_prompt_chars), { count: 0, max: 280, remaining: 280, ok: false, over: false, text: "0 / 280" });
  assert.equal(house.promptStatus("a".repeat(280), 280).ok, true);
  const over = house.promptStatus("a".repeat(281), 280);
  assert.equal(over.ok, false);
  assert.equal(over.over, true);
  assert.equal(house.promptStatus("   ", 280).ok, false, "blank text is not a prompt");
});

test("the recorded run labels come from the evidence and the request body matches the API contract", () => {
  assert.equal(house.recordedLabel(runs), "Reproducción de una corrida registrada (gemma4:e4b, seed 7)");
  assert.equal(house.LIVE_LABEL, "En vivo");
  assert.equal(house.HEADER_LABEL, "Dispositivos simulados · el modelo corre en este equipo");
  assert.deepEqual(house.runRequest({ tag: "gemma4:e4b", digest: "sha256:b" }, { scenario: "fuga_bano_2" }),
    { model: "gemma4:e4b", digest: "sha256:b", scenario: "fuga_bano_2" });
  assert.deepEqual(house.runRequest({ tag: "gemma4:e4b", digest: "sha256:b" }, { prompt: "Encienda la luz" }),
    { model: "gemma4:e4b", digest: "sha256:b", prompt: "Encienda la luz" });
  assert.equal(house.pollPath("a".repeat(32), 12), `/api/house/runs/${"a".repeat(32)}?after=12`);
  assert.equal(house.pollPath("a".repeat(32), 0), `/api/house/runs/${"a".repeat(32)}`);
  assert.equal(house.recordedRun(runs, "fuga_bano_2").scenario.id, "fuga_bano_2");
  assert.equal(house.recordedRun(runs, "nope"), null);
  assert.equal(house.recordedRun(null, "fuga_bano_2"), null);
});

test("events merge by sequence number without duplicates", () => {
  const first = [{ seq: 1 }, { seq: 2 }];
  assert.deepEqual(house.mergeEvents(first, [{ seq: 2 }, { seq: 3 }]).map((event) => event.seq), [1, 2, 3]);
  assert.deepEqual(house.mergeEvents([], []), []);
  assert.equal(house.lastSeq([{ seq: 4 }, { seq: 9 }]), 9);
  assert.equal(house.lastSeq([]), 0);
});

test("the chips under the house summarize the doors, the alarm, the water, leaks and lit lamps from the state", () => {
  const chips = Object.fromEntries(house.summaryChips(catalog.state).map((chip) => [chip.id, chip]));
  assert.equal(chips.puerta_principal.text, "Puerta principal: con llave");
  assert.equal(chips.alarma.text, "Alarma: desactivada");
  assert.equal(chips.valvula_agua.text, "Agua: abierta");
  assert.equal(chips.fugas.text, "Fugas: ninguna");
  const lit = catalog.state.devices.filter((entry) => entry.type === "light" && entry.state.on).length;
  assert.equal(chips.luces.text, `Luces encendidas: ${lit} de ${catalog.state.devices.filter((entry) => entry.type === "light").length}`);
  const run = runs.runs.find((entry) => entry.scenario.id === "fuga_bano_2");
  const before = Object.fromEntries(house.summaryChips(run.state_before).map((chip) => [chip.id, chip]));
  assert.equal(before.fugas.tone, "alert");
  assert.equal(before.fugas.text, "Fugas: 1");
  const after = Object.fromEntries(house.summaryChips(house.replayEvents(run.state_before, run.events)).map((chip) => [chip.id, chip]));
  assert.equal(after.valvula_agua.text, "Agua: cerrada");
  assert.deepEqual(house.summaryChips(null).map((chip) => chip.id), ["fugas", "luces"]);
});

test("the module is pure: it never touches the DOM, the network or innerHTML", async () => {
  const source = await readFile(new URL("../../docs/demos/pycon-2026/web/house-model.mjs", import.meta.url), "utf8");
  for (const forbidden of ["document.", "window.", "fetch(", "innerHTML", "eval(", "new Function", "Math.random", "Date.now"]) {
    assert.ok(!source.includes(forbidden), forbidden);
  }
  assert.doesNotMatch(source, /https?:\/\//);
});
