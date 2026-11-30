"""Offline tests for hue.py, run against a small made-up home. Nothing here talks to a bridge.

    uv run --with pytest --with httpx --with pyyaml pytest
"""
import copy
import json
import sys
import uuid
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import hue  # noqa: E402

EXAMPLE = ROOT / "examples" / "layout.example.yaml"
KEY = "k" * 40
PHONE = "p" * 40  # another app's key


# --- A sample home ------------------------------------------------------------

def uid(key: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"hue-tidy/{key}"))


# What a light can do, as the bridge describes it on the light.
WHITE = {"dimming": {"brightness": 100.0}, "color_temperature": {"mirek_schema": {"mirek_minimum": 153,
                                                                                   "mirek_maximum": 454}}}
COLOR = {"dimming": {"brightness": 100.0}, "color": {"xy": {"x": 0.3, "y": 0.3}, "gamut_type": "C"},
         "color_temperature": {"mirek_schema": {"mirek_minimum": 153, "mirek_maximum": 500}},
         "effects_v2": {"action": {"effect_values": ["no_effect", "candle", "fire", "sparkle"]}}}
MODES = ["interpolated_palette", "interpolated_palette_mirrored", "random_pixelated", "segmented_palette"]
GRADIENT = COLOR | {"gradient": {"points_capable": 5, "mode_values": MODES},
                    "effects_v2": {"action": {"effect_values": ["no_effect", "sparkle", "glisten"]}}}


def device(key, name, product, model, archetype, *, light=COLOR, online=True, zigbee=True):
    """A device, its connectivity, and its light with the given capabilities (None for a switch or sensor)."""
    services = [{"rid": uid(f"{key}/zigbee"), "rtype": "zigbee_connectivity"}] if zigbee else []
    services += [{"rid": uid(f"{key}/light"), "rtype": "light"}] if light else []
    yield {"id": uid(key), "type": "device", "metadata": {"name": name, "archetype": archetype},
           "product_data": {"product_name": product, "model_id": model}, "services": services}
    if zigbee:
        yield {"id": uid(f"{key}/zigbee"), "type": "zigbee_connectivity",
               "status": "connected" if online else "connectivity_issue"}
    if light:
        yield {"id": uid(f"{key}/light"), "type": "light", "owner": {"rid": uid(key), "rtype": "device"}} | light


def group(rtype, key, name, archetype, children, child_rtype):
    return {"id": uid(key), "type": rtype, "metadata": {"name": name, "archetype": archetype},
            "children": [{"rid": uid(c), "rtype": child_rtype} for c in children]}


def target(light_key):
    return {"rid": uid(f"{light_key}/light"), "rtype": "light"}


def scene(key, name, room, lights=(), *, recalled=None, **fields):
    """A scene that turns these lights on, last recalled at `recalled` (never if None). `fields` override."""
    status = {"active": "inactive"} | ({"last_recall": recalled} if recalled else {})
    return {"id": uid(key), "type": "scene", "metadata": {"name": name}, "group": {"rid": uid(room), "rtype": "room"},
            "actions": [{"target": target(l), "action": {"on": {"on": True}}} for l in lights],
            "status": status} | fields


GOLD, RED = {"xy": {"x": 0.52, "y": 0.44}}, {"xy": {"x": 0.675, "y": 0.322}}
EVENING = [  # a gradient on the string, a sparkle effect on the spot
    {"target": target("garden1"), "action": {"on": {"on": True}, "dimming": {"brightness": 100.0}, "gradient": {
        "points": [{"color": GOLD}, {"color": RED}, {"color": GOLD}], "mode": "interpolated_palette"}}},
    {"target": target("garden2"), "action": {"on": {"on": True}, "dimming": {"brightness": 80.0}, "effects_v2": {
        "action": {"effect": "sparkle", "parameters": {"color": GOLD, "speed": 0.5}}}}},
]


def sample_snapshot() -> dict:
    v2 = [{"id": uid("bridge"), "type": "device", "metadata": {"name": "Hue Bridge", "archetype": "bridge_v3"},
           "product_data": {"product_name": "Hue Bridge Pro", "model_id": "BSB003"},
           "services": [{"rid": uid("bridge/svc"), "rtype": "bridge"}]}]
    v2 += device("kit1", "Kit l1", "Hue color downlight", "LCD007", "recessed_ceiling")
    v2 += device("kit2", "Kitchen pendant", "Hue white ambiance bulb", "LTA004", "pendant_round", light=WHITE)
    v2 += device("lr1", "LR lamp", "Hue color lamp", "LCA005", "classic_bulb")
    v2 += device("hall1", "Hallway ceiling", "Hue color downlight", "LCD007", "recessed_ceiling", online=False)
    v2 += device("garden1", "Garden string", "Festavia string lights", "LCX015", "string_light", light=GRADIENT)
    v2 += device("garden2", "Garden spot", "Hue Lily outdoor spotlight", "1741730V7", "garden_spot")
    v2 += device("dimmer", "Hue dimmer switch 1", "Hue dimmer switch", "RWL022", "unknown_archetype", light=None)
    v2 += device("tap", "Hue tap switch 1", "Hue tap switch", "ZGPSWITCH", "unknown_archetype",
                 light=None, zigbee=False)
    v2 += [
        group("room", "kitchen", "Kitchen", "kitchen", ["kit1", "kit2"], "device"),
        group("room", "living", "Living room", "living_room", ["lr1"], "device"),
        group("room", "hallway", "Hallway", "hallway", ["hall1"], "device"),
        group("room", "garden", "Garden", "garden", ["garden1", "garden2"], "device"),
        group("zone", "downstairs", "Downstairs", "downstairs", ["kit1/light", "lr1/light"], "light"),
        scene("relax", "Relax", "kitchen", ["kit1", "kit2"], recalled="2025-12-20T19:30:00.000Z"),
        scene("newscene", "New scene", "kitchen", ["kit2"]),
        scene("read", "Read", "living", ["lr1"], recalled="2025-11-02T21:05:00.000Z"),
        scene("evening", "Evening", "garden", recalled="2025-12-31T17:00:00.000Z", actions=EVENING, speed=0.6,
              palette={"color": [{"color": c, "dimming": {"brightness": 100.0}} for c in (GOLD, RED)], "dimming": [],
                       "color_temperature": [], "effects": [], "effects_v2": []}),
        {"id": uid("natural"), "type": "smart_scene", "metadata": {"name": "Natural light"},
         "group": {"rid": uid("hallway"), "rtype": "room"}},
        {"id": uid("schedule"), "type": "behavior_script", "metadata": {"name": "Schedule"}},
        {"id": uid("goodnight"), "type": "behavior_instance", "metadata": {"name": "Good Night"}, "enabled": True,
         "script_id": uid("schedule"),
         "configuration": {"what": [{"group": {"rid": uid("living"), "rtype": "room"},
                                     "recall": {"rid": uid("read"), "rtype": "scene"}}],
                           "where": [{"group": {"rid": uid("living"), "rtype": "room"}}]}},
    ]
    return {"taken": "2026-01-01T20:00:00", "v2": v2, "v1": {}}


@pytest.fixture
def res():
    return hue.index(sample_snapshot())


@pytest.fixture
def want(tmp_path):
    path = tmp_path / "layout.yaml"
    path.write_text(hue.export(sample_snapshot(), "a sample home"), encoding="utf-8")
    return hue.load(path)


def descriptions(ops):
    return [what for *_, what in ops]


def move(want, device, source, target):
    want["rooms"][uid(target)]["devices"][uid(device)] = want["rooms"][uid(source)]["devices"].pop(uid(device))


# --- Export -------------------------------------------------------------------

def test_unedited_export_changes_nothing(want, res):
    assert hue.check(want, res) == []
    assert hue.plan(want, res) == ([], [])


