# Architecture

hue-tidy is one Python file, `hue.py`. It talks to the Hue Bridge over its local HTTPS API (CLIP v2) and turns a desired state, a layout file or a scene file, into an ordered list of small requests: mostly `PUT`, a `POST` for each scene it creates, and a `DELETE` for each scene it deletes.

## Overview

```mermaid
flowchart LR
    subgraph machine["Your computer"]
        direction TB
        env[".env<br/>address · bridge id · key"]
        snaps[("snapshots/<br/>full backups")]
        files["layout or scene file<br/>desired state"]
        subgraph tool["hue.py"]
            direction TB
            pair["pair"]
            snapshot["snapshot"]
            export["export"]
            scenes["scenes"]
            apply["apply"]
            diff["diff"]
        end
    end
    subgraph bridge["Hue Bridge (local network)"]
        v2["CLIP API v2<br/>/clip/v2/resource"]
        v1["Legacy API v1<br/>/api/&lt;key&gt;"]
    end

    pair -- "link button + POST /api" --> v1
    pair --> env
    snapshot -- "GET" --> v2 & v1
    snapshot --> snaps
    export -- "GET (or a snapshot)" --> v2
    scenes -- "GET (or a snapshot)" --> v2
    export & scenes --> files
    files --> apply
    apply -- "GET" --> v1
    apply -- "GET, then PUT, POST or DELETE, one change per second" --> v2
    apply -- "backup first" --> snaps
    snaps -- "two snapshots" --> diff
```

Apart from `pair`, which asks v1 for an app key (`POST /api`), the v1 API is only ever read. `fetch` reads it, along with every v2 resource, whenever a command reads the live bridge, so that snapshots are complete: rules and schedules created by third-party apps, and the list of connected apps, exist only there. Each app's API key appears in it wherever v1 refers to that app, so `fetch` replaces every occurrence with `<key of whitelist[N]>` (see `without_keys`). `export` and `scenes` use only v2 data. `apply` reads v1 only to refuse deleting a scene that a v1 rule, schedule or resourcelink uses, and to warn when one uses a scene under `swap:`. Every write goes through v2.

`diff` works offline: it compares the v2 resources of two snapshot files, and only their setup fields (`SETUP`), not live state such as which lights are on. Each `~` line ends with the fields that changed.

## How `apply` works

```mermaid
flowchart TD
    load["load<br/>parse YAML strictly<br/>a mapping is a layout file, a list a scene file"] --> fetch["fetch<br/>GET v2 resources and v1 data"]
    fetch --> check{"check<br/>is the file valid?"}
    check -- "no" --> stop["exit 1<br/>nothing written"]
    check -- "yes" --> plan["plan<br/>ordered changes + side effects"]
    plan --> preview["print warnings and changes"]
    preview --> yes{"--yes?"}
    yes -- "no" --> done["exit 0<br/>nothing written"]
    yes -- "yes" --> backup["save snapshot"]
    backup --> send["send each change in order, DELETEs last<br/>1 per second · retry if busy · stop on first error<br/>re-read before the first DELETE"]
    send --> verify{"fetch again:<br/>anything left to change?"}
    verify -- "no" --> ok["Verified"]
    verify -- "yes" --> fail["exit 1<br/>list what didn't stick"]
```

`load` refuses a file of neither kind. `check` and `plan` take either kind. For a layout file, `check` runs `layout_problems` and `layout_warnings`, and `plan` runs `plan_layout`, which puts together `swaps`, `membership`, `settings` and `deletions`. For a scene file, `check` runs `scene_problems` and `scene_warnings`, and `plan` runs `plan_scenes`.

Desired and actual state are compared fresh on every run, so `apply` is idempotent. A run that stops halfway is finished by running it again: only what still differs is sent. That holds for scene files too: a scene created without an ID is found by its name on the next run.

## Code map

`hue.py` reads top to bottom in seven parts, after a few constants.

