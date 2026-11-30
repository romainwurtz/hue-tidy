# Architecture

hue-tidy is one Python file, `hue.py`. It talks to the Hue Bridge over its local HTTPS API (CLIP v2) and turns a desired state, the layout file, into an ordered list of small `PUT` requests, and a `DELETE` for each scene it lists.

## Overview

```mermaid
flowchart LR
    subgraph machine["Your computer"]
        direction TB
        env[".env<br/>address · bridge id · key"]
        snaps[("snapshots/<br/>full backups")]
        layout["layout.yaml<br/>desired state"]
        subgraph tool["hue.py"]
            direction TB
            pair["pair"]
            snapshot["snapshot"]
            export["export"]
            apply["apply"]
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
    export --> layout
    layout --> apply
    apply -- "GET, then PUT or DELETE one change per second" --> v2
    apply -- "backup first" --> snaps
```

The v1 API is only ever read. `fetch` includes it so that snapshots are complete: rules and schedules created by third-party apps, and the list of connected apps, exist only there. Each app's API key appears in it wherever v1 refers to that app, so `fetch` replaces every occurrence with `<key of whitelist[N]>` (see `without_keys`). Export uses only v2 data. Apply reads v1 only to refuse deleting a scene that a v1 rule, schedule or resourcelink uses. Every write goes through v2.

## How `apply` works

```mermaid
flowchart TD
    load["load<br/>parse YAML strictly"] --> fetch["fetch<br/>GET /clip/v2/resource"]
    fetch --> check{"check<br/>is the file valid?"}
    check -- "no" --> stop["exit 1<br/>nothing written"]
    check -- "yes" --> plan["plan<br/>ordered changes + side effects"]
    plan --> preview["print warnings and changes"]
    preview --> yes{"--yes?"}
    yes -- "no" --> done["exit 0<br/>nothing written"]
    yes -- "yes" --> backup["save snapshot"]
    backup --> put["PUT each change, then DELETE scenes<br/>1 per second · retry if busy · stop on first error<br/>re-read before the first DELETE"]
    put --> verify{"fetch again:<br/>anything left to change?"}
    verify -- "no" --> ok["Verified"]
    verify -- "yes" --> fail["exit 1<br/>list what didn't stick"]
```

Desired and actual state are compared fresh on every run, so `apply` is idempotent. A run that stops halfway is finished by running it again: only what still differs is sent.

## Code map

`hue.py` reads top to bottom in four parts.

| Part | Functions | Role |
|---|---|---|
| Bridge | `tls`, `client`, `bridge`, `pair`, `new_key`, `fetch`, `without_keys`, `write_private`, `save`, `load_snapshot`, `send` | HTTPS with certificate pinning, pairing, full reads, private backups, careful writes |
| Layout | `index`, `of_type`, `name`, `mentions`, `devices`, `members`, `scene_group`, `layout`, `placed`, `groups`, `quote`, `plain`, `heading`, `by_name`, `about`, `export` | Turn the raw resource list into the editable view, and print it as YAML |
| Apply | `StrictLoader`, `has_fields`, `load`, `named`, `valid_name`, `repeated`, `spoken`, `sounds_like`, `titled`, `users`, `v1_users`, `deletion_problems`, `problems`, `warnings`, `check`, `names_of`, `owners`, `regroup`, `side_effects`, `membership`, `settings`, `deletions`, `plan`, `refuse_scenes_in_use`, `apply` | Read the file, validate it, compute ordered changes and their side effects, write and verify |
| CLI | `main` | Four commands |

The central data structure is the **layout**: a dict with five sections. `layout(res)` builds it from the bridge, and `load(file)` builds it from YAML. `plan(want, res)` compares the two: `membership` computes the room and zone changes and their side effects, `settings` computes names, icons and on/off states, and `deletions` the scene swaps and deletions. `load` also returns the file's `delete` section as `{scene_id: replace_with or None}`, empty when the file has none. `placed(lay)` and `groups(lay)` give a layout's devices and its rooms and zones, wherever they sit.

```python
{
  "rooms":       {room_id: {"name", "archetype", "devices": {device_id: name}}},
  "unassigned":  {device_id: name},
  "zones":       {zone_id: {"name", "archetype", "lights": [light_id, ...]}},
  "scenes":      {scene_id: name},
  "automations": {automation_id: {"name", "enabled"}},
}
```

## The writes