def test_example_layout_is_real_export_output():
    assert EXAMPLE.read_text(encoding="utf-8") == hue.export(sample_snapshot(), "a sample home")


def test_export_flags_offline_devices():
    assert '"Hallway ceiling"  # was "Hallway ceiling" · Hue color downlight (LCD007) · OFFLINE' in \
        hue.export(sample_snapshot(), "a sample home")


@pytest.mark.parametrize("odd", ["\n", "\r", "\x85", "\u2028", "\u2029", "\x7f", "\x9b", "\x1b", "\ufffe", "\uffff"])
def test_any_bridge_name_survives_export(tmp_path, odd):
    # Another app can name things on the bridge. Whatever it writes, an unedited export changes nothing:
    # a name that ended its comment early would add the hallway light to the zone here.
    snap, tail = sample_snapshot(), f"{odd}      - {uid('hall1/light')}"
    for r in snap["v2"]:
        if "metadata" in r:
            r["metadata"]["name"] += tail
        if "product_data" in r:
            r["product_data"]["product_name"] += tail
    want = hue.load(write(tmp_path, hue.export(snap, "x")))
    assert hue.plan(want, hue.index(snap)) == ([], [])


def test_export_explains_a_file_that_is_not_a_snapshot():
    with pytest.raises(SystemExit, match="isn't a snapshot file"):
        hue.main("export", str(EXAMPLE))


# --- Planning -----------------------------------------------------------------

def test_renames(want, res):
    want["rooms"][uid("kitchen")]["devices"][uid("kit1")] = "Kitchen ceiling 1"
    want["scenes"][uid("newscene")] = "Pendant only"
    want["automations"][uid("goodnight")] = {"name": "Midnight off", "enabled": False}
    want["rooms"][uid("kitchen")]["archetype"] = "dining"
    ops, _ = hue.plan(want, res)
    assert [(rtype, body) for _, rtype, _, body, _ in ops] == [
        ("room", {"metadata": {"name": "Kitchen", "archetype": "dining"}}),
        ("device", {"metadata": {"name": "Kitchen ceiling 1"}}),
        ("scene", {"metadata": {"name": "Pendant only"}}),
        ("behavior_instance", {"metadata": {"name": "Midnight off"}, "enabled": False}),
    ]


def test_move_removes_from_the_old_room_before_adding_to_the_new_one(want, res):
    move(want, "kit2", "kitchen", "living")
    ops, warnings = hue.plan(want, res)
    assert descriptions(ops) == ['"Kitchen": remove "Kitchen pendant"', '"Living room": add "Kitchen pendant"']
    assert ops[0][3] == {"children": [{"rid": uid("kit1"), "rtype": "device"}]}
    assert {c["rid"] for c in ops[1][3]["children"]} == {uid("lr1"), uid("kit2")}
    assert warnings == [
        'taking "Kitchen pendant" out of "Kitchen" affects 2 scenes (New scene, Relax)',
        'adding "Kitchen pendant" to "Living room" affects 1 scene (Read), 1 automation (Good Night)',
    ]


def test_moving_a_switch_warns_about_nothing(want, res):
    want["rooms"][uid("living")]["devices"][uid("dimmer")] = want["unassigned"].pop(uid("dimmer"))
    ops, warnings = hue.plan(want, res)
    assert descriptions(ops) == ['"Living room": add "Hue dimmer switch 1"'] and warnings == []


def test_swapping_devices_does_not_report_an_empty_room(want, res):
    one, other = want["rooms"][uid("kitchen")], want["rooms"][uid("living")]
    one["devices"], other["devices"] = other["devices"], one["devices"]
    assert not any("left empty" in what for what in descriptions(hue.plan(want, res)[0]))


def test_zone_edit(want, res):
    want["zones"][uid("downstairs")]["lights"].remove(uid("lr1/light"))
    ops, warnings = hue.plan(want, res)
    assert descriptions(ops) == ['zone "Downstairs": add -; remove "LR lamp"']
    assert ops[0][3] == {"children": [{"rid": uid("kit1/light"), "rtype": "light"}]}
    assert warnings == []  # nothing in the sample home uses the zone


def test_scene_deleted_on_the_bridge_is_skipped(want, res):
    del res[uid("read")]
    assert hue.check(want, res) == [f"scene {uid('read')} is no longer on the bridge; skipped"]
    assert hue.plan(want, res) == ([], [])


def test_rollback_restores_the_original_names(want, res):
    renamed = copy.deepcopy(res)
    renamed[uid("kit1")]["metadata"]["name"] = "Kitchen ceiling 1"
    assert hue.plan(want, renamed)[0] == [
        ("PUT", "device", uid("kit1"), {"metadata": {"name": "Kit l1"}}, 'device "Kitchen ceiling 1" → "Kit l1"')]


# --- Validation: anything doubtful stops before a single write ----------------

def kitchen(want):
    return want["rooms"][uid("kitchen")]


@pytest.mark.parametrize("edit, message", [
    (lambda w: kitchen(w)["devices"].pop(uid("kit1")), "is missing from the file"),
    (lambda w: w["unassigned"].update({uid("kit1"): "Kit l1"}), "is listed 2 times"),
    (lambda w: w["rooms"].pop(uid("hallway")), "room 'Hallway' is missing from the file"),
    (lambda w: kitchen(w).update(archetype="patio"), "unknown archetype 'patio'"),
    (lambda w: kitchen(w)["devices"].update({uid("kit1"): "x" * 33}), "must be text of 1-32 bytes"),
    (lambda w: kitchen(w)["devices"].update({uid("kit1"): True}), "must be text of 1-32 bytes"),
    (lambda w: w["automations"][uid("goodnight")].update(enabled="no"), "enabled must be true or false"),
    (lambda w: w["zones"][uid("downstairs")]["lights"].append(uid("kit1/light")), "is listed 2 times"),
    (lambda w: w["scenes"].update({uid("kit1"): "Oops"}), "is listed under scenes but isn't one"),
])
def test_invalid_files_are_refused(want, res, edit, message):
    edit(want)
    with pytest.raises(SystemExit, match=message):
        hue.check(want, res)


def write(tmp_path, text, encoding="utf-8"):
    path = tmp_path / "layout.yaml"
    path.write_text(text, encoding=encoding)
    return path


@pytest.mark.parametrize("text, message", [
    ("rooms: {}\nunassigned:\n  a: one\n  a: two\nzones: {}\nscenes: {}\nautomations: {}\n", "repeated key"),
    ("rooms: {}\n", "needs these sections"),
    ("rooms: [kitchen]\nunassigned: {}\nzones: {}\nscenes: {}\nautomations: {}\n", "isn't shaped like an export"),
    ("rooms: {r: {archetype: other}}\nunassigned: {}\nzones: {}\nscenes: {}\nautomations: {}\n",
     "isn't shaped like an export"),
    ('rooms: {}\nunassigned: {}\nzones: {}\nscenes: {}\nautomations: {a: "Good Night"}\n',
     "isn't shaped like an export"),
    ('rooms: {r: {name: R, archetype: other, devices: [{d: "Lamp"}]}}\nunassigned: {}\nzones: {}\nscenes: {}\n'
     'automations: {}\n', "aren't shaped like an export"),
    ("rooms: {? [a, b] : 1}\nunassigned: {}\nzones: {}\nscenes: {}\nautomations: {}\n", "unhashable key"),
    ("rooms: {r: 2024-13-45}\nunassigned: {}\nzones: {}\nscenes: {}\nautomations: {}\n", "nothing was written"),
    ("rooms: " + "[" * 5000 + "]" * 5000 + "\nunassigned: {}\nzones: {}\nscenes: {}\nautomations: {}\n", "recursion"),
])
def test_malformed_files_are_refused(tmp_path, text, message):
    with pytest.raises(SystemExit, match=message):
        hue.load(write(tmp_path, text))