| Part | Functions | Role |
|---|---|---|
| Bridge | `tls`, `client`, `bridge`, `pair`, `new_key`, `fetch`, `without_keys`, `write_private`, `save`, `load_snapshot`, `send` | HTTPS with certificate pinning, pairing, full reads, private backups, careful writes |
| Layout | `index`, `of_type`, `name`, `mentions`, `users`, `devices`, `members`, `light_name`, `scene_group`, `titled`, `titled_in`, `plural`, `layout`, `placed`, `groups`, `quote`, `plain`, `heading`, `by_name`, `about`, `about_scene`, `export` | Turn the raw resource list into the editable view, name things for messages, and print the layout file |
| Layout files | `has_fields`, `load_layout`, `named`, `valid_name`, `repeated`, `spoken`, `sounds_like`, `v1_users`, `unswappable`, `can_replace`, `deletion_problems`, `layout_problems`, `repeated_scene_names`, `layout_warnings`, `names_of`, `owners`, `regroup`, `side_effects`, `membership`, `settings`, `swaps`, `deletions`, `plan_layout` | Read and check a layout file, and plan its changes and their side effects |
| Scene files | `bridge_color`, `file_color`, `bridge_action`, `file_entry`, `file_scene`, `bridge_palette`, `bridge_scene`, `flow`, `scenes_named`, `export_scenes`, `load_scenes`, `existing`, `lights_of`, `in_range`, `valid_color`, `bad_colors`, `light_problems`, `entry_problems`, `scene_problems`, `scene_warnings`, `scene_changes`, `plan_scenes` | Print scenes as a scene file, with colors by name from `COLORS`, check each light's entry against what it can show, and turn each scene into a `POST` or a minimal `PUT` |
| Apply | `StrictLoader`, `load`, `check`, `plan`, `refuse_scenes_in_use`, `apply` | Read either kind of file, check it, plan its changes, then back up, write and verify |
| Diff | `diff` | Compare the setup fields (`SETUP`) of two snapshots' v2 resources |
| CLI | `main` | Six commands and `--help`. Wrong arguments show the usage; Ctrl-C and network errors end with a message, never a traceback |

## Data structures

A **change** is a tuple `(method, rtype, rid, body, description)`. `rid` is `None` for a `POST`, and `body` is `None` for a `DELETE`. `send` turns a change into one request, and its description is the preview's `•` line.

A **layout** is a dict with five sections. `layout(res)` builds it from the bridge, and `load(file)` builds it from a layout file (through `load_layout`), adding the file's `swap` and `delete` sections (empty when the file has none). `plan_layout(want, res)` compares the two: `swaps` points whatever uses a scene under `swap:`, or a scene to delete, to its replacement; `membership` computes the room and zone changes and their side effects; `settings` computes names, icons and on/off states; and `deletions` the scene deletions. `placed(lay)` and `groups(lay)` give a layout's devices and its rooms and zones, wherever they sit.

```python
{
  "rooms":       {room_id: {"name", "archetype", "devices": {device_id: name}}},
  "unassigned":  {device_id: name},
  "zones":       {zone_id: {"name", "archetype", "lights": [light_id, ...]}},
  "scenes":      {scene_id: name},
  "automations": {automation_id: {"name", "enabled"}},
  "swap":        {scene_id: scene_id},              # from a file only
  "delete":      {scene_id: replace_with or None},  # from a file only
}
```

A **scene file** loads as a list of scenes, as written. Colors are `[x, y]` or a name from `COLORS`.

```python
[
  {"id": scene_id,  # optional
   "name", "group": room_or_zone_id, "speed", "palette": [color, ...],
   "lights": {light_id: {"on", "brightness", "color", "mirek", "gradient", "mode", "effect", "effect_speed"}}},
]
```

`bridge_scene` and `bridge_action` turn an entry into the bridge's scene body. `file_scene` goes the other way, from a scene on the bridge or a body about to be sent, with numbers rounded as the bridge may store them. `scene_changes` compares the two views, so it sends only what differs, and a light the file leaves alone keeps the bridge's own action.

## The writes

Each change is one request to `/clip/v2/resource/<type>`, plus `/<id>` for a `PUT` or a `DELETE`, with a minimal body.

| Change | Request |
|---|---|
| Rename a device | `PUT` `{"metadata": {"name": …}}` on `device` |
| Rename or re-icon a room or zone | `PUT` `{"metadata": {"name": …, "archetype": …}}` on `room` / `zone` |
| Room membership | `PUT` `{"children": [...]}` on `room`. The list is complete, because the bridge replaces it. |
| Zone lights | `PUT` `{"children": [...]}` on `zone` |
| Rename a scene | `PUT` `{"metadata": {"name": …}}` on `scene` / `smart_scene` |
| Rename or toggle an automation | `PUT` `{"metadata": {"name": …}}` and/or `{"enabled": …}` on `behavior_instance` |
| Swap a scene, or a deleted scene's replacement | `PUT` `{"configuration": …}` on `behavior_instance`, `{"week_timeslots": …}` on `smart_scene`: the whole field as read, with the scene IDs swapped |
| Create a scene | `POST` on `scene`: `type`, `metadata`, `group`, `actions`, `palette`, and `speed` if given |
| Edit a scene | `PUT` on `scene` with only what differs: `metadata`, `actions` (the complete list), `palette`, `speed` |
| Delete a scene | `DELETE` on `scene` / `smart_scene`, no body |

A layout file's changes are sent in this order:

