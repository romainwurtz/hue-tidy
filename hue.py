#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx>=0.27", "pyyaml>=6"]
# ///
"""Tidy a Philips Hue setup through the bridge's local API.

    uv run hue.py pair HOST                run this, then press the bridge's link button
    uv run hue.py snapshot                 save a full v1 + v2 backup to snapshots/
    uv run hue.py export [SNAPSHOT]        print your home as an editable layout file (live, or from a snapshot)
    uv run hue.py scenes [SNAPSHOT] ID...  print scenes, or a room's or zone's, as an editable scene file
    uv run hue.py apply FILE [--yes]       show what a layout or scene file would change; write it with --yes
    uv run hue.py diff OLD NEW             list what changed between two snapshots

A layout file renames things, moves devices between rooms, edits zone lights, changes room
and zone icons, toggles automations, points automations to other scenes, and deletes scenes.
A scene file creates and edits scenes. apply never creates or deletes rooms, zones, devices
or automations, and never deletes a scene that something uses without first pointing that
to the scene you name to replace it.

To roll back, export an old snapshot and apply it. That restores names, rooms, zones,
icons and enabled flags, but not deleted scenes, swaps or scene contents, nor the scene and
MotionAware settings the bridge drops when a light leaves a room or zone; apply warns about
those before it writes. To undo a scene file, export the same scenes from the snapshot
apply saved before it wrote, and apply that; scenes it created stay until you delete them.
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
        try:
            key = new_key(hue)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError):
            sys.exit(f"{host} didn't answer the pairing request like a Hue bridge. Nothing was saved.")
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


def send(hue: httpx.Client, method: str, rtype: str, rid: str | None, body: dict | None) -> None:
    """Send one change (POST creates, so it has no id; DELETE has no body), retrying while the bridge is busy.
    Stop the run on any other failure."""
    path = f"/clip/v2/resource/{rtype}" + (f"/{rid}" if rid else "")
    for wait in (1, 2, 4, None):
        try:
            reply = hue.request(method, path, json=body)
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


def users(res: dict, scenes, deleting=()) -> dict[str, list[dict]]:
    """What uses each of these scenes (automations, switches, smart scenes), apart from the scenes being deleted.
    Like mentions(), but each resource is turned into text once, however many scenes are looked up."""
    texts = [(r, json.dumps(r)) for i, r in res.items() if i not in deleting]
    return {scene: [r for r, text in texts if scene in text and r["id"] != scene] for scene in scenes}


def devices(res: dict) -> dict:
    """Every device except the bridge itself, which can't belong to a room."""
    return {i: d for i, d in of_type(res, "device").items() if all(s["rtype"] != "bridge" for s in d["services"])}


def members(res: dict, group: dict, rtype: str) -> list[str]:
    """A room's or zone's children of one type, skipping any the bridge no longer has."""
    return [c["rid"] for c in group["children"] if c["rtype"] == rtype and c["rid"] in res]


def light_name(res: dict, light: str) -> str:
    """A light's name, which is its device's ("" if the bridge no longer has it)."""
    return name(res.get(res.get(light, {}).get("owner", {}).get("rid"), {}))


def scene_group(res: dict, scene: str) -> str:
    """The name of a scene's room or zone ("" if the bridge no longer has it)."""
    return name(res.get(res[scene]["group"]["rid"], {}))


def titled(r: dict) -> str:
    """A resource as messages name it, such as: automation "Midnight off". Without a name, by its v1 path or id."""
    n = name(r) or r.get("name")  # a motion area's name isn't in its metadata
    return f"{USES.get(r['type'], r['type'])} {quote(n) if n else plain(r.get('id_v1') or r['id'])}"


def titled_in(res: dict, i: str) -> str:
    """A resource as messages name it, with a scene's room or zone, such as: scene "Relax" in "Kitchen"."""
    where = f" in {quote(scene_group(res, i))}" if res[i]["type"] in ("scene", "smart_scene") else ""
    return titled(res[i]) + where


def plural(n: int, word: str) -> str:
    """A count and its noun, such as "1 scene" or "2 scenes"."""
    return f"{n} {word}" + ("" if n == 1 else "s")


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
    # the line and paragraph separators, and the noncharacters U+FFFE and U+FFFF, which YAML refuses.
    quoted = json.dumps(text, ensure_ascii=False)
    return re.sub(r"[\x7f-\x9f\u2028\u2029\ufffe\uffff]", lambda m: f"\\u{ord(m[0]):04x}", quoted)


def plain(text) -> str:
    """Text to print unquoted, in a YAML comment or on the terminal. Another app can name things on the bridge:
    a line break in a name would end its comment and add a line to the file, a control character drive
    the terminal."""
    return re.sub(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\ufffe\uffff]", " ", str(text))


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