def test_files_saved_as_utf16_still_load(tmp_path, res):
    want = hue.load(write(tmp_path, hue.export(sample_snapshot(), "x"), encoding="utf-16"))  # PowerShell's `>`
    assert hue.plan(want, res) == ([], [])


def test_warns_when_a_light_sounds_like_a_room(want, res):
    want["rooms"][uid("hallway")]["devices"][uid("hall1")] = "Hallway light"
    assert hue.check(want, res) == ["device 'Hallway light' sounds like 'Hallway'"]


def test_bridge_names_cannot_drive_the_terminal(want, res):
    for i in (uid("relax"), uid("kit1")):
        res[i]["metadata"]["name"] += "\x1b]0;pwned\x07"  # would retitle the terminal
    move(want, "kit2", "kitchen", "living")
    ops, warnings = hue.plan(want, res)
    del kitchen(want)["devices"][uid("kit1")]
    with pytest.raises(SystemExit) as stop:
        hue.check(want, res)
    assert not any("\x1b" in line for line in warnings + descriptions(ops) + [str(stop.value)])


# --- Deleting scenes -----------------------------------------------------------

def switch_using(scene_key):
    """A switch whose button recalls a scene, as the bridge stores a tap dial's setup."""
    recall = {"action": {"recall": {"rid": uid(scene_key), "rtype": "scene"}}}
    return {"id": uid("dial"), "type": "behavior_instance", "metadata": {"name": "Kitchen dial"}, "enabled": True,
            "script_id": uid("schedule"),
            "configuration": {"button1": {"on_short_release": {"scene_cycle_extended": {"slots": [[recall]]}}}}}


def delete(want, scene_key, replace_with=None):
    """Move a scene's line under delete:, as load() reads it."""
    del want["scenes"][uid(scene_key)]
    want["delete"][uid(scene_key)] = uid(replace_with) if replace_with else None


def test_deleting_a_scene_nothing_uses(want, res):
    delete(want, "newscene")
    assert hue.check(want, res, {}) == []
    assert hue.plan(want, res) == (
        [("DELETE", "scene", uid("newscene"), None, 'delete scene "New scene" in "Kitchen"')], [])


def test_no_scene_is_deleted_when_the_v1_rules_cannot_be_read(want, res):
    delete(want, "newscene")
    with pytest.raises(SystemExit, match="v1 rules and schedules couldn't be read"):
        hue.check(want, res, [{"error": {"description": "unauthorized user"}}])


def test_a_scene_in_use_needs_a_replacement(want, res):
    res[uid("dial")] = switch_using("relax")
    delete(want, "relax")
    with pytest.raises(SystemExit, match='"Relax" in "Kitchen" is used by automation "Kitchen dial". '
                                         'Say which scene of "Kitchen" replaces it'):
        hue.check(want, res, {})


def test_the_replacement_is_swapped_in_first_and_the_scene_deleted_last(want, res):
    # A swap rewrites the whole configuration as read before the run, so it goes before any other write.
    res[uid("dial")] = switch_using("relax")
    delete(want, "relax", replace_with="newscene")
    move(want, "lr1", "living", "kitchen")
    assert hue.check(want, res, {}) == []
    ops, _ = hue.plan(want, res)
    assert descriptions(ops) == ['automation "Kitchen dial": use "New scene" instead of "Relax"',
                                 '"Living room": remove "LR lamp" (the room is left empty)',
                                 '"Kitchen": add "LR lamp"',
                                 'delete scene "Relax" in "Kitchen"']
    assert ops[0][3] == {"configuration": switch_using("newscene")["configuration"]}
    assert ops[-1][0] == "DELETE"


def test_a_smart_scene_is_pointed_to_the_replacement(want, res):
    def slots(key):
        return [{"timeslots": [{"target": {"rid": uid(key), "rtype": "scene"}}]}]
    res[uid("natural")]["week_timeslots"] = slots("relax")
    delete(want, "relax", replace_with="newscene")
    assert hue.check(want, res, {}) == []
    assert hue.plan(want, res)[0][0] == ("PUT", "smart_scene", uid("natural"), {"week_timeslots": slots("newscene")},
                                         'smart scene "Natural light": use "New scene" instead of "Relax"')


@pytest.mark.parametrize("replace_with, why", [("read", "another room"), ("relax", "itself"),
                                               ("newscene", "deleted too"), ("kit1", "not a scene"),
                                               ("natural", "a smart scene")])
def test_the_replacement_must_be_another_scene_of_the_same_room(want, res, replace_with, why):
    res[uid("dial")] = switch_using("relax")
    res[uid("natural")]["group"] = res[uid("relax")]["group"]  # a smart scene of the same room
    delete(want, "relax", replace_with=replace_with)
    if why == "deleted too":
        delete(want, "newscene")
    with pytest.raises(SystemExit, match='replace_with must be another scene of "Kitchen"'):
        hue.check(want, res, {})


def test_a_scene_another_app_uses_is_never_deleted(want, res):
    # apply never writes v1, so it can't point another app's rule to the replacement.
    res[uid("relax")]["id_v1"] = "/scenes/AbCdEfGh12345678"
    v1 = {"rules": {"7": {"name": "Essentials button", "actions": [{"body": {"scene": "AbCdEfGh12345678"}}]}}}
    delete(want, "relax", replace_with="newscene")
    with pytest.raises(SystemExit, match='used by v1 rule "Essentials button", which apply can\'t change'):
        hue.check(want, res, v1)


def test_a_smart_scene_deleted_with_the_scene_it_uses_goes_first(want, res):
    res[uid("dusk")] = scene("dusk", "Dusk", "hallway", ["hall1"])
    res[uid("natural")]["week_timeslots"] = [{"timeslots": [{"target": {"rid": uid("dusk"), "rtype": "scene"}}]}]
    want["delete"][uid("dusk")] = None  # listed first, so only the sort can put the smart scene first
    delete(want, "natural")
    assert hue.check(want, res, {}) == []
    assert descriptions(hue.plan(want, res)[0]) == ['delete smart scene "Natural light" in "Hallway"',
                                                    'delete scene "Dusk" in "Hallway"']


@pytest.mark.parametrize("edit, message", [
    (lambda w: w["delete"].update({uid("relax"): None}), 'is listed under both scenes and delete'),
    (lambda w: w["delete"].update({uid("kit1"): None}), "is listed under delete but isn't a scene"),
])
def test_invalid_deletions_are_refused(want, res, edit, message):
    edit(want)
    with pytest.raises(SystemExit, match=message):
        hue.check(want, res, {})


def test_a_scene_being_deleted_is_not_a_duplicate(want, res):
    want["scenes"][uid("newscene")] = "Relax"
    delete(want, "relax")
    assert hue.check(want, res, {}) == []


def test_a_scene_already_deleted_is_skipped(want, res):
    delete(want, "read")
    del res[uid("read")]
    assert hue.check(want, res) == [f"scene {uid('read')} is no longer on the bridge; skipped"]
    assert hue.plan(want, res) == ([], [])


def test_files_exported_before_delete_existed_still_load(tmp_path, res):
    want = hue.load(write(tmp_path, hue.export(sample_snapshot(), "x").split("\nswap:")[0]))  # no swap or delete
    assert want["swap"] == want["delete"] == {} and hue.plan(want, res) == ([], [])


def test_delete_lines_load_as_the_scene_that_replaces_each(tmp_path):
    text = hue.export(sample_snapshot(), "x") + '  a: "Relax"\n  b: {name: "Read", replace_with: c}\n'
    assert hue.load(write(tmp_path, text))["delete"] == {"a": None, "b": "c"}


