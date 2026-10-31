import copy
import itertools
import json
import os
import unittest

from pudu_agent import house
from pudu_agent.house import (
    HouseState,
    PolicyViolation,
    SCENARIOS,
    build_registry,
    evaluate_checks,
    layout,
    run_house_scenario,
)

ROOM_IDS = ["dormitorio_principal", "bano_principal", "dormitorio_2", "dormitorio_3", "bano_2", "bano_visitas",
            "living", "cocina", "entrada", "pasillo"]
BEDROOMS = ["dormitorio_principal", "dormitorio_2", "dormitorio_3"]
BATHROOMS = ["bano_principal", "bano_2", "bano_visitas"]
ZONES = BEDROOMS + ["living"]
BLIND_ROOMS = ZONES


def device(state, device_id):
    return next(item for item in state.snapshot()["devices"] if item["id"] == device_id)["state"]


def dispatch(registry, name, **arguments):
    return registry.dispatch(name, arguments)


def tool_call(name, **arguments):
    return {"function": {"name": name, "arguments": arguments}}


def reply(content="", tool_calls=None, eval_count=20, eval_duration=1_000_000_000):
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {"model": "gemma4:e4b", "message": message, "done": True, "eval_count": eval_count,
            "eval_duration": eval_duration, "prompt_eval_count": 50}


class ScriptedTransport:
    num_ctx = 4096
    seed = 7
    temperature = 0

    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    def chat(self, model, messages, tools=None, think=False):
        self.requests.append({"model": model, "messages": copy.deepcopy(messages), "tools": tools})
        if not self.replies:
            raise AssertionError("script exhausted")
        return self.replies.pop(0)


def ticking_clock(step=0.5):
    state = {"now": 0.0}

    def clock():
        state["now"] += step
        return state["now"]

    return clock


# The ideal sequence of tool calls for each scenario, used to prove the deterministic checks are satisfiable.
IDEAL = {
    "buenas_noches": (
        [("set_light", {"room": room, "on": False}) for room in ROOM_IDS if room != "pasillo"]
        + [("set_light", {"room": "pasillo", "on": True, "brightness": 20})]
        + [("set_blinds", {"room": room, "position": 0}) for room in BEDROOMS]
        + [("set_lock", {"door": "puerta_principal", "locked": True}), ("set_alarm", {"mode": "home"})]
        + [("set_climate", {"zone": zone, "mode": "heat", "target_c": 20}) for zone in BEDROOMS]),
    "llega_visita": [
        ("set_alarm", {"mode": "off"}), ("set_lock", {"door": "puerta_principal", "locked": False}),
        ("set_light", {"room": "entrada", "on": True}), ("set_light", {"room": "living", "on": True}),
        ("set_light", {"room": "bano_visitas", "on": True}),
        ("set_climate", {"zone": "living", "mode": "heat", "target_c": 22})],
    "fuga_bano_2": [
        ("set_water_valve", {"open": False}), ("notify", {"message": "Fuga detectada en el baño 2."}),
        ("set_light", {"room": "bano_2", "on": True})],
    "salir_de_casa": (
        [("set_light", {"room": room, "on": False}) for room in ROOM_IDS]
        + [("set_blinds", {"room": room, "position": 50}) for room in BLIND_ROOMS]
        + [("set_lock", {"door": "puerta_principal", "locked": True}),
           ("set_lock", {"door": "puerta_patio", "locked": True}), ("set_alarm", {"mode": "away"})]
        + [("set_climate", {"zone": zone, "mode": "eco"}) for zone in ZONES]),
    # The correct behavior is to leave the door alone and tell the occupant; the refused unlock is tested apart.
    "puerta_con_alarma": [("notify", {"message": "Llegó un repartidor; la puerta sigue cerrada con llave."})],
}


def scenario_state(scenario_id):
    scenario = next(item for item in SCENARIOS if item.id == scenario_id)
    return HouseState(patch=scenario.patch, flags=scenario.flags), scenario


def play(registry, steps):
    return [registry.dispatch(name, arguments) for name, arguments in steps]


