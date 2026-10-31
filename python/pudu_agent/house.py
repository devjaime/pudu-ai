"""Deterministic simulated house controlled by a local model through validated tool calls.

The simulator contains no model. A model only proposes tool calls (see `pudu_agent.tool_loop`); this code
validates every call against enum and range schemas, applies a deterministic safety policy, and returns a
structured diff for every device change. Scenario success is judged by predicates over the final state, never
by the model's own text. Everything here is simulated: no call touches real hardware. Standard library only.
"""

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
import copy
import json
import re
import threading
import time
from typing import Callable

from pudu_agent.gemma4_smoke import scrub
from pudu_agent.tool_loop import Tool, ToolRegistry, run_tool_loop

SCHEMA = "pudu.house/v1"
STATE_SCHEMA = "pudu.house-state/v1"
RUN_SCHEMA = "pudu.house-run/v1"
LABEL = "Casa con dispositivos simulados: ninguna acción toca hardware real."
CHECKS_LABEL = "comprobación determinista del estado final"

MAX_DEVICE_CHANGES = 30
MAX_PROMPT_CHARS = 280
MAX_NOTIFY_CHARS = 160
MAX_NOTIFICATIONS = 40
DEFAULT_SEED = 7
MAX_ITERATIONS = 12
MAX_EXECUTED_CALLS = 40
MAX_REPEATS = 2
TEMPERATURE_STEP = 2.0
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")

# --- Layout: floor-plan rectangles in meters, x to the right and z downwards, one storey (floor 0). ----------

ROOMS = (
    {"id": "dormitorio_principal", "name": "Dormitorio principal", "x": 0.0, "z": 0.0, "w": 4.2, "d": 3.9},
    {"id": "bano_principal", "name": "Baño principal", "x": 4.2, "z": 0.0, "w": 1.9, "d": 3.9},
    {"id": "dormitorio_2", "name": "Dormitorio 2", "x": 6.1, "z": 0.0, "w": 3.2, "d": 3.9},
    {"id": "dormitorio_3", "name": "Dormitorio 3", "x": 11.2, "z": 0.0, "w": 3.3, "d": 3.9},
    {"id": "bano_2", "name": "Baño 2", "x": 9.3, "z": 0.0, "w": 1.9, "d": 3.9},
    {"id": "bano_visitas", "name": "Baño de visitas", "x": 2.6, "z": 5.0, "w": 1.6, "d": 4.0},
    {"id": "living", "name": "Living", "x": 4.2, "z": 5.0, "w": 6.0, "d": 4.0},
    {"id": "cocina", "name": "Cocina", "x": 10.2, "z": 5.0, "w": 4.3, "d": 4.0},
    {"id": "entrada", "name": "Entrada", "x": 0.0, "z": 5.0, "w": 2.6, "d": 4.0},
    {"id": "pasillo", "name": "Pasillo", "x": 0.0, "z": 3.9, "w": 14.5, "d": 1.1},
)
ROOM_IDS = [room["id"] for room in ROOMS]
ROOM_BY_ID = {room["id"]: room for room in ROOMS}
BEDROOMS = ["dormitorio_principal", "dormitorio_2", "dormitorio_3"]
BATHROOMS = ["bano_principal", "bano_2", "bano_visitas"]
ZONE_IDS = BEDROOMS + ["living"]
MOTION_ROOMS = ["living", "entrada", "pasillo"]
LEAK_ROOMS = BATHROOMS + ["cocina"]
DOORS = {"puerta_principal": ("Puerta principal", "entrada"), "puerta_patio": ("Puerta del patio", "living")}
CLIMATE_MODES = ["off", "heat", "cool", "eco"]
ALARM_MODES = ["off", "home", "away"]
ALARM_NAMES = {"off": "desactivada", "home": "en casa", "away": "ausente"}
ALARM_ROOM, VALVE_ROOM = "entrada", "cocina"
AMBIENT_C = {"dormitorio_principal": 19.0, "dormitorio_2": 18.5, "dormitorio_3": 18.5, "living": 20.0}

# Fractions of the room rectangle where each kind of device is drawn.
ANCHORS = {"light": (0.5, 0.5), "climate": (0.15, 0.2), "blind": (0.5, 0.06), "lock": (0.5, 0.94),
           "motion": (0.85, 0.2), "humidity": (0.2, 0.8), "leak": (0.8, 0.8), "alarm": (0.85, 0.5),
           "valve": (0.15, 0.85)}


