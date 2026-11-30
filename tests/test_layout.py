"""Layout files: export, planning, validation, and deleting and swapping scenes."""
import copy

import pytest

import hue
from home import ROOT, delete, descriptions, move, sample_snapshot, scene, switch_using, uid, write


EXAMPLE = ROOT / "examples" / "layout.example.yaml"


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
