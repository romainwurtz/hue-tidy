# Cleaning up a large Hue setup

A method that worked on a real home with 150+ devices, 25 rooms, nearly 300 scenes and 38 automations, lessons for designing scenes, and the Hue behaviors worth knowing before you start.

## The method

1. **Snapshot first.** `uv run hue.py snapshot` saves everything, read-only. Every later decision comes from this file, not from memory.
2. **Audit before changing anything.** Not everything is worth fixing, so look at the whole setup and rate each finding:
   - **Fix:** confusing or broken, and a clear win
   - **Worth it:** a low-risk cleanup
   - **Leave:** cosmetic, or not worth the risk
3. **Agree on conventions** (below) with everyone who uses the lights or talks to the voice assistant.
4. **Pilot.** Apply a handful of low-stakes changes, such as one device rename, one scene rename, one automation rename and one switch or sensor moved to a room. Then take a snapshot and compare it with the backup `apply` printed after `Backup:`, to confirm the bridge changed only what you expected:
   ```sh
   uv run hue.py snapshot
   uv run hue.py diff snapshots/<before>.json snapshots/<after>.json
   ```
   ```
   ~ automation "Midnight off": metadata
   ~ device "Kitchen ceiling 1": metadata
   ~ room "Living room": children
   ~ scene "Pendant only" in "Kitchen": metadata
   ```
   Each `~` line ends with the fields that changed. `diff` compares how the v2 resources are set up: not live state, such as which lights are on, nor v1 data such as other apps' rules and schedules.
5. **Edit the layout file and preview it.** Read every `⚠` line. If someone else will review the plan, give them the preview output.
6. **Apply.** One run is fine once the pilot has passed. `apply` verifies at the end.
7. **Do the manual steps in the Hue app** (deleting rooms, zones, devices and automations, re-pairing, schedule edits), then re-sync your voice assistants. Scenes are the exception: swap and delete them in the layout file, and create or edit them in a [scene file](scene-file.md).

## Naming conventions that work

- **Lights:** `<Room> <fixture> <N>` in sentence case, for example `Kitchen ceiling 1`, `Master bedroom lamp`, `Garden spot 3`.
  - Take the fixture word from the product (bulb, downlight, ceiling, strip, pendant, spot, candle…).
  - **Never use just `<Room> light`.** Voice assistants confuse `Foyer light 2` with the room `Foyer`. hue-tidy warns about this.
- **Switches and sensors:** `<Room> switch`, `<Room> motion`.
- **Plugs:** name them after what's plugged in, such as `Christmas tree` or `Diffuser`.
- **Scenes:** short and descriptive, with no room prefix (scenes already belong to a room) and no number suffix.
  - Don't give a multi-color scene a bare color name: "Alexa, set the kitchen to blue" sets solid blue rather than recalling your scene.
- **Automations:** `<Where> - <What/when>`, for example `Upstairs - Midnight off` or `Garden - Sunset to 1am`.
  - Starting with the room keeps each room's automations together, and matches how devices are named.
  - Name a switch's or sensor's setup after its device, such as `Kitchen switch` or `Garage motion`.
  - The bridge stores times; the name only has to be true.
- **Names are limited to 32 bytes.** Stick to plain ASCII punctuation: `-` rather than `–`.

## Designing scenes

A [scene file](scene-file.md) makes it quick to try a look: apply it, recall the scene in the app, adjust the file and apply again. Only what changed is sent. Some lessons:

