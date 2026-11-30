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
  <scene id>: "Read"  # Living room · last recalled 2025-11-02 · used by 1

automations:
  <automation id>: {name: "Midnight off", enabled: true}  # Schedule

swap:
  <scene id>: <scene id>

delete:
  <scene id>: "New scene"  # Kitchen · never recalled
```

- **IDs** are the bridge's own and never change. Don't edit them.
- **Comments** (after `#`) are for you, and `apply` ignores them.
  - A device's comment keeps its *original* name, so you can always see what you changed. `OFFLINE` means the bridge can't reach that Zigbee device right now.
  - A scene's comment is its room or zone, then:
    - `· smart` for a smart scene
    - `· last recalled 2025-11-02`, or `· never recalled`: when it was last recalled, from the app, a switch, an automation or by voice. Smart scenes may have no record.
    - `· used by 1`: how many automations, switches and smart scenes use it. Other apps' v1 rules aren't counted.
  - An automation's comment is its type.
- **Names** are quoted. Keep the quotes so YAML doesn't read `On`, `No` or `2024-01-01` as something other than text. The bridge allows 32 bytes per name, and accented letters count twice.
- **Devices and lights** have different IDs. A *device* is the product: it sits in a room. Its *light* is the part a zone controls.
- **Automations** include the setups of switches and motion sensors, not just schedules. Disabling one of those stops that accessory working.
- **swap** points whatever uses a scene to another scene. **delete** lists the scenes to delete. Both are empty in an export, and optional: files made before they existed still work.

## What you can change