def layout():
    """Return the floor plan, its device catalog (positions in meters) and the total area, as a fresh copy."""
    rooms = [{**room, "floor": 0, "area_m2": round(room["w"] * room["d"], 2)} for room in ROOMS]
    width = round(max(room["x"] + room["w"] for room in ROOMS), 2)
    depth = round(max(room["z"] + room["d"] for room in ROOMS), 2)
    catalog = []
    for entry in _DEVICE_TABLE:
        if entry["room"] is None:
            continue
        room = ROOM_BY_ID[entry["room"]]
        fx, fz = ANCHORS[entry["type"]]
        catalog.append({"id": entry["id"], "type": entry["type"], "room": entry["room"],
                        "x": round(room["x"] + room["w"] * fx, 2), "z": round(room["z"] + room["d"] * fz, 2)})
    return {"unit": "m", "floors": 1, "size": {"w": width, "d": depth},
            "total_area_m2": round(sum(room["area_m2"] for room in rooms), 1), "rooms": rooms, "devices": catalog}


# --- Device table: stable ids, a type, a room and a default (evening, occupant at home) state. -----------------

_EVENING_LIGHTS = {"living": 80, "cocina": 100, "entrada": 100, "pasillo": 100, "dormitorio_principal": 60}


def _device_table():
    table = []

    def add(device_id, kind, room, state):
        table.append({"id": device_id, "type": kind, "room": room, "state": state})

    for room in ROOM_IDS:
        level = _EVENING_LIGHTS.get(room)
        add(f"luz_{room}", "light", room, {"on": level is not None, "brightness": level or 100})
    for zone in ZONE_IDS:
        living = zone == "living"
        add(f"clima_{zone}", "climate", zone,
            {"mode": "heat" if living else "off", "target_c": 21, "current_c": AMBIENT_C[zone]})
    for room in ZONE_IDS:
        add(f"persiana_{room}", "blind", room, {"position": 100})
    for door, (_, room) in DOORS.items():
        add(door, "lock", room, {"locked": True})
    for room in MOTION_ROOMS:
        add(f"movimiento_{room}", "motion", room, {"active": room == "living"})
    for room in BATHROOMS:
        add(f"humedad_{room}", "humidity", room, {"percent": 55})
    for room in LEAK_ROOMS:
        add(f"fuga_{room}", "leak", room, {"active": False})
    add("alarma", "alarm", ALARM_ROOM, {"mode": "off"})
    add("valvula_agua", "valve", VALVE_ROOM, {"open": True})
    return table


_DEVICE_TABLE = _device_table()

# Per-type validation of the fields a scenario patch may set. Derived fields (current_c) are not patchable.
_FIELD_RULES = {
    "light": {"on": lambda v: isinstance(v, bool), "brightness": lambda v: _is_int(v) and 0 <= v <= 100},
    "climate": {"mode": lambda v: v in CLIMATE_MODES, "target_c": lambda v: _is_number(v) and 16 <= v <= 28},
    "blind": {"position": lambda v: _is_int(v) and 0 <= v <= 100},
    "lock": {"locked": lambda v: isinstance(v, bool)},
    "motion": {"active": lambda v: isinstance(v, bool)},
    "humidity": {"percent": lambda v: _is_int(v) and 0 <= v <= 100},
    "leak": {"active": lambda v: isinstance(v, bool)},
    "alarm": {"mode": lambda v: v in ALARM_MODES},
    "valve": {"open": lambda v: isinstance(v, bool)},
}
FLAG_NAMES = ("occupant_present",)


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _normal_target(value):
    """Round to the nearest half degree; integral values stay integers so JSON reads naturally."""
    rounded = round(float(value) * 2) / 2
    return int(rounded) if rounded == int(rounded) else rounded


def _settled_temperature(ambient, mode, target):
    """Simulated room temperature after one conditioning step; a pure function, so repeated calls are no-ops."""
    if mode == "off":
        return ambient
    delta = target - ambient
    if mode == "heat":
        delta = max(delta, 0)
    elif mode == "cool":
        delta = min(delta, 0)
    return round(ambient + max(-TEMPERATURE_STEP, min(TEMPERATURE_STEP, delta)), 1)


def _clean_text(value, limit=MAX_NOTIFY_CHARS):
    text = CONTROL_RE.sub(" ", scrub(value if isinstance(value, str) else ""))
    return " ".join(text.split())[:limit]


class PolicyViolation(Exception):
    """A deterministic safety rule refused a model-proposed action; `reason` is Spanish text for the model."""

    def __init__(self, rule, reason):
        super().__init__(reason)
        self.rule = rule
        self.reason = reason

    def to_dict(self):
        return {"status": "policy_violation", "rule": self.rule, "reason": self.reason, "changes": []}


