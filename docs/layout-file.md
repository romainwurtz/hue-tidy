# The layout file

`uv run hue.py export` prints your home as YAML. You edit it, and `uv run hue.py apply FILE` previews the changes before writing them. [examples/layout.example.yaml](../examples/layout.example.yaml) is a complete file for a small home.

Keep layout files in `private/`, which is git-ignored. They describe your home.

## Sections

```yaml
rooms:
  <room id>:
    name: "Kitchen"
    archetype: kitchen
    devices:
      <device id>: "Kitchen ceiling 1"  # was "Kit l1" · Hue color downlight (LCD007) · OFFLINE

unassigned:
  <device id>: "Hallway dimmer"         # devices that aren't in any room

zones:
  <zone id>:
    name: "Downstairs"
    archetype: downstairs
    lights:
      - <light id>  # Kitchen ceiling 1

scenes:
  <scene id>: "Relax"  # Kitchen

automations:
  <automation id>: {name: "Midnight off", enabled: true}  # Schedule
```

- **IDs** are the bridge's own and never change. Don't edit them.
- **Comments** (after `#`) are for you, and `apply` ignores them.
  - A device's comment keeps its *original* name, so you can always see what you changed. `OFFLINE` means the bridge can't reach that Zigbee device right now.
  - A scene's comment is its room or zone (`· smart` marks a smart scene).
  - An automation's comment is its type.
- **Names** are quoted. Keep the quotes so YAML doesn't read `On`, `No` or `2024-01-01` as something other than text. The bridge allows 32 bytes per name, and accented letters count twice.
- **Devices and lights** have different IDs. A *device* is the product: it sits in a room. Its *light* is the part a zone controls.
- **Automations** include the setups of switches and motion sensors, not just schedules. Disabling one of those stops that accessory working.

## What you can change

| To… | Do this |
|---|---|
| Rename a device, room, zone, scene or automation | Edit the quoted name |
| Move a device to another room | Move its line under that room's `devices:` |
| Take a device out of every room | Move its line under `unassigned:` |
| Change a room or zone icon | Edit `archetype` (values below) |
| Add or remove a light from a zone | Add or remove its light ID under `lights:` (see below) |
| Switch an automation off or on | Set `enabled: false` / `true` |
| Leave something unchanged | Leave it alone, or delete zone, scene and automation entries you don't care about |

To find a light's ID, list every light with its device name from a snapshot (`jq` ships with macOS and most Linux distributions):

```sh
jq -r '.v2 | (map({(.id): .metadata.name}) | add) as $n | .[] | select(.type=="light") | "- \(.id)  # \($n[.owner.rid])"' snapshots/<time>.json
```

You can't create or delete anything here. Do that in the Hue app. See [Safety](../README.md#safety) for why.

## Validation

`apply` refuses the whole file, before writing anything, if:

- a device is missing, listed twice, or unknown to the bridge
- a room is missing, or a room or zone ID is unknown
- a zone lists an unknown light, or the same light twice
- an ID under `scenes:` or `automations:` belongs to something else
- an `archetype` you changed isn't one the bridge accepts
- a name you changed isn't text of 1–32 bytes
- `enabled` isn't `true` or `false`
- a YAML key is repeated, a section is missing, or a section or entry isn't shaped like an export

## Warnings

Warnings don't block. They tell you what a change will do.

| Warning | Meaning |
|---|---|
| `taking X out of R affects …` | X leaves room or zone R. It drops out of R's listed scenes, automations that control R no longer control it, and any listed MotionAware area changes. |
| `adding X to R affects …` | X joins R. The bridge adds it to R's scenes (switched on), and R's automations now control it. |
| `device 'X' sounds like 'R'` | A device's name, without its number and generic words like "light", matches the start of a room or zone name. Voice assistants may confuse them. |
| `… is used by more than one device` / `room or zone` / `scene … more than once in R` | Duplicate names (ignoring case). |
| `scene/automation … is no longer on the bridge; skipped` | It was deleted since the file was made. Harmless. |

A `•` line ending in `(the room is left empty)` means the room will have no devices once the run is done.

## Room and zone archetypes

`living_room` `kitchen` `dining` `bedroom` `kids_bedroom` `bathroom` `nursery` `recreation` `office` `gym` `hallway` `toilet` `front_door` `garage` `terrace` `garden` `driveway` `carport` `home` `downstairs` `upstairs` `top_floor` `attic` `guest_room` `staircase` `lounge` `man_cave` `computer` `studio` `music` `tv` `reading` `closet` `storage` `laundry_room` `balcony` `porch` `barbecue` `pool` `other`
