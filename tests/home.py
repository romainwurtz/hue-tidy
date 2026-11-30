"""The made-up home the offline tests run against, and helpers to change it, read it back, or fake a bridge.
Nothing here talks to a real bridge.
"""
import json
import uuid
from pathlib import Path

import httpx

import hue  # importable once conftest.py has put the repository's root on the path

ROOT = Path(__file__).resolve().parent.parent

KEY = "k" * 40
PHONE = "p" * 40  # another app's key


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


def write(tmp_path, text, encoding="utf-8"):
    path = tmp_path / "layout.yaml"
    path.write_text(text, encoding=encoding)
    return path


def descriptions(ops):
    return [what for *_, what in ops]


def move(want, device, source, target):
    want["rooms"][uid(target)]["devices"][uid(device)] = want["rooms"][uid(source)]["devices"].pop(uid(device))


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