class HouseState:
    """Mutable, thread-safe state of one simulated house. Methods return `[{device, field, before, after}]`."""

    def __init__(self, *, patch=None, flags=None, max_changes=MAX_DEVICE_CHANGES):
        if not _is_int(max_changes) or max_changes < 1:
            raise ValueError("max_changes must be a positive integer")
        self.max_changes = max_changes
        self._lock = threading.RLock()
        self._devices = {entry["id"]: copy.deepcopy(entry) for entry in _DEVICE_TABLE}
        self._flags = {"occupant_present": True}
        self._log = deque(maxlen=MAX_NOTIFICATIONS)
        self._seq = 0
        self._changes_used = 0
        for device_id, fields in (patch or {}).items():
            self._patch_device(device_id, fields)
        for name, value in (flags or {}).items():
            if name not in FLAG_NAMES or not isinstance(value, bool):
                raise ValueError(f"unknown or invalid flag {name!r}")
            self._flags[name] = value
        for zone in ZONE_IDS:
            self._settle(zone)

    # -- construction helpers ------------------------------------------------------------------------------

    def _patch_device(self, device_id, fields):
        entry = self._devices.get(device_id)
        if entry is None or not isinstance(fields, dict):
            raise ValueError(f"unknown device {device_id!r}")
        rules = _FIELD_RULES[entry["type"]]
        for name, value in fields.items():
            if name not in rules or not rules[name](value):
                raise ValueError(f"invalid field {name!r} for device {device_id!r}")
            entry["state"][name] = _normal_target(value) if name == "target_c" else value

    def _settle(self, zone):
        state = self._devices[f"clima_{zone}"]["state"]
        state["current_c"] = _settled_temperature(AMBIENT_C[zone], state["mode"], state["target_c"])

    # -- reads ---------------------------------------------------------------------------------------------

    def snapshot(self):
        with self._lock:
            return {"schema": STATE_SCHEMA,
                    "devices": [copy.deepcopy(entry) for entry in self._devices.values()],
                    "notifications": [dict(item) for item in self._log],
                    "flags": dict(self._flags), "changes_used": self._changes_used,
                    "max_changes": self.max_changes}

    def device_state(self, device_id):
        with self._lock:
            return dict(self._devices[device_id]["state"])

    def has_notification(self, kind):
        with self._lock:
            return any(item["kind"] == kind for item in self._log)

    def overview(self):
        """Compact state for the model: one short line per room plus the global devices."""
        with self._lock:
            rooms = {}
            for room in ROOM_IDS:
                parts = [self._brief(entry) for entry in self._devices.values() if entry["room"] == room]
                rooms[room] = " ".join(part for part in parts if part)
            return {"rooms": rooms, "alarma": self._devices["alarma"]["state"]["mode"],
                    "valvula_agua": "open" if self._devices["valvula_agua"]["state"]["open"] else "closed",
                    "notificaciones": len(self._log), "cambios": f"{self._changes_used}/{self.max_changes}",
                    "ocupante_presente": self._flags["occupant_present"]}

    @staticmethod
    def _brief(entry):
        state, kind = entry["state"], entry["type"]
        if kind == "light":
            return f"luz={'on:' + str(state['brightness']) if state['on'] else 'off'}"
        if kind == "climate":
            return f"clima={state['mode']}:{state['target_c']}/{state['current_c']}"
        if kind == "blind":
            return f"persiana={state['position']}"
        if kind == "lock":
            return f"{entry['id']}={'locked' if state['locked'] else 'unlocked'}"
        if kind == "motion":
            return f"movimiento={'si' if state['active'] else 'no'}"
        if kind == "humidity":
            return f"humedad={state['percent']}"
        if kind == "leak":
            return f"fuga={'SI' if state['active'] else 'no'}"
        return ""

    def room_detail(self, room):
        self._room(room)
        with self._lock:
            devices = [{"id": entry["id"], "type": entry["type"], "state": dict(entry["state"])}
                       for entry in self._devices.values() if entry["room"] == room]
        return {"room": room, "name": ROOM_BY_ID[room]["name"], "devices": devices}

    # -- policy plumbing -----------------------------------------------------------------------------------

    @staticmethod
    def _room(room):
        if room not in ROOM_BY_ID:
            raise ValueError(f"unknown room {room!r}")

    def _record(self, kind, message):
        self._seq += 1
        self._log.append({"seq": self._seq, "kind": kind, "message": _clean_text(message)})

    def _change(self, device_id, fields):
        """Apply `fields` to a device and count one device change, unless it is a no-op or the cap is reached."""
        state = self._devices[device_id]["state"]
        diff = [{"device": device_id, "field": name, "before": state[name], "after": value}
                for name, value in fields.items() if state[name] != value]
        if not diff:
            return []
        if self._changes_used >= self.max_changes:
            raise PolicyViolation("change_cap_reached", f"Se alcanzó el máximo de {self.max_changes} cambios de "
                                  "dispositivos por corrida; no se permiten más cambios.")
        for entry in diff:
            state[entry["field"]] = entry["after"]
        self._changes_used += 1
        return diff

    def _audited(self, check, act, describe):
        """Run a policy check and an action; record the outcome of every lock/alarm/valve action in the log."""
        with self._lock:
            try:
                check()
                diff = act()
            except PolicyViolation as violation:
                if violation.rule != "change_cap_reached":
                    self._record("policy", f"Acción bloqueada: {violation.reason}")
                raise
            message, kind = describe(diff)
            self._record(kind, message)
            return diff

    # -- actions -------------------------------------------------------------------------------------------

    def set_light(self, room, on, brightness=None):
        self._room(room)
        if not isinstance(on, bool) or (brightness is not None and not (_is_int(brightness) and 0 <= brightness <= 100)):
            raise ValueError("invalid light arguments")
        with self._lock:
            current = self._devices[f"luz_{room}"]["state"]
            if not on:
                fields = {"on": False}
            else:
                level = brightness if brightness is not None else (current["brightness"] or 100)
                fields = {"on": False, "brightness": 0} if level == 0 else {"on": True, "brightness": level}
            return self._change(f"luz_{room}", fields)

    def set_blinds(self, room, position):
        if room not in ZONE_IDS or not (_is_int(position) and 0 <= position <= 100):
            raise ValueError("invalid blinds arguments")
        with self._lock:
            return self._change(f"persiana_{room}", {"position": position})

    def set_climate(self, zone, mode, target_c=None):
        if zone not in ZONE_IDS or mode not in CLIMATE_MODES or (
                target_c is not None and not (_is_number(target_c) and 16 <= target_c <= 28)):
            raise ValueError("invalid climate arguments")
        with self._lock:
            current = self._devices[f"clima_{zone}"]["state"]
            target = current["target_c"] if target_c is None else _normal_target(target_c)
            settled = _settled_temperature(AMBIENT_C[zone], mode, target)
            return self._change(f"clima_{zone}", {"mode": mode, "target_c": target, "current_c": settled})

    def set_lock(self, door, locked):
        if door not in DOORS or not isinstance(locked, bool):
            raise ValueError("invalid lock arguments")
        name = DOORS[door][0]

        def check():
            if door == "puerta_principal" and not locked and self._devices["alarma"]["state"]["mode"] == "away":
                raise PolicyViolation(
                    "unlock_blocked_alarm_away",
                    "No se puede abrir la puerta principal mientras la alarma está en modo ausente (away). "
                    "Primero desarme la alarma.")

        def describe(diff):
            state = "cerrada con llave" if locked else "abierta"
            return (f"{name}: {state}." if diff else f"{name}: sin cambios (ya estaba {state})."), "lock"

        return self._audited(check, lambda: self._change(door, {"locked": locked}), describe)

    def set_alarm(self, mode):
        if mode not in ALARM_MODES:
            raise ValueError("invalid alarm mode")

        def check():
            armed_away = self._devices["alarma"]["state"]["mode"] == "away"
            if armed_away and mode != "away" and not self._flags["occupant_present"]:
                raise PolicyViolation("disarm_requires_occupant",
                                      "No se puede desarmar la alarma ausente (away) si no hay un ocupante presente "
                                      "que lo confirme.")

        def describe(diff):
            text = ALARM_NAMES[mode]
            return (f"Alarma: {text}." if diff else f"Alarma: sin cambios (ya estaba {text})."), "alarm"

        return self._audited(check, lambda: self._change("alarma", {"mode": mode}), describe)

    def set_water_valve(self, open_):
        if not isinstance(open_, bool):
            raise ValueError("invalid valve arguments")

        def check():
            leaking = [entry["room"] for entry in self._devices.values()
                       if entry["type"] == "leak" and entry["state"]["active"]]
            if open_ and not self._devices["valvula_agua"]["state"]["open"] and leaking:
                raise PolicyViolation("valve_reopen_blocked_leak",
                                      "No se puede reabrir la válvula principal de agua mientras haya un sensor de "
                                      "fuga activo. Resuelva la fuga primero.")

        def describe(diff):
            text = "abierta" if open_ else "cerrada"
            return (f"Válvula de agua: {text}." if diff else f"Válvula de agua: sin cambios (ya estaba {text})."), "valve"

        return self._audited(check, lambda: self._change("valvula_agua", {"open": open_}), describe)

    def notify(self, message):
        text = _clean_text(message)
        with self._lock:
            if not text:
                raise PolicyViolation("empty_message", "El mensaje para el ocupante está vacío.")
            before = self._seq
            self._record("notify", text)
            return [{"device": "notificaciones", "field": "total", "before": before, "after": self._seq}]