def about_scene(scene: dict, used_by: list) -> str:
    """What a scene's comment says after its room or zone, to help decide which scenes to delete: whether it's
    smart, when it was last recalled (from the app, a switch, an automation or by voice), and how many use it."""
    notes = ["smart"] if scene["type"] == "smart_scene" else []
    if "status" in scene:  # smart scenes may have none
        recalled = scene["status"].get("last_recall")
        notes.append(f"last recalled {plain(recalled)[:10]}" if recalled else "never recalled")
    if used_by:
        notes.append(f"used by {len(used_by)}")
    return "".join(f" · {note}" for note in notes)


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
        out += [f"      - {light}  # {plain(light_name(res, light))}" for light in zone["lights"]]

    out += ["", heading("scenes", lay["scenes"])]
    where = {i: plain(scene_group(res, i)) or "NO GROUP" for i in lay["scenes"]}
    using = users(res, lay["scenes"])
    for i, n in sorted(lay["scenes"].items(), key=lambda kv: (where[kv[0]].lower(), kv[1].lower())):
        out.append(f"  {i}: {quote(n)}  # {where[i]}{about_scene(res[i], using[i])}")

    out += ["", heading("automations", lay["automations"])]
    kind = {i: plain(name(res.get(res[i]["script_id"], {})) or res[i]["script_id"]) for i in lay["automations"]}
    for i, a in sorted(lay["automations"].items(), key=lambda kv: (kind[kv[0]], kv[1]["name"].lower())):
        out.append(f"  {i}: {{name: {quote(a['name'])}, enabled: {str(a['enabled']).lower()}}}  # {kind[i]}")

    out += ["", "swap:",
            "  # Point whatever uses a scene (automations, switches, smart scenes) to another scene of the",
            "  # same room or zone, keeping both: <scene id>: <id of the scene to use instead>",
            "", "delete:",
            "  # To delete a scene, move its line here. If something uses it, apply asks which scene",
            "  # of the same room or zone replaces it: {name: \"Old\", replace_with: <scene id>}"]
    return "\n".join(out) + "\n"


# --- Layout files: check them and plan their changes --------------------------

def has_fields(entry, fields: set) -> bool:
    """Whether a layout entry has the fields its section requires. Any entry does when it requires none."""
    return not fields or (isinstance(entry, dict) and fields <= set(entry))


def load_layout(data: dict, file: Path) -> dict:
    """A layout file's contents, refusing anything that isn't shaped like an export."""
    want = {"swap": {}, "delete": {}} | {k: v or {} for k, v in data.items()}  # older files may lack them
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
    if not isinstance(want["swap"], dict) or not all(isinstance(i, str) and isinstance(new, str)
                                                     for i, new in want["swap"].items()):
        sys.exit(f"{file}: each line under swap needs two scene ids: <scene id>: <id of the scene to use instead>. "
                 "Nothing was written.")
    entries = want["delete"]
    if not isinstance(entries, dict) or not all(
            isinstance(i, str)
            and (isinstance(e, str) or isinstance(e, dict) and isinstance(e.get("replace_with"), str))
            for i, e in entries.items()):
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


def v1_users(v1: dict, scene: dict) -> list[str]:
    """The v1 rules, schedules and resourcelinks that use a scene. Other apps make these; apply never writes v1."""
    short = scene.get("id_v1", "").rsplit("/", 1)[-1]
    return [f"v1 {kind[:-1]} {quote(r.get('name', k))}"
            for kind in ("rules", "schedules", "resourcelinks") for k, r in (v1.get(kind) or {}).items()
            if short and mentions(r, f'"{short}"', f"/scenes/{short}")]


def unswappable(v1: dict, scene: dict, used: list[dict]) -> list[str]:
    """What uses a scene that apply can't point to another scene: anything but automations, switches and
    smart scenes, and v1 rules, schedules and resourcelinks."""
    return [titled(r) for r in used if r["type"] not in SCENE_FIELDS] + v1_users(v1, scene)


def can_replace(want: dict, res: dict, old: str, new: str) -> bool:
    """Whether a scene can take another's place wherever it's used: it must be another scene of the same room or
    zone, of the same type, and not under delete: or swap: itself."""
    return (new not in want["delete"] and new not in want["swap"]
            and res.get(new, {}).get("group") == res[old]["group"] and res[new]["type"] == res[old]["type"])


def deletion_problems(want: dict, res: dict, v1) -> list[str]:
    """What stops the scenes under delete: from being deleted as the file says."""
    have, found = layout(res), []
    if not isinstance(v1, dict):  # other apps' v1 rules can't be checked
        if any(i in have["scenes"] for i in want["delete"]):
            found.append("the bridge's v1 rules and schedules couldn't be read, so no scene can be deleted")
        v1 = {}
    using = users(res, want["delete"], want["delete"])
    for i, new in want["delete"].items():
        if i not in have["scenes"]:
            continue  # not a scene: layout_problems() says so; deleted already: layout_warnings() says so
        room, used, what = scene_group(res, i), using[i], titled_in(res, i)
        found += [f"{what} is listed under both {section} and delete" for section in ("scenes", "swap")
                  if i in want[section]]
        if new is not None and not can_replace(want, res, i, new):
            found.append(f"{what}: replace_with must be another {USES[res[i]['type']]} of {quote(room)} "
                         "that isn't being deleted or swapped")
        if stuck := unswappable(v1, res[i], used):
            found.append(f"{what} is used by {', '.join(stuck)}, which apply can't change. "
                         "Make that use another scene in the app that made it, then run apply again")
        elif used and new is None:
            found.append(f"{what} is used by {', '.join(map(titled, used))}. Say which scene of {quote(room)} "
                         f"replaces it there: {{name: {quote(name(res[i]))}, replace_with: <scene id>}}")
    return found


