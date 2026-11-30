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


def device(key, name, product, model, archetype, *, light=True, online=True, zigbee=True):
    services = [{"rid": uid(f"{key}/zigbee"), "rtype": "zigbee_connectivity"}] if zigbee else []
    services += [{"rid": uid(f"{key}/light"), "rtype": "light"}] if light else []
    yield {"id": uid(key), "type": "device", "metadata": {"name": name, "archetype": archetype},
           "product_data": {"product_name": product, "model_id": model}, "services": services}
    if zigbee:
        yield {"id": uid(f"{key}/zigbee"), "type": "zigbee_connectivity",
               "status": "connected" if online else "connectivity_issue"}
    if light:
        yield {"id": uid(f"{key}/light"), "type": "light", "owner": {"rid": uid(key), "rtype": "device"}}


def group(rtype, key, name, archetype, children, child_rtype):
    return {"id": uid(key), "type": rtype, "metadata": {"name": name, "archetype": archetype},
            "children": [{"rid": uid(c), "rtype": child_rtype} for c in children]}


def scene(key, name, room, lights):
    return {"id": uid(key), "type": "scene", "metadata": {"name": name}, "group": {"rid": uid(room), "rtype": "room"},
            "actions": [{"target": {"rid": uid(f"{l}/light"), "rtype": "light"}, "action": {"on": {"on": True}}}
                        for l in lights]}


