<p align="center">
  <img src="docs/logo.svg" width="96" alt="">
</p>

<h1 align="center">hue-tidy</h1>

<p align="center">Bulk-edit a Philips Hue setup from a text file.</p>

<p align="center">
  <a href="https://github.com/romainwurtz/hue-tidy/actions/workflows/tests.yml"><img src="https://github.com/romainwurtz/hue-tidy/actions/workflows/tests.yml/badge.svg" alt="tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT license"></a>
</p>

Export your bridge to YAML, fix names, rooms, zones and automations in your editor, and create or edit scenes light by light. Preview the exact changes, then apply them.

Nothing is written without `--yes`. A `--yes` run backs up the bridge before its first write, and verifies the result. Scenes are the only thing hue-tidy creates or deletes.

```console
$ uv run hue.py apply private/layout.yaml
⚠ taking "Kitchen pendant" out of "Kitchen" affects 2 scenes (New scene, Relax)
⚠ adding "Kitchen pendant" to "Living room" affects 1 scene (Read), 1 automation (Good Night)
• "Kitchen": remove "Kitchen pendant"
• "Living room": add "Kitchen pendant"
• device "Kit l1" → "Kitchen ceiling 1"
• scene "New scene" → "Pendant only" in "Kitchen"
• automation "Good Night": rename to "Midnight off"

5 changes. Nothing written; rerun with --yes to apply.
```

Built for homes that outgrew the Hue app: a hundred lights, two dozen rooms, a few hundred scenes. No cloud account, no app, no background service. One Python file that talks to your bridge on the local network.

## How it works

```mermaid
flowchart LR
    bridge[("Hue Bridge<br/>local API v2")] -- "export, scenes" --> file["layout or scene file"]
    you(["You"]) -- "edit" --> file
    file -- "apply (preview)" --> you
    file -- "apply --yes" --> bridge
    bridge -. "backup before writing" .-> snaps[("snapshots/")]
```

`export` turns your home into one YAML file: rooms and their devices, zones, scenes and automations. `scenes` does the same for scenes, light by light. You edit the file like any text file. `apply` compares it with the bridge and lists every change and what it affects. Add `--yes` and it saves a snapshot, writes those changes one per second, then reads the bridge back to confirm.

## Features

| | |
|---|---|
| One file for the whole house | Every room, device, zone, scene and automation, keyed by ID. Comments keep each device's original name, model and offline status, and when each scene was last recalled and how many things use it. |
| Scenes as text | Create and edit scenes light by light: brightness, colors, gradients and effects. Each light is checked against what it can show before anything is written. |
| Preview first | Every change is listed with its side effects, such as the scenes a light drops out of when it changes rooms. |
| Careful deletes | Deleting a scene on the bridge can silently take the automations and switches that use it. hue-tidy deletes only the scenes you list, and first points whatever uses one to the scene you choose to replace it. `swap:` does the same without deleting anything. Rooms, zones, devices and automations stay in the Hue app. |
| Backed up and verified | A full snapshot before the first write, a stop at the first error, and a final check that the bridge matches the file. `diff` shows what changed between two snapshots. |
| Pinned to your bridge | TLS is checked against Signify's root certificates and the ID of the bridge you paired with. Your key goes nowhere else. |
| Small enough to read | One Python file, two dependencies, offline tests on Linux, macOS and Windows. |

## Get started