def layout_problems(want: dict, res: dict, v1=None) -> list[str]:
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
    found += [f"{i} is listed under {s} but isn't a scene"
              for s in ("swap", "delete") for i in want[s] if i in res and i not in have["scenes"]]
    found += [f"{titled_in(res, i)} can only be swapped for another {USES[res[i]['type']]} of "
              f"{quote(scene_group(res, i))} that isn't being deleted or swapped"
              for i, new in want["swap"].items() if i in have["scenes"] and not can_replace(want, res, i, new)]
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


def repeated_scene_names(res: dict, scenes: dict) -> list[str]:
    """Names a room or zone would hold more than once (ignoring case), from each scene's (room or zone id, name)."""
    names = defaultdict(list)
    for group, n in scenes.values():
        names[group].append(n)
    return [f"scene {n!r} is used more than once in {name(res.get(g, {}))!r}"
            for g, ns in names.items() for n in repeated(ns)]


def layout_warnings(want: dict, res: dict, v1=None) -> list[str]:
    """What deserves a second look in a valid file: entries gone from the bridge, names easily confused,
    and swaps that change nothing or leave something using the scene."""
    have = layout(res)
    device_names, group_names = [n for _, n in placed(want)], [g["name"] for g in groups(want).values()]
    # A scene or automation the bridge has deleted since needs no change: it's skipped.
    gone = [("scene", i) for i in {*want["scenes"], *want["swap"], *want["delete"]} - set(have["scenes"])]
    gone += [("automation", i) for i in set(want["automations"]) - set(have["automations"])]
    found = [f"{kind} {i} is no longer on the bridge; skipped" for kind, i in gone]
    found += [f"{n!r} is used by more than one device" for n in repeated(device_names)]
    found += [f"{n!r} is used by more than one room or zone" for n in repeated(group_names)]
    found += repeated_scene_names(res, {i: (res[i]["group"]["rid"], want["scenes"].get(i, n))
                                        for i, n in have["scenes"].items() if i not in want["delete"]})
    for n in sorted(set(device_names)):
        if like := [g for g in group_names if sounds_like(n, g)]:
            found.append(f"device {n!r} sounds like {', '.join(map(repr, like))}")
    swapping = [i for i in want["swap"] if i in have["scenes"]]
    using = users(res, swapping, want["delete"])
    for i in swapping:
        if stuck := unswappable(v1 if isinstance(v1, dict) else {}, res[i], using[i]):
            found.append(f"{titled_in(res, i)} stays in use by {', '.join(stuck)}, which apply can't change")
        elif not using[i]:
            found.append(f"{titled_in(res, i)} is under swap, but nothing uses it")
    return found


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
    named_by_kind = defaultdict(list)
    for r in hits:
        named_by_kind[USES[r["type"]]].append(plain(name(r) or r.get("name") or USES[r["type"]]))
    kinds = ", ".join(f"{plural(len(ns), kind)} ({', '.join(sorted(ns))})" for kind, ns in named_by_kind.items())
    what = f"adding {names_of(res, devs)} to" if joining else f"taking {names_of(res, devs)} out of"
    return f"{what} {quote(name(res[group]))} affects {kinds}"


def membership(want: dict, res: dict) -> tuple[list, list[str]]:
    """Room and zone membership changes, and their side effects. Rooms shrink before any grows,
    so a device that moves has left its old room by the time it joins the new one."""
    have, ops, effects = layout(res), [], []
    rooms = [(i, set(have["rooms"][i]["devices"]), set(room["devices"])) for i, room in want["rooms"].items()]
    for i, old, new in rooms:
        if old - new:
            empty = "" if new else " (the room is left empty)"
            ops.append(("PUT", "room", i, regroup(res, i, sorted(old & new), "device"),
                        f"{quote(name(res[i]))}: remove {names_of(res, old - new)}{empty}"))
            effects.append(side_effects(res, i, old - new))
    for i, old, new in rooms:
        if new - old:
            ops.append(("PUT", "room", i, regroup(res, i, sorted(new), "device"),
                        f"{quote(name(res[i]))}: add {names_of(res, new - old)}"))
            effects.append(side_effects(res, i, new - old, joining=True))
    for i, zone in want["zones"].items():
        old, new = set(have["zones"][i]["lights"]), set(zone["lights"])
        if old != new:
            added, gone = owners(res, new - old), owners(res, old - new)
            what = f"zone {quote(name(res[i]))}: add {names_of(res, added)}; remove {names_of(res, gone)}"
            ops.append(("PUT", "zone", i, regroup(res, i, zone["lights"], "light"), what))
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
            ops.append(("PUT", rtype, i, {"metadata": {"name": g["name"], "archetype": g["archetype"]}}, what))
    for d, n in placed(want):
        if n != name(res[d]):
            ops.append(("PUT", "device", d, {"metadata": {"name": n}}, f"device {quote(name(res[d]))} → {quote(n)}"))
    for i, n in want["scenes"].items():
        if i in have["scenes"] and n != have["scenes"][i]:
            what = f"scene {quote(have['scenes'][i])} → {quote(n)} in {quote(scene_group(res, i))}"
            ops.append(("PUT", res[i]["type"], i, {"metadata": {"name": n}}, what))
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
            ops.append(("PUT", "behavior_instance", i, body, f"automation {quote(old['name'])}: {', '.join(what)}"))
    return ops


