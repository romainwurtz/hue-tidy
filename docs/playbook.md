# Cleaning up a large Hue setup

A method that worked on a real home with 150+ devices, 25 rooms, nearly 300 scenes and 38 automations, and the Hue behaviours worth knowing before you start.

## The method

1. **Snapshot first.** `uv run hue.py snapshot` saves everything, read-only. Every later decision comes from this file, not from memory.
2. **Audit before changing anything.** Not everything is worth fixing, so look at the whole setup and rate each finding:
   - **Fix:** confusing or broken, and a clear win
   - **Worth it:** a low-risk cleanup
   - **Leave:** cosmetic, or not worth the risk
3. **Agree on conventions** (below) with everyone who uses the lights or talks to the voice assistant.
4. **Pilot.** Apply a handful of low-stakes changes, such as one device rename, one scene rename, one automation rename and one sensor move. Then compare the snapshots from before and after to confirm the bridge behaves as expected:
   ```sh
   diff <(uv run hue.py export snapshots/<before>.json) <(uv run hue.py export snapshots/<after>.json)
   ```
5. **Edit the layout file and preview it.** Read every `⚠` line. If someone else will review the plan, give them the preview output.
6. **Apply.** One run is fine once the pilot has passed. `apply` verifies at the end.
7. **Do the manual steps in the Hue app** (deleting rooms, zones, devices and automations, re-pairing, schedule edits), then re-sync your voice assistants. Scenes can be deleted from the layout file.

## Naming conventions that work

- **Lights:** `<Room> <fixture> <N>` in sentence case, for example `Kitchen ceiling 1`, `Master bedroom lamp`, `Garden spot 3`.
  - Take the fixture word from the product (bulb, downlight, ceiling, strip, pendant, spot, candle…).
  - **Never use just `<Room> light`.** Voice assistants confuse `Foyer light 2` with the room `Foyer`. hue-tidy warns about this.
- **Switches and sensors:** `<Room> switch`, `<Room> motion`.
- **Plugs:** name them after what's plugged in, such as `Christmas tree` or `Diffuser`.
- **Scenes:** short and descriptive, with no room prefix (scenes already belong to a room) and no number suffix.
  - Don't give a multi-colour scene a bare colour name: "Alexa, set the kitchen to blue" sets solid blue rather than recalling your scene.
- **Automations:** `<Where> - <What/when>`, for example `Upstairs - Midnight off` or `Garden - Sunset to 1am`.
  - Starting with the room keeps each room's automations together, and matches how devices are named.
  - Name a switch's or sensor's setup after its device, such as `Kitchen switch` or `Garage motion`.
  - The bridge stores times; the name only has to be true.
- **Names are limited to 32 bytes.** Stick to plain ASCII punctuation: `-` rather than `–`.

## Hue behaviours worth knowing

### Dependencies and deleting

- **Deleting cascades.** An automation lists the rooms, zones and scenes it uses as dependencies. Delete a *critical* one in the app and the automation is deleted too. Before deleting a room, remove it from every automation that targets it.
- **hue-tidy deletes a scene only once nothing uses it.** For a scene that an automation, switch or smart scene uses, you name a replacement and hue-tidy swaps it in first. See [Deleting scenes](layout-file.md#deleting-scenes).
- **Every switch and sensor is a critical dependency of its own configuration.** Deleting a dead switch deletes its button setup. Re-pair dead accessories instead of deleting them.

### Rooms, scenes and automations

- **Room moves change scenes.** A light leaving a room drops out of that room's scenes. A light joining a room is added to all of its scenes, switched on. Plugs count as lights: a plug in a room turns on with every scene of that room.
- **Scenes record when they were last used** (`status.last_recall`, set whether the scene was recalled from the app, a switch or by voice). Use it, not "last updated", before deleting scenes. The bridge rewrites "last updated" for a whole room at once.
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
  - scenes (duplicates, "New scene", unused, which ones automations and switches depend on)
  - automations, accessories and connected apps
- **Re-verify every claim against the snapshot before acting on it.** Agents occasionally produce a plausible but wrong ID, or misread a time offset: offsets can be stored in hours as well as minutes.
- **Ask a fresh reviewer, one that didn't write the plan, to check the final preview** against your decisions and the raw data.
- **Keep the outputs in `private/`:** the audit, the decisions and the manual checklist for the Hue app.

[CLAUDE.md](../CLAUDE.md) holds the rules the agent follows in this repository.
