"""Scene files: export, create and edit scenes, and what's checked before a write."""
import copy
import json

import pytest

import hue
from home import EVENING, ROOT, sample_snapshot, scene, target, uid, write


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
