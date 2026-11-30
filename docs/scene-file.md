# The scene file

`uv run hue.py scenes ID...` prints scenes as YAML, light by light. You edit them or add new ones, and `uv run hue.py apply FILE` previews the changes before writing them. [examples/scenes.example.yaml](../examples/scenes.example.yaml) is a complete file: the one scene of a small garden.

Keep scene files in `private/`, which is git-ignored. They describe your home.

## Exporting scenes

Give `scenes` scene IDs, room or zone IDs, or both. A room or zone ID stands for all of its scenes, sorted by name. Take the IDs from a [layout file](layout-file.md).

```sh
mkdir -p private
uv run hue.py scenes 0905dafe-7b74-5f97-81d7-93cd2237117e > private/garden.yaml   # every scene of the Garden
```

To read the scenes as they were at a snapshot, give the snapshot's `.json` file first, then at least one ID: `uv run hue.py scenes snapshots/<time>.json <id>`. That's how you [undo a scene file](#rolling-back). Smart scenes are left out, and a smart scene's ID is refused: a scene file can't edit them.

## Format

The file is a list of scenes:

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

Comments name each scene's room or zone and each light. `apply` ignores them.

| Key | | Meaning |
|---|---|---|
| `id` | optional | The scene to edit. Leave it out to create a scene, or to edit one by its name (see [Create or edit](#create-or-edit)). |
| `name` | required | Quoted, 1 to 32 bytes. |
| `group` | required | The ID of the scene's room or zone. A scene can't move to another one. |
| `speed` | optional | How fast the scene's colors change when it plays dynamically, from 0 to 1. |
| `palette` | optional | The [colors](#colors) the scene moves through when it plays dynamically. |
| `lights` | required | Each light in the scene, by light ID, and what it shows. At least one. |

Light IDs aren't device IDs ([how to find one](layout-file.md#what-you-can-change)). Each light must be in the scene's room or zone.

### Lights

Give a light one of `color`, `mirek`, `gradient` or `effect`, or none of them. An effect can take a `color` or a `mirek`. An empty entry, `{}`, only switches the light on.

| Key | Value | The light must |
|---|---|---|
| `on` | `false` switches the light off. Leave it out for on. | |
| `brightness` | 0 to 100, in percent | dim, unlike a smart plug that only switches on and off |
| `color` | A [color](#colors): `[x, y]` or a name | show colors |
| `mirek` | A white temperature: a whole number in the light's range, such as 153 to 454. Kelvin is 1,000,000 ÷ mirek, so 153 is about 6500 K (cool) and 454 about 2200 K (warm). | show white temperatures |
| `gradient` | A list of [colors](#colors), from 2 up to the light's number of gradient points | show gradients |
| `mode` | How the gradient is laid out (see [Gradients](#gradients)). Only with `gradient`. | list that mode |
| `effect` | An effect, such as `candle`, `fire` or `sparkle` (see [Effects](#effects)) | list that effect |
| `effect_speed` | 0 to 1. Only with `effect`. | |

### Colors

A color is `[x, y]`, a point in the CIE 1931 color space with both numbers from 0 to 1, or one of these names:

| Name | x, y |
|---|---|
| `red` | 0.675, 0.32 |
| `orange` | 0.59, 0.38 |
| `gold` | 0.52, 0.43 |
| `yellow` | 0.44, 0.49 |
| `green` | 0.17, 0.7 |
| `teal` | 0.17, 0.34 |
| `blue` | 0.16, 0.06 |
| `purple` | 0.25, 0.1 |
| `pink` | 0.45, 0.25 |
| `white` | 0.3227, 0.329 |
| `warm white` | 0.4598, 0.4105 |

Each is inside gamut C, the color range of recent Hue color lights. Exports write every color as `[x, y]`, rounded to 4 decimals, so a name reads back as its numbers.

### Gradients

A gradient light, such as a gradient light strip or string lights, shows several colors along its length. `gradient` lists them in order, from 2 up to the light's number of points. `mode` says how they're laid out, and defaults to `interpolated_palette`:

| Mode | Looks |
|---|---|
| `interpolated_palette` | Linear: the colors blend from one end to the other, in order. |
| `interpolated_palette_mirrored` | Mirrored: the same blend, reflected around the middle. |
| `random_pixelated` | Scattered: the colors placed at random along the light. |
| `segmented_palette` | Segmented: each color in its own section. |

Each light lists the modes it supports, and `apply` refuses the others. [Designing scenes](playbook.md#designing-scenes) has advice on choosing colors and modes.

### Effects

`effect` takes an effect from the light's own list, which differs from light to light. When a light doesn't list the effect you give, the error message lists the ones it has, such as `effect must be one of candle, fire, sparkle`.

An effect can take a `color` or a `mirek`, and an `effect_speed` from 0 to 1. An entry can't have both an effect and a gradient.

### Palette and speed

`palette` and `speed` belong to the whole scene. They're used when the scene plays dynamically: the lights move through the palette's colors at that speed.

When it changes an existing palette, `apply` keeps each color's brightness and the palette's other lists (brightness, white temperature and effects) as they were. A color added to the palette plays at full brightness.

## Create or edit

An entry with an `id` edits that scene. An entry without one is matched by name, ignoring case, in its room or zone. Scenes that other entries in the file change by `id` are left out of the match, since those entries may rename them:

| The entry has | `apply` |
|---|---|
| an `id` | edits that scene |
| no `id`, and no scene of that name | creates the scene |
| no `id`, and one scene of that name | edits that scene, with a warning |
| no `id`, and several scenes of that name | refuses the file: add the `id` of the one to change |

So a file that creates scenes can be applied again: the next run finds each scene by its name and sends only what differs. To copy a scene, export it, delete its `id` line and give it a new name.

A new scene for the Garden, with a gradient on the string lights and a gold sparkle on the spot:

```yaml
- name: "Gilded"
  group: 0905dafe-7b74-5f97-81d7-93cd2237117e  # Garden
  palette: [warm white, gold]
  lights:
    c1e79050-27ec-5759-9fe7-33d11fed2d2e: {brightness: 90, gradient: [red, orange, gold], mode: interpolated_palette}  # Garden string
    3f0b3c68-f321-5e0e-b139-b718e475543d: {brightness: 60, effect: sparkle, color: gold, effect_speed: 0.4}  # Garden spot
```

```console
$ uv run hue.py apply private/garden.yaml
• create scene "Gilded" in "Garden" (2 lights)

1 change. Nothing written; rerun with --yes to apply.
```

An edit is listed by what it changes, such as `• scene "Evening" in "Garden": rename to "Dusk", change 1 of 2 lights, speed 0.5`.

Each new scene is one `POST`. Each changed scene is one `PUT`, with only what differs:

- A light the file leaves as it is keeps the bridge's own settings.
- Removing a light's line removes that light from the scene.
- Leaving out `palette` or `speed` leaves them as they are.

`apply` writes scenes but never recalls them. Recall one in the Hue app to see it, adjust the file, and apply again.

## Validation

`apply` refuses the whole file, before writing anything, if:

- a scene has no `name`, `group` or `lights`, or isn't shaped like an export's
- a key is unknown
- `group` isn't a room or zone
- an `id` isn't a scene on the bridge, is a smart scene, or belongs to another room or zone
- an entry without an `id` matches several scenes, or the file lists the same scene twice
- a new scene's name, or a name you changed, isn't text of 1–32 bytes
- a scene has no lights
- `brightness` isn't from 0 to 100, `speed` or `effect_speed` isn't from 0 to 1, or `on` isn't `true` or `false`
- a color isn't `[x, y]` with both numbers from 0 to 1, or a name from the table
- a light ID is unknown, or the light isn't in the scene's room or zone
- an entry has more than one of `color`, `mirek` and `gradient`, or an `effect` with a `gradient`, or a `mode` without a `gradient`, or an `effect_speed` without an `effect`
- a light can't show what its entry asks for: a `brightness` (a light that only switches on and off, such as a smart plug), colors, white temperatures or that `mirek`, gradients or that many points, that `mode` or that `effect`

As in a layout file, names and lights are checked only where the file changes them. An unedited export always passes, even when the bridge holds a value `apply` would refuse.

Each problem names its scene and light:

```
The file has problems, nothing was written:
  scene "Evening" in "Garden": "Garden spot": effect must be one of candle, fire, sparkle
```

## Warnings

| Warning | Meaning |
|---|---|
| `scene "X" in "R" has no id: it changes the existing scene of that name` | An entry without an `id` matches a scene of R, so it edits that scene. To create a new one, give it another name. |
| `scene 'X' is used more than once in 'R'` | Once the file is applied, R would hold more than one scene of that name (ignoring case), such as a copy you forgot to rename. |

## Rolling back

A layout file holds only scene names, so it can't undo a scene file. Before its first write, `apply --yes` saves a snapshot and prints its path after `Backup:`. Export the same scenes from that snapshot, and apply them:

```sh
uv run hue.py scenes snapshots/<time>.json <scene, room or zone id> > private/scenes-rollback.yaml
uv run hue.py apply private/scenes-rollback.yaml          # preview
uv run hue.py apply private/scenes-rollback.yaml --yes
```

- **Scenes you changed** go back only as precisely as the file shows them, such as brightness to the whole percent and colors to 4 decimals. Settings a scene file doesn't show aren't restored. Lights you didn't change keep their exact settings.
- **Scenes you created** stay. Delete them under `delete:` in a [layout file](layout-file.md#deleting-scenes).
- **A scene deleted since** is refused by its `id`. Remove its `id:` line to create it again: it gets a new ID, so nothing that used the old scene uses it.

## What a scene file can't do

- **Edit smart scenes.** A smart scene, such as Natural light, is a schedule of scenes, not a scene. A layout file can rename, swap or delete one.
- **Move a scene** to another room or zone.
- **Delete a scene.** List it under `delete:` in a [layout file](layout-file.md#deleting-scenes).
- **Recall a scene.** `apply` never switches lights.
- **Set a picture.** `apply` sends no picture for the scenes it creates.
- **Keep settings it doesn't show on a light you change.** That light's action is written from its entry alone. Lights you leave as they are keep everything.