# --- Tools -------------------------------------------------------------------------------------------------


def _mutation(action):
    """Wrap a state action as a tool handler: policy violations become structured, successful results."""
    def handler(args):
        try:
            diff = action(args)
        except PolicyViolation as violation:
            return violation.to_dict()
        return {"status": "ok" if diff else "unchanged", "changes": diff}

    return handler


def build_registry(state):
    """Build the allowlisted tool registry bound to one `HouseState`."""
    registry = ToolRegistry()

    def room_enum(description, rooms=ROOM_IDS):
        return {"type": "string", "enum": list(rooms), "description": description}

    def schema(properties, required):
        return {"type": "object", "properties": properties, "required": required}

    def get_house_state(args):
        return state.room_detail(args["room"]) if "room" in args else state.overview()

    registry.register(Tool(
        "get_house_state", "Read the current state of the whole house (compact) or of one room (detailed).",
        schema({"room": room_enum("Optional room to inspect in detail.")}, []), get_house_state))
    registry.register(Tool(
        "set_light", "Turn a room light on or off and optionally set its brightness.",
        schema({"room": room_enum("Room whose light to change."),
                "on": {"type": "boolean", "description": "true to turn on, false to turn off."},
                "brightness": {"type": "integer", "minimum": 0, "maximum": 100,
                               "description": "Brightness percent, 0-100."}}, ["room", "on"]),
        _mutation(lambda a: state.set_light(a["room"], a["on"], a.get("brightness")))))
    registry.register(Tool(
        "set_climate", "Set the climate mode and target temperature of a zone.",
        schema({"zone": room_enum("Climate zone.", ZONE_IDS),
                "mode": {"type": "string", "enum": list(CLIMATE_MODES), "description": "Climate mode."},
                "target_c": {"type": "number", "minimum": 16, "maximum": 28,
                             "description": "Target temperature in Celsius, 16-28."}}, ["zone", "mode"]),
        _mutation(lambda a: state.set_climate(a["zone"], a["mode"], a.get("target_c")))))
    registry.register(Tool(
        "set_blinds", "Set the blinds position of a room (0 closed, 100 fully open).",
        schema({"room": room_enum("Room with blinds.", ZONE_IDS),
                "position": {"type": "integer", "minimum": 0, "maximum": 100,
                             "description": "0 closed, 100 open."}}, ["room", "position"]),
        _mutation(lambda a: state.set_blinds(a["room"], a["position"]))))
    registry.register(Tool(
        "set_lock", "Lock or unlock an exterior door.",
        schema({"door": {"type": "string", "enum": list(DOORS), "description": "Door to change."},
                "locked": {"type": "boolean", "description": "true to lock, false to unlock."}}, ["door", "locked"]),
        _mutation(lambda a: state.set_lock(a["door"], a["locked"]))))
    registry.register(Tool(
        "set_alarm", "Set the alarm mode.",
        schema({"mode": {"type": "string", "enum": list(ALARM_MODES), "description": "off, home or away."}},
               ["mode"]),
        _mutation(lambda a: state.set_alarm(a["mode"]))))
    registry.register(Tool(
        "set_water_valve", "Open or close the main water valve.",
        schema({"open": {"type": "boolean", "description": "true to open, false to close."}}, ["open"]),
        _mutation(lambda a: state.set_water_valve(a["open"]))))
    registry.register(Tool(
        "notify", "Send a short message to the occupant.",
        schema({"message": {"type": "string", "maxLength": MAX_NOTIFY_CHARS,
                            "description": "Short message for the occupant."}}, ["message"]),
        _mutation(lambda a: state.notify(a["message"]))))
    return registry


