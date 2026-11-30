# CLAUDE.md

Guidance for Claude Code (and other agents) working in this repository.

## What this is

`hue.py` is a single-file CLI that cleans up a Philips Hue setup through the bridge's local CLIP v2 API.
- It exports the home as an editable YAML layout, and scenes as editable YAML scene files.
- It previews changes, then applies them with a backup and verification.

`README.md` is for users. Before an audit or cleanup, read `docs/playbook.md` (method, naming conventions, scene design, Hue gotchas) and `docs/layout-file.md` (format, validation, warnings). Before writing a scene file, read `docs/scene-file.md`. `docs/architecture.md` explains the code.

## Commands

```sh
uv run hue.py pair HOST                  # then the user presses the bridge's link button
uv run hue.py snapshot                   # read-only full backup → snapshots/
uv run hue.py export [SNAPSHOT] > private/layout.yaml
uv run hue.py scenes [SNAPSHOT] ID... > private/scenes.yaml   # scenes, or a room's or zone's, live or from a snapshot
uv run hue.py apply private/layout.yaml  # preview only, never writes (layout or scene file)
uv run hue.py apply private/layout.yaml --yes   # WRITES to the bridge
uv run hue.py diff OLD NEW               # how two snapshots' v2 resources differ in setup (not live state, not v1), offline
uv run --with pytest --with httpx --with pyyaml pytest   # offline tests
```

## Rules that matter

### Writing to the bridge

- **Never run `apply … --yes` without the user's explicit go-ahead for that specific preview.** Show them the preview (the `⚠` and `•` lines) first.
  - Approval of an earlier plan doesn't cover a changed file.
- **Scenes are the only thing `apply` creates or deletes:** a scene file creates them, `delete:` in a layout file deletes them. Both follow the `--yes` rule above.
  - When a scene is in use, the user picks its `replace_with` or `swap:` target, not you.
- **Never create or delete rooms, zones, devices or automations**, and never write to the bridge with raw API calls. Those deletions are manual steps for the user in the Hue app, so write them as a checklist with the dependency warnings.
- **Pilot before a large first run on a new bridge.** Apply a few changes, then `diff` the snapshots from before and after.
- **`snapshot`, `export`, `scenes`, `diff` and `apply` without `--yes` are read-only** and safe to run.

### Secrets and private data

- **Never read `.env`.** It holds the API key.
- **Never print API keys from a snapshot.** Snapshots made by `hue.py` replace each app's key with `<key of whitelist[N]>`. Older snapshots and dumps made any other way keep them: as the keys of `v1.config.whitelist`, as the `owner` of v1 scenes, rules and resourcelinks, and in schedule addresses (`/api/<key>/…`). Refer to apps by their `name` field.
- **Write everything derived from the home under `private/`:** audits, plans, checklists, layouts, command output. It's git-ignored.
- **Never commit, publish or paste home data** into issues, gists, web tools or connectors. `.env`, `snapshots/`, `private/`, layout files and scene files describe a real home: names of people, rooms, schedules.

### Reading snapshots

- **Don't read snapshots whole** (several MB). Query them with small scripts: `python3 -I script.py snapshots/<file>.json`.
- **Verify claims against the snapshot before acting.** This applies to claims from subagents and from your own earlier analysis: IDs, current names, schedule times. Time offsets can be stored in `hours` as well as `minutes`.

## Code conventions

- **Keep it one small file:**
  - stdlib plus `httpx` and `pyyaml`, declared in the inline `# /// script` block
  - plain functions, no frameworks, no new abstractions without a real need
- **Validate before writing.** Anything ambiguous belongs in `layout_problems()` (layout files) or `scene_problems()` (scene files): `check()` exits on it before the first write. Non-blocking concerns go in `layout_warnings()` or `scene_warnings()`.
- **Keep writes minimal:** one request per change, with the smallest body that does the job.
- **Messages say exactly what happened.** Fail with a clear message that says whether anything was written. User mistakes and network errors must never end in a traceback.
- **Tests run offline** against the made-up home in `tests/home.py`, one test file per part of `hue.py`: `test_bridge.py`, `test_layout.py`, `test_scenes.py` and `test_cli.py`.
  - If `export` output changes, regenerate `examples/layout.example.yaml`: `test_example_layout_is_real_export_output` fails until you do. Likewise `scenes` output and `examples/scenes.example.yaml` (`test_example_scene_file_is_real_export_output`).
  - Add a test for every bug fixed.

## Useful snapshot fields

- `device`: `metadata.name` (the real name), `product_data`, `services`
- `room` / `zone`: `children`, `metadata.archetype`
- `scene`: `group`, `actions[].target.rid`, `actions[].action`, `palette`, `speed`, `status.last_recall`
- `smart_scene`: `week_timeslots` (the scenes it plays)
- `light` (what a scene file is checked against): `dimming`, `color`, `color_temperature.mirek_schema`, `gradient.points_capable` / `mode_values`, `effects_v2.action.effect_values`
- `behavior_instance` (automations and accessory setups):
  - `configuration`: `when` / `when_extended`, `where`, `what`
  - `dependees[].level` (`critical` means deleting the target deletes the automation)
- `zigbee_connectivity.status`, `device_power.power_state`, `motion_area_configuration`
- v1: `config.whitelist` (connected apps), `rules`, `schedules`, `resourcelinks`
  - `owner: <key of whitelist[N]>` names the app that made a v1 scene, rule or resourcelink