@pytest.mark.parametrize("line", ["  x: {replace_with: 1}", "  12: x", "  yes: x"])  # YAML reads 12 and yes as non-text
def test_a_malformed_delete_line_is_refused(tmp_path, line):
    with pytest.raises(SystemExit, match="each line under delete needs"):
        hue.load(write(tmp_path, hue.export(sample_snapshot(), "x") + line + "\n"))


# --- Swapping scenes -------------------------------------------------------------

def test_a_swap_points_whatever_uses_a_scene_to_another_and_keeps_both(want, res):
    res[uid("dial")] = switch_using("relax")
    want["swap"][uid("relax")] = uid("newscene")
    assert hue.check(want, res, {}) == []
    assert hue.plan(want, res) == ([("PUT", "behavior_instance", uid("dial"),
                                     {"configuration": switch_using("newscene")["configuration"]},
                                     'automation "Kitchen dial": use "New scene" instead of "Relax"')], [])


def test_once_swapped_nothing_is_left_to_do(want, res):
    res[uid("dial")] = switch_using("relax")
    want["swap"][uid("relax")] = uid("newscene")
    (_, _, i, body, _), = hue.plan(want, res)[0]
    res[i] |= body  # as the bridge applies the PUT
    assert hue.plan(want, res) == ([], [])  # so apply's verification passes
    assert hue.check(want, res, {}) == ['scene "Relax" in "Kitchen" is under swap, but nothing uses it']


def test_swaps_and_replacements_of_deleted_scenes_are_written_together(want, res):
    # The dial uses a scene to swap and a scene to delete: one PUT points it to both.
    res[uid("nightlight")] = scene("nightlight", "Nightlight", "living", ["lr1"])
    res[uid("dial")] = dial = switch_using("relax")
    dial["configuration"]["button2"] = switch_using("read")["configuration"]["button1"]
    want["swap"][uid("relax")] = uid("newscene")
    delete(want, "read", replace_with="nightlight")
    assert hue.check(want, res, {}) == []
    ops, _ = hue.plan(want, res)
    assert descriptions(ops) == [
        'automation "Good Night": use "Nightlight" instead of "Read"',
        'automation "Kitchen dial": use "Nightlight" instead of "Read", "New scene" instead of "Relax"',
        'delete scene "Read" in "Living room"']
    assert ops[1][3] == {"configuration": {"button1": switch_using("newscene")["configuration"]["button1"],
                                           "button2": switch_using("nightlight")["configuration"]["button1"]}}


@pytest.mark.parametrize("swap_with, why", [("read", "another room"), ("relax", "itself"), ("kit1", "not a scene"),
                                            ("natural", "a smart scene"), ("gone", "not on the bridge"),
                                            ("newscene", "deleted"), ("newscene", "swapped")])
def test_a_scene_is_swapped_only_for_another_kept_scene_of_its_room(want, res, swap_with, why):
    res[uid("natural")]["group"] = res[uid("relax")]["group"]  # a smart scene of the same room
    want["swap"][uid("relax")] = uid(swap_with)
    if why == "deleted":
        delete(want, "newscene")
    if why == "swapped":
        want["swap"][uid("newscene")] = uid("relax")
    with pytest.raises(SystemExit, match='"Relax" in "Kitchen" can only be swapped for another scene of "Kitchen"'):
        hue.check(want, res, {})


def test_a_deleted_scene_is_not_replaced_by_a_swapped_one(want, res):
    res[uid("dial")] = switch_using("relax")
    res[uid("dim")] = scene("dim", "Dim", "kitchen", ["kit1"])
    delete(want, "relax", replace_with="newscene")
    want["swap"][uid("newscene")] = uid("dim")
    with pytest.raises(SystemExit, match="replace_with must be another scene of \"Kitchen\" that isn't being deleted "
                                         "or swapped"):
        hue.check(want, res, {})


@pytest.mark.parametrize("edit, message", [
    (lambda w: w["swap"].update({uid("kit1"): uid("relax")}), "is listed under swap but isn't a scene"),
    (lambda w: w["delete"].update({uid("newscene"): None}), '"New scene" in "Kitchen" is listed under both swap and '
                                                            'delete'),
])
def test_invalid_swaps_are_refused(want, res, edit, message):
    want["swap"][uid("newscene")] = uid("relax")
    edit(want)
    with pytest.raises(SystemExit, match=message):
        hue.check(want, res, {})


def test_a_swap_warns_about_what_apply_cannot_change(want, res):
    # apply never writes v1: another app's rule keeps using the scene. Nothing is deleted, so it isn't refused.
    res[uid("relax")]["id_v1"] = "/scenes/AbCdEfGh12345678"
    v1 = {"rules": {"7": {"name": "Essentials button", "actions": [{"body": {"scene": "AbCdEfGh12345678"}}]}}}
    res[uid("dial")] = switch_using("relax")
    want["swap"][uid("relax")] = uid("newscene")
    assert hue.check(want, res, v1) == ['scene "Relax" in "Kitchen" stays in use by v1 rule "Essentials button", '
                                        "which apply can't change"]
    assert descriptions(hue.plan(want, res)[0]) == ['automation "Kitchen dial": use "New scene" instead of "Relax"']


def test_a_swapped_scene_already_deleted_is_skipped(want, res):
    want["swap"][uid("relax")] = uid("newscene")
    del res[uid("relax")]
    assert hue.check(want, res, {}) == [f"scene {uid('relax')} is no longer on the bridge; skipped"]
    assert hue.plan(want, res) == ([], [])


def test_swap_lines_load_as_written(tmp_path):
    text = hue.export(sample_snapshot(), "x").replace("\nswap:\n", "\nswap:\n  a: b\n")
    assert hue.load(write(tmp_path, text))["swap"] == {"a": "b"}


def test_files_exported_before_swap_existed_still_load(tmp_path, res):
    text = hue.export(sample_snapshot(), "x")
    text = text[:text.index("\nswap:")] + text[text.index("\ndelete:"):]  # as the version before swap wrote it
    want = hue.load(write(tmp_path, text))
    assert want["swap"] == want["delete"] == {} and hue.plan(want, res) == ([], [])


@pytest.mark.parametrize("line", ['  a: {name: "Relax"}', "  12: a"])  # YAML reads 12 as a number
def test_a_malformed_swap_line_is_refused(tmp_path, line):
    text = hue.export(sample_snapshot(), "x").replace("\nswap:\n", f"\nswap:\n{line}\n")
    with pytest.raises(SystemExit, match="each line under swap needs two scene ids"):
        hue.load(write(tmp_path, text))


def test_apply_swaps_and_verifies(monkeypatch, tmp_path, capsys):
    log = fake_bridge(monkeypatch, tmp_path, extra=[switch_using("relax")])
    text = hue.export(sample_snapshot(), "x").replace("\nswap:\n", f"\nswap:\n  {uid('relax')}: {uid('newscene')}\n")
    hue.apply(write(tmp_path, text), write=True)
    assert [method for method, _ in log if method != "GET"] == ["PUT"]
    assert "Verified: the bridge matches the file." in capsys.readouterr().out


# --- Export notes ----------------------------------------------------------------

def test_export_notes_when_each_scene_was_last_recalled_and_what_uses_it():
    text = hue.export(sample_snapshot(), "x")
    assert '"Read"  # Living room · last recalled 2025-11-02 · used by 1\n' in text  # by Good Night
    assert '"New scene"  # Kitchen · never recalled\n' in text
    assert '"Natural light"  # Hallway · smart\n' in text  # it has no status: when it was recalled isn't known


def test_a_smart_scene_counts_among_the_users_of_its_scenes():
    snap = sample_snapshot()
    natural = next(r for r in snap["v2"] if r["id"] == uid("natural"))
    natural["week_timeslots"] = [{"timeslots": [{"target": {"rid": uid("relax"), "rtype": "scene"}}]}]
    assert '"Relax"  # Kitchen · last recalled 2025-12-20 · used by 1\n' in hue.export(snap, "x")