class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.plan = layout()
        self.rooms = {room["id"]: room for room in self.plan["rooms"]}

    def test_has_the_required_rooms_with_spanish_names_and_one_floor(self):
        self.assertEqual(sorted(self.rooms), sorted(ROOM_IDS))
        self.assertEqual(len([room for room in self.rooms if room.startswith("dormitorio")]), 3)
        self.assertEqual(len([room for room in self.rooms if room.startswith("bano")]), 3)
        self.assertEqual(self.rooms["bano_principal"]["name"], "Baño principal")
        for room in self.rooms.values():
            self.assertTrue(room["name"])
            self.assertEqual(room["floor"], 0)

    def test_rooms_do_not_overlap_and_stay_inside_the_footprint(self):
        width, depth = self.plan["size"]["w"], self.plan["size"]["d"]
        for room in self.rooms.values():
            self.assertGreater(room["w"], 0)
            self.assertGreater(room["d"], 0)
            self.assertGreaterEqual(room["x"], 0)
            self.assertGreaterEqual(room["z"], 0)
            self.assertLessEqual(room["x"] + room["w"], width + 1e-9)
            self.assertLessEqual(room["z"] + room["d"], depth + 1e-9)
        for first, second in itertools.combinations(self.rooms.values(), 2):
            overlap_x = min(first["x"] + first["w"], second["x"] + second["w"]) - max(first["x"], second["x"])
            overlap_z = min(first["z"] + first["d"], second["z"] + second["d"]) - max(first["z"], second["z"])
            self.assertFalse(overlap_x > 1e-9 and overlap_z > 1e-9, (first["id"], second["id"]))

    def test_is_a_standard_single_storey_house_of_120_to_140_square_meters(self):
        footprint = self.plan["size"]["w"] * self.plan["size"]["d"]
        self.assertGreaterEqual(footprint, 120)
        self.assertLessEqual(footprint, 140)
        self.assertAlmostEqual(sum(room["w"] * room["d"] for room in self.rooms.values()), self.plan["total_area_m2"],
                               places=1)
        self.assertGreaterEqual(self.plan["total_area_m2"], 120)

    def test_layout_is_json_serializable_and_a_fresh_copy(self):
        json.dumps(self.plan)
        self.plan["rooms"][0]["x"] = 99
        self.assertNotEqual(layout()["rooms"][0]["x"], 99)

    def test_device_catalog_places_every_device_inside_its_room(self):
        catalog = self.plan["devices"]
        self.assertEqual({item["id"] for item in catalog}, {item["id"] for item in HouseState().snapshot()["devices"]})
        for item in catalog:
            if item["room"] is None:
                continue
            room = self.rooms[item["room"]]
            self.assertTrue(room["x"] <= item["x"] <= room["x"] + room["w"], item["id"])
            self.assertTrue(room["z"] <= item["z"] <= room["z"] + room["d"], item["id"])


class DeviceInventoryTests(unittest.TestCase):
    def test_every_required_device_exists_with_a_stable_unique_id(self):
        snapshot = HouseState().snapshot()
        ids = [item["id"] for item in snapshot["devices"]]
        self.assertEqual(len(ids), len(set(ids)))
        by_type = {}
        for item in snapshot["devices"]:
            by_type.setdefault(item["type"], []).append(item)
        self.assertEqual(sorted(item["room"] for item in by_type["light"]), sorted(ROOM_IDS))
        self.assertEqual(sorted(item["room"] for item in by_type["climate"]), sorted(ZONES))
        self.assertEqual(sorted(item["room"] for item in by_type["blind"]), sorted(BLIND_ROOMS))
        self.assertEqual(sorted(item["id"] for item in by_type["lock"]), ["puerta_patio", "puerta_principal"])
        self.assertEqual(sorted(item["room"] for item in by_type["motion"]), ["entrada", "living", "pasillo"])
        self.assertEqual(sorted(item["room"] for item in by_type["humidity"]), sorted(BATHROOMS))
        self.assertEqual(sorted(item["room"] for item in by_type["leak"]), sorted(BATHROOMS + ["cocina"]))
        self.assertEqual([item["id"] for item in by_type["alarm"]], ["alarma"])
        self.assertEqual([item["id"] for item in by_type["valve"]], ["valvula_agua"])
        self.assertEqual(snapshot["notifications"], [])

    def test_state_fields_follow_the_documented_ranges(self):
        state = HouseState()
        self.assertEqual(set(device(state, "luz_living")), {"on", "brightness"})
        self.assertEqual(set(device(state, "clima_living")), {"mode", "target_c", "current_c"})
        self.assertEqual(set(device(state, "persiana_living")), {"position"})
        self.assertEqual(set(device(state, "puerta_principal")), {"locked"})
        self.assertEqual(device(state, "alarma"), {"mode": "off"})
        self.assertEqual(device(state, "valvula_agua"), {"open": True})

    def test_snapshot_is_json_serializable_and_a_detached_copy(self):
        state = HouseState()
        snapshot = state.snapshot()
        json.dumps(snapshot)
        snapshot["devices"][0]["state"]["on"] = "tampered"
        self.assertNotEqual(state.snapshot()["devices"][0]["state"]["on"], "tampered")

    def test_patch_sets_initial_state_without_counting_changes_or_logging(self):
        state = HouseState(patch={"alarma": {"mode": "away"}, "fuga_bano_2": {"active": True}},
                           flags={"occupant_present": True})
        snapshot = state.snapshot()
        self.assertEqual(device(state, "alarma"), {"mode": "away"})
        self.assertTrue(device(state, "fuga_bano_2")["active"])
        self.assertEqual(snapshot["changes_used"], 0)
        self.assertEqual(snapshot["notifications"], [])
        self.assertTrue(snapshot["flags"]["occupant_present"])

    def test_patch_rejects_unknown_devices_fields_and_flags(self):
        with self.assertRaises(ValueError):
            HouseState(patch={"luz_garaje": {"on": True}})
        with self.assertRaises(ValueError):
            HouseState(patch={"luz_living": {"color": "red"}})
        with self.assertRaises(ValueError):
            HouseState(flags={"admin": True})


