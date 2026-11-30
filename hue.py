#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx>=0.27", "pyyaml>=6"]
# ///
"""Tidy a Philips Hue setup through the bridge's local API.

    uv run hue.py pair HOST            run this, then press the bridge's link button
    uv run hue.py snapshot             save a full v1 + v2 backup to snapshots/
    uv run hue.py export [SNAPSHOT]    print your home as editable YAML (live, or from a snapshot)
    uv run hue.py apply FILE [--yes]   show what FILE would change; write it with --yes

apply renames things, moves devices between rooms, edits zone lights, changes room and
zone icons, toggles automations, and deletes the scenes listed under delete:. It never
creates anything, and never deletes a scene that something uses without first pointing
that to the scene you name to replace it.

To roll back, export an old snapshot and apply it. That restores names, rooms, zones,
icons and enabled flags, but not deleted scenes, nor the scene or MotionAware settings
the bridge drops when a light leaves a room or zone; apply warns about those before it writes.
"""
import json
import re
import ssl
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import httpx
import yaml

HERE = Path(__file__).parent
ENV, SNAPSHOTS, CA = HERE / ".env", HERE / "snapshots", HERE / "hue-ca.pem"
ARCHETYPES = """living_room kitchen dining bedroom kids_bedroom bathroom nursery recreation office gym
    hallway toilet front_door garage terrace garden driveway carport home downstairs upstairs top_floor attic
    guest_room staircase lounge man_cave computer studio music tv reading closet storage laundry_room balcony
    porch barbecue pool other""".split()
# The layout file's sections, and the fields each entry of a section must have.
FIELDS = {"rooms": {"name", "archetype"}, "unassigned": set(), "zones": {"name", "archetype"},
          "scenes": set(), "automations": {"name", "enabled"}}
# What can use a room's or zone's lights, as warnings name it.
USES = {"scene": "scene", "smart_scene": "smart scene", "behavior_instance": "automation",
        "motion_area_configuration": "motion area"}
# Where each kind of resource uses scenes: a field apply can write back with another scene in their place.
SCENE_FIELDS = {"behavior_instance": "configuration", "smart_scene": "week_timeslots"}
STOPPED = "Stopped. Run apply again to see what is left: it only sends what still differs."


# --- Bridge -------------------------------------------------------------------

def tls(check_name: bool = True) -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=CA)  # trust only Signify's Hue root CAs
    ctx.check_hostname = check_name
    return ctx


def client(host: str, bridge_id: str, key: str = "") -> httpx.Client:
    def pin(request: httpx.Request) -> None:
        # A bridge certificate is issued to the bridge id, not to its address: check it against our bridge's id.
        request.extensions["sni_hostname"] = bridge_id

    return httpx.Client(base_url=f"https://{host}", verify=tls(), timeout=15, event_hooks={"request": [pin]},
                        headers={"hue-application-key": key} if key else {})


def bridge() -> httpx.Client:
    """A client for the paired bridge."""
    if not ENV.exists():
        sys.exit("Not paired yet: run `uv run hue.py pair HOST` first.")
    lines = [line for line in ENV.read_text().splitlines() if "=" in line and not line.startswith("#")]
    env = {k.strip(): v.strip() for k, v in (line.split("=", 1) for line in lines)}
    if missing := [k for k in ("HUE_BRIDGE", "HUE_ID", "HUE_KEY") if not env.get(k)]:
        sys.exit(f"{ENV} has no {', '.join(missing)}: run `uv run hue.py pair HOST` again.")
    return client(env["HUE_BRIDGE"], env["HUE_ID"], env["HUE_KEY"])


def pair(host: str) -> None:
    try:
        config = httpx.get(f"https://{host}/api/0/config", verify=tls(check_name=False)).json()
        bridge_id = config["bridgeid"].lower()
    except (ValueError, KeyError, TypeError, AttributeError):  # network and TLS errors are reported by main()
        sys.exit(f"{host} doesn't answer like a Hue bridge. Nothing was saved.")
    print(f"Bridge {bridge_id}: waiting for its link button (2 min)...")
    with client(host, bridge_id) as hue:
        key = new_key(hue)
    write_private(ENV, f"HUE_BRIDGE={host}\nHUE_ID={bridge_id}\nHUE_KEY={key}\n")
    print(f"Paired. Key saved to {ENV}")