# --- Diff ----------------------------------------------------------------------

def test_diff_of_a_snapshot_with_itself(tmp_path, capsys):
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(sample_snapshot()), encoding="utf-8")
    hue.main("diff", str(path), str(path))
    assert capsys.readouterr().out == "No differences.\n"


def test_diff_lists_what_was_added_removed_and_set_up_differently():
    new = sample_snapshot()
    now = hue.index(new)  # the resources of new, to edit in place
    now[uid("kit1")]["metadata"]["name"] = "Kitchen ceiling 1"
    now[uid("goodnight")]["configuration"]["what"][0]["recall"]["rid"] = uid("relax")
    now[uid("goodnight")]["dependees"] = [{"target": {"rid": uid("relax"), "rtype": "scene"}, "level": "critical"}]
    now[uid("kit1/light")]["on"] = {"on": True}  # live state, like the next two: left out
    now[uid("read")]["status"]["last_recall"] = "2026-01-01T19:00:00.000Z"
    now[uid("hall1/zigbee")]["status"] = "connected"
    new["v2"] = [r for r in new["v2"] if r["id"] != uid("relax")] + [
        scene("gilded", "Gilded", "garden", ["garden1"]),
        {"id": uid("group117"), "id_v1": "/groups/117", "type": "grouped_light", "owner": {"rid": uid("garden")}},
        {"id": uid("geo"), "type": "geolocation", "is_configured": True},  # no name and no v1 path: its id
    ]
    assert hue.diff(sample_snapshot(), new) == (
        f"+ geolocation {uid('geo')}\n"
        "+ grouped_light /groups/117\n"
        '+ scene "Gilded" in "Garden"\n'
        '- scene "Relax" in "Kitchen"\n'
        '~ automation "Good Night": configuration, dependees\n'
        '~ device "Kitchen ceiling 1": metadata\n')


# --- Bridges that differ from the sample home ---------------------------------

def test_children_the_bridge_no_longer_has_are_ignored(tmp_path):
    snap = sample_snapshot()
    for r in snap["v2"]:
        if r["id"] in (uid("kitchen"), uid("downstairs")):
            r["children"].append({"rid": uid("gone"), "rtype": "device" if r["type"] == "room" else "light"})
    want = hue.load(write(tmp_path, hue.export(snap, "x")))
    assert hue.plan(want, hue.index(snap)) == ([], [])


def test_an_archetype_hue_py_does_not_know_does_not_block_the_file(tmp_path):
    # A firmware update can add archetypes. Only the ones the file changes are checked, like names.
    snap = sample_snapshot()
    next(r for r in snap["v2"] if r["id"] == uid("kitchen"))["metadata"]["archetype"] = "sauna"
    want = hue.load(write(tmp_path, hue.export(snap, "x")))
    assert hue.check(want, hue.index(snap)) == []


def test_an_unnamed_automation_does_not_block_the_file(tmp_path):
    snap = sample_snapshot()
    next(r for r in snap["v2"] if r["type"] == "behavior_instance").pop("metadata")
    want = hue.load(write(tmp_path, hue.export(snap, "x")))
    assert hue.check(want, hue.index(snap)) == []


# --- Scene files ---------------------------------------------------------------

@pytest.fixture
def garden(tmp_path):
    """The garden's scene file, as exported: its one scene, Evening."""
    return hue.load(write(tmp_path, hue.export_scenes(sample_snapshot(), [uid("garden")])))


def lights(want):
    return want[0]["lights"]


def string(want):
    return lights(want)[uid("garden1/light")]


def spot(want):
    return lights(want)[uid("garden2/light")]


def cozy(room, light_key, entry):
    """A new scene with one light."""
    return {"name": "Cozy", "group": uid(room), "lights": {uid(f"{light_key}/light"): entry}}


def test_unedited_scene_file_changes_nothing(tmp_path):
    snap = sample_snapshot()
    snap["v2"].append(scene("cozy", "Cozy", "kitchen", actions=[  # numbers as the bridge may store them
        {"target": target("kit1"), "action": {"on": {"on": False}, "dimming": {"brightness": 39.37},
                                              "color": {"xy": {"x": 0.41234, "y": 0.4}}}},
        {"target": target("kit2"), "action": {"on": {"on": True}, "color_temperature": {"mirek": 366}}}]))
    snap["v2"].append(scene("bare", "Bare", "living"))  # its lights all left the room
    every_group = [uid(k) for k in ("kitchen", "living", "hallway", "garden", "downstairs")]
    want = hue.load(write(tmp_path, hue.export_scenes(snap, every_group)))
    assert [s["name"] for s in want] == ["Cozy", "New scene", "Relax", "Bare", "Read", "Evening"]
    assert hue.check(want, hue.index(snap)) == []
    assert hue.plan(want, hue.index(snap)) == ([], [])


def test_a_room_without_scenes_exports_an_empty_scene_file(tmp_path, res):
    want = hue.load(write(tmp_path, hue.export_scenes(sample_snapshot(), [uid("hallway")])))  # a smart scene only
    assert want == [] and hue.plan(want, res) == ([], [])


def test_example_scene_file_is_real_export_output():
    example = ROOT / "examples" / "scenes.example.yaml"
    assert example.read_text(encoding="utf-8") == hue.export_scenes(sample_snapshot(), [uid("garden")])


def test_scene_export():
    lines = [f"- id: {uid('evening')}", '  name: "Evening"', f"  group: {uid('garden')}  # Garden", "  speed: 0.6",
             "  palette: [[0.52, 0.44], [0.675, 0.322]]", "  lights:",
             f"    {uid('garden1/light')}: {{brightness: 100, gradient: [[0.52, 0.44], [0.675, 0.322], [0.52, 0.44]], "
             "mode: interpolated_palette}  # Garden string",
             f"    {uid('garden2/light')}: {{brightness: 80, effect: sparkle, color: [0.52, 0.44], effect_speed: 0.5}}"
             "  # Garden spot"]
    assert hue.export_scenes(sample_snapshot(), [uid("evening")]).endswith("\n".join(lines) + "\n")


@pytest.mark.parametrize("key, message", [("natural", "is a smart scene"), ("kit1", "isn't a scene, room or zone")])
def test_scene_export_refuses_what_a_scene_file_cannot_edit(key, message):
    with pytest.raises(SystemExit, match=message):
        hue.export_scenes(sample_snapshot(), [uid(key)])


@pytest.mark.parametrize("odd", ["\n", "\x85", "\u2028", "\uffff"])
def test_any_bridge_name_survives_scene_export(tmp_path, odd):
    # A name that ended its comment early would add a kitchen light to Evening here.
    snap, tail = sample_snapshot(), f"{odd}    {uid('kit1/light')}: {{}}"
    for r in snap["v2"]:
        if "metadata" in r:
            r["metadata"]["name"] += tail
    want = hue.load(write(tmp_path, hue.export_scenes(snap, [uid("garden")])))
    assert hue.plan(want, hue.index(snap)) == ([], [])