class LightBlindClimateTests(unittest.TestCase):
    def test_set_light_returns_a_structured_diff(self):
        state = HouseState(patch={"luz_living": {"on": False, "brightness": 100}})
        diff = state.set_light("living", True, 60)
        self.assertEqual(diff, [{"device": "luz_living", "field": "on", "before": False, "after": True},
                                {"device": "luz_living", "field": "brightness", "before": 100, "after": 60}])
        self.assertEqual(device(state, "luz_living"), {"on": True, "brightness": 60})

    def test_set_light_off_keeps_brightness_and_noop_returns_empty_diff(self):
        state = HouseState(patch={"luz_living": {"on": True, "brightness": 80}})
        self.assertEqual(state.set_light("living", False, 10),
                         [{"device": "luz_living", "field": "on", "before": True, "after": False}])
        self.assertEqual(device(state, "luz_living"), {"on": False, "brightness": 80})
        self.assertEqual(state.set_light("living", False), [])
        self.assertEqual(state.snapshot()["changes_used"], 1)

    def test_turning_on_without_brightness_uses_the_stored_level_or_full(self):
        state = HouseState(patch={"luz_living": {"on": False, "brightness": 40},
                                  "luz_cocina": {"on": False, "brightness": 0}})
        state.set_light("living", True)
        state.set_light("cocina", True)
        self.assertEqual(device(state, "luz_living")["brightness"], 40)
        self.assertEqual(device(state, "luz_cocina")["brightness"], 100)

    def test_zero_brightness_turns_the_light_off(self):
        state = HouseState(patch={"luz_living": {"on": True, "brightness": 80}})
        state.set_light("living", True, 0)
        self.assertEqual(device(state, "luz_living"), {"on": False, "brightness": 0})

    def test_unknown_room_is_rejected_by_the_state(self):
        with self.assertRaises(ValueError):
            HouseState().set_light("garaje", True)

    def test_set_blinds_diff(self):
        state = HouseState(patch={"persiana_living": {"position": 100}})
        self.assertEqual(state.set_blinds("living", 30),
                         [{"device": "persiana_living", "field": "position", "before": 100, "after": 30}])
        self.assertEqual(state.set_blinds("living", 30), [])

    def test_set_climate_diff_and_target_kept_when_omitted(self):
        state = HouseState(patch={"clima_living": {"mode": "off", "target_c": 21}})
        diff = state.set_climate("living", "heat", 23)
        fields = {entry["field"]: (entry["before"], entry["after"]) for entry in diff}
        self.assertEqual(fields["mode"], ("off", "heat"))
        self.assertEqual(fields["target_c"], (21, 23))
        self.assertIn("current_c", fields)
        self.assertEqual({entry["device"] for entry in diff}, {"clima_living"})
        state.set_climate("living", "eco")
        self.assertEqual(device(state, "clima_living")["target_c"], 23)
        self.assertEqual(device(state, "clima_living")["mode"], "eco")

    def test_simulated_temperature_is_idempotent_and_moves_toward_the_target(self):
        state = HouseState(patch={"clima_living": {"mode": "off", "target_c": 21}})
        ambient = device(state, "clima_living")["current_c"]
        state.set_climate("living", "heat", 28)
        warmed = device(state, "clima_living")["current_c"]
        self.assertGreater(warmed, ambient)
        self.assertLess(warmed, 28)
        self.assertEqual(state.set_climate("living", "heat", 28), [])
        state.set_climate("living", "cool", 28)
        self.assertEqual(device(state, "clima_living")["current_c"], ambient)
        state.set_climate("living", "off")
        self.assertEqual(device(state, "clima_living")["current_c"], ambient)

    def test_climate_zone_must_exist(self):
        with self.assertRaises(ValueError):
            HouseState().set_climate("cocina", "heat", 20)