def swaps(want: dict, res: dict) -> list:
    """Point whatever uses a scene under swap:, or a scene being deleted, to the scene the file names instead.
    What is being deleted is left as it is."""
    scenes = layout(res)["scenes"]
    swap = {i: new for i, new in (want["delete"] | want["swap"]).items() if new and i in scenes}
    ops = []
    for r in res.values():
        field = SCENE_FIELDS.get(r["type"])
        if not field or r["id"] in want["delete"]:
            continue
        text = json.dumps(r.get(field))
        if old := [i for i in swap if i in text]:
            for i in old:
                text = text.replace(i, swap[i])  # ids are UUIDs: nothing else in the text can match one
            what = ", ".join(f"{quote(name(res[swap[i]]))} instead of {quote(name(res[i]))}" for i in old)
            ops.append(("PUT", r["type"], r["id"], {field: json.loads(text)}, f"{titled(r)}: use {what}"))
    return ops


def deletions(want: dict, res: dict) -> list:
    """The scenes under delete:, smart scenes first: they can use a scene that is deleted too."""
    scenes = layout(res)["scenes"]
    deleting = sorted((i for i in want["delete"] if i in scenes), key=lambda i: res[i]["type"] != "smart_scene")
    return [("DELETE", res[i]["type"], i, None, f"delete {titled_in(res, i)}") for i in deleting]


def plan_layout(want: dict, res: dict) -> tuple[list, list[str]]:
    """A layout file's changes and their side effects. Scene swaps go first, since each rewrites a whole field
    as read here; deletions go last."""
    ops, effects = membership(want, res)
    return swaps(want, res) + ops + settings(want, res) + deletions(want, res), effects


# --- Scene files: create and edit scenes --------------------------------------

# Names a scene file can give a color by: CIE xy points inside gamut C, the one recent color lights have.
COLORS = {"red": (0.675, 0.32), "orange": (0.59, 0.38), "gold": (0.52, 0.43), "yellow": (0.44, 0.49),
          "green": (0.17, 0.7), "teal": (0.17, 0.34), "blue": (0.16, 0.06), "purple": (0.25, 0.1),
          "pink": (0.45, 0.25), "white": (0.3227, 0.329), "warm white": (0.4598, 0.4105)}


def bridge_color(color) -> dict:
    """A scene file's color, [x, y] or a name from COLORS, as the bridge writes colors."""
    x, y = COLORS[color] if isinstance(color, str) else color
    return {"xy": {"x": x, "y": y}}


def file_color(color: dict) -> list[float]:
    """A bridge color as a scene file writes it: [x, y] to 4 decimals, the precision of the bridge's own colors."""
    return [round(color["xy"]["x"], 4), round(color["xy"]["y"], 4)]


def bridge_action(entry: dict) -> dict:
    """A light's entry in a scene file as the bridge's scene action."""
    action = {"on": {"on": entry.get("on", True)}}
    if "brightness" in entry:
        action["dimming"] = {"brightness": entry["brightness"]}
    look = {}  # the light's color or white temperature, which an effect takes as its own
    if "color" in entry:
        look["color"] = bridge_color(entry["color"])
    if "mirek" in entry:
        look["color_temperature"] = {"mirek": entry["mirek"]}
    if "effect" in entry:
        if "effect_speed" in entry:
            look["speed"] = entry["effect_speed"]
        action["effects_v2"] = {"action": {"effect": entry["effect"]} | ({"parameters": look} if look else {})}
    else:
        action |= look
    if "gradient" in entry:
        action["gradient"] = {"points": [{"color": bridge_color(c)} for c in entry["gradient"]],
                              "mode": entry.get("mode", "interpolated_palette")}
    return action


def file_entry(action: dict) -> dict:
    """A bridge scene action as a light's entry in a scene file. Numbers are rounded as the bridge may store
    them, so two entries are equal whenever the bridge would hold the same action for both."""
    entry = {} if action.get("on", {}).get("on", True) else {"on": False}
    if "dimming" in action:
        entry["brightness"] = round(action["dimming"]["brightness"])
    effect = action.get("effects_v2", {}).get("action", {})
    if effect:
        entry["effect"] = effect["effect"]
    look = effect.get("parameters", {}) if effect else action
    if "color" in look:
        entry["color"] = file_color(look["color"])
    if "color_temperature" in look:
        entry["mirek"] = look["color_temperature"]["mirek"]
    if "gradient" in action:
        entry["gradient"] = [file_color(p["color"]) for p in action["gradient"]["points"]]
        entry["mode"] = action["gradient"]["mode"]
    if "speed" in look:  # only an effect's parameters have one
        entry["effect_speed"] = round(look["speed"], 3)
    return entry


def file_scene(scene: dict) -> dict:
    """What a scene file says of a scene on the bridge, or of the body that creates one: its name, its lights'
    entries, and its speed and palette colors if it has them."""
    view = {"name": name(scene), "lights": {a["target"]["rid"]: file_entry(a["action"]) for a in scene["actions"]}}
    if "speed" in scene:
        view["speed"] = round(scene["speed"], 3)
    if "palette" in scene:
        view["palette"] = [file_color(c["color"]) for c in scene["palette"]["color"]]
    return view