Each change is one `PUT /clip/v2/resource/<type>/<id>` with a minimal body, or a `DELETE` of a scene.

| Change | Request body |
|---|---|
| Rename a device | `{"metadata": {"name": …}}` on `device` |
| Rename or re-icon a room or zone | `{"metadata": {"name": …, "archetype": …}}` on `room` / `zone` |
| Room membership | `{"children": [...]}` on `room`. The list is complete, because the bridge replaces it. |
| Zone lights | `{"children": [...]}` on `zone` |
| Rename a scene | `{"metadata": {"name": …}}` on `scene` / `smart_scene` |
| Rename or toggle an automation | `{"metadata": {"name": …}}` and/or `{"enabled": …}` on `behavior_instance` |
| Swap a deleted scene for its replacement | `{"configuration": …}` on `behavior_instance`, `{"week_timeslots": …}` on `smart_scene`: the whole field as read, with the scene IDs swapped |
| Delete a scene | `DELETE` on `scene` / `smart_scene`, no body |

Changes are sent in this order:

1. Scene swaps: whatever uses a scene to delete is pointed to its replacement. Each rewrites a whole field as it was read, so they go before anything else can change it.
2. Remove devices from rooms. A device can belong to only one room, so it must leave the old room before joining the new one.
3. Add devices to rooms.
4. Zone edits.
5. Room and zone names and icons.
6. Device renames.
7. Scene renames.
8. Automation changes.
9. A fresh read of the bridge. If anything still uses a scene to delete, the run stops before deleting.
10. Scene deletions, smart scenes first (one can use a scene that is deleted too).

## Design decisions

- **One file, two dependencies.** The tool is small enough to read in one sitting, which matters for something that writes to your home. `uv run` resolves the inline dependency block, so there's nothing to install or package.
- **The desired state is a file, not a list of commands.** A file can be reviewed, diffed, versioned and re-applied. Rollback is just exporting an old snapshot and applying it, so there's no separate undo code.
- **Keyed by ID, annotated with comments.** IDs make every edit unambiguous, even when names are duplicated, which is the reason a cleanup is needed in the first place. Comments carry the human context: original name, product, offline flag, a scene's room.
- **Names are written as JSON strings.** JSON strings are valid YAML, so any punctuation round-trips safely; `quote` also escapes the few characters JSON leaves raw but YAML reads as line breaks or refuses. A strict loader rejects repeated keys, and validation rejects names that YAML turned into something else, such as `On` → `true`.
- **Names from the bridge are untrusted text.** Any connected app can set them. Comments and terminal output pass them through `plain`, which turns line breaks and control characters into spaces, so a name can't end its comment and add a line to the file, or send escape codes to the terminal.
- **No creating, and deleting only scenes nothing uses.** On the bridge, removing a room, zone or scene cascades to automations that list it as a *critical* dependency. Unused scenes pile up by the hundred, so `apply` deletes the ones you list, but only once nothing uses them: a scene in use needs a replacement, which `apply` swaps in first, and the bridge is read again before the first `DELETE`. Rooms, zones, devices and automations stay in the Hue app. Apart from deleted scenes and the scene changes the bridge makes when lights move, the tool's writes are reversible.
- **Validate everything, then write.** All checks run before the first `PUT`, so an invalid file never leaves the bridge half-changed.
- **Slow on purpose.** One write per second stays at or below the bridge's published limits (≈10 light commands/s, ≈1 group command/s). These are configuration writes, not light commands. Writes back off on `429`/`503`.
- **Pinned TLS.** Bridge certificates are signed by Signify's private root CA, and their common name is the bridge ID. `pair` reads that ID from the bridge on first contact (trust on first use, with the certificate still checked against the CA) and records it. Every later request is checked against it (via the `sni_hostname` request extension), not just against the CA.

## API notes

These were observed on a Hue Bridge Pro and are relied on above:

- `GET /clip/v2/resource` returns every resource in one call. That's the snapshot.
- The name that counts is `device.metadata.name`. The bridge copies it to the v1 light name, which voice assistants read. `light.metadata.name` is deprecated.
- Room children are devices, and a device belongs to one room. Zone children are light services and can overlap.
- A light that leaves a room is removed from that room's scenes. A light that joins a room is added to all of its scenes, switched on.
- A scene rename keeps its image, app data and light settings.
- Changing room membership regenerates some of the bridge's hidden `private_group` light groups (same v1 IDs). Nothing user-facing depends on them.