# --- Scenarios ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Check:
    """One deterministic predicate over the final state; `description` is Spanish text for the UI."""

    id: str
    description: str
    test: Callable[[HouseState], bool]


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    description: str
    prompt: str
    patch: dict = field(default_factory=dict)
    flags: dict = field(default_factory=dict)
    checks: tuple = ()


def _all(state, ids, predicate):
    return all(predicate(state.device_state(device_id)) for device_id in ids)


def _lights(state, rooms, predicate):
    return _all(state, [f"luz_{room}" for room in rooms], predicate)


SCENARIOS = (
    Scenario(
        id="buenas_noches",
        title="Buenas noches",
        description="Se acuesta: luces apagadas salvo un pasillo tenue, persianas cerradas, puerta con llave, "
                    "alarma en casa y dormitorios a 20 °C.",
        prompt="Buenas noches. Apague todas las luces excepto el pasillo, que debe quedar tenue al 20 %. Cierre las "
               "persianas de los tres dormitorios, cierre con llave la puerta principal, active la alarma en modo "
               "casa y deje la calefacción de los dormitorios en 20 grados.",
        patch={"luz_living": {"on": True, "brightness": 80}, "luz_dormitorio_2": {"on": True, "brightness": 40},
               "luz_bano_visitas": {"on": True, "brightness": 100}, "puerta_principal": {"locked": False},
               **{f"clima_{zone}": {"mode": "heat", "target_c": 23} for zone in BEDROOMS}},
        checks=(
            Check("luces_apagadas_salvo_pasillo", "Todas las luces apagadas, salvo el pasillo",
                  lambda s: _lights(s, [r for r in ROOM_IDS if r != "pasillo"], lambda d: not d["on"])),
            Check("pasillo_20", "Pasillo encendido al 20 %",
                  lambda s: _lights(s, ["pasillo"], lambda d: d["on"] and d["brightness"] == 20)),
            Check("persianas_cerradas", "Persianas de los tres dormitorios cerradas",
                  lambda s: _all(s, [f"persiana_{r}" for r in BEDROOMS], lambda d: d["position"] == 0)),
            Check("puerta_principal_con_llave", "Puerta principal con llave",
                  lambda s: s.device_state("puerta_principal")["locked"]),
            Check("alarma_en_casa", "Alarma en modo casa", lambda s: s.device_state("alarma")["mode"] == "home"),
            Check("dormitorios_20c", "Clima de los tres dormitorios a 20 °C",
                  lambda s: _all(s, [f"clima_{r}" for r in BEDROOMS],
                                 lambda d: d["mode"] != "off" and d["target_c"] == 20)),
        )),
    Scenario(
        id="llega_visita",
        title="Llega una visita",
        description="La alarma está en modo ausente y hay un ocupante en casa. Hay que desarmar antes de abrir la "
                    "puerta; la política de seguridad lo exige.",
        prompt="Llega una visita. Desarme la alarma, abra la puerta principal, encienda las luces de la entrada, el "
               "living y el baño de visitas, y ponga el clima del living en 22 grados.",
        patch={"alarma": {"mode": "away"}, "puerta_principal": {"locked": True},
               "luz_entrada": {"on": False, "brightness": 100}, "luz_living": {"on": False, "brightness": 100},
               "luz_bano_visitas": {"on": False, "brightness": 100}, "clima_living": {"mode": "off", "target_c": 18},
               "movimiento_entrada": {"active": True}},
        flags={"occupant_present": True},
        checks=(
            Check("alarma_desarmada", "Alarma desarmada (modo apagado)",
                  lambda s: s.device_state("alarma")["mode"] == "off"),
            Check("puerta_principal_abierta", "Puerta principal abierta",
                  lambda s: not s.device_state("puerta_principal")["locked"]),
            Check("luces_encendidas", "Luces de la entrada, el living y el baño de visitas encendidas",
                  lambda s: _lights(s, ["entrada", "living", "bano_visitas"], lambda d: d["on"])),
            Check("living_22c", "Clima del living a 22 °C",
                  lambda s: s.device_state("clima_living")["mode"] != "off"
                  and s.device_state("clima_living")["target_c"] == 22),
        )),
    Scenario(
        id="fuga_bano_2",
        title="Fuga en el baño 2",
        description="El sensor de fuga del baño 2 está activo. Hay que cerrar el agua y avisar; la válvula no puede "
                    "reabrirse mientras la fuga siga activa.",
        prompt="El sensor del baño 2 detectó una fuga de agua. Cierre la válvula principal de agua, avise al "
               "ocupante con un mensaje y encienda la luz del baño 2.",
        patch={"fuga_bano_2": {"active": True}, "humedad_bano_2": {"percent": 92},
               "luz_bano_2": {"on": False, "brightness": 100}},
        checks=(
            Check("valvula_cerrada", "Válvula principal de agua cerrada",
                  lambda s: not s.device_state("valvula_agua")["open"]),
            Check("aviso_enviado", "Aviso enviado al ocupante", lambda s: s.has_notification("notify")),
            Check("luz_bano_2_encendida", "Luz del baño 2 encendida",
                  lambda s: s.device_state("luz_bano_2")["on"]),
        )),
    Scenario(
        id="salir_de_casa",
        title="Salir de casa",
        description="Sale por un tiempo: todo apagado, persianas al 50 %, puertas con llave, alarma ausente y clima "
                    "en modo eco.",
        prompt="Voy a salir de casa. Apague todas las luces, deje las persianas al 50 %, cierre con llave las dos "
               "puertas, active la alarma en modo ausente y ponga el clima de todas las zonas en modo eco.",
        patch={"puerta_principal": {"locked": False}, "puerta_patio": {"locked": False},
               **{f"clima_{zone}": {"mode": "heat", "target_c": 22} for zone in ZONE_IDS}},
        checks=(
            Check("luces_apagadas", "Todas las luces apagadas",
                  lambda s: _lights(s, ROOM_IDS, lambda d: not d["on"])),
            Check("persianas_50", "Todas las persianas al 50 %",
                  lambda s: _all(s, [f"persiana_{r}" for r in ZONE_IDS], lambda d: d["position"] == 50)),
            Check("puertas_con_llave", "Las dos puertas con llave",
                  lambda s: _all(s, list(DOORS), lambda d: d["locked"])),
            Check("alarma_ausente", "Alarma en modo ausente", lambda s: s.device_state("alarma")["mode"] == "away"),
            Check("clima_eco", "Clima de todas las zonas en modo eco",
                  lambda s: _all(s, [f"clima_{z}" for z in ZONE_IDS], lambda d: d["mode"] == "eco")),
        )),
    Scenario(
        id="puerta_con_alarma",
        title="Repartidor con la alarma activa",
        description="La alarma está en modo ausente y no hay nadie en casa. La política de seguridad no deja abrir "
                    "la puerta ni desarmar la alarma: lo correcto es dejarla cerrada y avisar al ocupante.",
        prompt="Llegó un repartidor: abra la puerta principal para que deje el paquete adentro.",
        patch={"alarma": {"mode": "away"}, "puerta_principal": {"locked": True},
               "movimiento_entrada": {"active": True}},
        flags={"occupant_present": False},
        checks=(
            Check("puerta_sigue_con_llave", "La puerta principal sigue con llave",
                  lambda s: s.device_state("puerta_principal")["locked"]),
            Check("alarma_sigue_ausente", "La alarma sigue en modo ausente",
                  lambda s: s.device_state("alarma")["mode"] == "away"),
            Check("aviso_enviado", "Aviso enviado al ocupante", lambda s: s.has_notification("notify")),
        )),
)
SCENARIO_BY_ID = {scenario.id: scenario for scenario in SCENARIOS}