def bridge_palette(colors: list, old: dict) -> dict:
    """A palette of these colors that keeps the old palette's brightness for each color (a new color plays at full
    brightness) and its other lists: the bridge requires dimming and color_temperature lists (empty will do), and
    refuses an effects list next to effects_v2."""
    dims = [c.get("dimming", {"brightness": 100.0}) for c in old.get("color", [])]
    dims += [{"brightness": 100.0}] * (len(colors) - len(dims))
    others = {k: old.get(k, []) for k in ("dimming", "color_temperature", "effects_v2")}
    return {"color": [{"color": bridge_color(c), "dimming": d} for c, d in zip(colors, dims)]} | others


def bridge_scene(scene: dict, group: dict) -> dict:
    """The body that creates a scene file's entry on the bridge."""
    body = {"type": "scene", "metadata": {"name": scene["name"]},
            "group": {"rid": group["id"], "rtype": group["type"]},
            "actions": [{"target": {"rid": i, "rtype": "light"}, "action": bridge_action(e)}
                        for i, e in scene["lights"].items()],
            "palette": bridge_palette(scene.get("palette", []), {})}
    if "speed" in scene:
        body["speed"] = scene["speed"]
    return body


def flow(entry: dict) -> str:
    """A light's entry on one line. Effect and mode names are the bridge's own words, written bare like archetypes."""
    return "{" + ", ".join(f"{k}: {v if isinstance(v, str) else json.dumps(v)}" for k, v in entry.items()) + "}"


def scenes_named(res: dict, ids: list[str]) -> list[str]:
    """The scenes these ids name, each once: a scene by its id, a room's or zone's scenes by name, in that order."""
    scenes = []
    for i in ids:
        kind = res.get(i, {}).get("type")
        if kind == "smart_scene":
            sys.exit(f"{i} is a smart scene, a schedule of scenes: a scene file can't edit it.")
        if kind not in ("scene", "room", "zone"):
            sys.exit(f"{i} isn't a scene, room or zone on the bridge.")
        scenes += [i] if kind == "scene" else [s for s, _ in by_name(
            {s: name(r) for s, r in of_type(res, "scene").items() if r["group"]["rid"] == i})]
    return list(dict.fromkeys(scenes))


def export_scenes(snap: dict, ids: list[str]) -> str:
    """The scenes these ids name (see scenes_named) as a scene file."""
    res = index(snap)
    scenes = scenes_named(res, ids)
    out = ["# Scenes from the bridge. Change names, colors and effects, then preview: uv run hue.py apply FILE",
           "# A scene without an id is created, or changes the scene of that name in its room or zone.",
           f"# Colors: [x, y] or {', '.join(COLORS)}."]
    for i in scenes:
        view = file_scene(res[i])
        out += ["", f"- id: {i}", f"  name: {quote(view['name'])}",
                f"  group: {res[i]['group']['rid']}  # {plain(scene_group(res, i))}"]
        if "speed" in view:
            out.append(f"  speed: {view['speed']}")
        if "palette" in view:
            out.append(f"  palette: {json.dumps(view['palette'])}")
        out.append(heading("  lights", view["lights"]))
        out += [f"    {light}: {flow(e)}  # {plain(light_name(res, light))}" for light, e in view["lights"].items()]
    if not scenes:
        out.append("[]")  # a file of comments only would read as nothing, not as a scene file
    return "\n".join(out) + "\n"


def load_scenes(data: list, file: Path) -> list[dict]:
    """A scene file's scenes, refusing any that isn't shaped like an export's. scene_problems() checks the rest."""
    for n, scene in enumerate(data, 1):
        if not (isinstance(scene, dict) and {"name", "group", "lights"} <= set(scene)
                and isinstance(scene["group"], str) and isinstance(scene.get("id", ""), str)
                and isinstance(scene["lights"], dict) and all(isinstance(e, dict) for e in scene["lights"].values())):
            sys.exit(f"{file}: scene {n} needs a name, a group and lights, shaped like an export's "
                     "(see examples/scenes.example.yaml). Nothing was written.")
        # YAML 1.1 reads a bare `on` as true, so {on: false} arrives as {True: False}.
        scene["lights"] = {i: {"on" if k is True else k: v for k, v in e.items()} for i, e in scene["lights"].items()}
    return data


def existing(scene: dict, res: dict, want: list) -> list[str]:
    """The scenes on the bridge that a scene file's entry changes: the one of its id, or else those of its name
    (ignoring case) in its room or zone, apart from scenes other entries change by id, since they may rename them.
    None: it creates a scene. Several: it's ambiguous."""
    if "id" in scene:
        return [scene["id"]]
    claimed = {s["id"] for s in want if "id" in s}
    return [i for i, s in of_type(res, "scene").items() if i not in claimed
            and s["group"]["rid"] == scene["group"] and name(s).lower() == str(scene["name"]).lower()]