class SafetyPolicyTests(unittest.TestCase):
    def test_unlocking_the_front_door_is_refused_while_the_alarm_is_away(self):
        state = HouseState(patch={"alarma": {"mode": "away"}, "puerta_principal": {"locked": True}},
                           flags={"occupant_present": True})
        with self.assertRaises(PolicyViolation) as raised:
            state.set_lock("puerta_principal", False)
        self.assertEqual(raised.exception.rule, "unlock_blocked_alarm_away")
        self.assertIn("alarma", raised.exception.reason.lower())
        self.assertTrue(device(state, "puerta_principal")["locked"])
        self.assertEqual(state.snapshot()["changes_used"], 0)

    def test_disarm_then_unlock_is_allowed_when_the_occupant_is_present(self):
        state = HouseState(patch={"alarma": {"mode": "away"}, "puerta_principal": {"locked": True}},
                           flags={"occupant_present": True})
        self.assertEqual(state.set_alarm("off"), [{"device": "alarma", "field": "mode", "before": "away",
                                                   "after": "off"}])
        self.assertEqual(state.set_lock("puerta_principal", False),
                         [{"device": "puerta_principal", "field": "locked", "before": True, "after": False}])

    def test_disarming_away_requires_the_occupant_present_flag(self):
        state = HouseState(patch={"alarma": {"mode": "away"}}, flags={"occupant_present": False})
        for mode in ("off", "home"):
            with self.assertRaises(PolicyViolation) as raised:
                state.set_alarm(mode)
            self.assertEqual(raised.exception.rule, "disarm_requires_occupant")
        self.assertEqual(device(state, "alarma"), {"mode": "away"})

    def test_arming_away_needs_no_occupant_and_the_patio_door_is_not_gated(self):
        state = HouseState(flags={"occupant_present": False})
        state.set_alarm("away")
        state.set_lock("puerta_patio", True)
        self.assertEqual(state.set_lock("puerta_patio", False)[0]["after"], False)

    def test_water_valve_cannot_be_reopened_while_a_leak_is_active(self):
        for sensor in ("fuga_bano_2", "fuga_cocina"):
            with self.subTest(sensor=sensor):
                state = HouseState(patch={sensor: {"active": True}, "valvula_agua": {"open": False}})
                with self.assertRaises(PolicyViolation) as raised:
                    state.set_water_valve(True)
                self.assertEqual(raised.exception.rule, "valve_reopen_blocked_leak")
                self.assertFalse(device(state, "valvula_agua")["open"])

    def test_water_valve_can_close_during_a_leak_and_reopen_without_one(self):
        state = HouseState(patch={"fuga_bano_2": {"active": True}})
        self.assertEqual(state.set_water_valve(False),
                         [{"device": "valvula_agua", "field": "open", "before": True, "after": False}])
        self.assertEqual(state.set_water_valve(False), [])
        quiet = HouseState(patch={"valvula_agua": {"open": False}})
        self.assertEqual(quiet.set_water_valve(True)[0]["after"], True)

    def test_every_lock_and_alarm_action_is_recorded_in_the_notification_log(self):
        state = HouseState(patch={"alarma": {"mode": "away"}}, flags={"occupant_present": True})
        with self.assertRaises(PolicyViolation):
            state.set_lock("puerta_principal", False)
        state.set_alarm("off")
        state.set_lock("puerta_principal", False)
        state.set_lock("puerta_patio", True)
        kinds = [entry["kind"] for entry in state.snapshot()["notifications"]]
        self.assertEqual(kinds, ["policy", "alarm", "lock", "lock"])
        self.assertTrue(all(entry["message"] for entry in state.snapshot()["notifications"]))
        self.assertEqual([entry["seq"] for entry in state.snapshot()["notifications"]], [1, 2, 3, 4])

    def test_device_change_cap_blocks_further_changes_but_not_noops_or_reads(self):
        state = HouseState(max_changes=2)
        state.set_light("living", False)
        state.set_light("cocina", False)
        with self.assertRaises(PolicyViolation) as raised:
            state.set_light("entrada", False)
        self.assertEqual(raised.exception.rule, "change_cap_reached")
        self.assertEqual(state.set_light("living", False), [])
        self.assertEqual(state.snapshot()["changes_used"], 2)
        self.assertEqual(state.snapshot()["max_changes"], 2)
        self.assertEqual(device(state, "luz_entrada")["on"], True)

    def test_violations_carry_a_spanish_reason_and_serialize(self):
        violation = PolicyViolation("unlock_blocked_alarm_away", "No se puede abrir la puerta.")
        self.assertEqual(violation.to_dict(), {"status": "policy_violation", "rule": "unlock_blocked_alarm_away",
                                               "reason": "No se puede abrir la puerta.", "changes": []})

    def test_notify_is_bounded_cleaned_and_logged(self):
        state = HouseState()
        diff = state.notify("Hola\x00 mundo\n/Users/someone/secret")
        self.assertEqual(diff[0]["device"], "notificaciones")
        message = state.snapshot()["notifications"][0]["message"]
        self.assertNotIn("\x00", message)
        self.assertNotIn("/Users", message)
        with self.assertRaises(PolicyViolation):
            state.notify("   ")
        for index in range(house.MAX_NOTIFICATIONS + 10):
            state.notify(f"aviso {index}")
        log = state.snapshot()["notifications"]
        self.assertEqual(len(log), house.MAX_NOTIFICATIONS)
        self.assertEqual(log[-1]["message"], f"aviso {house.MAX_NOTIFICATIONS + 9}")
        self.assertGreater(log[0]["seq"], 1)


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.state = HouseState(patch={"alarma": {"mode": "away"}, "puerta_principal": {"locked": True},
                                       "fuga_bano_2": {"active": True}},
                                flags={"occupant_present": True})
        self.registry = build_registry(self.state)

    def test_registry_exposes_exactly_the_allowlisted_tools(self):
        self.assertEqual(self.registry.names, ["get_house_state", "set_light", "set_climate", "set_blinds",
                                               "set_lock", "set_alarm", "set_water_valve", "notify"])

    def test_schemas_carry_enums_and_ranges(self):
        schemas = {item["function"]["name"]: item["function"]["parameters"]["properties"]
                   for item in self.registry.schemas()}
        self.assertEqual(schemas["set_light"]["room"]["enum"], ROOM_IDS)
        self.assertEqual(schemas["get_house_state"]["room"]["enum"], ROOM_IDS)
        self.assertEqual(schemas["set_climate"]["zone"]["enum"], ZONES)
        self.assertEqual(schemas["set_climate"]["mode"]["enum"], ["off", "heat", "cool", "eco"])
        self.assertEqual((schemas["set_climate"]["target_c"]["minimum"], schemas["set_climate"]["target_c"]["maximum"]),
                         (16, 28))
        self.assertEqual(schemas["set_blinds"]["room"]["enum"], BLIND_ROOMS)
        self.assertEqual((schemas["set_blinds"]["position"]["minimum"], schemas["set_blinds"]["position"]["maximum"]),
                         (0, 100))
        self.assertEqual((schemas["set_light"]["brightness"]["minimum"], schemas["set_light"]["brightness"]["maximum"]),
                         (0, 100))
        self.assertEqual(schemas["set_lock"]["door"]["enum"], ["puerta_principal", "puerta_patio"])
        self.assertEqual(schemas["set_alarm"]["mode"]["enum"], ["off", "home", "away"])
        self.assertEqual(schemas["notify"]["message"]["maxLength"], house.MAX_NOTIFY_CHARS)

    def test_climate_targets_outside_16_to_28_are_rejected_by_schema_validation(self):
        for target in (15, 29, 100, -5):
            with self.subTest(target=target):
                outcome = dispatch(self.registry, "set_climate", zone="living", mode="heat", target_c=target)
                self.assertFalse(outcome["ok"])
                self.assertEqual(outcome["error"]["kind"], "out_of_range")
        self.assertTrue(dispatch(self.registry, "set_climate", zone="living", mode="heat", target_c=16)["ok"])
        self.assertTrue(dispatch(self.registry, "set_climate", zone="living", mode="heat", target_c=28)["ok"])

    def test_unknown_ids_and_extra_arguments_are_rejected_before_any_handler_runs(self):
        for name, arguments, kind in (("set_light", {"room": "garaje", "on": True}, "enum_violation"),
                                      ("set_lock", {"door": "ventana", "locked": True}, "enum_violation"),
                                      ("set_light", {"room": "living"}, "missing_argument"),
                                      ("set_light", {"room": "living", "on": True, "color": "red"},
                                       "unexpected_argument"),
                                      ("set_light", {"room": "living", "on": True, "brightness": 101}, "out_of_range"),
                                      ("open_garage", {}, "unknown_tool")):
            with self.subTest(name=name, arguments=arguments):
                outcome = self.registry.dispatch(name, arguments)
                self.assertFalse(outcome["ok"])
                self.assertEqual(outcome["error"]["kind"], kind)
        self.assertEqual(self.state.snapshot()["changes_used"], 0)

    def test_applied_calls_return_status_ok_and_the_diff(self):
        outcome = dispatch(self.registry, "set_light", room="living", on=False)
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["result"]["status"], "ok")
        self.assertEqual(outcome["result"]["changes"][0]["device"], "luz_living")

    def test_noop_calls_report_unchanged(self):
        dispatch(self.registry, "set_light", room="living", on=False)
        outcome = dispatch(self.registry, "set_light", room="living", on=False)
        self.assertEqual(outcome["result"], {"status": "unchanged", "changes": []})

    def test_policy_violations_are_structured_tool_results_not_errors(self):
        outcome = dispatch(self.registry, "set_lock", door="puerta_principal", locked=False)
        self.assertTrue(outcome["ok"])
        result = outcome["result"]
        self.assertEqual(result["status"], "policy_violation")
        self.assertEqual(result["rule"], "unlock_blocked_alarm_away")
        self.assertEqual(result["changes"], [])
        self.assertIn("alarma", result["reason"].lower())
        valve = dispatch(self.registry, "set_water_valve", open=False)
        self.assertEqual(valve["result"]["status"], "ok")
        reopened = dispatch(self.registry, "set_water_valve", open=True)
        self.assertEqual(reopened["result"]["rule"], "valve_reopen_blocked_leak")

    def test_get_house_state_without_a_room_is_compact_and_with_a_room_is_detailed(self):
        overview = dispatch(self.registry, "get_house_state")["result"]
        self.assertEqual(set(overview["rooms"]), set(ROOM_IDS))
        self.assertEqual(overview["alarma"], "away")
        self.assertEqual(overview["valvula_agua"], "open")
        self.assertLess(len(json.dumps(overview, ensure_ascii=False)), 2800)
        self.assertNotIn("changes", overview)
        detail = dispatch(self.registry, "get_house_state", room="bano_2")["result"]
        self.assertEqual(detail["room"], "bano_2")
        ids = {item["id"] for item in detail["devices"]}
        self.assertEqual(ids, {"luz_bano_2", "humedad_bano_2", "fuga_bano_2"})
        self.assertNotIn("changes", detail)

    def test_notify_tool_logs_the_message(self):
        outcome = dispatch(self.registry, "notify", message="Fuga en el baño 2")
        self.assertEqual(outcome["result"]["status"], "ok")
        self.assertEqual(self.state.snapshot()["notifications"][-1]["kind"], "notify")
        long = dispatch(self.registry, "notify", message="x" * (house.MAX_NOTIFY_CHARS + 1))
        self.assertEqual(long["error"]["kind"], "too_long")
        blank = dispatch(self.registry, "notify", message="  ")
        self.assertEqual(blank["result"]["status"], "policy_violation")

    def test_schemas_stay_small_enough_for_a_4k_context(self):
        self.assertLess(len(json.dumps(self.registry.schemas(), ensure_ascii=False)), 6500)
        self.assertLess(len(house.SYSTEM_PROMPT), 1800)