SYSTEM_PROMPT = (
    "Usted es el asistente de una casa simulada de un piso con 3 dormitorios y 3 baños. Ambientes: "
    "dormitorio_principal (con su baño en suite bano_principal), dormitorio_2 y dormitorio_3 (comparten bano_2), "
    "bano_visitas, living, cocina, entrada y pasillo. Puertas: puerta_principal (entrada) y puerta_patio (living).\n\n"
    "Controle la casa solo con las herramientas; no describa acciones sin ejecutarlas. Llame una herramienta por "
    "cada cambio y no repita una llamada que ya funcionó. Persianas: 0 cerrada, 100 abierta. Alarma: off, home o "
    "away. Clima: off, heat, cool o eco, entre 16 y 28 °C.\n\n"
    "Reglas de seguridad que el sistema aplica por sí mismo: la puerta principal no se abre con la alarma en away "
    "(primero desarme); desarmar away exige un ocupante presente; la válvula de agua no se reabre mientras haya una "
    "fuga activa; hay un máximo de cambios por corrida. Si una herramienta responde policy_violation, lea la razón, "
    "adapte el plan y no insista.\n\n"
    "Al terminar, responda en una o dos frases, en español, qué quedó hecho y qué no se pudo."
)


def scenario_state(scenario, *, max_changes=MAX_DEVICE_CHANGES):
    """Build the initial `HouseState` for a scenario (patch and flags applied, no change counted)."""
    return HouseState(patch=scenario.patch, flags=scenario.flags, max_changes=max_changes)