def test_a_scene_without_id_is_created(res):
    want = [{"name": "Gilded", "group": uid("garden"), "speed": 0.4, "palette": ["gold"],
             "lights": {uid("garden1/light"): {"gradient": ["gold", [0.3, 0.3]]},
                        uid("garden2/light"): {"brightness": 50, "effect": "fire", "color": "red"}}},
            cozy("downstairs", "lr1", {"mirek": 400})]
    assert hue.check(want, res) == []
    ops, effects = hue.plan(want, res)
    gold, red = {"xy": {"x": 0.52, "y": 0.43}}, {"xy": {"x": 0.675, "y": 0.32}}
    assert ops[0] == ("POST", "scene", None, {
        "type": "scene", "metadata": {"name": "Gilded"}, "group": {"rid": uid("garden"), "rtype": "room"},
        "actions": [
            {"target": target("garden1"), "action": {"on": {"on": True}, "gradient": {
                "points": [{"color": gold}, {"color": {"xy": {"x": 0.3, "y": 0.3}}}], "mode": "interpolated_palette"}}},
            {"target": target("garden2"), "action": {"on": {"on": True}, "dimming": {"brightness": 50}, "effects_v2": {
                "action": {"effect": "fire", "parameters": {"color": red}}}}}],
        "palette": {"color": [{"color": gold, "dimming": {"brightness": 100.0}}], "dimming": [],
                    "color_temperature": [], "effects_v2": []},
        "speed": 0.4}, 'create scene "Gilded" in "Garden" (2 lights)')
    assert ops[1][3]["group"] == {"rid": uid("downstairs"), "rtype": "zone"}
    assert ops[1][3]["actions"] == [{"target": target("lr1"), "action": {"on": {"on": True},
                                                                         "color_temperature": {"mirek": 400}}}]
    assert ops[1][4] == 'create scene "Cozy" in "Downstairs" (1 light)'
    assert effects == []


def test_changing_a_light_keeps_the_others_as_the_bridge_has_them(garden, res):
    lights(garden)[uid("garden2/light")] = {"brightness": 80, "color": "red"}
    assert hue.check(garden, res) == []
    action = {"on": {"on": True}, "dimming": {"brightness": 80}, "color": {"xy": {"x": 0.675, "y": 0.32}}}
    assert hue.plan(garden, res) == ([("PUT", "scene", uid("evening"),
                                       {"actions": [EVENING[0], {"target": target("garden2"), "action": action}]},
                                       'scene "Evening" in "Garden": change 1 of 2 lights')], [])


def test_a_scene_change_sends_only_what_differs(garden, res):
    garden[0].update(name="Dusk", palette=["red"], speed=0.5)
    spot(garden)["color"] = "gold"
    ops, _ = hue.plan(garden, res)
    assert [(method, body.keys()) for method, _, _, body, _ in ops] == [
        ("PUT", {"metadata", "actions", "palette", "speed"})]
    assert ops[0][3]["metadata"] == {"name": "Dusk"} and ops[0][3]["speed"] == 0.5
    assert ops[0][3]["palette"] == {  # dimming and color_temperature as they were; never effects next to effects_v2
        "color": [{"color": {"xy": {"x": 0.675, "y": 0.32}}, "dimming": {"brightness": 100.0}}],
        "dimming": [], "color_temperature": [], "effects_v2": []}
    assert ops[0][4] == 'scene "Evening" in "Garden": rename to "Dusk", change 1 of 2 lights, palette, speed 0.5'


def test_adding_and_removing_lights(tmp_path, res):
    want = hue.load(write(tmp_path, hue.export_scenes(sample_snapshot(), [uid("newscene")])))
    want[0]["lights"] = {uid("kit1/light"): {"brightness": 50}}
    assert hue.plan(want, res)[0] == [(
        "PUT", "scene", uid("newscene"),
        {"actions": [{"target": target("kit1"), "action": {"on": {"on": True}, "dimming": {"brightness": 50}}}]},
        'scene "New scene" in "Kitchen": add 1 light, remove 1 light')]


def test_a_scene_without_id_changes_the_scene_of_its_name(garden, res):
    del garden[0]["id"]
    assert hue.check(garden, res) == [
        'scene "Evening" in "Garden" has no id: it changes the existing scene of that name']
    assert hue.plan(garden, res) == ([], [])  # so a file that creates a scene creates it once
    garden[0]["speed"] = 0.5
    assert hue.plan(garden, res)[0][0][:3] == ("PUT", "scene", uid("evening"))


def test_a_scene_without_id_must_name_one_scene(garden, res):
    res[uid("evening2")] = scene("evening2", "Evening", "garden")
    del garden[0]["id"]
    with pytest.raises(SystemExit, match='"Garden" has 2 scenes of that name: add the id of the one to change'):
        hue.check(garden, res)


@pytest.mark.parametrize("edit, message", [
    (lambda w: w[0].update(group=uid("kit1")), "isn't a room or zone"),
    (lambda w: w[0].update(group=uid("kitchen")), "that scene is in \"Garden\", and a scene can't move"),
    (lambda w: w[0].update(id=uid("natural")), "is a smart scene"),
    (lambda w: w[0].update(id=uid("gone")), "leave the id out to create one"),
    (lambda w: w[0].update(name="x" * 33), "must be text of 1-32 bytes"),
    (lambda w: w[0].update(colour="red"), "unknown key colour"),
    (lambda w: w[0].update(speed=2), "speed must be a number from 0 to 1"),
    (lambda w: w[0].update(palette=["chartreuse"]), "palette: bad color chartreuse"),
    (lambda w: w[0].update(palette="red"), "isn't a list of colors"),
    (lambda w: w[0].update(lights={}), "no lights"),
    (lambda w: lights(w).update({uid("garden1"): {}}), "unknown light"),  # a device's id, not its light's
    (lambda w: lights(w).update({uid("kit1/light"): {}}), "\"Kit l1\" isn't in \"Garden\""),
    (lambda w: w.append(cozy("downstairs", "kit2", {})), "\"Kitchen pendant\" isn't in \"Downstairs\""),
    (lambda w: w.append(copy.deepcopy(w[0])), "listed more than once"),
    (lambda w: w.extend([cozy("garden", "garden2", {})] * 2), "listed more than once"),
    (lambda w: spot(w).update(dim=3), "unknown key dim"),
    (lambda w: spot(w).update(on="yes"), "on must be true or false"),
    (lambda w: spot(w).update(brightness=101), "brightness must be a number from 0 to 100"),
    (lambda w: spot(w).update(brightness=True), "brightness must be a number from 0 to 100"),
    (lambda w: spot(w).update(effect_speed=2), "effect_speed must be a number from 0 to 1"),
    (lambda w: spot(w).update(color=[0.5, 1.5]), "bad color"),
    (lambda w: spot(w).update(mirek=300), "give one of color, mirek, gradient or effect"),
    (lambda w: string(w).update(effect="sparkle"), "give one of color, mirek, gradient or effect"),
    (lambda w: spot(w).update(mode="random_pixelated"), "mode goes with gradient"),
    (lambda w: string(w).update(effect_speed=0.5), "effect_speed goes with effect"),
    (lambda w: spot(w).update(effect="glisten"), "effect must be one of candle, fire, sparkle"),
    (lambda w: spot(w).update(effect="no_effect"), "effect must be one of candle, fire, sparkle"),
    (lambda w: string(w).update(gradient=["red"]), "a gradient takes 2 to 5 colors"),
    (lambda w: string(w).update(gradient=["red"] * 6), "a gradient takes 2 to 5 colors"),
    (lambda w: string(w).update(mode="sideways"), "mode must be one of"),
    (lambda w: lights(w).update({uid("garden2/light"): {"gradient": ["red", "blue"]}}), "can't show gradients"),
    (lambda w: w.append(cozy("kitchen", "kit2", {"color": "red"})), "can't show colors"),
    (lambda w: w.append(cozy("kitchen", "kit2", {"mirek": 500})), "mirek must be a whole number from 153 to 454"),
    (lambda w: w.append(cozy("kitchen", "kit2", {"effect": "candle"})), "can't show effects"),
])
def test_invalid_scene_files_are_refused(garden, res, edit, message):
    edit(garden)
    with pytest.raises(SystemExit, match=message):
        hue.check(garden, res)


