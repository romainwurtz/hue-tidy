<p align="center">
  <img src="docs/logo.svg" width="96" alt="">
</p>

<h1 align="center">hue-tidy</h1>

<p align="center">Bulk-edit a Philips Hue setup from a text file.</p>

<p align="center">
  <a href="https://github.com/romainwurtz/hue-tidy/actions/workflows/tests.yml"><img src="https://github.com/romainwurtz/hue-tidy/actions/workflows/tests.yml/badge.svg" alt="tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT license"></a>
</p>

Export your bridge to YAML. Fix names, rooms, zones and automations in your editor. Preview the exact changes, then apply them. Nothing is written without `--yes`, every run is backed up first, and the only thing hue-tidy deletes is a scene you list, once nothing uses it.

```console
$ uv run hue.py apply private/layout.yaml
⚠ taking "Kitchen pendant" out of "Kitchen" affects 2 scenes: New scene, Relax
⚠ adding "Kitchen pendant" to "Living room" affects 1 scene, 1 automation: Good Night, Read
• "Kitchen": remove "Kitchen pendant"
• "Living room": add "Kitchen pendant"
• device "Kit l1" → "Kitchen ceiling 1"
• scene "New scene" → "Pendant only" in "Kitchen"
• automation "Good Night": rename to "Midnight off"

5 change(s). Nothing written; rerun with --yes to apply.
```

Built for homes that outgrew the Hue app: a hundred lights, two dozen rooms, a few hundred scenes. No cloud account, no app, no background service. One Python file that talks to your bridge on the local network.

## How It Works

```mermaid
flowchart LR
    bridge[("Hue Bridge<br/>local API v2")] -- "export" --> file["layout.yaml"]
    you(["You"]) -- "edit" --> file
    file -- "apply (preview)" --> you
    file -- "apply --yes" --> bridge
    bridge -. "backup before writing" .-> snaps[("snapshots/")]
```

`export` turns your home into one YAML file: rooms and their devices, zones, scenes and automations. You edit it like any text file. `apply` compares it with the bridge and lists every change and what it affects. Add `--yes` and it writes those changes, one per second, then reads the bridge back to confirm.

## Features

| | |
|---|---|
| One file for the whole house | Every room, device, zone, scene and automation, keyed by ID. Comments keep each device's original name, model and offline status. |
| Preview first | Every change is listed with its side effects, such as the scenes a light drops out of when it changes rooms. |
| Careful deletes | Deleting a scene on the bridge can silently take the automations and switches that use it. hue-tidy deletes only the scenes you list, and first points whatever uses one to the scene you choose to replace it. Rooms, zones, devices and automations stay in the Hue app. |
| Backed up and verified | A full snapshot before the first write, a stop at the first error, and a final check that the bridge matches the file. |
| Pinned to your bridge | TLS is checked against Signify's root certificates and the ID of the bridge you paired with. Your key goes nowhere else. |
| Small enough to read | One Python file, two dependencies, offline tests on Linux, macOS and Windows. |

## Get Started