1. Scene swaps: whatever uses a scene under `swap:`, or a scene to delete, is pointed to its replacement, in one `PUT` per automation or smart scene. Each rewrites a whole field as it was read, so they go before anything else can change it.
2. Remove devices from rooms. A device can belong to only one room, so it must leave the old room before joining the new one.
3. Add devices to rooms.
4. Zone edits.
5. Room and zone names and icons.
6. Device renames.
7. Scene renames.
8. Automation changes.
9. A fresh read of the bridge. If anything still uses a scene to delete, the run stops before deleting.
10. Scene deletions, smart scenes first (one can use a scene that is deleted too).

A scene file's changes are sent in the file's order: a `POST` for each new scene, a `PUT` for each changed one. Scenes affect nothing else, so there are no side effects to order around.

## Design decisions

- **One file, two dependencies.** The tool is small enough to read in one sitting, which matters for something that writes to your home. `uv run` resolves the inline dependency block, so there's nothing to install or package.
- **The desired state is a file, not a list of commands.** A file can be reviewed, diffed, versioned and re-applied. Rollback is just exporting an old snapshot and applying it, so there's no separate undo code.
- **Keyed by ID, annotated with comments.** IDs make every edit unambiguous, even when names are duplicated, which is the reason a cleanup is needed in the first place. Comments carry the human context: original name, product, offline flag, a scene's room or zone, when it was last recalled and what uses it.
- **Names are written as JSON strings.** JSON strings are valid YAML, so any punctuation round-trips safely; `quote` also escapes the few characters JSON leaves raw but YAML reads as line breaks or refuses. A strict loader rejects repeated keys, and validation rejects names that YAML turned into something else, such as `On` → `true`.
- **Names from the bridge are untrusted text.** Any connected app can set them. Comments and terminal output pass them through `plain`, which turns line breaks and control characters into spaces, so a name can't end its comment and add a line to the file, or send escape codes to the terminal.
- **Scenes are the only thing it creates or deletes.** A scene stands alone: creating or editing one changes nothing else on the bridge, and deleting one can only break what uses it, which `apply` checks and repoints first. Rooms, zones, devices and automations are tied to everything around them (removing a room, zone or scene cascades to automations that list it as a *critical* dependency), so they stay in the Hue app. Unused scenes pile up by the hundred, so `apply` deletes the ones you list, but only once nothing uses them: a scene in use needs a replacement, which `apply` swaps in first, and the bridge is read again before the first `DELETE`. Apart from deleted scenes, created scenes, swaps, and the scene and MotionAware settings the bridge drops when lights move, the tool's writes can be undone by applying a file exported from the backup snapshot, scene contents to the precision a scene file shows.
- **A scene without an ID is matched by name.** Otherwise every run of a file that creates a scene would create another copy, and the check after a `POST` couldn't find the scene it just made. Matching by name in its room or zone makes re-runs idempotent. A warning flags the match, in case a new scene was meant, and a name shared by several scenes is refused rather than guessed.
- **Validate everything, then write.** All checks run before the first write, so an invalid file never leaves the bridge half-changed.
- **Check only what the file changes.** The bridge can hold values `apply` would refuse, set by another app or added by a firmware update: an archetype, an effect, a name. Names, icons and a scene's lights are checked only where the file changes them, so an unedited export always passes.
- **Slow on purpose.** One write per second stays at or below the bridge's published limits (≈10 light commands/s, ≈1 group command/s). These are configuration writes, not light commands. Writes back off on `429`/`503`.
- **Pinned TLS.** Bridge certificates are signed by Signify's private root CA, and their common name is the bridge ID. `pair` reads that ID from the bridge on first contact (trust on first use, with the certificate still checked against the CA) and records it. Every later request is checked against it (via the `sni_hostname` request extension), not just against the CA.

## API notes

These were observed on a Hue Bridge Pro and are relied on above:

- `GET /clip/v2/resource` returns every resource in one call. That's the snapshot.
- The name that counts is `device.metadata.name`. The bridge copies it to the v1 light name, which voice assistants read. `light.metadata.name` is deprecated.
- Room children are devices, and a device belongs to one room. Zone children are light services and can overlap.
- A light that leaves a room is removed from that room's scenes. A light that joins a room is added to all of its scenes, switched on.
- A scene rename keeps its image, app data and light settings.
- A scene's `palette` must have `dimming` and `color_temperature` lists (empty ones do), and the bridge refuses one with an `effects` list next to `effects_v2`. `bridge_palette` sends back the lists it read and leaves `effects` out.
- In a scene action, an effect's color or white temperature goes in `effects_v2.action.parameters`, not at the action's top level.
- The bridge stores a scene's xy colors exactly as sent, so the check after a write finds them unchanged.
- Changing an automation's `configuration` makes the bridge recompute its `dependees`. After a swap, the automation depends on the new scene, not the old one.
- Changing room membership regenerates some of the bridge's hidden `private_group` light groups (same v1 IDs). Editing a schedule or automation that covers several rooms can make the bridge create or regenerate them too. Nothing user-facing refers to them; `diff` lists them as `grouped_light` lines.