You need a Hue Bridge with the v2 API (a Bridge Pro, or the square bridge on current firmware), [uv](https://docs.astral.sh/uv/getting-started/installation/), and a computer on the same network. uv installs Python and the two dependencies on first run.

```sh
git clone https://github.com/romainwurtz/hue-tidy.git && cd hue-tidy
```

**1. Pair.** Use the bridge's IP address from the Hue app (Settings → Bridges → ⓘ). If it changes later, pair again.

```sh
# Run this, then press the round button on the bridge within 2 minutes
uv run hue.py pair 192.168.1.20
```

**2. Back up and export.** `snapshot` saves a full, read-only copy of the bridge's configuration. `private/` is git-ignored, because the layout file describes your home.

```sh
uv run hue.py snapshot
mkdir -p private && uv run hue.py export > private/layout.yaml
```

**3. Edit and preview.** Start with one or two renames. The preview never writes.

```sh
uv run hue.py apply private/layout.yaml
```

**4. Apply.** If a run stops partway, run it again. Only what still differs is sent.

```sh
uv run hue.py apply private/layout.yaml --yes
```

**5. Re-sync voice assistants.** Say "Alexa, discover devices" and "Hey Google, sync my devices" so they pick up the new names.

> [!NOTE]
> On Windows, use Git Bash. In PowerShell, run `[Console]::OutputEncoding = [Text.Encoding]::UTF8` first, or `export > file` and `scenes > file` can garble accented names.

## Commands

| Command | What it does | Writes to the bridge |
|---|---|---|
| `pair HOST` | Waits for the link button, then saves the bridge address, its ID and an API key to `.env`, readable only by you. | One app key |
| `snapshot` | Saves the bridge's full configuration to `snapshots/<time>.json`. | No |
| `export [SNAPSHOT]` | Prints the layout file, from the live bridge or from a snapshot. | No |
| `scenes [SNAPSHOT] ID...` | Prints a scene file: each scene ID, and every scene of each room or zone ID, from the live bridge or a snapshot (a `.json` file, given first). | No |
| `apply FILE` | Validates a layout or scene file and lists the changes it implies, with side effects. | No |
| `apply FILE --yes` | The same, then backs up, writes and verifies. | Yes |
| `diff OLD NEW` | Lists what was added (`+`), removed (`-`) or set up differently (`~`, followed by the fields that changed) between two snapshots. It compares v2 resources only: not live state, such as which lights are on, nor v1 data such as other apps' rules and schedules. | No |

## The layout file

This is the file behind the preview at the top: [examples/layout.example.yaml](examples/layout.example.yaml) after a few edits, trimmed for brevity. A real file keeps every room and device; only zone, scene and automation entries can be left out.

```yaml
rooms:
  3d7e6424-315e-53f0-81d4-a2acfc421f7f:
    name: "Kitchen"
    archetype: kitchen            # the room's icon
    devices:
      13afb9be-11a5-5478-af27-a16b0541c66b: "Kitchen ceiling 1"  # was "Kit l1" · Hue color downlight (LCD007)
  8c1fa1b4-2b22-53f7-b9cd-1ad73c3e8b1c:
    name: "Living room"
    archetype: living_room
    devices:
      bafd996a-a1b2-5829-8d24-fd8942216f54: "LR lamp"  # was "LR lamp" · Hue color lamp (LCA005)
      841c0c81-e77e-5591-9b70-cc5ec5d43e9a: "Kitchen pendant"  # was "Kitchen pendant" · Hue white ambiance bulb (LTA004)
unassigned:
  4bddc838-99dd-5d7f-a421-13e9520e1ef9: "Hue dimmer switch 1"  # was "Hue dimmer switch 1" · Hue dimmer switch (RWL022)
zones:
  93574319-5025-5829-aef6-62c3648b01a9:
    name: "Downstairs"
    archetype: downstairs
    lights:
      - e5fb5ffa-2dc6-5f42-b87e-28517065b730  # Kit l1
      - 91d4fc7f-5af1-5e09-9e5f-9399c1607238  # LR lamp
scenes:
  a2c96303-a3b7-5475-8083-0a824cc652f2: "Pendant only"  # Kitchen · never recalled
automations:
  a75ec990-731f-5844-8fa0-0f7a89d981e8: {name: "Midnight off", enabled: true}  # Schedule
```

Rename something by editing its quoted name. Move a device by moving its line to another room, or to `unassigned`. Change a room or zone icon with `archetype`, switch an automation with `enabled`, and add or remove zone lights by their light ID ([how to find one](docs/layout-file.md#what-you-can-change)). Point whatever uses a scene to another one with `swap:` ([details](docs/layout-file.md#swapping-scenes)), and delete a scene by moving its line under `delete:` at the end ([details](docs/layout-file.md#deleting-scenes)).

IDs never change, so renames can't break the file. If you add or remove devices or rooms in the Hue app, export a fresh one. The full reference is in [docs/layout-file.md](docs/layout-file.md).

## Scene files

A scene file creates and edits scenes. `scenes` prints the scenes you name, or all of a room's or zone's, like this one from [examples/scenes.example.yaml](examples/scenes.example.yaml):

```sh
uv run hue.py scenes 0905dafe-7b74-5f97-81d7-93cd2237117e > private/garden.yaml
```

```yaml
- id: 1ee5482e-9fdc-520d-b487-95d746b822eb
  name: "Evening"
  group: 0905dafe-7b74-5f97-81d7-93cd2237117e  # Garden
  speed: 0.6
  palette: [[0.52, 0.44], [0.675, 0.322]]
  lights:
    c1e79050-27ec-5759-9fe7-33d11fed2d2e: {brightness: 100, gradient: [[0.52, 0.44], [0.675, 0.322], [0.52, 0.44]], mode: interpolated_palette}  # Garden string
    3f0b3c68-f321-5e0e-b139-b718e475543d: {brightness: 80, effect: sparkle, color: [0.52, 0.44], effect_speed: 0.5}  # Garden spot
```

Rename the scene, add or remove lights, or change their brightness, colors (`[x, y]` or a name such as `gold`), gradients and effects. To create a scene, leave out `id` and give it a name its room or zone doesn't have: an entry without `id` edits the scene of that name (ignoring case) if there is one, so applying the file twice doesn't create the scene twice. Then preview and apply the file like a layout file. The full reference is in [docs/scene-file.md](docs/scene-file.md).

## Safety

Your household uses these lights every day, so hue-tidy is conservative by default.

- **Nothing is written without `--yes`.** The preview lists every change and its side effects: a light leaving a room drops out of that room's scenes and automations, and a light joining one is added to all of its scenes.
- **The whole file is checked before the first write.** A device listed twice or missing, an unknown ID, a name or icon the bridge won't accept, or a light asked for something it can't show (dimming, colors, its range of whites, gradient points and modes, effects) stops the run with nothing written.
- **Scenes are the only thing it creates or deletes.** Rooms, zones, devices and automations are created and deleted in the Hue app, where you can see what goes with them. A scene in use is deleted only once whatever uses it points to the replacement you name, and never while another app's v1 rule uses it.
- **Writes are paced.** One change per second, with a back-off when the bridge is busy, stays within the bridge's rate limits. A run that stops partway is finished by running it again.
- **Your data stays local.** `.env` holds the API key, which only the bridge you paired with ever receives. `.env`, `snapshots/` and `private/` are git-ignored, and so are YAML and JSON files at the top of the repository.

> [!WARNING]
> Don't share snapshots, layout files or scene files. They contain your bridge's IP and MAC address, your connected apps and phone names, names of people and rooms, and automation times that show when the house is empty. When reporting a bug, paste only the error and the relevant `⚠` or `•` lines, with names changed.

### Rolling back

Before its first write, `apply --yes` saves a snapshot and prints its path after `Backup:`. To undo a layout file, export that snapshot with `export` and apply it. To undo a scene file, export the same scenes from it with `scenes` and apply that. Both have limits, such as deleted scenes: see [rolling back a layout file](docs/layout-file.md#rolling-back) and [a scene file](docs/scene-file.md#rolling-back).

## Limitations

hue-tidy edits what the layout and scene files show. It never switches lights, and automation settings such as times and triggers are out of scope, apart from pointing automations to another scene. A scene can't move to another room or zone. A scene file can't edit smart scenes, though a layout file can rename, swap or delete them. hue-tidy needs the bridge on your local network and doesn't use the Hue cloud API.

Other integrations keep their own copy of names. Alexa and Google pick up renames when you ask them to rediscover devices. Apple Home and Home Assistant may keep the names they already have.

## Using it with Claude Code

The repository ships a [CLAUDE.md](CLAUDE.md), so [Claude Code](https://claude.com/claude-code) can take on the tedious part. It can audit a snapshot for naming chaos, duplicate scenes, dead devices and dependency traps, propose a naming convention, prepare the layout file, draft scene files and walk you through the preview. It never applies without your go-ahead.

[docs/playbook.md](docs/playbook.md) describes the method, and the Hue behaviors worth knowing before a big cleanup.

## Documentation

- [Layout file](docs/layout-file.md): format, validation rules, warnings and rollback
- [Scene file](docs/scene-file.md): format, colors, gradients, effects and rollback
- [Playbook](docs/playbook.md): how to clean up a large setup, design scenes, and Hue gotchas
- [Architecture](docs/architecture.md): how hue.py works, and why it's built this way

## Development

```sh
uv run --with pytest --with httpx --with pyyaml pytest
```

The tests run offline against a small made-up home. [examples/layout.example.yaml](examples/layout.example.yaml) and [examples/scenes.example.yaml](examples/scenes.example.yaml) are generated from it, and tests keep them in sync.

## License

[MIT](LICENSE). `hue-ca.pem` contains Signify's public Hue root CA certificates, as distributed in Signify's developer documentation and the [openHAB Hue binding](https://github.com/openhab/openhab-addons/tree/main/bundles/org.openhab.binding.hue). Not affiliated with or endorsed by Signify or Philips.