def new_key(hue: httpx.Client) -> str:
    """Ask for an API key every 2 seconds until someone presses the bridge's link button, for 2 minutes."""
    for _ in range(60):
        reply = hue.post("/api", json={"devicetype": "hue-tidy#cli"}).json()[0]
        if "success" in reply:
            return reply["success"]["username"]
        time.sleep(2)
    sys.exit(f"Not paired: {reply['error']['description']}")


def fetch(hue: httpx.Client) -> dict:
    """Everything on the bridge: every v2 resource, and the v1 data without its API keys."""
    v2 = hue.get("/clip/v2/resource").raise_for_status().json()["data"]
    v1 = hue.get(f"/api/{hue.headers['hue-application-key']}").raise_for_status().json()
    return {"taken": datetime.now().isoformat(timespec="seconds"), "v2": v2, "v1": without_keys(v1)}


def without_keys(v1):
    """v1 data with the connected apps kept as a list, and each app's API key replaced by <key of whitelist[N]>.
    A key also marks what its app made: the owner of scenes, rules and resourcelinks, and schedule addresses."""
    apps = v1.get("config", {}).get("whitelist") if isinstance(v1, dict) else None
    if not isinstance(apps, dict):
        return v1
    v1["config"]["whitelist"] = list(apps.values())
    text = json.dumps(v1, ensure_ascii=False)
    for n, key in enumerate(apps):
        text = text.replace(key, f"<key of whitelist[{n}]>")
    return json.loads(text)


def write_private(path: Path, text: str) -> None:
    """Write a file only you can read. It is private before anything is written to it."""
    path.touch(mode=0o600)
    path.chmod(0o600)
    path.write_text(text, encoding="utf-8")


def save(snap: dict) -> Path:
    SNAPSHOTS.mkdir(mode=0o700, exist_ok=True)
    path = SNAPSHOTS / f"{snap['taken'].replace(':', '')}.json"
    write_private(path, json.dumps(snap, indent=1, ensure_ascii=False))  # a snapshot describes your home
    return path