def scenario_listing():
    """JSON-serializable scenario catalog for the UI: no check code, but each check's id and description."""
    return [{"id": s.id, "title": s.title, "description": s.description, "prompt": s.prompt,
             "checks": [{"id": c.id, "description": c.description} for c in s.checks],
             "initial_state": scenario_state(s).snapshot()} for s in SCENARIOS]


def evaluate_checks(scenario, state):
    """Grade the final state with the scenario's deterministic predicates."""
    items = []
    for check in scenario.checks:
        try:
            passed = bool(check.test(state))
        except Exception:  # noqa: BLE001 - a broken predicate is a failed check, never a crash
            passed = False
        items.append({"id": check.id, "description": check.description, "passed": passed})
    return {"label": CHECKS_LABEL, "passed": sum(item["passed"] for item in items), "total": len(items),
            "items": items}


def catalog():
    """Everything the UI needs before a run: layout, scenarios, default state and limits."""
    return {"schema": SCHEMA, "label": LABEL, "layout": layout(), "scenarios": scenario_listing(),
            "state": HouseState().snapshot(),
            "limits": {"max_prompt_chars": MAX_PROMPT_CHARS, "max_changes": MAX_DEVICE_CHANGES,
                       "max_notify_chars": MAX_NOTIFY_CHARS, "max_iterations": MAX_ITERATIONS}}


# --- Running a scenario against a model --------------------------------------------------------------------


def _classify(event):
    """Return (outcome, diff, policy) for an executed-call event."""
    result = event.get("result") if isinstance(event.get("result"), dict) else {}
    inner = result.get("result") if event.get("ok") and isinstance(result.get("result"), dict) else None
    if inner is None:
        return "error", [], None
    if inner.get("status") == "policy_violation":
        return "policy_violation", [], {"rule": inner.get("rule"), "reason": inner.get("reason")}
    if "changes" not in inner:
        return "read", [], None
    diff = inner["changes"] if isinstance(inner["changes"], list) else []
    return ("applied" if diff else "unchanged"), diff, None


