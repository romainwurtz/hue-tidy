# CLAUDE.md

Guidance for Claude Code (and other agents) working in this repository.

## What this is

`hue.py` is a single-file CLI that cleans up a Philips Hue setup through the bridge's local CLIP v2 API.
- It exports the home as an editable YAML layout.
- It previews changes, then applies them with a backup and verification.

`README.md` is for users. Before an audit or cleanup, read `docs/playbook.md` (method, naming conventions, Hue gotchas) and `docs/layout-file.md` (format, validation, warnings). `docs/architecture.md` explains the code.

## Commands

```sh
uv run hue.py pair HOST                  # then the user presses the bridge's link button
uv run hue.py snapshot                   # read-only full backup → snapshots/
uv run hue.py export [SNAPSHOT] > private/layout.yaml
uv run hue.py apply private/layout.yaml  # preview only, never writes
uv run hue.py apply private/layout.yaml --yes   # WRITES to the bridge
uv run --with pytest --with httpx --with pyyaml pytest   # offline tests
```

## Rules that matter

### Writing to the bridge

- **Never run `apply … --yes` without the user's explicit go-ahead for that specific preview.** Show them the preview (the `⚠` and `•` lines) first.
  - Approval of an earlier plan doesn't cover a changed file.
- **Never create anything on the bridge, and delete only scenes, only through `apply`.** Never via raw API calls.
  - Scene deletions go under `delete:` in a layout file and follow the `--yes` rule above. When a scene is in use, the user picks its `replace_with`, not you.
  - Deleting rooms, zones, devices and automations is a manual step for the user in the Hue app, so write those as a checklist with the dependency warnings.
- **Pilot before a large first run on a new bridge.** Apply a few changes, then diff the snapshots from before and after.
- **`snapshot`, `export` and `apply` without `--yes` are read-only** and safe to run.

### Secrets and private data

- **Never read `.env`.** It holds the API key.
- **Never print API keys from a snapshot.** Snapshots made by `hue.py` replace each app's key with `<key of whitelist[N]>`. Older snapshots and dumps made any other way keep them: as the keys of `v1.config.whitelist`, as the `owner` of v1 scenes, rules and resourcelinks, and in schedule addresses (`/api/<key>/…`). Refer to apps by their `name` field.
- **Write everything derived from the home under `private/`:** audits, plans, checklists, layouts, command output. It's git-ignored.
- **Never commit, publish or paste home data** into issues, gists, web tools or connectors. `.env`, `snapshots/`, `private/` and layout files describe a real home: names of people, rooms, schedules.

### Reading snapshots

- **Don't read snapshots whole** (several MB). Query them with small scripts: `python3 -I script.py snapshots/<file>.json`.
- **Verify claims against the snapshot before acting.** This applies to claims from subagents and from your own earlier analysis: IDs, current names, schedule times. Time offsets can be stored in `hours` as well as `minutes`.

## Code conventions

- **Keep it one small file:**
  - stdlib plus `httpx` and `pyyaml`, declared in the inline `# /// script` block
  - plain functions, no frameworks, no new abstractions without a real need
- **Validate before writing.** Anything ambiguous belongs in `problems()`: `check()` exits on it before the first write. Non-blocking concerns go in `warnings()`.
- **Keep writes minimal:** one request per change, with the smallest body that does the job.
- **Messages say exactly what happened.** Fail with a clear message that says whether anything was written. User mistakes and network errors must never end in a traceback.
- **Tests run offline** against the made-up home in `tests/test_hue.py`.
  - If `export` output changes, regenerate `examples/layout.example.yaml`: `test_example_layout_is_real_export_output` fails until you do.
  - Add a test for every bug fixed.

## Useful snapshot fields

- `device`: `metadata.name` (the real name), `product_data`, `services`
- `room` / `zone`: `children`, `metadata.archetype`
- `scene`: `group`, `actions[].target.rid`, `status.last_recall`
- `behavior_instance` (automations and accessory setups):
  - `configuration`: `when` / `when_extended`, `where`, `what`
  - `dependees[].level` (`critical` means deleting the target deletes the automation)
- `zigbee_connectivity.status`, `device_power.power_state`, `motion_area_configuration`
- v1: `config.whitelist` (connected apps), `rules`, `schedules`, `resourcelinks`
  - `owner: <key of whitelist[N]>` names the app that made a v1 scene, rule or resourcelink