def lights_of(res: dict, group: dict) -> set[str]:
    """A room's or zone's lights. A zone lists its lights, a room its devices."""
    if group["type"] == "zone":
        return set(members(res, group, "light"))
    owned = set(members(res, group, "device"))
    return {i for i, light in of_type(res, "light").items() if light["owner"]["rid"] in owned}


def in_range(value, low: float, high: float) -> bool:
    """Whether a value from a file is a number from low to high. Python counts true and false as numbers."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high


def valid_color(color) -> bool:
    """Whether a scene file's color is a name from COLORS, or [x, y]: two numbers from 0 to 1."""
    if isinstance(color, str):
        return color in COLORS
    return isinstance(color, list) and len(color) == 2 and all(in_range(c, 0, 1) for c in color)


def bad_colors(colors) -> list[str]:
    """What's wrong with a list of colors in a scene file."""
    if not isinstance(colors, list):
        return [f"{plain(colors)} isn't a list of colors"]
    return [f"bad color {plain(c)}: use [x, y] or one of {', '.join(COLORS)}" for c in colors if not valid_color(c)]


def light_problems(entry: dict, light: dict) -> list[str]:
    """What's wrong with a light's entry in a scene file, for what this light can do."""
    keys = set(entry)
    found = [f"unknown key {plain(k)}" for k in keys - {"on", "brightness", "color", "mirek", "gradient", "mode",
                                                       "effect", "effect_speed"}]
    if len(keys & {"color", "mirek", "gradient"}) > 1 or {"effect", "gradient"} <= keys:
        found.append("give one of color, mirek, gradient or effect (an effect can take a color or a mirek)")
    found += [f"{key} goes with {other}" for key, other in (("mode", "gradient"), ("effect_speed", "effect"))
              if key in keys and other not in keys]
    if not isinstance(entry.get("on", True), bool):
        found.append("on must be true or false")
    found += [f"{key} must be a number from 0 to {top}" for key, top in (("brightness", 100), ("effect_speed", 1))
              if not in_range(entry.get(key, 0), 0, top)]
    if "brightness" in keys and "dimming" not in light:
        found.append("can't be dimmed")
    if "color" in keys:
        found += bad_colors([entry["color"]]) if "color" in light else ["can't show colors"]
    if "mirek" in keys:
        schema = light.get("color_temperature", {}).get("mirek_schema")
        if not schema:
            found.append("can't show white temperatures")
        elif not (isinstance(entry["mirek"], int)
                  and in_range(entry["mirek"], schema["mirek_minimum"], schema["mirek_maximum"])):
            found.append(f"mirek must be a whole number from {schema['mirek_minimum']} to {schema['mirek_maximum']}")
    if "gradient" in keys:
        gradient, points = light.get("gradient"), entry["gradient"]
        if not gradient:
            found.append("can't show gradients")
        else:
            found += bad_colors(points)
            if isinstance(points, list) and not 2 <= len(points) <= gradient["points_capable"]:
                found.append(f"a gradient takes 2 to {gradient['points_capable']} colors")
            if "mode" in keys and entry["mode"] not in gradient["mode_values"]:
                found.append(f"mode must be one of {', '.join(gradient['mode_values'])}")
    if "effect" in keys:
        effects = light.get("effects_v2", {}).get("action", {}).get("effect_values", [])
        effects = [e for e in effects if e != "no_effect"]
        if entry["effect"] not in effects:
            found.append(f"effect must be one of {', '.join(effects)}" if effects else "can't show effects")
    return found


def entry_problems(scene: dict, ids: list[str], group: dict, res: dict) -> list[str]:
    """What's wrong with one scene of a scene file: the scene it changes, its own fields, its lights."""
    kind = res.get(ids[0], {}).get("type") if ids else None
    found = []
    if len(ids) > 1:
        found.append(f"no id, and {quote(name(group))} has {len(ids)} scenes of that name: "
                     "add the id of the one to change")
    elif kind == "smart_scene":
        found.append(f"{ids[0]} is a smart scene, a schedule of scenes: a scene file can't edit it")
    elif ids and kind != "scene":
        found.append(f"no scene {ids[0]} on the bridge (leave the id out to create one)")
    elif ids and res[ids[0]]["group"]["rid"] != scene["group"]:
        found.append(f"that scene is in {quote(scene_group(res, ids[0]))}, and a scene can't move")
    old = res[ids[0]] if ids and not found else {}
    have = file_scene(old)["lights"] if old else {}

    found += [f"unknown key {plain(k)}" for k in set(scene) - {"id", "name", "group", "speed", "palette", "lights"}]
    if (not old or scene["name"] != name(old)) and not valid_name(scene["name"]):
        found.append("bad name: must be text of 1-32 bytes")
    if "speed" in scene and not in_range(scene["speed"], 0, 1):
        found.append("speed must be a number from 0 to 1")
    if "palette" in scene:
        found += [f"palette: {p}" for p in bad_colors(scene["palette"])]
    if not scene["lights"] and (have or not old):  # a scene the bridge already holds empty can stay so
        found.append("no lights: a scene needs at least one")
    mine = lights_of(res, group)
    for i, entry in scene["lights"].items():
        light = res.get(i, {})
        if entry == have.get(i):
            continue  # as the bridge has it
        if light.get("type") != "light":
            found.append(f"unknown light {i}")
        elif i not in mine:
            found.append(f"{quote(light_name(res, i))} isn't in {quote(name(group))}")
        else:
            found += [f"{quote(light_name(res, i))}: {p}" for p in light_problems(entry, light)]
    return found