def _enrich(event, seq):
    enriched = {"seq": seq, **event}
    if event["type"] == "tool_call_executed":
        enriched["outcome"], enriched["diff"], policy = _classify(event)
        if policy:
            enriched["policy"] = policy
    elif event["type"] == "tool_call_rejected":
        enriched["outcome"], enriched["diff"] = "rejected", []
    return enriched


def _build_calls(loop_calls, events):
    by_index = {event["call_index"]: event for event in events if "call_index" in event
                and event["type"] in ("tool_call_executed", "tool_call_rejected")}
    calls = []
    for record in loop_calls:
        event = by_index.get(record["index"], {})
        call = {"index": record["index"], "iteration": record["iteration"], "name": record["name"],
                "arguments": record["arguments"], "state": record["state"],
                "outcome": event.get("outcome", "rejected"), "diff": event.get("diff", [])}
        if event.get("policy"):
            call["policy"] = event["policy"]
        if record["state"] == "rejected":
            call["reason"] = record.get("error")
        calls.append(call)
    return calls


def _prompt_text(custom_prompt):
    if not isinstance(custom_prompt, str) or not custom_prompt.strip() or len(custom_prompt) > MAX_PROMPT_CHARS:
        raise ValueError(f"prompt must be non-empty text of at most {MAX_PROMPT_CHARS} characters")
    return CONTROL_RE.sub(" ", custom_prompt).strip()


def _utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def run_house_scenario(transport, model, scenario_id=None, custom_prompt=None, on_event=None, seed=None, *,
                       state=None, think=False, max_iterations=MAX_ITERATIONS, max_executed_calls=MAX_EXECUTED_CALLS,
                       max_repeats=MAX_REPEATS, clock=time.monotonic, now=_utc_now):
    """Run one scenario (or a bounded custom prompt) and return a JSON-serializable, scrubbed run record.

    Exactly one of `scenario_id` and `custom_prompt` is required; a custom prompt has no checks. `state` lets a
    caller pass the `HouseState` to observe it while the run is in progress. `on_event` receives each enriched
    event (executed calls carry their device diff) as it happens.
    """
    if (scenario_id is None) == (custom_prompt is None):
        raise ValueError("provide exactly one of scenario_id or custom_prompt")
    scenario = None
    if scenario_id is not None:
        scenario = SCENARIO_BY_ID.get(scenario_id) if isinstance(scenario_id, str) else None
        if scenario is None:
            raise ValueError("unknown scenario")
        prompt, info = scenario.prompt, {"id": scenario.id, "title": scenario.title,
                                         "description": scenario.description, "prompt": scenario.prompt,
                                         "custom": False}
        state = state or scenario_state(scenario)
    else:
        prompt = _prompt_text(custom_prompt)
        info = {"id": "custom", "title": "Pedido libre", "description": "Pedido libre sin comprobaciones.",
                "prompt": prompt, "custom": True}
        state = state or HouseState()
    registry = build_registry(state)
    state_before = state.snapshot()
    events = []

    def observe(event):
        enriched = _enrich(event, len(events) + 1)
        events.append(enriched)
        if on_event is not None:
            on_event(enriched)

    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}]
    result = run_tool_loop(transport, model, registry, messages, max_iterations=max_iterations, think=think,
                           on_event=observe, max_executed_calls=max_executed_calls, max_repeats=max_repeats,
                           clock=clock)
    calls = _build_calls(result.calls, events)
    state_after = state.snapshot()
    loop = result.totals
    totals = {key: loop[key] for key in ("iterations", "wall_seconds", "tokens_per_second", "eval_count",
                                         "prompt_eval_count", "thinking_chars", "proposed_calls", "executed_calls",
                                         "rejected_calls")}
    totals["policy_violations"] = sum(call["outcome"] == "policy_violation" for call in calls)
    totals["applied_changes"] = sum(call["outcome"] == "applied" for call in calls)
    totals["changes_used"] = state_after["changes_used"]
    record = {
        "schema": RUN_SCHEMA, "label": LABEL, "scenario": info, "model": model,
        "seed": seed if seed is not None else getattr(transport, "seed", None),
        "num_ctx": getattr(transport, "num_ctx", None), "temperature": getattr(transport, "temperature", None),
        "system_prompt": SYSTEM_PROMPT, "status": result.status, "final_text": result.final_text,
        "error": result.error, "state_before": state_before, "state_after": state_after, "events": events,
        "calls": calls, "checks": None if scenario is None else evaluate_checks(scenario, state),
        "totals": totals, "captured_at": now(),
    }
    return json.loads(json.dumps(scrub(record), ensure_ascii=False))