@pytest.mark.parametrize("text", [
    "- Evening\n",
    "- {name: Evening, group: g}\n",
    "- {name: Evening, group: g, lights: [l]}\n",
    "- {name: Evening, group: g, lights: {l: 1}}\n",
    "- {id: [i], name: Evening, group: g, lights: {}}\n",
])
def test_malformed_scene_files_are_refused(tmp_path, text):
    with pytest.raises(SystemExit, match="scene 1 needs a name, a group and lights"):
        hue.load(write(tmp_path, text))


def test_a_light_can_be_off_in_a_scene(tmp_path, res):
    # YAML 1.1 reads a bare `on` as true: PyYAML reads {on: false} as {True: False}.
    text = f"- {{name: Night, group: {uid('garden')}, lights: {{{uid('garden2/light')}: {{on: false}}}}}}\n"
    want = hue.load(write(tmp_path, text))
    assert hue.check(want, res) == []
    assert hue.plan(want, res)[0][0][3]["actions"][0]["action"] == {"on": {"on": False}}


def test_colors_can_be_named(res):
    want = [cozy("garden", "garden2", {"color": "warm white"})]
    assert hue.plan(want, res)[0][0][3]["actions"][0]["action"]["color"] == {"xy": {"x": 0.4598, "y": 0.4105}}


def test_named_colors_are_inside_gamut_c():
    # The corners of gamut C, which recent color lights have, counterclockwise: a point inside is left of each side.
    corners = [(0.6915, 0.3083), (0.17, 0.7), (0.1532, 0.0475)]
    for x, y in hue.COLORS.values():
        for (ax, ay), (bx, by) in zip(corners, corners[1:] + corners[:1]):
            assert (bx - ax) * (y - ay) - (by - ay) * (x - ax) >= 0


def test_a_new_scene_needs_a_name(res):
    with pytest.raises(SystemExit, match="bad name"):
        hue.check([cozy("kitchen", "kit1", {}) | {"name": ""}], res)


def test_brightness_needs_a_light_that_dims(res):
    del res[uid("kit1/light")]["dimming"]  # like a smart plug: on or off
    with pytest.raises(SystemExit, match="can't be dimmed"):
        hue.check([cozy("kitchen", "kit1", {"brightness": 50})], res)


def test_a_palette_edit_keeps_each_colors_brightness(garden, res):
    for color, brightness in zip(res[uid("evening")]["palette"]["color"], (40.0, 60.0)):
        color["dimming"] = {"brightness": brightness}
    garden[0]["palette"][1] = "green"
    body = hue.plan(garden, res)[0][0][3]
    assert [c["dimming"]["brightness"] for c in body["palette"]["color"]] == [40.0, 60.0]


def test_one_file_can_rename_a_scene_and_reuse_its_name(garden, res):
    garden[0]["name"] = "Evening (old)"
    garden.append({"name": "Evening", "group": uid("garden"), "lights": {uid("garden2/light"): {"color": "gold"}}})
    assert hue.check(garden, res) == []
    ops, _ = hue.plan(garden, res)
    assert [method for method, *_ in ops] == ["PUT", "POST"]
    res[uid("evening")]["metadata"].update(ops[0][3]["metadata"])  # as the bridge would have them
    res[uid("new")] = {"id": uid("new")} | ops[1][3]
    assert hue.plan(garden, res) == ([], [])


def test_a_scene_is_found_by_name_whatever_its_case(garden, res):
    del garden[0]["id"]
    garden[0]["name"] = "evening"
    assert hue.check(garden, res) == [
        'scene "evening" in "Garden" has no id: it changes the existing scene of that name']
    assert [(method, rid) for method, _, rid, *_ in hue.plan(garden, res)[0]] == [("PUT", uid("evening"))]


def test_a_scene_file_warns_about_a_name_its_room_would_hold_twice(garden, res):
    garden.append({k: v for k, v in garden[0].items() if k != "id"})  # a copy, its new name forgotten
    assert hue.check(garden, res) == ["scene 'Evening' is used more than once in 'Garden'"]


@pytest.mark.parametrize("text", ['name: "Evening"\ngroup: x\nlights: {}\n', "# only a comment\n"])
def test_a_file_of_neither_kind_says_what_each_needs(tmp_path, text):
    with pytest.raises(SystemExit, match="neither a scene file .* nor a layout file"):
        hue.load(write(tmp_path, text))


def test_scenes_can_be_exported_from_a_snapshot(tmp_path, capsys):
    path = tmp_path / "backup.json"
    path.write_text(json.dumps(sample_snapshot()), encoding="utf-8")
    hue.main("scenes", str(path), uid("garden"))
    assert capsys.readouterr().out == hue.export_scenes(sample_snapshot(), [uid("garden")])


# --- Writing ------------------------------------------------------------------

def bridge_answering(*replies):
    replies = list(replies)

    def answer(request):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply
    return httpx.Client(base_url="https://bridge", transport=httpx.MockTransport(answer)), replies


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(hue.time, "sleep", lambda seconds: None)


def test_put_retries_when_the_bridge_is_busy():
    client, replies = bridge_answering(httpx.Response(429), httpx.Response(200, json={"data": [], "errors": []}))
    hue.send(client, "PUT", "light", "x", {})
    assert replies == []


def test_put_gives_up_when_the_bridge_stays_busy():
    client, replies = bridge_answering(*(httpx.Response(503) for _ in range(4)))
    with pytest.raises(SystemExit, match="503"):
        hue.send(client, "PUT", "light", "x", {})
    assert replies == []  # four tries, then it stops


def test_put_stops_on_errors_in_a_successful_reply():
    client, _ = bridge_answering(httpx.Response(200, json={"data": [], "errors": [{"description": "invalid value"}]}))
    with pytest.raises(SystemExit, match="invalid value"):
        hue.send(client, "PUT", "light", "x", {})


def test_put_stops_when_the_bridge_is_unreachable():
    client, _ = bridge_answering(httpx.ConnectError("no route to host"))
    with pytest.raises(SystemExit, match="Stopped. Run apply again"):
        hue.send(client, "PUT", "light", "x", {})


def fake_bridge(monkeypatch, tmp_path, v1_status=200, sticks=True, extra=()):
    """The sample home, plus `extra` resources, on a pretend bridge that applies POSTs, PUTs and DELETEs, or accepts
    and ignores them if not `sticks`. Returns a log of (method, backup on disk)."""
    v2, log = sample_snapshot()["v2"] + list(extra), []

    def answer(request):
        log.append((request.method, any(tmp_path.glob("snapshots/*.json"))))
        if request.method == "POST":
            new = {"id": str(uuid.uuid4())} | json.loads(request.content)
            assert request.url.path == f"/clip/v2/resource/{new['type']}"  # a collection: no id
            if sticks:
                v2.append(new)
            return httpx.Response(200, json={"data": [{"rid": new["id"], "rtype": new["type"]}], "errors": []})
        rid = request.url.path.rsplit("/", 1)[1]
        if request.method == "PUT" and sticks:
            target = next(r for r in v2 if r["id"] == rid)
            for field, value in json.loads(request.content).items():
                target[field] = target["metadata"] | value if field == "metadata" else value
        if request.method == "DELETE" and sticks:
            v2[:] = [r for r in v2 if r["id"] != rid]
        if request.url.path.startswith("/api/"):
            return httpx.Response(v1_status, json={
                "config": {"whitelist": {KEY: {"name": "hue-tidy#cli"}, PHONE: {"name": "Hue#iPhone"}}},
                "scenes": {"1": {"name": "Relax", "owner": PHONE}},
                "schedules": {"1": {"command": {"address": f"/api/{PHONE}/groups/0/action"}}}})
        return httpx.Response(200, json={"data": v2, "errors": []})
    monkeypatch.setattr(hue, "bridge", lambda: httpx.Client(
        base_url="https://bridge", headers={"hue-application-key": KEY}, transport=httpx.MockTransport(answer)))
    monkeypatch.setattr(hue, "SNAPSHOTS", tmp_path / "snapshots")
    return log