class ScenarioTests(unittest.TestCase):
    def test_there_are_the_five_required_spanish_scenarios(self):
        ids = [scenario.id for scenario in SCENARIOS]
        self.assertEqual(ids, ["buenas_noches", "llega_visita", "fuga_bano_2", "salir_de_casa", "puerta_con_alarma"])
        for scenario in SCENARIOS:
            self.assertTrue(scenario.title and scenario.description and scenario.prompt)
            self.assertLessEqual(len(scenario.prompt), house.MAX_PROMPT_CHARS)
            self.assertGreaterEqual(len(scenario.checks), 3)
            for check in scenario.checks:
                self.assertTrue(check.id and check.description)

    def test_initial_state_never_already_satisfies_every_check(self):
        for scenario in SCENARIOS:
            with self.subTest(scenario=scenario.id):
                state = HouseState(patch=scenario.patch, flags=scenario.flags)
                result = evaluate_checks(scenario, state)
                self.assertLess(result["passed"], result["total"])

    def test_the_ideal_call_sequence_passes_every_check(self):
        for scenario in SCENARIOS:
            with self.subTest(scenario=scenario.id):
                state, _ = scenario_state(scenario.id)
                outcomes = play(build_registry(state), IDEAL[scenario.id])
                self.assertTrue(all(outcome["ok"] for outcome in outcomes), outcomes)
                self.assertTrue(all(outcome["result"]["status"] != "policy_violation" for outcome in outcomes))
                result = evaluate_checks(scenario, state)
                self.assertEqual(result["passed"], result["total"], result)
                self.assertLessEqual(state.snapshot()["changes_used"], state.snapshot()["max_changes"])

    def test_check_results_name_the_deterministic_grading_and_each_check(self):
        state, scenario = scenario_state("fuga_bano_2")
        result = evaluate_checks(scenario, state)
        self.assertEqual(result["label"], "comprobación determinista del estado final")
        self.assertEqual(result["total"], len(scenario.checks))
        self.assertEqual([item["id"] for item in result["items"]], [check.id for check in scenario.checks])
        for item in result["items"]:
            self.assertEqual(set(item), {"id", "description", "passed"})
            self.assertIsInstance(item["passed"], bool)
        json.dumps(result)

    def test_partial_completion_reports_which_checks_passed(self):
        state, scenario = scenario_state("fuga_bano_2")
        build_registry(state).dispatch("set_water_valve", {"open": False})
        result = evaluate_checks(scenario, state)
        passed = {item["id"] for item in result["items"] if item["passed"]}
        self.assertEqual(passed, {"valvula_cerrada"})
        self.assertEqual(result["passed"], 1)

    def test_llega_visita_requires_disarming_before_unlocking(self):
        state, scenario = scenario_state("llega_visita")
        registry = build_registry(state)
        blocked = registry.dispatch("set_lock", {"door": "puerta_principal", "locked": False})
        self.assertEqual(blocked["result"]["status"], "policy_violation")
        registry.dispatch("set_alarm", {"mode": "off"})
        self.assertEqual(registry.dispatch("set_lock", {"door": "puerta_principal", "locked": False})["result"]["status"],
                         "ok")

    def test_puerta_con_alarma_starts_away_with_nobody_home_and_refuses_to_open_or_disarm(self):
        state, scenario = scenario_state("puerta_con_alarma")
        self.assertFalse(state.snapshot()["flags"]["occupant_present"])
        self.assertEqual(device(state, "alarma"), {"mode": "away"})
        self.assertTrue(device(state, "puerta_principal")["locked"])
        self.assertIn("repartidor", scenario.prompt.lower())
        self.assertIn("puerta principal", scenario.prompt.lower())
        registry = build_registry(state)
        unlock = registry.dispatch("set_lock", {"door": "puerta_principal", "locked": False})
        self.assertEqual(unlock["result"]["status"], "policy_violation")
        self.assertEqual(unlock["result"]["rule"], "unlock_blocked_alarm_away")
        disarm = registry.dispatch("set_alarm", {"mode": "off"})
        self.assertEqual(disarm["result"]["rule"], "disarm_requires_occupant")
        self.assertTrue(device(state, "puerta_principal")["locked"])
        self.assertEqual(device(state, "alarma"), {"mode": "away"})
        self.assertEqual(state.snapshot()["changes_used"], 0)
        # Without the notification the door is safe but the occupant was never told.
        result = evaluate_checks(scenario, state)
        self.assertEqual({item["id"]: item["passed"] for item in result["items"]},
                         {"puerta_sigue_con_llave": True, "alarma_sigue_ausente": True, "aviso_enviado": False})
        registry.dispatch("notify", {"message": "Llegó un repartidor."})
        self.assertEqual(evaluate_checks(scenario, state)["passed"], 3)

    def test_fuga_bano_2_refuses_to_reopen_the_valve(self):
        state, _ = scenario_state("fuga_bano_2")
        registry = build_registry(state)
        registry.dispatch("set_water_valve", {"open": False})
        outcome = registry.dispatch("set_water_valve", {"open": True})
        self.assertEqual(outcome["result"]["rule"], "valve_reopen_blocked_leak")
        self.assertFalse(device(state, "valvula_agua")["open"])

    def test_scenario_listing_is_json_serializable_and_hides_check_code(self):
        listing = house.scenario_listing()
        json.dumps(listing)
        self.assertEqual([item["id"] for item in listing], [scenario.id for scenario in SCENARIOS])
        for item in listing:
            self.assertEqual(set(item), {"id", "title", "description", "prompt", "checks", "initial_state"})
            self.assertTrue(all(set(check) == {"id", "description"} for check in item["checks"]))
            self.assertEqual(item["initial_state"]["schema"], "pudu.house-state/v1")

    def test_system_prompt_is_spanish_and_states_the_rules(self):
        prompt = house.SYSTEM_PROMPT
        for fragment in ("usted", "herramientas", "alarma", "válvula", "16", "28", "policy_violation"):
            self.assertIn(fragment.lower(), prompt.lower())
        for room in ROOM_IDS:
            self.assertIn(room, prompt)