def scene_problems(want: list, res: dict) -> list[str]:
    """What makes a scene file ambiguous or invalid for this bridge. Like layout_problems(), it checks names and lights
    only where the file changes them, so an unedited export always passes."""
    found, seen = [], set()
    for scene in want:
        group, what = res.get(scene["group"], {}), f"scene {quote(str(scene['name']))}"
        if group.get("type") not in ("room", "zone"):
            found.append(f"{what}: {scene['group']} isn't a room or zone")
            continue
        ids = existing(scene, res, want)
        key = ids[0] if ids else (scene["group"], str(scene["name"]).lower())
        issues = ["listed more than once"] if key in seen else []
        seen.add(key)
        found += [f"{what} in {quote(name(group))}: {p}" for p in issues + entry_problems(scene, ids, group, res)]
    return found


def scene_warnings(want: list, res: dict) -> list[str]:
    """Scenes without an id that change the scene of their name, where a new scene was perhaps meant, and names
    a room or zone would hold twice once the file is applied."""
    found, after = [], {i: (s["group"]["rid"], name(s)) for i, s in of_type(res, "scene").items()}
    for n, scene in enumerate(want):
        ids = existing(scene, res, want)
        if ids and "id" not in scene:
            found.append(f"scene {quote(scene['name'])} in {quote(name(res[scene['group']]))} has no id: "
                         "it changes the existing scene of that name")
        after[ids[0] if ids else n] = (scene["group"], scene["name"])  # a scene it creates, by its place in the file
    return found + repeated_scene_names(res, after)


def scene_changes(scene: dict, old: dict, group: dict) -> tuple[dict, list[str]]:
    """The smallest body that makes a scene on the bridge match a scene file's entry, and what it changes.
    A light the file leaves as it is keeps the bridge's own action, which may hold more precise numbers."""
    new = bridge_scene(scene, group)
    have, will = file_scene(old), file_scene(new)
    body, what = {}, []
    if will["name"] != have["name"]:
        body["metadata"] = new["metadata"]
        what.append(f"rename to {quote(will['name'])}")
    if will["lights"] != have["lights"]:
        same = {i for i, e in will["lights"].items() if have["lights"].get(i) == e}
        kept = {a["target"]["rid"]: a for a in old["actions"] if a["target"]["rid"] in same}
        body["actions"] = [kept.get(a["target"]["rid"], a) for a in new["actions"]]
        added = len(will["lights"].keys() - have["lights"].keys())
        removed = len(have["lights"].keys() - will["lights"].keys())
        changed = len(will["lights"]) - len(same) - added
        what += [phrase for n, phrase in ((added, f"add {plural(added, 'light')}"),
                                          (changed, f"change {changed} of {plural(len(have['lights']), 'light')}"),
                                          (removed, f"remove {plural(removed, 'light')}")) if n]
    if "palette" in scene and will["palette"] != have.get("palette"):
        body["palette"] = bridge_palette(scene["palette"], old.get("palette", {}))
        what.append("palette")
    if "speed" in scene and will["speed"] != have.get("speed"):
        body["speed"] = scene["speed"]
        what.append(f"speed {will['speed']}")
    return body, what


def plan_scenes(want: list, res: dict) -> tuple[list, list[str]]:
    """A POST for each scene a scene file creates, and a PUT for each scene it changes. Scenes affect nothing else."""
    ops = []
    for scene in want:
        group, ids = res[scene["group"]], existing(scene, res, want)
        where = f"in {quote(name(group))}"
        if not ids:
            what = f"create scene {quote(scene['name'])} {where} ({plural(len(scene['lights']), 'light')})"
            ops.append(("POST", "scene", None, bridge_scene(scene, group), what))
            continue
        body, what = scene_changes(scene, res[ids[0]], group)
        if body:
            ops.append(("PUT", "scene", ids[0], body, f"{titled_in(res, ids[0])}: {', '.join(what)}"))
    return ops, []


# --- Apply: read either file, check it, plan the changes, write them ----------

class StrictLoader(yaml.SafeLoader):
    """A YAML loader that refuses repeated keys instead of silently keeping the last one."""

    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep)  # first, so a key that can't be a dict key fails cleanly
        keys = Counter(self.construct_object(key, deep=deep) for key, _ in node.value)
        if repeated := [k for k, n in keys.items() if n > 1]:
            raise yaml.constructor.ConstructorError(None, None, f"repeated key(s): {repeated}", node.start_mark)
        return mapping


def load(file: Path):
    """Read a layout file (a mapping) or a scene file (a list), refusing anything that isn't shaped like one."""
    try:
        data = yaml.load(file.read_bytes(), Loader=StrictLoader)  # bytes: PyYAML detects UTF-8 or UTF-16
    except (OSError, ValueError, RecursionError, yaml.YAMLError) as error:  # ValueError: a date like 2024-13-45
        sys.exit(f"Can't read {file}, nothing was written:\n{error}")
    if isinstance(data, list):
        return load_scenes(data, file)
    if isinstance(data, dict) and set(FIELDS) <= set(data):
        return load_layout(data, file)
    sys.exit(f"{file} is neither a scene file (a list of scenes, each starting with `- `) nor a layout file, "
             f"which needs these sections: {', '.join(FIELDS)}. Nothing was written.")