You need a Hue Bridge with the v2 API (a Bridge Pro, or the square bridge on current firmware), [uv](https://docs.astral.sh/uv/getting-started/installation/), and a computer on the same network. uv installs Python and the two dependencies on first run.

```sh
git clone https://github.com/romainwurtz/hue-tidy.git && cd hue-tidy
```

**1. Pair.** Use the bridge's IP address from the Hue app (Settings → Bridges → ⓘ). If it changes later, pair again.

```sh
# Run this, then press the round button on the bridge within 2 minutes
uv run hue.py pair 192.168.1.20
```

**2. Back up.** A full copy of the bridge's configuration, read-only.

```sh
uv run hue.py snapshot
```

**3. Export.** `private/` is git-ignored, because the file describes your home.

```sh
mkdir -p private && uv run hue.py export > private/layout.yaml
```

**4. Edit and preview.** Start with one or two renames. The preview never writes.

```sh
uv run hue.py apply private/layout.yaml
```

**5. Apply.** If a run stops partway, run it again. Only what still differs is sent.

```sh
uv run hue.py apply private/layout.yaml --yes
```

**6. Re-sync voice assistants.** Say "Alexa, discover devices" and "Hey Google, sync my devices" so they pick up the new names.

That's it.

> [!NOTE]
> On Windows, use Git Bash. In PowerShell, run `[Console]::OutputEncoding = [Text.Encoding]::UTF8` first, or `export > file` can garble accented names.

## Commands

| Command | What it does | Writes to the bridge |
|---|---|---|
| `pair HOST` | Waits for the link button, then saves the bridge address, its ID and an API key to `.env`, readable only by you. | One app key |
| `snapshot` | Saves the bridge's full configuration to `snapshots/<time>.json`. | No |
| `export [SNAPSHOT]` | Prints the layout file, from the live bridge or from a snapshot. | No |
| `apply FILE` | Validates the file and lists the changes it implies, with side effects. | No |
| `apply FILE --yes` | The same, then backs up, writes and verifies. | Yes |

## The Layout File

This is the file behind the preview at the top: [examples/layout.example.yaml](examples/layout.example.yaml) after a few edits. Unchanged entries are left out.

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
  a2c96303-a3b7-5475-8083-0a824cc652f2: "Pendant only"  # Kitchen
automations:
  a75ec990-731f-5844-8fa0-0f7a89d981e8: {name: "Midnight off", enabled: true}  # Schedule
```

Rename something by editing its quoted name. Move a device by moving its line to another room, or to `unassigned`. Change a room or zone icon with `archetype`, switch an automation with `enabled`, and add or remove zone lights by their light ID ([how to find one](docs/layout-file.md#what-you-can-change)). Delete a scene by moving its line under `delete:` at the end ([details](docs/layout-file.md#deleting-scenes)).

IDs never change, so renames can't break the file. If you add or remove devices or rooms in the Hue app, export a fresh one. The full reference is in [docs/layout-file.md](docs/layout-file.md).

## Safety

Your household uses these lights every day, so hue-tidy is conservative by default.

It never creates anything, and the only thing it deletes is a scene you list under `delete:`. On the bridge, deleting a scene can silently delete or break the automations and switches that use it. So hue-tidy refuses a scene in use until you name the scene that replaces it. It then points them to that scene, reads the bridge again, and deletes the old scene only once nothing uses it. A scene that another app's v1 rule uses is never deleted. Rooms, zones, devices and automations are deleted in the Hue app, where you can see what goes with them.

The whole file is checked before the first write. A device listed twice or missing, an unknown ID, an `archetype` or a name you changed that the bridge won't accept, or a malformed file stops the run with nothing written.

The preview spells out side effects. A light leaving a room drops out of that room's scenes and automations. A light joining a room is added to its scenes.

Writes are slow and careful: a full snapshot first, one change per second, a back-off when the bridge is busy, a stop at the first error, and a re-read of the bridge after the last write.

Connections are pinned. TLS is checked against Signify's Hue root certificates and the ID of the bridge you paired with, so the API key is only ever sent to that bridge.

Your data stays local. `.env` holds the API key; snapshots and layout files describe your home. `.env`, `snapshots/` and `private/` are git-ignored, and so are YAML and JSON files at the top of the repository.

> [!WARNING]
> Don't share snapshots or layout files. They contain your bridge's IP and MAC address, your connected apps and phone names, names of people and rooms, and automation times that show when the house is empty. When reporting a bug, paste only the error and the relevant `⚠` or `•` lines, with names changed.

### Rolling Back

Every `apply --yes` prints the snapshot it saved after `Backup:`. Export it and apply it:

```sh
uv run hue.py export snapshots/<time>.json > private/rollback.yaml
uv run hue.py apply private/rollback.yaml          # preview
uv run hue.py apply private/rollback.yaml --yes
```

This restores names, room membership, zones, icons and automation on/off states. It can't restore deleted scenes, or scene or MotionAware settings the bridge changed when lights moved. If devices or rooms were added or removed since the snapshot, `apply` lists them; add or remove those entries in `private/rollback.yaml` to match.

## Limitations

hue-tidy edits what the layout file shows. Light states, scene contents and automation settings such as times and triggers are out of scope, apart from swapping a deleted scene for its replacement. It needs the bridge on your local network and doesn't use the Hue cloud API.

Other integrations keep their own copy of names. Alexa and Google pick up renames when you ask them to rediscover devices. Apple Home and Home Assistant may keep the names they already have.

## Using It with Claude Code

The repository ships a [CLAUDE.md](CLAUDE.md), so [Claude Code](https://claude.com/claude-code) can take on the tedious part. It can audit a snapshot for naming chaos, duplicate scenes, dead devices and dependency traps, propose a naming convention, prepare the layout file and walk you through the preview. It never applies without your go-ahead.

[docs/playbook.md](docs/playbook.md) describes the method, and the Hue behaviours worth knowing before a big cleanup.

## Documentation

- [Layout file](docs/layout-file.md): format, validation rules and warnings
- [Playbook](docs/playbook.md): how to clean up a large setup, and Hue gotchas
- [Architecture](docs/architecture.md): how hue.py works, and why it's built this way

## Development

```sh
uv run --with pytest --with httpx --with pyyaml pytest
```

The tests run offline against a small made-up home. [examples/layout.example.yaml](examples/layout.example.yaml) is generated from it, and a test keeps the two in sync.

## License

[MIT](LICENSE). `hue-ca.pem` contains Signify's public Hue root CA certificates, as distributed in Signify's developer documentation and the [openHAB Hue binding](https://github.com/openhab/openhab-addons/tree/main/bundles/org.openhab.binding.hue). Not affiliated with or endorsed by Signify or Philips.