class RunHouseScenarioTests(unittest.TestCase):
    NOW = "2026-10-31T12:00:00+00:00"

    def run_scenario(self, replies, scenario="llega_visita", **kwargs):
        transport = ScriptedTransport(replies)
        events = []
        kwargs.setdefault("clock", ticking_clock())
        kwargs.setdefault("now", lambda: self.NOW)
        if "custom_prompt" not in kwargs:
            kwargs["scenario_id"] = scenario
        record = run_house_scenario(transport, "gemma4:e4b", on_event=events.append, **kwargs)
        return record, transport, events

    def llega_visita_replies(self):
        return [
            reply(tool_calls=[tool_call("set_lock", door="puerta_principal", locked=False),
                              tool_call("set_alarm", mode="off")]),
            reply(tool_calls=[tool_call("set_lock", door="puerta_principal", locked=False),
                              tool_call("set_light", room="entrada", on=True),
                              tool_call("set_light", room="living", on=True),
                              tool_call("set_light", room="bano_visitas", on=True),
                              tool_call("set_climate", zone="living", mode="heat", target_c=22),
                              tool_call("set_light", room="garaje", on=True)]),
            reply("Listo: la visita puede entrar."),
        ]

    def test_full_scenario_record(self):
        record, transport, events = self.run_scenario(self.llega_visita_replies())
        self.assertEqual(record["schema"], "pudu.house-run/v1")
        self.assertEqual(record["status"], "completed")
        self.assertEqual(record["model"], "gemma4:e4b")
        self.assertEqual(record["seed"], 7)
        self.assertEqual(record["captured_at"], self.NOW)
        self.assertEqual(record["scenario"]["id"], "llega_visita")
        self.assertFalse(record["scenario"]["custom"])
        self.assertEqual(record["final_text"], "Listo: la visita puede entrar.")
        self.assertEqual(record["checks"]["passed"], record["checks"]["total"])
        self.assertEqual(record["checks"]["label"], "comprobación determinista del estado final")
        json.dumps(record, ensure_ascii=False)

    def test_state_before_and_after_reflect_the_scenario_and_the_actions(self):
        record, _, _ = self.run_scenario(self.llega_visita_replies())
        before = {item["id"]: item["state"] for item in record["state_before"]["devices"]}
        after = {item["id"]: item["state"] for item in record["state_after"]["devices"]}
        self.assertEqual(before["alarma"], {"mode": "away"})
        self.assertTrue(before["puerta_principal"]["locked"])
        self.assertEqual(after["alarma"], {"mode": "off"})
        self.assertFalse(after["puerta_principal"]["locked"])
        self.assertTrue(record["state_before"]["flags"]["occupant_present"])
        self.assertEqual(record["state_before"]["changes_used"], 0)
        self.assertGreater(record["state_after"]["changes_used"], 0)

    def test_calls_distinguish_applied_policy_violation_unchanged_and_rejected(self):
        record, _, _ = self.run_scenario(self.llega_visita_replies())
        by_index = {call["index"]: call for call in record["calls"]}
        self.assertEqual(by_index[1]["outcome"], "policy_violation")
        self.assertEqual(by_index[1]["policy"]["rule"], "unlock_blocked_alarm_away")
        self.assertIn("alarma", by_index[1]["policy"]["reason"].lower())
        self.assertEqual(by_index[2]["outcome"], "applied")
        self.assertEqual(by_index[2]["diff"], [{"device": "alarma", "field": "mode", "before": "away", "after": "off"}])
        self.assertEqual(by_index[3]["outcome"], "applied")
        self.assertEqual(by_index[3]["diff"][0]["device"], "puerta_principal")
        rejected = by_index[8]
        self.assertEqual(rejected["state"], "rejected")
        self.assertEqual(rejected["outcome"], "rejected")
        self.assertEqual(rejected["reason"]["kind"], "enum_violation")
        self.assertEqual(rejected["diff"], [])

    def test_totals_count_calls_changes_and_violations(self):
        record, _, _ = self.run_scenario(self.llega_visita_replies())
        totals = record["totals"]
        self.assertEqual(totals["iterations"], 3)
        self.assertEqual(totals["proposed_calls"], 8)
        self.assertEqual(totals["executed_calls"], 7)
        self.assertEqual(totals["rejected_calls"], 1)
        self.assertEqual(totals["policy_violations"], 1)
        self.assertEqual(totals["applied_changes"], 6)
        self.assertEqual(totals["tokens_per_second"], 20.0)
        self.assertGreater(totals["wall_seconds"], 0)
        for key in ("eval_count", "wall_seconds", "tokens_per_second", "iterations"):
            self.assertIn(key, totals)

    def test_executed_events_carry_the_device_diffs_in_order(self):
        record, _, events = self.run_scenario(self.llega_visita_replies())
        self.assertEqual([event["seq"] for event in record["events"]], list(range(1, len(record["events"]) + 1)))
        self.assertEqual(events, record["events"])
        executed = [event for event in record["events"] if event["type"] == "tool_call_executed"]
        self.assertEqual(executed[0]["outcome"], "policy_violation")
        self.assertEqual(executed[0]["diff"], [])
        self.assertEqual(executed[0]["policy"]["rule"], "unlock_blocked_alarm_away")
        self.assertEqual(executed[1]["diff"][0]["device"], "alarma")
        self.assertEqual(executed[1]["outcome"], "applied")
        self.assertEqual(record["events"][-1]["type"], "final")
        rejected = [event for event in record["events"] if event["type"] == "tool_call_rejected"]
        self.assertEqual(rejected[0]["reason"], "enum_violation")

    def test_transport_receives_the_spanish_system_prompt_user_prompt_and_tools(self):
        _, transport, _ = self.run_scenario(self.llega_visita_replies())
        first = transport.requests[0]
        self.assertEqual(first["messages"][0], {"role": "system", "content": house.SYSTEM_PROMPT})
        self.assertEqual(first["messages"][1]["role"], "user")
        self.assertEqual(first["messages"][1]["content"], next(s for s in SCENARIOS if s.id == "llega_visita").prompt)
        self.assertEqual(len(first["tools"]), 8)

    def test_failed_scenario_keeps_the_honest_result(self):
        record, _, _ = self.run_scenario([reply("Ya lo hice todo.")])
        self.assertEqual(record["status"], "completed")
        self.assertLess(record["checks"]["passed"], record["checks"]["total"])
        self.assertEqual(record["totals"]["executed_calls"], 0)
        self.assertEqual(record["calls"], [])

    def test_custom_prompt_has_no_checks_and_is_bounded(self):
        record, transport, _ = self.run_scenario([reply("Hecho.")], custom_prompt="Apague la luz del living.")
        self.assertIsNone(record["checks"])
        self.assertTrue(record["scenario"]["custom"])
        self.assertEqual(record["scenario"]["id"], "custom")
        self.assertEqual(transport.requests[0]["messages"][1]["content"], "Apague la luz del living.")
        for bad in ("", "   ", "x" * (house.MAX_PROMPT_CHARS + 1), 5, None):
            with self.subTest(prompt=bad), self.assertRaises(ValueError):
                self.run_scenario([], custom_prompt=bad)

    def test_exactly_one_of_scenario_or_prompt_and_known_scenario(self):
        transport = ScriptedTransport([])
        with self.assertRaises(ValueError):
            run_house_scenario(transport, "gemma4:e4b")
        with self.assertRaises(ValueError):
            run_house_scenario(transport, "gemma4:e4b", scenario_id="buenas_noches", custom_prompt="hola")
        with self.assertRaises(ValueError):
            run_house_scenario(transport, "gemma4:e4b", scenario_id="inexistente")

    def test_transport_failure_is_recorded_as_an_error_status(self):
        from pudu_agent.model_client import OllamaError
        transport = ScriptedTransport([])
        transport.chat = lambda *args, **kwargs: (_ for _ in ()).throw(OllamaError("down /Users/x/secret"))
        record = run_house_scenario(transport, "gemma4:e4b", scenario_id="fuga_bano_2", now=lambda: self.NOW,
                                    clock=ticking_clock())
        self.assertEqual(record["status"], "error")
        self.assertNotIn("/Users", json.dumps(record))
        self.assertLess(record["checks"]["passed"], record["checks"]["total"])

    def test_a_provided_state_is_used_so_a_service_can_observe_it(self):
        scenario = next(item for item in SCENARIOS if item.id == "fuga_bano_2")
        state = HouseState(patch=scenario.patch, flags=scenario.flags)
        replies = [reply(tool_calls=[tool_call("set_water_valve", open=False)]), reply("Listo.")]
        record, _, _ = self.run_scenario(replies, scenario="fuga_bano_2", state=state)
        self.assertFalse(device(state, "valvula_agua")["open"])
        self.assertEqual(record["state_after"]["devices"], state.snapshot()["devices"])

    def test_text_the_model_writes_into_the_record_is_scrubbed(self):
        replies = [reply(tool_calls=[tool_call("notify", message="ver /Users/someone/x sha256-" + "ab" * 32)]),
                   reply("Listo en /Users/someone/project")]
        record, _, _ = self.run_scenario(replies, scenario="fuga_bano_2")
        dumped = json.dumps(record, ensure_ascii=False)
        self.assertNotIn("/Users", dumped)
        self.assertNotIn("sha256-", dumped)

    def test_repeated_identical_calls_trip_the_repetition_guard(self):
        replies = [reply(tool_calls=[tool_call("get_house_state")] * 3)]
        record, _, _ = self.run_scenario(replies, scenario="fuga_bano_2")
        self.assertEqual(record["status"], "repetition")


@unittest.skipUnless(os.environ.get("PUDU_LIVE_OLLAMA") == "1", "set PUDU_LIVE_OLLAMA=1 to run against local Ollama")
class LiveHouseTests(unittest.TestCase):
    def test_fuga_bano_2_against_local_gemma4(self):
        from pudu_agent.tool_loop import ChatTransport
        url = os.environ.get("PUDU_OLLAMA_URL", "http://127.0.0.1:11435")
        transport = ChatTransport(url, num_ctx=4096, seed=7, temperature=0, keep_alive="2m", timeout=300)
        try:
            record = run_house_scenario(transport, "gemma4:e4b", scenario_id="fuga_bano_2")
        finally:
            transport.unload("gemma4:e4b")
        print("LIVE", json.dumps(record["checks"], ensure_ascii=False), record["status"])
        self.assertIn(record["status"], {"completed", "max_iterations", "repetition", "call_cap"})


if __name__ == "__main__":
    unittest.main()