def sample_snapshot() -> dict:
    v2 = [{"id": uid("bridge"), "type": "device", "metadata": {"name": "Hue Bridge", "archetype": "bridge_v3"},
           "product_data": {"product_name": "Hue Bridge Pro", "model_id": "BSB003"},
           "services": [{"rid": uid("bridge/svc"), "rtype": "bridge"}]}]
    v2 += device("kit1", "Kit l1", "Hue color downlight", "LCD007", "recessed_ceiling")
    v2 += device("kit2", "Kitchen pendant", "Hue white ambiance bulb", "LTA004", "pendant_round")
    v2 += device("lr1", "LR lamp", "Hue color lamp", "LCA005", "classic_bulb")
    v2 += device("hall1", "Hallway ceiling", "Hue color downlight", "LCD007", "recessed_ceiling", online=False)
    v2 += device("dimmer", "Hue dimmer switch 1", "Hue dimmer switch", "RWL022", "unknown_archetype", light=False)
    v2 += device("tap", "Hue tap switch 1", "Hue tap switch", "ZGPSWITCH", "unknown_archetype",
                 light=False, zigbee=False)
    v2 += [
        group("room", "kitchen", "Kitchen", "kitchen", ["kit1", "kit2"], "device"),
        group("room", "living", "Living room", "living_room", ["lr1"], "device"),
        group("room", "hallway", "Hallway", "hallway", ["hall1"], "device"),
        group("zone", "downstairs", "Downstairs", "downstairs", ["kit1/light", "lr1/light"], "light"),
        scene("relax", "Relax", "kitchen", ["kit1", "kit2"]),
        scene("newscene", "New scene", "kitchen", ["kit2"]),
        scene("read", "Read", "living", ["lr1"]),
        {"id": uid("natural"), "type": "smart_scene", "metadata": {"name": "Natural light"},
         "group": {"rid": uid("hallway"), "rtype": "room"}},
        {"id": uid("schedule"), "type": "behavior_script", "metadata": {"name": "Schedule"}},
        {"id": uid("goodnight"), "type": "behavior_instance", "metadata": {"name": "Good Night"}, "enabled": True,
         "script_id": uid("schedule"),
         "configuration": {"where": [{"group": {"rid": uid("living"), "rtype": "room"}}]}},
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


@pytest.mark.parametrize("odd", ["\n", "\r", "\x85", "\u2028", "\u2029", "\x7f", "\x9b", "\x1b"])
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
    assert [(rtype, body) for rtype, _, body, _ in ops] == [
        ("room", {"metadata": {"name": "Kitchen", "archetype": "dining"}}),
        ("device", {"metadata": {"name": "Kitchen ceiling 1"}}),
        ("scene", {"metadata": {"name": "Pendant only"}}),
        ("behavior_instance", {"metadata": {"name": "Midnight off"}, "enabled": False}),
    ]


def test_move_removes_from_the_old_room_before_adding_to_the_new_one(want, res):
    move(want, "kit2", "kitchen", "living")
    ops, warnings = hue.plan(want, res)
    assert descriptions(ops) == ['"Kitchen": remove "Kitchen pendant"', '"Living room": add "Kitchen pendant"']
    assert ops[0][2] == {"children": [{"rid": uid("kit1"), "rtype": "device"}]}
    assert {c["rid"] for c in ops[1][2]["children"]} == {uid("lr1"), uid("kit2")}
    assert warnings == [
        'taking "Kitchen pendant" out of "Kitchen" affects 2 scenes: New scene, Relax',
        'adding "Kitchen pendant" to "Living room" affects 1 scene, 1 automation: Good Night, Read',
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
    assert ops[0][2] == {"children": [{"rid": uid("kit1/light"), "rtype": "light"}]}
    assert warnings == []  # nothing in the sample home uses the zone


def test_scene_deleted_on_the_bridge_is_skipped(want, res):
    del res[uid("read")]
    assert hue.check(want, res) == [f"scene {uid('read')} is no longer on the bridge; skipped"]
    assert hue.plan(want, res) == ([], [])


def test_rollback_restores_the_original_names(want, res):
    renamed = copy.deepcopy(res)
    renamed[uid("kit1")]["metadata"]["name"] = "Kitchen ceiling 1"
    assert hue.plan(want, renamed)[0] == [
        ("device", uid("kit1"), {"metadata": {"name": "Kit l1"}}, 'device "Kitchen ceiling 1" → "Kit l1"')]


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
    assert hue.plan(want, res) == ([("scene", uid("newscene"), None, 'delete scene "New scene" in "Kitchen"')], [])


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
    assert ops[0][2] == {"configuration": switch_using("newscene")["configuration"]}
    assert ops[-1][2] is None


def test_a_smart_scene_is_pointed_to_the_replacement(want, res):
    def slots(key):
        return [{"timeslots": [{"target": {"rid": uid(key), "rtype": "scene"}}]}]
    res[uid("natural")]["week_timeslots"] = slots("relax")
    delete(want, "relax", replace_with="newscene")
    assert hue.check(want, res, {}) == []
    assert hue.plan(want, res)[0][0] == ("smart_scene", uid("natural"), {"week_timeslots": slots("newscene")},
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
    res[uid("evening")] = scene("evening", "Evening", "hallway", ["hall1"])
    res[uid("natural")]["week_timeslots"] = [{"timeslots": [{"target": {"rid": uid("evening"), "rtype": "scene"}}]}]
    want["delete"][uid("evening")] = None  # listed first, so only the sort can put the smart scene first
    delete(want, "natural")
    assert hue.check(want, res, {}) == []
    assert descriptions(hue.plan(want, res)[0]) == ['delete smart scene "Natural light" in "Hallway"',
                                                    'delete scene "Evening" in "Hallway"']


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
    want = hue.load(write(tmp_path, hue.export(sample_snapshot(), "x").split("\ndelete:")[0]))
    assert want["delete"] == {} and hue.plan(want, res) == ([], [])


def test_delete_lines_load_as_the_scene_that_replaces_each(tmp_path):
    text = hue.export(sample_snapshot(), "x") + '  a: "Relax"\n  b: {name: "Read", replace_with: c}\n'
    assert hue.load(write(tmp_path, text))["delete"] == {"a": None, "b": "c"}


def test_a_malformed_delete_line_is_refused(tmp_path):
    text = hue.export(sample_snapshot(), "x") + "  x: {replace_with: 1}\n"
    with pytest.raises(SystemExit, match="each line under delete needs"):
        hue.load(write(tmp_path, text))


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
    hue.send(client, "light", "x", {})
    assert replies == []


def test_put_gives_up_when_the_bridge_stays_busy():
    client, replies = bridge_answering(*(httpx.Response(503) for _ in range(4)))
    with pytest.raises(SystemExit, match="503"):
        hue.send(client, "light", "x", {})
    assert replies == []  # four tries, then it stops


def test_put_stops_on_errors_in_a_successful_reply():
    client, _ = bridge_answering(httpx.Response(200, json={"data": [], "errors": [{"description": "invalid value"}]}))
    with pytest.raises(SystemExit, match="invalid value"):
        hue.send(client, "light", "x", {})


def test_put_stops_when_the_bridge_is_unreachable():
    client, _ = bridge_answering(httpx.ConnectError("no route to host"))
    with pytest.raises(SystemExit, match="Stopped. Run apply again"):
        hue.send(client, "light", "x", {})


def fake_bridge(monkeypatch, tmp_path, v1_status=200, sticks=True, extra=()):
    """The sample home, plus `extra` resources, on a pretend bridge that applies PUTs and DELETEs, or accepts and
    ignores them if not `sticks`. Returns a log of (method, backup on disk)."""
    v2, log = sample_snapshot()["v2"] + list(extra), []

    def answer(request):
        log.append((request.method, any(tmp_path.glob("snapshots/*.json"))))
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
    text = hue.export(snap, "x").replace(f'  {uid("relax")}: "Relax"  # Kitchen\n', "")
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


def test_pairing_with_something_that_is_not_a_bridge(monkeypatch):
    monkeypatch.setattr(hue.httpx, "get", lambda *args, **kwargs: httpx.Response(200, text="<html>Sign in</html>"))
    with pytest.raises(SystemExit, match="doesn't answer like a Hue bridge"):
        hue.pair("10.0.0.3")
