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

delete:
  <scene id>: "New scene"  # Kitchen
```

- **IDs** are the bridge's own and never change. Don't edit them.
- **Comments** (after `#`) are for you, and `apply` ignores them.
  - A device's comment keeps its *original* name, so you can always see what you changed. `OFFLINE` means the bridge can't reach that Zigbee device right now.
  - A scene's comment is its room or zone (`· smart` marks a smart scene).
  - An automation's comment is its type.
- **Names** are quoted. Keep the quotes so YAML doesn't read `On`, `No` or `2024-01-01` as something other than text. The bridge allows 32 bytes per name, and accented letters count twice.
- **Devices and lights** have different IDs. A *device* is the product: it sits in a room. Its *light* is the part a zone controls.
- **Automations** include the setups of switches and motion sensors, not just schedules. Disabling one of those stops that accessory working.
- **delete** lists the scenes to delete. It's empty in an export, and optional: files made before it existed still work.

## What you can change

| To… | Do this |
|---|---|
| Rename a device, room, zone, scene or automation | Edit the quoted name |
| Move a device to another room | Move its line under that room's `devices:` |
| Take a device out of every room | Move its line under `unassigned:` |
| Change a room or zone icon | Edit `archetype` (values below) |
| Add or remove a light from a zone | Add or remove its light ID under `lights:` (see below) |
| Switch an automation off or on | Set `enabled: false` / `true` |
| Delete a scene | Move its line under `delete:` (see [Deleting scenes](#deleting-scenes)) |
| Leave something unchanged | Leave it alone, or delete zone, scene and automation entries you don't care about |

To find a light's ID, list every light with its device name from a snapshot (`jq` ships with macOS and most Linux distributions):

```sh
jq -r '.v2 | (map({(.id): .metadata.name}) | add) as $n | .[] | select(.type=="light") | "- \(.id)  # \($n[.owner.rid])"' snapshots/<time>.json
```

You can't create anything here, or delete anything but scenes. Do that in the Hue app. See [Safety](../README.md#safety) for why.

## Deleting scenes

Move a scene's line from `scenes:` to `delete:` at the end of the file. The preview lists it as `• delete scene "New scene" in "Kitchen"`.

If an automation, a switch or a smart scene uses the scene, `apply` refuses and names them, because deleting the scene would delete or break them too. Say which scene takes its place there: another scene of the same room or zone, one you're keeping.

```yaml
delete:
  a2c96303-a3b7-5475-8083-0a824cc652f2: {name: "New scene", replace_with: 37ba5158-65fa-51dc-b6a9-22fca72e0c2c}  # Kitchen
```

The preview then shows each swap, such as `• automation "Kitchen dial": use "Relax" instead of "New scene"`. With `--yes`, `apply` writes the swaps, reads the bridge again, and deletes the scenes only if nothing uses them any more. Otherwise it stops with no scene deleted.

A scene that a v1 rule, schedule or resourcelink uses can't be swapped, because hue-tidy never writes to v1. Those come from other apps: change them there first.

Deleting is final. Rolling back restores names and rooms, not deleted scenes. The snapshot `apply --yes` saves first still holds their settings for reference.

## Validation

`apply` refuses the whole file, before writing anything, if:

- a device is missing, listed twice, or unknown to the bridge
- a room is missing, or a room or zone ID is unknown
- a zone lists an unknown light, or the same light twice
- an ID under `scenes:` or `automations:` belongs to something else
- an `archetype` you changed isn't one the bridge accepts
- a name you changed isn't text of 1–32 bytes
- `enabled` isn't `true` or `false`
- a scene is under both `scenes:` and `delete:`, or an ID under `delete:` isn't a scene
- a scene under `delete:` is in use and has no `replace_with`, or its `replace_with` isn't another kept scene of the same room or zone
- a scene under `delete:` is used by a v1 rule, schedule or resourcelink, or the bridge's v1 data can't be read to check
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