| To… | Do this |
|---|---|
| Rename a device, room, zone, scene or automation | Edit the quoted name |
| Move a device to another room | Move its line under that room's `devices:` |
| Take a device out of every room | Move its line under `unassigned:` |
| Change a room or zone icon | Edit `archetype` (values below) |
| Add or remove a light from a zone | Add or remove its light ID under `lights:` (see below) |
| Switch an automation off or on | Set `enabled: false` / `true` |
| Point automations, switches and smart scenes to another scene | Add a line under `swap:` (see [Swapping scenes](#swapping-scenes)) |
| Delete a scene | Move its line under `delete:` (see [Deleting scenes](#deleting-scenes)) |
| Create a scene, or change its lights and colors | Use a [scene file](scene-file.md) |
| Leave something unchanged | Leave it alone, or delete zone, scene and automation entries you don't care about |

To find a light's ID, list every light with its device name from a snapshot (`jq` ships with macOS and most Linux distributions):

```sh
jq -r '.v2 | (map({(.id): .metadata.name}) | add) as $n | .[] | select(.type=="light") | "- \(.id)  # \($n[.owner.rid])"' snapshots/<time>.json
```

A layout file creates nothing, and deletes only scenes. Create and edit scenes with a [scene file](scene-file.md). Create or delete rooms, zones, devices and automations in the Hue app: see [Safety](../README.md#safety) for why.

## Swapping scenes

To point whatever uses a scene (automations, switches, smart scenes) to another scene, keeping both, add a line under `swap:`: the scene's ID, then the ID of the scene to use instead.

```yaml
swap:
  37ba5158-65fa-51dc-b6a9-22fca72e0c2c: a2c96303-a3b7-5475-8083-0a824cc652f2  # Kitchen: "Relax" → "New scene"
```

The replacement must be another scene of the same room or zone, of the same kind (a smart scene for a smart scene), and not under `swap:` or `delete:` itself.

The preview shows each change, such as `• automation "Kitchen dial": use "New scene" instead of "Relax"`. An automation or smart scene that uses several swapped scenes is changed in one write.

Once applied, the line changes nothing more, and the preview warns that nothing uses the scene. To swap back, reverse the line. Something `apply` can't change, such as another app's v1 rule, keeps using the old scene: the preview warns about it.

## Deleting scenes

Move a scene's line from `scenes:` to `delete:` at the end of the file. The preview lists it as `• delete scene "New scene" in "Kitchen"`. The export's `· used by` comment shows which scenes are in use before you start.

If an automation, a switch or a smart scene uses the scene, `apply` refuses and names them, because deleting the scene would delete or break them too. Say which scene takes its place there, with the same rules as a [swap](#swapping-scenes): another scene of the same room or zone and of the same kind, not under `swap:` or `delete:` itself.

```yaml
delete:
  a2c96303-a3b7-5475-8083-0a824cc652f2: {name: "New scene", replace_with: 37ba5158-65fa-51dc-b6a9-22fca72e0c2c}  # Kitchen
```

The preview then shows each swap, such as `• automation "Kitchen dial": use "Relax" instead of "New scene"`. With `--yes`, `apply` writes the swaps, reads the bridge again, and deletes the scenes only if nothing uses them any more. Otherwise it stops with no scene deleted.

A scene that a v1 rule, schedule or resourcelink uses is never deleted: hue-tidy never writes to v1, so it can't point them to the replacement. Those come from other apps: change them there first.

Deleting is final: [rolling back](#rolling-back) doesn't bring a scene back. To recreate one, export it from the snapshot `apply --yes` saved first (`uv run hue.py scenes snapshots/<time>.json <scene id>`), remove its `id:` line, and apply that [scene file](scene-file.md). The scene comes back with a new ID, so nothing that used the old one uses it. A smart scene can't be recreated this way.

## Rolling back

Before its first write, `apply --yes` saves a snapshot and prints its path after `Backup:`. Export that snapshot and apply it:

```sh
uv run hue.py export snapshots/<time>.json > private/rollback.yaml
uv run hue.py apply private/rollback.yaml          # preview
uv run hue.py apply private/rollback.yaml --yes
```

This restores names, room membership, zone lights, icons and automation on/off states. It doesn't restore:

- **Deleted scenes.** See [Deleting scenes](#deleting-scenes) to recreate one.
- **Swaps.** Reverse the line under `swap:` instead.
- **Scene contents**, such as lights and colors, since a layout file holds only scene names. [Roll back the scene file](scene-file.md#rolling-back) instead.
- **Scene and MotionAware settings** the bridge dropped when a light left a room or zone. The preview warned about them before the run.

If devices or rooms were added or removed since the snapshot, or zones removed, `apply` refuses the file and lists them: add or remove those entries in `private/rollback.yaml` to match.

## Validation

`apply` refuses the whole file, before writing anything, if:

- a device is missing, listed twice, or unknown to the bridge
- a room is missing, or a room or zone ID is unknown
- a zone lists an unknown light, or the same light twice
- an ID under `scenes:` or `automations:` belongs to something else
- an `archetype` you changed isn't one the bridge accepts
- a name you changed isn't text of 1–32 bytes
- `enabled` isn't `true` or `false`
- an ID under `swap:` or `delete:` isn't a scene, or a scene under `delete:` is also under `scenes:` or `swap:`
- a scene under `swap:` isn't paired with another scene of the same room or zone and of the same kind, that isn't under `swap:` or `delete:` itself
- a scene under `delete:` is in use and has no `replace_with`, or its `replace_with` breaks the same rule
- a scene under `delete:` is used by a v1 rule, schedule or resourcelink, or the bridge's v1 data can't be read to check
- a YAML key is repeated, a section is missing, or a section or entry isn't shaped like an export (a line under `swap:` is two scene IDs)

## Warnings

Warnings don't block. They tell you what a change will do.

| Warning | Meaning |
|---|---|
| `taking X out of R affects …` | X leaves room or zone R. It drops out of R's listed scenes, automations that control R no longer control it, and any listed MotionAware area changes. |
| `adding X to R affects …` | X joins R. The bridge adds it to R's scenes (switched on), and R's automations now control it. |
| `device 'X' sounds like 'R'` | A device's name, without its number and generic words like "light", matches the start of a room or zone name. Voice assistants may confuse them. |
| `… is used by more than one device` / `room or zone` / `scene … more than once in R` | Duplicate names (ignoring case). |
| `scene "X" in "R" is under swap, but nothing uses it` | Nothing to point elsewhere: the swap is done already, or the scene was never in use. |
| `scene "X" in "R" stays in use by …, which apply can't change` | Something other than an automation, switch or smart scene uses X, such as another app's v1 rule. It keeps using X after the swap. |
| `scene/automation … is no longer on the bridge; skipped` | It was deleted since the file was made. Harmless. |

The two side-effect warnings name what they affect, kind by kind, such as `taking "Kitchen pendant" out of "Kitchen" affects 2 scenes (New scene, Relax)`. A `•` line ending in `(the room is left empty)` means the room will have no devices once the run is done.

## Room and zone archetypes

`living_room` `kitchen` `dining` `bedroom` `kids_bedroom` `bathroom` `nursery` `recreation` `office` `gym` `hallway` `toilet` `front_door` `garage` `terrace` `garden` `driveway` `carport` `home` `downstairs` `upstairs` `top_floor` `attic` `guest_room` `staircase` `lounge` `man_cave` `computer` `studio` `music` `tv` `reading` `closet` `storage` `laundry_room` `balcony` `porch` `barbecue` `pool` `other`