def load_snapshot(file: str) -> dict:
    try:
        snap = json.loads(Path(file).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        sys.exit(f"{file} isn't a snapshot file: {error}")
    if not isinstance(snap, dict) or not isinstance(snap.get("v2"), list):
        sys.exit(f"{file} isn't a snapshot file made by `hue.py snapshot`.")
    return snap


def send(hue: httpx.Client, rtype: str, rid: str, body: dict | None) -> None:
    """Send one change, a PUT of `body` or a DELETE when it's None, retrying while the bridge is busy.
    Stop the run on any other failure."""
    for wait in (1, 2, 4, None):
        try:
            reply = hue.request("DELETE" if body is None else "PUT", f"/clip/v2/resource/{rtype}/{rid}", json=body)
        except httpx.HTTPError as error:
            sys.exit(f"  ✗ {error!r}\n{STOPPED}")
        if reply.status_code not in (429, 503) or wait is None:
            break
        time.sleep(wait)  # the bridge is busy: back off and retry
    try:
        errors = reply.json().get("errors")  # the bridge can answer 200 with errors in the body
    except ValueError:
        errors = None
    if reply.is_error or errors:
        sys.exit(f"  ✗ {reply.status_code} {reply.text}\n{STOPPED}")
    time.sleep(1)  # one change per second stays within the bridge's rate limits


# --- Layout: the editable view of the bridge ----------------------------------

def index(snap: dict) -> dict:
    return {r["id"]: r for r in snap["v2"]}


def of_type(res: dict, rtype: str) -> dict:
    return {i: r for i, r in res.items() if r["type"] == rtype}


def name(r: dict) -> str:
    return r.get("metadata", {}).get("name", "")


def mentions(r: dict, *ids: str) -> bool:
    """Whether a resource refers to any of these ids. References sit at a different depth in each kind of
    resource, and in an automation they depend on its script, so this searches the resource's text.
    Ids are UUIDs: nothing else in it can match one."""
    text = json.dumps(r)
    return any(i in text for i in ids)


def devices(res: dict) -> dict:
    """Every device except the bridge itself, which can't belong to a room."""
    return {i: d for i, d in of_type(res, "device").items() if all(s["rtype"] != "bridge" for s in d["services"])}


def members(res: dict, group: dict, rtype: str) -> list[str]:
    """A room's or zone's children of one type, skipping any the bridge no longer has."""
    return [c["rid"] for c in group["children"] if c["rtype"] == rtype and c["rid"] in res]


def scene_group(res: dict, scene: str) -> str:
    """The name of a scene's room or zone ("" if the bridge no longer has it)."""
    return name(res.get(res[scene]["group"]["rid"], {}))


def layout(res: dict) -> dict:
    """The bridge as a layout: the file's five sections, keyed by id (see docs/architecture.md)."""
    rooms = {i: {"name": name(r), "archetype": r["metadata"]["archetype"],
                 "devices": {d: name(res[d]) for d in members(res, r, "device")}}
             for i, r in of_type(res, "room").items()}
    zones = {i: {"name": name(z), "archetype": z["metadata"]["archetype"], "lights": members(res, z, "light")}
             for i, z in of_type(res, "zone").items()}
    roomed = {d for room in rooms.values() for d in room["devices"]}
    return {
        "rooms": rooms,
        "unassigned": {i: name(d) for i, d in devices(res).items() if i not in roomed},
        "zones": zones,
        "scenes": {i: name(s) for i, s in res.items() if s["type"] in ("scene", "smart_scene")},
        "automations": {i: {"name": name(a), "enabled": a["enabled"]}
                        for i, a in of_type(res, "behavior_instance").items()},
    }


def placed(lay: dict) -> list[tuple[str, str]]:
    """Every (device id, name) in a layout's rooms and unassigned section. A device listed twice comes twice."""
    in_rooms = [entry for room in lay["rooms"].values() for entry in room["devices"].items()]
    return in_rooms + list(lay["unassigned"].items())


def groups(lay: dict) -> dict:
    """A layout's rooms and zones, by id."""
    return lay["rooms"] | lay["zones"]


def quote(text: str) -> str:
    """Text as a quoted YAML string."""
    # A JSON string is valid YAML, whatever punctuation it holds, once the characters JSON leaves as they are
    # but YAML doesn't are escaped too: DEL and C1 controls, which YAML refuses or (\x85) reads as a line break,
    # and the line and paragraph separators.
    quoted = json.dumps(text, ensure_ascii=False)
    return re.sub(r"[\x7f-\x9f\u2028\u2029]", lambda m: f"\\u{ord(m[0]):04x}", quoted)


def plain(text) -> str:
    """Text to print unquoted, in a YAML comment or on the terminal. Another app can name things on the bridge:
    a line break in a name would end its comment and add a line to the file, a control character drive
    the terminal."""
    return re.sub(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", " ", str(text))


def heading(key: str, entries) -> str:
    """A YAML key for a mapping or a list, with an explicit {} or [] when it's empty."""
    if entries:
        return f"{key}:"
    return f"{key}: []" if isinstance(entries, list) else f"{key}: {{}}"


def by_name(names: dict) -> list:
    """(id, name) pairs, sorted by name, ignoring case."""
    return sorted(names.items(), key=lambda kv: kv[1].lower())


def about(res: dict, d: str) -> str:
    """A device's comment: its name on the bridge, its product, and whether the bridge can reach it."""
    device, product = res[d], res[d]["product_data"]
    links = [res[s["rid"]] for s in device["services"] if s["rtype"] == "zigbee_connectivity"]
    offline = " · OFFLINE" if any(link.get("status") != "connected" for link in links) else ""
    return f"was {quote(name(device))} · {plain(product['product_name'])} ({plain(product['model_id'])}){offline}"


def export(snap: dict, source: str) -> str:
    """A snapshot as a layout file: every entry keyed by id, with a comment that says what it is."""
    res = index(snap)
    lay = layout(res)
    out = [f"# Hue layout from {plain(source)}",
           "# Rename things, move device lines between rooms, edit zone lights, toggle automations.",
           "# Preview: uv run hue.py apply FILE        Write: uv run hue.py apply FILE --yes"]

    out += ["", heading("rooms", lay["rooms"])]
    for i, room in sorted(lay["rooms"].items(), key=lambda kv: kv[1]["name"].lower()):
        out += [f"  {i}:", f"    name: {quote(room['name'])}", f"    archetype: {room['archetype']}",
                heading("    devices", room["devices"])]
        out += [f"      {d}: {quote(n)}  # {about(res, d)}" for d, n in by_name(room["devices"])]

    out += ["", heading("unassigned", lay["unassigned"])]
    out += [f"  {d}: {quote(n)}  # {about(res, d)}" for d, n in by_name(lay["unassigned"])]

    out += ["", heading("zones", lay["zones"])]
    for i, zone in sorted(lay["zones"].items(), key=lambda kv: kv[1]["name"].lower()):
        out += [f"  {i}:", f"    name: {quote(zone['name'])}", f"    archetype: {zone['archetype']}",
                heading("    lights", zone["lights"])]
        out += [f"      - {light}  # {plain(name(res[res[light]['owner']['rid']]))}" for light in zone["lights"]]

    out += ["", heading("scenes", lay["scenes"])]
    where = {i: plain(scene_group(res, i)) or "NO GROUP" for i in lay["scenes"]}
    for i, n in sorted(lay["scenes"].items(), key=lambda kv: (where[kv[0]].lower(), kv[1].lower())):
        smart = " · smart" if res[i]["type"] == "smart_scene" else ""
        out.append(f"  {i}: {quote(n)}  # {where[i]}{smart}")

    out += ["", heading("automations", lay["automations"])]
    kind = {i: plain(name(res.get(res[i]["script_id"], {})) or res[i]["script_id"]) for i in lay["automations"]}
    for i, a in sorted(lay["automations"].items(), key=lambda kv: (kind[kv[0]], kv[1]["name"].lower())):
        out.append(f"  {i}: {{name: {quote(a['name'])}, enabled: {str(a['enabled']).lower()}}}  # {kind[i]}")

    out += ["", "delete:",
            "  # To delete a scene, move its line here. If something uses it, apply asks which scene",
            "  # of the same room or zone replaces it: {name: \"Old\", replace_with: <scene id>}"]
    return "\n".join(out) + "\n"


# --- Apply: read the file, check it, plan the changes, write them --------------

class StrictLoader(yaml.SafeLoader):
    """A YAML loader that refuses repeated keys instead of silently keeping the last one."""

    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep)  # first, so a key that can't be a dict key fails cleanly
        keys = Counter(self.construct_object(key, deep=deep) for key, _ in node.value)
        if repeated := [k for k, n in keys.items() if n > 1]:
            raise yaml.constructor.ConstructorError(None, None, f"repeated key(s): {repeated}", node.start_mark)
        return mapping


def has_fields(entry, fields: set) -> bool:
    """Whether a layout entry has the fields its section requires. Any entry does when it requires none."""
    return not fields or (isinstance(entry, dict) and fields <= set(entry))


def load(file: Path) -> dict:
    """Read a layout file, refusing anything that isn't shaped like an export."""
    try:
        data = yaml.load(file.read_bytes(), Loader=StrictLoader)  # bytes: PyYAML detects UTF-8 or UTF-16
    except (OSError, ValueError, RecursionError, yaml.YAMLError) as error:  # ValueError: a date like 2024-13-45
        sys.exit(f"Can't read {file}, nothing was written:\n{error}")
    if not isinstance(data, dict) or not set(FIELDS) <= set(data):
        sys.exit(f"{file} needs these sections: {', '.join(FIELDS)}. Nothing was written.")
    want = {"delete": {}} | {k: v or {} for k, v in data.items()}  # files exported before delete: have none
    for section, fields in FIELDS.items():
        entries = want[section]
        if not isinstance(entries, dict) or not all(has_fields(e, fields) for e in entries.values()):
            sys.exit(f"{file}: the {section} section isn't shaped like an export (see examples/). "
                     "Nothing was written.")
    for section, field, kind in (("rooms", "devices", dict), ("zones", "lights", list)):
        for entry in want[section].values():
            entry[field] = entry.get(field) or kind()
            if not (isinstance(entry[field], kind) and all(isinstance(i, str) for i in entry[field])):
                sys.exit(f"{file}: {entry['name']!r} has {field} that aren't shaped like an export. "
                         "Nothing was written.")
    entries = want["delete"]
    if not isinstance(entries, dict) or not all(
            isinstance(e, str) or isinstance(e, dict) and isinstance(e.get("replace_with"), str)
            for e in entries.values()):
        sys.exit(f"{file}: each line under delete needs a scene's name, or {{name: ..., replace_with: <scene id>}}. "
                 "Nothing was written.")
    # All that counts in a line under delete: is the scene it names to replace the deleted one, if any.
    want["delete"] = {i: e["replace_with"] if isinstance(e, dict) else None for i, e in entries.items()}
    return want


def named(lay: dict) -> dict:
    """Every name in a layout, by id: devices, rooms, zones, scenes and automations."""
    return (dict(placed(lay)) | {i: g["name"] for i, g in groups(lay).items()} | lay["scenes"]
            | {i: a["name"] for i, a in lay["automations"].items()})


def valid_name(n) -> bool:
    """The bridge takes names of 1 to 32 bytes."""
    return isinstance(n, str) and 1 <= len(n.encode()) <= 32


def repeated(texts: list[str]) -> list[str]:
    """Names that occur more than once, ignoring case."""
    counts = Counter(t.lower() for t in texts)
    return list({t.lower(): t for t in texts if counts[t.lower()] > 1}.values())


def spoken(text: str) -> list[str]:
    """A name's words as a voice assistant goes by them: without a final number, or generic words like "light"."""
    return [w for w in re.sub(r"[\d\s]+$", "", text).lower().split() if w not in ("light", "lights", "lamp")]


def sounds_like(device: str, group: str) -> bool:
    """Whether a voice assistant may take a device for a room or zone, because the room's name starts with
    the device's once numbers and generic words are set aside ("Foyer light 2" vs "Foyer")."""
    words = spoken(device)
    return bool(words) and spoken(group)[:len(words)] == words


def titled(r: dict) -> str:
    """A resource as messages name it, such as: automation "Midnight off"."""
    return f"{USES.get(r['type'], r['type'])} {quote(name(r))}"


def users(res: dict, deleting) -> dict[str, list[dict]]:
    """What uses each scene being deleted (automations, switches, smart scenes), apart from those scenes.
    Like mentions(), but each resource is turned into text once, however many scenes are deleted."""
    texts = [(r, json.dumps(r)) for i, r in res.items() if i not in deleting]
    return {scene: [r for r, text in texts if scene in text] for scene in deleting}


def v1_users(v1: dict, scene: dict) -> list[str]:
    """The v1 rules, schedules and resourcelinks that use a scene. Other apps make these; apply never writes v1."""
    short = scene.get("id_v1", "").rsplit("/", 1)[-1]
    return [f"v1 {kind[:-1]} {quote(r.get('name', k))}"
            for kind in ("rules", "schedules", "resourcelinks") for k, r in (v1.get(kind) or {}).items()
            if short and mentions(r, f'"{short}"', f"/scenes/{short}")]


def deletion_problems(want: dict, res: dict, v1) -> list[str]:
    """What stops the scenes under delete: from being deleted as the file says."""
    have, found = layout(res), []
    if not isinstance(v1, dict):  # other apps' v1 rules can't be checked
        if any(i in have["scenes"] for i in want["delete"]):
            found.append("the bridge's v1 rules and schedules couldn't be read, so no scene can be deleted")
        v1 = {}
    using = users(res, want["delete"])
    for i, new in want["delete"].items():
        if i in res and i not in have["scenes"]:
            found.append(f"{i} is listed under delete but isn't a scene")
        if i not in have["scenes"]:
            continue  # deleted already: warnings() says so
        room, used = scene_group(res, i), using[i]
        what = f"{titled(res[i])} in {quote(room)}"
        if i in want["scenes"]:
            found.append(f"{what} is listed under both scenes and delete")
        if new is not None and (new in want["delete"] or res.get(new, {}).get("group") != res[i]["group"]
                                or res[new]["type"] != res[i]["type"]):
            found.append(f"{what}: replace_with must be another {USES[res[i]['type']]} of {quote(room)} "
                         "that isn't being deleted")
        if stuck := [titled(r) for r in used if r["type"] not in SCENE_FIELDS] + v1_users(v1, res[i]):
            found.append(f"{what} is used by {', '.join(stuck)}, which apply can't change. "
                         "Make that use another scene in the app that made it, then run apply again")
        elif used and new is None:
            found.append(f"{what} is used by {', '.join(map(titled, used))}. Say which scene of {quote(room)} "
                         f"replaces it there: {{name: {quote(name(res[i]))}, replace_with: <scene id>}}")
    return found


def problems(want: dict, res: dict, v1=None) -> list[str]:
    """What makes a layout file ambiguous or invalid for this bridge. `v1` is the snapshot's v1 data:
    without it, no scene can be deleted."""
    have, known, lights = layout(res), devices(res), of_type(res, "light")
    listed = [d for d, _ in placed(want)]
    found = [f"device {d} is listed {n} times" for d, n in Counter(listed).items() if n > 1]
    found += [f"device {d} ({name(res[d])!r}) is missing from the file" for d in set(known) - set(listed)]
    found += [f"unknown device {d}" for d in set(listed) - set(known)]
    found += [f"room {name(res[i])!r} is missing from the file" for i in set(have["rooms"]) - set(want["rooms"])]
    found += [f"unknown {s} entry {i}" for s in ("rooms", "zones") for i in set(want[s]) - set(have[s])]
    found += [f"{i} is listed under {s} but isn't one"
              for s in ("scenes", "automations") for i in want[s] if i in res and i not in have[s]]
    for zone in want["zones"].values():
        where, counts = f"zone {zone['name']!r}", Counter(zone["lights"])
        found += [f"{where}: unknown light {light}" for light in counts if light not in lights]
        found += [f"{where}: light {light} is listed {n} times" for light, n in counts.items() if n > 1]
    found += [f"automation {a['name']!r}: enabled must be true or false"
              for a in want["automations"].values() if not isinstance(a["enabled"], bool)]

    # Names and icons are checked only where the file changes them, so an unedited export always passes:
    # the bridge can hold values that we would refuse, set by another app or added by a firmware update.
    old_names, old_icons = named(have), {i: g["archetype"] for i, g in groups(have).items()}
    found += [f"{i}: bad name {n!r}: must be text of 1-32 bytes"
              for i, n in named(want).items() if n != old_names.get(i) and not valid_name(n)]
    found += [f"{g['name']!r}: unknown archetype {g['archetype']!r}" for i, g in groups(want).items()
              if g["archetype"] != old_icons.get(i) and g["archetype"] not in ARCHETYPES]
    return found + deletion_problems(want, res, v1)


def warnings(want: dict, res: dict) -> list[str]:
    """What deserves a second look in a valid file: entries gone from the bridge, and names easily confused."""
    have = layout(res)
    device_names, group_names = [n for _, n in placed(want)], [g["name"] for g in groups(want).values()]
    # A scene or automation the bridge has deleted since needs no change: it's skipped.
    gone = [("scene", i) for i in (set(want["scenes"]) | set(want["delete"])) - set(have["scenes"])]
    gone += [("automation", i) for i in set(want["automations"]) - set(have["automations"])]
    found = [f"{kind} {i} is no longer on the bridge; skipped" for kind, i in gone]
    found += [f"{n!r} is used by more than one device" for n in repeated(device_names)]
    found += [f"{n!r} is used by more than one room or zone" for n in repeated(group_names)]
    scene_names = defaultdict(list)  # each room or zone's scene names, once the file is applied
    for i, n in have["scenes"].items():
        if i not in want["delete"]:
            scene_names[res[i]["group"]["rid"]].append(want["scenes"].get(i, n))
    for g, ns in scene_names.items():
        found += [f"scene {n!r} is used more than once in {name(res.get(g, {}))!r}" for n in repeated(ns)]
    for n in sorted(set(device_names)):
        if like := [g for g in group_names if sounds_like(n, g)]:
            found.append(f"device {n!r} sounds like {', '.join(map(repr, like))}")
    return found


def check(want: dict, res: dict, v1=None) -> list[str]:
    """Stop on anything ambiguous or invalid, before a single write. Return warnings that shouldn't block."""
    if found := problems(want, res, v1):
        sys.exit("The file has problems, nothing was written:\n  " + "\n  ".join(found))
    return warnings(want, res)


def names_of(res: dict, ids) -> str:
    """Quoted names, for a description. "-" for none."""
    return ", ".join(quote(name(res[i])) for i in sorted(ids)) or "-"


def owners(res: dict, lights) -> set:
    """The devices these lights belong to."""
    return {res[light]["owner"]["rid"] for light in lights}


def regroup(res: dict, group: str, ids, rtype: str) -> dict:
    """The body that sets a room's or zone's children of one type, keeping the others: we never drop those."""
    others = [c for c in res[group]["children"] if c["rtype"] != rtype]
    return {"children": others + [{"rid": i, "rtype": rtype} for i in ids]}


def side_effects(res: dict, group: str, devs: set, joining: bool = False) -> str:
    """What else changes when these devices' lights leave or join a room or zone, or "" if nothing does."""
    if not any(s["rtype"] == "light" for d in devs for s in res[d]["services"]):
        return ""  # a switch or sensor's room only decides where the app lists it
    ids = devs | {s["rid"] for d in devs for s in res[d]["services"]}
    # Leaving: what in the group uses these lights, plus every automation of the group (it loses them).
    # Joining: everything in the group (the bridge adds the lights to its scenes; its automations gain them).
    hits = [r for r in res.values() if r["type"] in USES and mentions(r, group)
            and (joining or r["type"] == "behavior_instance" or mentions(r, *ids))]
    if not hits:
        return ""
    counts = Counter(r["type"] for r in hits)
    kinds = ", ".join(f"{n} {USES[t]}" + ("s" if n > 1 else "") for t, n in counts.items())
    users = ", ".join(sorted(plain(name(r) or r.get("name") or USES[r["type"]]) for r in hits))
    what = f"adding {names_of(res, devs)} to" if joining else f"taking {names_of(res, devs)} out of"
    return f"{what} {quote(name(res[group]))} affects {kinds}: {users}"


def membership(want: dict, res: dict) -> tuple[list, list[str]]:
    """Room and zone membership changes, and their side effects. Rooms shrink before any grows,
    so a device that moves has left its old room by the time it joins the new one."""
    have, ops, effects = layout(res), [], []
    rooms = [(i, set(have["rooms"][i]["devices"]), set(room["devices"])) for i, room in want["rooms"].items()]
    for i, old, new in rooms:
        if old - new:
            empty = "" if new else " (the room is left empty)"
            ops.append(("room", i, regroup(res, i, sorted(old & new), "device"),
                        f"{quote(name(res[i]))}: remove {names_of(res, old - new)}{empty}"))
            effects.append(side_effects(res, i, old - new))
    for i, old, new in rooms:
        if new - old:
            ops.append(("room", i, regroup(res, i, sorted(new), "device"),
                        f"{quote(name(res[i]))}: add {names_of(res, new - old)}"))
            effects.append(side_effects(res, i, new - old, joining=True))
    for i, zone in want["zones"].items():
        old, new = set(have["zones"][i]["lights"]), set(zone["lights"])
        if old != new:
            added, gone = owners(res, new - old), owners(res, old - new)
            what = f"zone {quote(name(res[i]))}: add {names_of(res, added)}; remove {names_of(res, gone)}"
            ops.append(("zone", i, regroup(res, i, zone["lights"], "light"), what))
            effects += [side_effects(res, i, gone), side_effects(res, i, added, joining=True)]
    return ops, [e for e in effects if e]


def settings(want: dict, res: dict) -> list:
    """Names, room and zone icons, and automations switched on or off: changes that affect nothing else."""
    have, ops = layout(res), []
    old_groups = groups(have)
    for i, g in groups(want).items():
        old, rtype = old_groups[i], res[i]["type"]
        if (g["name"], g["archetype"]) != (old["name"], old["archetype"]):
            what = f"{rtype} {quote(old['name'])} ({old['archetype']}) → {quote(g['name'])} ({g['archetype']})"
            ops.append((rtype, i, {"metadata": {"name": g["name"], "archetype": g["archetype"]}}, what))
    for d, n in placed(want):
        if n != name(res[d]):
            ops.append(("device", d, {"metadata": {"name": n}}, f"device {quote(name(res[d]))} → {quote(n)}"))
    for i, n in want["scenes"].items():
        if i in have["scenes"] and n != have["scenes"][i]:
            what = f"scene {quote(have['scenes'][i])} → {quote(n)} in {quote(scene_group(res, i))}"
            ops.append((res[i]["type"], i, {"metadata": {"name": n}}, what))
    for i, a in want["automations"].items():
        old = have["automations"].get(i)
        if old is None:
            continue
        body, what = {}, []
        if a["name"] != old["name"]:
            body["metadata"] = {"name": a["name"]}
            what.append(f"rename to {quote(a['name'])}")
        if a["enabled"] != old["enabled"]:
            body["enabled"] = a["enabled"]
            what.append("enable" if a["enabled"] else "disable")
        if body:
            ops.append(("behavior_instance", i, body, f"automation {quote(old['name'])}: {', '.join(what)}"))
    return ops


def deletions(want: dict, res: dict) -> tuple[list, list]:
    """The swaps that point whatever uses a scene being deleted to its replacement, and the deletions
    (body None). Smart scenes are deleted first: they can use a scene that is deleted too."""
    swap = {i: new for i, new in want["delete"].items() if i in layout(res)["scenes"]}
    swaps = []
    for r in res.values():
        field = SCENE_FIELDS.get(r["type"])
        if not field or r["id"] in swap:
            continue
        text = json.dumps(r.get(field))
        if old := [i for i, new in swap.items() if new and i in text]:
            for i in old:
                text = text.replace(i, swap[i])  # ids are UUIDs: nothing else in the text can match one
            what = ", ".join(f"{quote(name(res[swap[i]]))} instead of {quote(name(res[i]))}" for i in old)
            swaps.append((r["type"], r["id"], {field: json.loads(text)}, f"{titled(r)}: use {what}"))
    deletes = [(res[i]["type"], i, None, f"delete {titled(res[i])} in {quote(scene_group(res, i))}")
               for i in sorted(swap, key=lambda i: res[i]["type"] != "smart_scene")]
    return swaps, deletes


def plan(want: dict, res: dict) -> tuple[list, list[str]]:
    """Ordered (rtype, id, body, description) changes that turn the bridge into `want`, plus their side effects.
    Scene swaps go first, since each rewrites a whole field as read here; deletions go last."""
    swaps, deletes = deletions(want, res)
    ops, effects = membership(want, res)
    return swaps + ops + settings(want, res) + deletes, effects


def refuse_scenes_in_use(res: dict, deleting, deletes: list) -> None:
    """Stop before deleting a scene that something still uses: deleting it would break or delete that too."""
    using = users(res, deleting)
    used = [f"{what}: used by {', '.join(map(titled, using[i]))}" for _, i, _, what in deletes if using[i]]
    if used:
        sys.exit("✗ Still in use, so no scene was deleted:\n  " + "\n  ".join(used) + f"\n{STOPPED}")


def apply(file: Path, write: bool) -> None:
    want = load(file)
    with bridge() as hue:
        snap = fetch(hue)
        res = index(snap)
        notes = check(want, res, snap["v1"])
        ops, effects = plan(want, res)
        for note in notes + effects:
            print(f"⚠ {note}")
        for *_, what in ops:
            print(f"• {what}")
        if not ops:
            print("No changes: the bridge already matches the file.")
            return
        if not write:
            print(f"\n{len(ops)} change(s). Nothing written; rerun with --yes to apply.")
            return

        print(f"\nBackup: {save(snap)}")
        deletes = [op for op in ops if op[2] is None]  # plan puts them last
        for rtype, rid, body, what in ops:
            if body is None and rid == deletes[0][1]:  # read the bridge again, now that replacements are written
                refuse_scenes_in_use(index(fetch(hue)), want["delete"], deletes)
            print(f"→ {what}")
            send(hue, rtype, rid, body)
        left, _ = plan(want, index(fetch(hue)))
        if left:
            sys.exit("✗ The bridge does not match the file yet:\n  " + "\n  ".join(what for *_, what in left))
        print("Verified: the bridge matches the file.")


# --- CLI ----------------------------------------------------------------------

def main(cmd: str = "", *args: str) -> None:
    try:
        if cmd == "pair" and args:
            pair(args[0])
        elif cmd == "snapshot":
            with bridge() as hue:
                print(save(fetch(hue)))
        elif cmd == "export" and args:
            print(export(load_snapshot(args[0]), args[0]), end="")
        elif cmd == "export":
            with bridge() as hue:
                print(export(fetch(hue), "the live bridge"), end="")
        elif cmd == "apply" and args:
            apply(Path(args[0]), "--yes" in args)
        else:
            sys.exit(__doc__)
    except httpx.HTTPError as error:
        hint = "\nIf apply was writing, run it again to see what is left." if cmd == "apply" else ""
        text = re.sub(r"/api/[\w-]{20,}", "/api/<key>", repr(error))  # a v1 URL holds the API key
        sys.exit(f"Bridge request failed: {text}{hint}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # names and ⚠ • → print the same on every OS
    main(*sys.argv[1:])
