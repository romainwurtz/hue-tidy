"""Commands end to end on a fake bridge: apply --yes writes and verifies, diff, usage, help and Ctrl-C."""
import json

import pytest

import hue
from home import fake_bridge, sample_snapshot, scene, switch_using, uid, write


# --- Writing ------------------------------------------------------------------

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


# --- Swapping scenes -------------------------------------------------------------

def test_apply_swaps_and_verifies(monkeypatch, tmp_path, capsys):
    log = fake_bridge(monkeypatch, tmp_path, extra=[switch_using("relax")])
    text = hue.export(sample_snapshot(), "x").replace("\nswap:\n", f"\nswap:\n  {uid('relax')}: {uid('newscene')}\n")
    hue.apply(write(tmp_path, text), write=True)
    assert [method for method, _ in log if method != "GET"] == ["PUT"]
    assert "Verified: the bridge matches the file." in capsys.readouterr().out


# --- Writing ------------------------------------------------------------------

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


# --- Writing ------------------------------------------------------------------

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