def test_apply_writes_only_with_yes_and_only_after_a_backup(monkeypatch, tmp_path, capsys):
    log = fake_bridge(monkeypatch, tmp_path)
    path = write(tmp_path, hue.export(sample_snapshot(), "x").replace('"Kit l1"', '"Kitchen ceiling 1"', 1))
    hue.apply(path, write=False)
    assert {method for method, _ in log} == {"GET"}
    hue.apply(path, write=True)
    assert [entry for entry in log if entry[0] == "PUT"] == [("PUT", True)]
    assert "Verified: the bridge matches the file." in capsys.readouterr().out


def test_apply_reports_changes_that_did_not_stick(monkeypatch, tmp_path):
    fake_bridge(monkeypatch, tmp_path, sticks=False)
    path = write(tmp_path, hue.export(sample_snapshot(), "x").replace('"Kit l1"', '"Kitchen ceiling 1"', 1))
    with pytest.raises(SystemExit, match='does not match the file yet:\n  device "Kit l1" → "Kitchen ceiling 1"'):
        hue.apply(path, write=True)


def deleting_relax(tmp_path):
    """A layout file that deletes Relax, which the kitchen dial uses, replacing it with New scene."""
    snap = sample_snapshot()
    snap["v2"].append(switch_using("relax"))
    lines = hue.export(snap, "x").splitlines(keepends=True)
    text = "".join(line for line in lines if not line.startswith(f'  {uid("relax")}: "Relax"'))
    return write(tmp_path, text + f'  {uid("relax")}: {{name: "Relax", replace_with: {uid("newscene")}}}\n')


def test_apply_deletes_a_scene_only_after_its_replacement_is_written(monkeypatch, tmp_path, capsys):
    log = fake_bridge(monkeypatch, tmp_path, extra=[switch_using("relax")])
    hue.apply(deleting_relax(tmp_path), write=True)
    methods = [method for method, _ in log]
    assert [m for m in methods if m != "GET"] == ["PUT", "DELETE"]
    assert "GET" in methods[methods.index("PUT"):methods.index("DELETE")]  # read again before deleting
    assert "Verified: the bridge matches the file." in capsys.readouterr().out


def test_apply_deletes_nothing_when_a_replacement_did_not_stick(monkeypatch, tmp_path):
    log = fake_bridge(monkeypatch, tmp_path, sticks=False, extra=[switch_using("relax")])
    with pytest.raises(SystemExit, match='Still in use, so no scene was deleted:\n  delete scene "Relax" in '
                                         '"Kitchen": used by automation "Kitchen dial"'):
        hue.apply(deleting_relax(tmp_path), write=True)
    assert "DELETE" not in [method for method, _ in log]


def test_snapshots_keep_connected_apps_but_not_their_keys(monkeypatch, tmp_path):
    fake_bridge(monkeypatch, tmp_path)
    v1 = hue.fetch(hue.bridge())["v1"]
    assert v1["config"]["whitelist"] == [{"name": "hue-tidy#cli"}, {"name": "Hue#iPhone"}]
    assert v1["scenes"]["1"]["owner"] == "<key of whitelist[1]>"  # a key also marks what its app made
    assert v1["schedules"]["1"]["command"]["address"] == "/api/<key of whitelist[1]>/groups/0/action"
    assert KEY not in json.dumps(v1) and PHONE not in json.dumps(v1)


def test_errors_never_show_the_api_key(monkeypatch, tmp_path):
    fake_bridge(monkeypatch, tmp_path, v1_status=503)
    with pytest.raises(SystemExit) as stop:
        hue.main("snapshot")
    assert "503" in str(stop.value) and KEY not in str(stop.value)


def test_commands_need_pairing_first(monkeypatch, tmp_path):
    monkeypatch.setattr(hue, "ENV", tmp_path / ".env")
    with pytest.raises(SystemExit, match="Not paired yet"):
        hue.bridge()


def test_a_hand_edited_env_file(monkeypatch, tmp_path):
    monkeypatch.setattr(hue, "ENV", tmp_path / ".env")
    hue.ENV.write_text(f"# my bridge\nHUE_BRIDGE=10.0.0.2\nHUE_ID=001788fffe000000\n\nHUE_KEY={KEY}\n")
    with hue.bridge() as client:
        assert client.headers["hue-application-key"] == KEY
    hue.ENV.write_text(f"HUE_BRIDGE=10.0.0.2\nHUE_KEY={KEY}\n")
    with pytest.raises(SystemExit, match="has no HUE_ID"):
        hue.bridge()


def test_a_bridge_connection_is_checked_against_the_paired_bridge():
    hook = hue.client("10.0.0.2", "001788fffe000000").event_hooks["request"][0]
    request = httpx.Request("GET", "https://10.0.0.2/clip/v2/resource")
    hook(request)
    assert request.extensions["sni_hostname"] == "001788fffe000000"  # the name its certificate must carry


def test_pairing_that_gets_an_odd_answer(monkeypatch):
    monkeypatch.setattr(hue.httpx, "get", lambda *args, **kwargs: httpx.Response(200, json={"bridgeid": "ABC"}))
    monkeypatch.setattr(hue, "client", lambda *args: httpx.Client(
        base_url="https://bridge", transport=httpx.MockTransport(lambda request: httpx.Response(200, json={}))))
    with pytest.raises(SystemExit, match="didn't answer the pairing request like a Hue bridge. Nothing was saved."):
        hue.pair("10.0.0.3")


@pytest.mark.parametrize("args", [("apply", "--yes", "layout.yaml"), ("apply", "layout.yaml", "--dry-run"),
                                  ("scenes", "backup.json"), ("diff", "one.json"), ("snapshot", "x"),
                                  ("export", "a.json", "b"), ("pair", "10.0.0.2", "extra")])
def test_commands_given_the_wrong_arguments_show_the_usage(args):
    with pytest.raises(SystemExit, match="uv run hue.py apply FILE"):
        hue.main(*args)


def test_help_is_not_an_error(capsys):
    hue.main("--help")
    assert "uv run hue.py apply FILE" in capsys.readouterr().out


def test_ctrl_c_never_ends_in_a_traceback(monkeypatch):
    def interrupted(*args):
        raise KeyboardInterrupt
    monkeypatch.setattr(hue, "apply", interrupted)
    with pytest.raises(SystemExit, match="Interrupted.\nIf apply was writing, run it again"):
        hue.main("apply", "layout.yaml", "--yes")


def test_pairing_with_something_that_is_not_a_bridge(monkeypatch):
    monkeypatch.setattr(hue.httpx, "get", lambda *args, **kwargs: httpx.Response(200, text="<html>Sign in</html>"))
    with pytest.raises(SystemExit, match="doesn't answer like a Hue bridge"):
        hue.pair("10.0.0.3")


def test_apply_creates_a_scene_once(monkeypatch, tmp_path, capsys):
    log = fake_bridge(monkeypatch, tmp_path)
    path = write(tmp_path, f'- name: "Gilded"\n  group: {uid("garden")}\n  lights:\n'
                           f'    {uid("garden2/light")}: {{brightness: 60, color: gold}}\n')
    hue.apply(path, write=True)
    assert [entry for entry in log if entry[0] != "GET"] == [("POST", True)]
    assert "Verified: the bridge matches the file." in capsys.readouterr().out
    hue.apply(path, write=True)  # the second run finds the scene by its name
    out = capsys.readouterr().out
    assert '⚠ scene "Gilded" in "Garden" has no id: it changes the existing scene of that name' in out
    assert "No changes" in out and [method for method, _ in log if method != "GET"] == ["POST"]