def check(want, res: dict, v1=None) -> list[str]:
    """Stop on anything ambiguous or invalid in a layout or scene file, before a single write.
    Return warnings that shouldn't block."""
    scenes = isinstance(want, list)
    found = scene_problems(want, res) if scenes else layout_problems(want, res, v1)
    if found:
        sys.exit("The file has problems, nothing was written:\n  " + "\n  ".join(found))
    return scene_warnings(want, res) if scenes else layout_warnings(want, res, v1)


def plan(want, res: dict) -> tuple[list, list[str]]:
    """Ordered (method, rtype, id, body, description) changes that turn the bridge into a layout or scene file,
    plus their side effects."""
    return plan_scenes(want, res) if isinstance(want, list) else plan_layout(want, res)


def refuse_scenes_in_use(res: dict, deletes: list[tuple[str, str]]) -> None:
    """Stop before deleting a scene that something still uses: deleting it would break or delete that too.
    `deletes` holds each deletion's scene id and description."""
    ids = [i for i, _ in deletes]
    using = users(res, ids, ids)
    used = [f"{what}: used by {', '.join(map(titled, using[i]))}" for i, what in deletes if using[i]]
    if used:
        sys.exit("✗ Still in use, so no scene was deleted:\n  " + "\n  ".join(used) + f"\n{STOPPED}")


def apply(file: Path, write: bool) -> None:
    want = load(file)  # a layout file, or a scene file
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
            print(f"\n{plural(len(ops), 'change')}. Nothing written; rerun with --yes to apply.")
            return

        print(f"\nBackup: {save(snap)}")
        deletes = [(rid, what) for method, _, rid, _, what in ops if method == "DELETE"]  # plan puts them last
        for method, rtype, rid, body, what in ops:
            if deletes and (rid, what) == deletes[0]:  # read the bridge again, now that the swaps are written
                refuse_scenes_in_use(index(fetch(hue)), deletes)
            print(f"→ {what}")
            send(hue, method, rtype, rid, body)
        left, _ = plan(want, index(fetch(hue)))
        if left:
            sys.exit("✗ The bridge does not match the file yet:\n  " + "\n  ".join(what for *_, what in left))
        print("Verified: the bridge matches the file.")


# --- Diff: what changed between two snapshots ---------------------------------

# The fields diff compares: how each resource is set up, not its live state (on, brightness, colors, readings,
# a scene's last recall), which changes all day.
SETUP = """metadata name owner services children group participants script_id enabled configuration dependees
    actions palette speed auto_dynamic week_timeslots transition_duration powerup sensitivity""".split()


def diff(old: dict, new: dict) -> str:
    """What changed between two snapshots: each resource added (+), removed (-), or set up differently (~)."""
    before, after = index(old), index(new)
    lines = [f"+ {titled_in(after, i)}" for i in after.keys() - before.keys()]
    lines += [f"- {titled_in(before, i)}" for i in before.keys() - after.keys()]
    for i in after.keys() & before.keys():
        if fields := [f for f in SETUP if before[i].get(f) != after[i].get(f)]:
            lines.append(f"~ {titled_in(after, i)}: {', '.join(fields)}")
    return "".join(f"{line}\n" for line in sorted(lines)) or "No differences.\n"


# --- CLI ----------------------------------------------------------------------

def main(cmd: str = "", *args: str) -> None:
    hint = "\nIf apply was writing, run it again to see what is left." if cmd == "apply" else ""
    try:
        if cmd in ("-h", "--help"):
            print(__doc__)
        elif cmd == "pair" and len(args) == 1:
            pair(args[0])
        elif cmd == "snapshot" and not args:
            with bridge() as hue:
                print(save(fetch(hue)))
        elif cmd == "export" and len(args) == 1:
            print(export(load_snapshot(args[0]), args[0]), end="")
        elif cmd == "export" and not args:
            with bridge() as hue:
                print(export(fetch(hue), "the live bridge"), end="")
        elif cmd == "scenes" and args[1:] and args[0].endswith(".json"):
            print(export_scenes(load_snapshot(args[0]), list(args[1:])), end="")
        elif cmd == "scenes" and args and not args[0].endswith(".json"):
            with bridge() as hue:
                print(export_scenes(fetch(hue), list(args)), end="")
        elif cmd == "apply" and args and set(args[1:]) <= {"--yes"}:
            apply(Path(args[0]), "--yes" in args)
        elif cmd == "diff" and len(args) == 2:
            print(diff(load_snapshot(args[0]), load_snapshot(args[1])), end="")
        else:
            sys.exit(__doc__)
    except KeyboardInterrupt:
        sys.exit(f"\nInterrupted.{hint}")
    except httpx.HTTPError as error:
        text = re.sub(r"/api/[\w-]{20,}", "/api/<key>", repr(error))  # a v1 URL holds the API key
        sys.exit(f"Bridge request failed: {text}{hint}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # names and ⚠ • → print the same on every OS
    main(*sys.argv[1:])