- **Run a gradient's colors one way.** Red → gold → green reads as one sweep along the light. Red → green → red reads as a repeat.
- **Pick the gradient mode on purpose.** `interpolated_palette` is linear, `interpolated_palette_mirrored` mirrored, `random_pixelated` scattered and `segmented_palette` segmented. Mirrored modes and symmetric color lists look repetitive.
- **Neighboring colors blend.** Red next to white shows pink between them. `segmented_palette` keeps each color in its own section.
- **Prefer warm whites.** Champagne and gold whites read as upscale. Saturated colors on every light read as busy: keep them for one or two accents.
- **Use effects sparingly.** A sparkle or glisten on a few accents, such as string lights or an uplit tree, catches the eye. On every light it's noise.
- **Keep color words out of scene names,** so voice assistants recall the scene rather than set a solid color (see [Naming conventions](#naming-conventions-that-work)).
- **Swap scenes for a season.** Create a holiday scene with a scene file, in the same room or zone as the evening scene your schedule recalls. Export again to get its ID (`export`, or `scenes <room or zone id>`), then point everything that uses the evening scene to it, switches included:
  ```yaml
  swap:
    <evening scene id>: <holiday scene id>
  ```
  When the season ends, reverse the line. Both scenes stay on the bridge throughout.

## Hue behaviors worth knowing

### Dependencies and deleting

- **Deleting cascades.** An automation lists the rooms, zones and scenes it uses as dependencies. Delete a *critical* one in the app and the automation is deleted too. Before deleting a room, remove it from every automation that targets it.
- **hue-tidy deletes a scene only once nothing uses it.** For a scene that an automation, switch or smart scene uses, you name a replacement and hue-tidy swaps it in first. See [Deleting scenes](layout-file.md#deleting-scenes).
- **Pointing an automation to another scene moves its dependency.** The bridge recomputes an automation's dependencies when its configuration changes, so after a swap, deleting the old scene no longer affects it.
- **Every switch and sensor is a critical dependency of its own configuration.** Deleting a dead switch deletes its button setup. Re-pair dead accessories instead of deleting them.

### Rooms, scenes and automations

- **Room moves change scenes.** A light leaving a room drops out of that room's scenes. A light joining a room is added to all of its scenes, switched on. Plugs count as lights: a plug in a room turns on with every scene of that room.
- **Scenes record when they were last used** (`status.last_recall`, set whether the scene was recalled from the app, a switch or by voice). Use it, not "last updated", before deleting scenes. The bridge rewrites "last updated" for a whole room at once.
  - The export notes it after each scene, `· last recalled 2025-11-02` or `· never recalled`, with `· used by N` when automations, switches or smart scenes use it. A scene never recalled and used by nothing is the easiest to delete.
- **Don't trust "running".** An automation can be enabled and report `running` while its accessory is offline, or while its MotionAware area (motion sensing by the lights themselves) is switched off.

### Names and connected apps

- **Renames are safe for automations,** which refer to rooms, scenes and devices by ID.
  - Voice assistants and some apps refer to them by **name**. After renaming, ask Alexa to discover devices and Google to sync. Then remove stale entries and fix routines.
- **The bridge copies device names to v1 light names,** which is what most integrations read.
- **Connected apps** are listed with their last-used date in a v1 snapshot (`config.whitelist`).
  - A v1 scene or rule whose `owner` is `<key of whitelist[N]>` was made by that app.
  - Revoke stale ones at account.meethue.com → Apps, picking by last-used date, because names repeat.
  - Keep the tokens of your voice assistants, Sync boxes and this tool.
- **Offline isn't always dead.** Lights behind a smart plug, such as low-voltage garden lights, show as offline whenever the plug is off. Check again after dark before declaring them dead.

## Auditing with Claude Code

Claude Code works well for the audit, because a snapshot is a few megabytes of JSON that a person won't read:

- **Split the audit into lenses** that run in parallel, then merge them:
  - devices, rooms and zones (naming, wrong rooms, offline or dead hardware)
  - scenes (duplicates, "New scene", never recalled, which ones automations and switches depend on)
  - automations, accessories and connected apps
- **Re-verify every claim against the snapshot before acting on it.** Agents occasionally produce a plausible but wrong ID, or misread a time offset: offsets can be stored in hours as well as minutes.
- **Ask a fresh reviewer, one that didn't write the plan, to check the final preview** against your decisions and the raw data.
- **Keep the outputs in `private/`:** the audit, the decisions and the manual checklist for the Hue app.

[CLAUDE.md](../CLAUDE.md) holds the rules the agent follows in this repository.
