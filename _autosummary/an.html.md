# an

an — AI-driven structured animation.

Public API surface (curated). See `an.ir` for the Scene IR, `an.adapters`
for renderer plumbing, `an.audio` for TTS/lip-sync protocols, `an.verify`
for verification, and `an.stores` for the project mall.

```pycon
>>> import an
>>> 'SceneIR' in an.__all__
True
```

### Functions

| [`set_`](#an.set_)(target, property, value, \*[, at])            | Discrete property set at time `at` (relative to its enclosing scope).          |
|-----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------|
| [`tween`](#an.tween)(target, property, to, duration, \*[, ...])   | Animate a property from `from_` (or its current value) to `to`.                |
| [`sequence`](#an.sequence)(\*actions)                                | Run children one after the other.                                              |
| [`parallel`](#an.parallel)(\*actions)                                | Run all children at once.                                                      |
| [`stagger`](#an.stagger)(lag, \*actions)                            | Start each action `lag` seconds after the previous one STARTS.                 |
| [`crowd`](#an.crowd)(id, \*, ref, count[, kind, store, ...])      | `count` entities of one asset (`kind`/`store`/`ref`) placed in `area`.         |
| [`fan_out`](#an.fan_out)(action, members, \*[, crowd_id])           | A copy of `action` per member, its targets moved from the crowd to the member. |
| [`delay`](#an.delay)(duration)                                    | An empty span that consumes time.                                              |
| [`loop`](#an.loop)(action, count)                                | Repeat `action` `count` times.                                                 |
| [`flatten`](#an.flatten)(action, \*[, start, play_extent])          | Walk a composition tree, emitting leaf actions with absolute times.            |
| [`validate_schema`](#an.validate_schema)(doc)                               | Validate that `doc` (dict, JSON string, or SceneIR) conforms to the schema.    |
| [`validate_semantic`](#an.validate_semantic)(scene, \*[, ...])                | Cross-field semantic checks.                                                   |
| [`markdown_to_ir`](#an.markdown_to_ir)(md_text)                            | Parse the structured Markdown form of a scene into a SceneIR.                  |
| [`ir_to_markdown`](#an.ir_to_markdown)(scene)                              | Render a SceneIR back into the structured Markdown form.                       |
| [`init`](#an.init)(project_dir, \*[, name, force])               | Create a fresh an project at `project_dir`.                                    |
| [`load`](#an.load)(project_dir, \*[, check_kinds, ...])          | Load an existing project.                                                      |
| [`save`](#an.save)(project)                                      | Persist a Project's current scene back to disk (md + json).                    |
| [`build_project_mall`](#an.build_project_mall)(project_dir, \*[, ensure, ...]) | Build the standard project mall over `project_dir`.                            |
| [`check_requirements`](#an.check_requirements)()                               | Return a per-tool status dict.                                                 |

### Classes

| [`SceneIR`](#an.SceneIR)(\*[, version, compatible_version, ...])   | Top-level Scene IR document.                             |
|----------------------------------------------------------------------------------------------------|----------------------------------------------------------|
| [`Meta`](#an.Meta)(\*[, title, author, duration, fps, ...])     | Scene metadata.                                          |
| [`AssetRef`](#an.AssetRef)(\*, kind, id, store, ref[, ...])         | Reference to an entry in a project store.                |
| [`Shot`](#an.Shot)(\*, id[, renderer, duration, camera, ...])   | A single rendered unit.                                  |
| [`Dialogue`](#an.Dialogue)(\*, speaker, text[, voice_ref, ...])     | One line of spoken dialogue.                             |
| [`Camera`](#an.Camera)(\*[, shake, follow, move, keys])           | Camera state for a shot: a named move, or explicit keys. |
| [`Resolution`](#an.Resolution)(\*[, width, height])                   | Pixel dimensions of the rendered output.                 |
| [`FlatAction`](#an.FlatAction)(start, end, action)                    | A leaf action with its absolute start and end times.     |
| [`Project`](#an.Project)(root, mall, scene)                        | A loaded an project: directory + mall + current scene.   |

### *class* an.AssetRef(\*, kind, id, store, ref, overrides=None, stage=None, library=None, joints=<factory>, \*\*extra_data)

Bases: `_IRModel`

Reference to an entry in a project store.

The IR never inlines large assets. Instead it references them by store
name + key, so the same character/voice/environment is reusable across
scenes. `overrides` lets a single shot tweak presentation without
forking the asset.

```pycon
>>> AssetRef(kind="character", id="maya", store="characters", ref="maya-v1").id
'maya'
```

#### joints *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[JointSpec](an.ir.schema.html.md#an.ir.schema.JointSpec)]*

its parts’
limits, its strings, its pins to other entities; `a` is relative to
the entity. Omitted when empty, so no stored scene changes.

* **Type:**
  Joints this entity declares (`JointSpec`, ADR 0008)

#### kind *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)*

it selected nothing (the compiler
skipped it, nothing read the styles store) and the name belonged to the
renderer selector. Art direction arrives as a StylePack (#112).

A `str` in the schema, not a `Literal` (ADR 0001 decision 2): the
values are the REGISTERED entity kinds ([`an.genres`](an.genres.html.md#module-an.genres)) — the core’s
`environment`, `prop` and `voice`, a genre’s `character` — and
`an validate` checks it against that registry, naming the genre that
provides an unregistered one.

* **Type:**
  `"style"` was retired in an#106

#### library *: [str](https://docs.python.org/3/builtins/stdtypes.html#str) | [None](https://docs.python.org/3/builtins/constants.html#None)*

The asset-library version this entry was checked out from (ADR 0005
decision 8): `"[<library>:]<asset_id>@<version>"`, e.g.
`"cutan:character.alice-reiniger@v003"` (grammar:
[`an.library.ids.parse_ref()`](an.library.ids.html.md#an.library.ids.parse_ref), a pinned version required: `vNNN` or
`sha256:<prefix>`, never `latest`). `None` — the
default, and every document written before the library existed — means
the asset is the project’s own. Today the strategy is check-out, so
`ref` still names the project-store key the compiler reads and this
field is the pin beside it; live reference resolves it instead, later.

Additive and omit-when-unset, like `stage`: an unset `library`
leaves no trace in a dump, so no stored scene changes and no schema
version moves.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {'extra': 'allow', 'populate_by_name': True}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### stage *: [StagePlacement](an.ir.schema.html.md#an.ir.schema.StagePlacement) | [None](https://docs.python.org/3/builtins/constants.html#None)*

Where on the stage this entity stands. `None` — the default and what
every existing document has — means “wherever the layout puts it”,
which for characters is the evenly-spaced row the compiler computes.

**Additive by construction, and hash-free by construction**: the
contract hashes the COMPILED document, and an `AssetRef` never reaches
it. So this field can grow without retiring a single ledger row.

### *class* an.Camera(`*`, shake=None, follow=None, move=None, keys=None, \*\*extra_data)

Bases: `_CameraShakes`

Camera state for a shot: a named move, or explicit keys.

```pycon
>>> Camera(move="push_in").move
'push_in'
>>> Camera(keys=[CameraKey(at=0.0), CameraKey(at=2.0, x=-200.0)]).keys[1].x
-200.0
```

**One code path, two front doors** — the shape the dialogue `[emotion]`
sugar already uses. A named `move` desugars to a key list; `keys` is that
list written out. Setting both raises, because a scene that says two
things about the same camera has no reading that is not a guess.

`keys` defaults to `None`, not `[]`, and that too is load-bearing: the
markdown writer dumps the camera with `exclude_none=True`, which KEEPS
empty lists — an empty default would write `keys: []` into every camera
block it regenerates.

`position`, `target` and `focal_length` were removed in an#109. They were
written into every `scene.md` this package ever generated and read by
nothing; a registered migration drops them.

#### keys *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[CameraKey](an.ir.schema.html.md#an.ir.schema.CameraKey)] | [None](https://docs.python.org/3/builtins/constants.html#None)*

The explicit door. `None` = use `move`.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {'extra': 'allow', 'populate_by_name': True}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### move *: [str](https://docs.python.org/3/builtins/stdtypes.html#str) | [None](https://docs.python.org/3/builtins/constants.html#None)*

A named preset — sugar for `keys`. The cutout renderer’s vocabulary is
`an.stage.compile.CAMERA_MOVES`; validate and the compiler are
pinned to the same table by test, because a move that validates and then
raises is the failure `_check_renderable` exists to prevent.

### *class* an.Dialogue(`*`, speaker, text, voice_ref=None, start=None, duration=None, emotion=None, emotion_intensity=None, viseme_track=None, word_timings=None, audio_ref=None, viseme_ref=None, leveled=None, spoken=None, pause=None, at=None, direction=None, \*\*extra_data)

Bases: `_IRModel`

One line of spoken dialogue.

`start` and `duration` are None until the audio pipeline runs (TTS
gives us a real duration); the pipeline stamps them then, deriving
`start` from the author’s `pause` / `at` ([`planned_start()`](#an.Dialogue.planned_start)).

#### at *: [float](https://docs.python.org/3/builtins/functions.html#float) | [None](https://docs.python.org/3/builtins/constants.html#None)*

Where this line starts, in SHOT seconds, whatever came before it —
`(at 3.0)` in `scene.md`. `start` is what the audio pipeline
DERIVES from `at`/`pause` on every pass; these two are what the
author wrote (an#187).

#### direction *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)] | [None](https://docs.python.org/3/builtins/constants.html#None)*

How the line is DELIVERED — cues such as `["excited"]` or
`["sighs", "annoyed"]`, `{excited}` in `scene.md` (an#209). A TTS
model that takes inline audio tags (ElevenLabs v3/v4) receives them as
`[excited] Hi!`; others ignore them. Never part of `text`, so
captions and lip-sync alignment never see a cue.

#### emotion_intensity *: [float](https://docs.python.org/3/builtins/functions.html#float) | [None](https://docs.python.org/3/builtins/constants.html#None)*

`maya [angry 0.4]: …`
in `scene.md`, a typed parameter on the (b-name) emotion. `None` is
full strength, and is omitted from JSON.

* **Type:**
  How strongly `emotion` shows, 0..1 (an#253)

#### leveled *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict) | [None](https://docs.python.org/3/builtins/constants.html#None)*

<the synthesized
line’s audio_ref>, “gain_db”: <its voice’s gain>}\`\` when `audio_ref`
is the leveled audio. `None` — unleveled — is omitted from JSON.

* **Type:**
  Stamped by voice leveling (an#315)
* **Type:**
  ```
  ``
  ```

  {“source”

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {'extra': 'allow', 'populate_by_name': True}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### pause *: [float](https://docs.python.org/3/builtins/functions.html#float) | [None](https://docs.python.org/3/builtins/constants.html#None)*

Seconds of silence before this line, after the previous line’s speech
ends (the shot start, for the first line) — `(pause 1.5)` in `scene.md`.

#### planned_start(cursor)

Where this line starts, given the previous line ends at `cursor`.

The one rule the audio pipeline stamps into `start` and `an validate`
lays lines out by: `at` if set, else `cursor + pause`. A `start`
on a line never synthesized (no `audio_ref`) was authored — the
spelling of `at` before an#187 — and counts as one; a synthesized
line’s `start` is the pipeline’s own stamp, re-derived here.

```pycon
>>> Dialogue(speaker="a", text="bye", pause=1.5).planned_start(0.8)
2.3
>>> Dialogue(speaker="a", text="bye", at=4.0).planned_start(0.8)
4.0
>>> Dialogue(speaker="a", text="bye").planned_start(0.8)
0.8
```

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

#### spoken *: [float](https://docs.python.org/3/builtins/functions.html#float) | [None](https://docs.python.org/3/builtins/constants.html#None)*

seconds from the line’s start to the end of its
AUDIBLE speech — its take’s own trailing silence left out — stamped
with `duration` from the line’s audio. The next line’s `pause` counts
from here (a line with no pause still follows the whole take).
`None` (silent audio, a line its voice’s `trim_silence` already cut to
the tail the author keeps, a line stamped before an#397) counts from the
end of `duration`, as before. Never written to JSON: it is read off
the line’s stored audio on every pass (the audio pipeline, and a render
that skips synthesis), so `scene.json` and its fixtures do not change.

* **Type:**
  DERIVED (an#397)

#### word_timings *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[WordTimingIR](an.ir.schema.html.md#an.ir.schema.WordTimingIR)] | [None](https://docs.python.org/3/builtins/constants.html#None)*

The provider’s word timings, line-relative; `None` when the provider
has none (offline, Rhubarb) or the line was stamped before an#96.

### *class* an.FlatAction(start, end, action)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A leaf action with its absolute start and end times.

The flat-form list is the canonical representation passed to renderers
and verifiers. Composition nodes (sequence/parallel/delay/loop) do not
appear in the flat form — they’re collapsed into time offsets.

### *class* an.Meta(\*, title='', author='', duration=0.0, fps=30, resolution=<factory>, default_renderer='cutout', notes='', step_hz=None, style_pack=None, default_easing=None, sounds=<factory>, captions=None, closing_transition=None, voice_loudness=None, light=None, px_per_metre=None, \*\*extra_data)

Bases: `_IRModel`

Scene metadata.

#### captions *: [Captions](an.ir.schema.html.md#an.ir.schema.Captions) | [None](https://docs.python.org/3/builtins/constants.html#None)*

Captions from the dialogue’s word timings (`Captions`, an#175);
`None` — the default — is none, omitted from JSON like `style_pack`.

#### closing_transition *: [Transition](an.ir.schema.html.md#an.ir.schema.Transition) | [None](https://docs.python.org/3/builtins/constants.html#None)*

a `fade` to its `color` over its
`duration`, on the last shot’s last frames (the film’s length is
unchanged, and its final frame is the colour; the sound fades with it).
`None` (or a `cut`) ends on the last frame as drawn. A dissolve has
nothing to dissolve into, so it is refused.

* **Type:**
  How the film ENDS (an#389)

#### default_easing *: [str](https://docs.python.org/3/builtins/stdtypes.html#str) | [tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[float](https://docs.python.org/3/builtins/functions.html#float), [float](https://docs.python.org/3/builtins/functions.html#float), [float](https://docs.python.org/3/builtins/functions.html#float), [float](https://docs.python.org/3/builtins/functions.html#float)] | [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[float](https://docs.python.org/3/builtins/functions.html#float)] | [None](https://docs.python.org/3/builtins/constants.html#None)*

The easing every authored `tween` that names none is drawn with
(an#166) — `"linear"` for a snappy South Park cadence, an overshooting
cubic-Bezier for a bouncy one. Precedence is \*\*tween > this > the
built-in `"ease_in_out"``** (:meth:`TweenAction.resolved_easing`).
``None` — the default and what every existing document has — changes
nothing, and is omitted from JSON like `style_pack`, so no committed
scene and no compiled document moves. It reaches authored tweens ONLY:
a motion preset writes its own easings, the camera’s named moves supply
theirs, and blinks, `play` clips and swap channels have none to
inherit. There is no per-shot override yet — style is a scene’s.

#### default_renderer *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)*

a registered renderer’s name.

* **Type:**
  Like [`Shot.renderer`](#an.Shot.renderer)

#### light *: [SceneLight](an.ir.schema.html.md#an.ir.schema.SceneLight) | [None](https://docs.python.org/3/builtins/constants.html#None)*

The scene’s one light (`SceneLight`, catalogue D1); `None` —
the default — declares none, checks nothing, and is omitted from JSON.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {'extra': 'allow', 'populate_by_name': True}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### px_per_metre *: [float](https://docs.python.org/3/builtins/functions.html#float) | [None](https://docs.python.org/3/builtins/constants.html#None)*

~235).
Falls (`release`, `topple`) derive their pull from it
(`gravity_from_scale()`) unless the shot or the style pack names
one; `None` — the default — keeps the bare 980 px/s² (an#805).

* **Type:**
  How many scene px make a metre (a figure 1.7 m tall at 400 px

#### sounds *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[SoundCue](an.ir.schema.html.md#an.ir.schema.SoundCue)]*

Sound cues in FILM time — a music bed, an ambience under every shot
(`SoundCue`). Empty, the default, is no sound layer at all.

#### step_hz *: [float](https://docs.python.org/3/builtins/functions.html#float) | [None](https://docs.python.org/3/builtins/constants.html#None)*

Stepped timing for AUTHORED TWEENS, in pose updates per second; `None`
(the default) leaves every tween smooth. At 30 fps, `15` is “on twos”
and `10` “on threes” — the character-animation practice Spider-Verse
made famous (characters on twos, simulation on ones). The camera is
exempt by construction, as are swap channels (already stepped by
format), compiled blinks and `play` clips: only `tween` curves are
resampled — sample-and-hold of the eased curve on a SHOT-wide grid
(every tween in a shot shares it; it restarts at a cut), not a retiming
into holds and fast transitions. A tween’s own START and END are always
pose changes too, so a tween that begins or ends off-grid changes pose
on that frame as well as on the grid (a `set` at an off-grid `at`
likewise lands where it was authored). A shot’s own `step_hz`
overrides this. Must be positive (schema) and `<= fps` (validate +
compile), an#89.

#### style_pack *: [str](https://docs.python.org/3/builtins/stdtypes.html#str) | [None](https://docs.python.org/3/builtins/constants.html#None)*

The `StylePack` in the project’s `styles` store this scene is drawn
under, by key. `None` — the default and what every existing document
has — leaves every colour exactly where it is, which is why adding this
moved no corpus hash (an#112).

A pack changes what the COMPILER decides: the character palette, the
leg and pupil colours, the environment presets’ sky and ground — and SVG
art whose descriptor tags its colours by role (`colour_roles`, written by
`an character new`). Untagged art is never inferred (inferring a role
from a pixel is what produced an#99’s wrong-tone lid); a rig a pack
cannot reach is WARNED about by name at compile.

#### voice_loudness *: [VoiceLoudness](an.ir.schema.html.md#an.ir.schema.VoiceLoudness) | [None](https://docs.python.org/3/builtins/constants.html#None)*

One loudness for every voice (`VoiceLoudness`, an#315); `None`
— the default — levels nothing, and is omitted from JSON.

### *class* an.Project(root, mall, scene)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A loaded an project: directory + mall + current scene.

### *class* an.Resolution(`*`, width=1920, height=1080, \*\*extra_data)

Bases: `_IRModel`

Pixel dimensions of the rendered output.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {'extra': 'allow', 'populate_by_name': True}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* an.SceneIR(\*, version='0.3.0', compatible_version='0.3.0', kind='SceneIR', meta=<factory>, assets=<factory>, timeline=<factory>, world=None, \*\*extra_data)

Bases: `_IRModel`

Top-level Scene IR document. The SSOT.

A document is portable, diffable, and renderer-agnostic. Persisted as JSON
at `ir/scene.json` inside an an project.

```pycon
>>> from an.base import SCHEMA_VERSION
>>> doc = SceneIR(meta=Meta(title="Hello"))
>>> doc.version == SCHEMA_VERSION
True
>>> round_tripped = SceneIR.model_validate_json(doc.model_dump_json())
>>> round_tripped.meta.title
'Hello'
```

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {'extra': 'allow', 'populate_by_name': True}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### world *: [World](an.ir.schema.html.md#an.ir.schema.World) | [None](https://docs.python.org/3/builtins/constants.html#None)*

its members at world positions, its
named viewpoints and its travel. `None` — the default, and every
document written before it existed — is no world at all: every shot is
placed by hand. Omitted from JSON when unset (the `stage` rule), so no
stored scene and no schema version moves.

* **Type:**
  The scene’s **world** (ADR 0009)

### *class* an.Shot(\*, id, renderer='cutout', duration=5.0, camera=None, entities=<factory>, actions=<factory>, dialogue=<factory>, narration=<factory>, options=<factory>, step_hz=None, transition=None, sounds=<factory>, policy=None, viewpoint=None, welds=<factory>, joints=<factory>, solve=None, continue_from=None, \*\*extra_data)

Bases: `_IRModel`

A single rendered unit. A scene is a sequence of shots.

A shot’s `renderer` selects the backend that draws it. Every renderer must accept the
same Shot fields; renderer-specific options go under `options`.

#### continue_from *: [str](https://docs.python.org/3/builtins/stdtypes.html#str) | [None](https://docs.python.org/3/builtins/constants.html#None)*

`"<shot id>"` in this
scene, or `"<scene file>#<shot id>"` in a sibling scene file. Every
entity this shot shares with that one opens as that one ends (its
transform, swap keys, alpha, and what holds it); this shot’s own opening
`set`/`tween` wins. Written `continue:` in the shot block; resolved
before compile ([`an.continuity`](an.continuity.html.md#module-an.continuity)). `None` (omitted): opens as staged.

* **Type:**
  Open from another shot’s end state (an#542)

#### joints *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[JointSpec](an.ir.schema.html.md#an.ir.schema.JointSpec)]*

Joints between this shot’s bodies (`JointSpec`, ADR 0008); the
`solve` compile pass keeps them at every frame. Omitted when empty.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {'extra': 'allow', 'populate_by_name': True}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### policy *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [Any](https://docs.python.org/3/library/typing.html#typing.Any)] | [None](https://docs.python.org/3/builtins/constants.html#None)*

per aspect, the methods it prefers in
order, over the style pack’s (`StylePack.policy`) and under an author’s
request — `{"locomotion": ["loco.glide"]}`. `None`: the style’s.

* **Type:**
  This shot’s **policy** (an#348)

#### renderer *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)*

Which RENDERER draws this shot — not art direction. The field was
called `style` until an#106, colliding with the styles store (which
holds art direction) and with `AssetRef(kind="style")`; one word for two
meanings is how a scene came to declare a “style” that selected a
renderer while the thing that actually styles it went unread.
A `str` in the schema (ADR 0001 decision 2): any name a renderer
registered (`an.adapters.register_renderer`), checked by `an
validate`. `cutout` stays the persisted default (decision 9).

#### solve *: [SolveSettings](an.ir.schema.html.md#an.ir.schema.SolveSettings) | [None](https://docs.python.org/3/builtins/constants.html#None)*

mode, gravity and
damping over the style pack’s. `None` (omitted): the defaults.

* **Type:**
  How this shot is solved (`SolveSettings`)

#### sounds *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[SoundCue](an.ir.schema.html.md#an.ir.schema.SoundCue)]*

Sound cues in SHOT-local time (`SoundCue`).

#### step_hz *: [float](https://docs.python.org/3/builtins/functions.html#float) | [None](https://docs.python.org/3/builtins/constants.html#None)*

Per-shot override of [`Meta.step_hz`](#an.Meta.step_hz) (`None` = inherit).

#### transition *: [Transition](an.ir.schema.html.md#an.ir.schema.Transition) | [None](https://docs.python.org/3/builtins/constants.html#None)*

How this shot is entered (`Transition`); `None` is a hard cut.

#### viewpoint *: [str](https://docs.python.org/3/builtins/stdtypes.html#str) | [Viewpoint](an.ir.schema.html.md#an.ir.schema.Viewpoint) | [None](https://docs.python.org/3/builtins/constants.html#None)*

the name
of one of `world.viewpoints` or an inline `Viewpoint`. `None`
(the default, and every document written before the world existed)
means the shot is placed by hand, as it always was. Omitted from JSON
when unset, like `policy`.

* **Type:**
  This shot’s **viewpoint** onto the scene’s world (ADR 0009)

#### welds *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[Weld](an.ir.schema.html.md#an.ir.schema.Weld)]*

Items held by something for a span (`Weld`); omitted when empty.

### an.build_project_mall(project_dir, `*`, ensure=False, scene_file='scene.md', \*\*overrides)

Build the standard project mall over `project_dir`.

Building it lays out nothing (an#696): every file store makes its folder
on its first write, a missing one reading as empty. `ensure=True`
(`an init`) lays out the tree at once: each store’s folder, through the
store, and the `UNSTORED_FOLDERS`. `scene_file` picks the scene
the `scenes` store holds (an#539; `scene.md` by default). Pass keyword
overrides to swap in alternate stores (e.g. an in-memory `dict` for tests).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`MutableMapping`](https://docs.python.org/3/library/typing.html#typing.MutableMapping)]

### an.check_requirements()

Return a per-tool status dict.

The CLI subcommand `an check` pretty-prints this. Programmatic callers
can inspect the dict directly.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### an.crowd(id, `*`, ref, count, kind='prop', store=None, layout='grid', area=(-480.0, -60.0, 480.0, 240.0), scale=1.0, scale_jitter=0.0, jitter=0.0, seed=0)

`count` entities of one asset (`kind`/`store`/`ref`) placed in `area`.

id: the crowd’s name; member `k` is `<id>_<k>` (`member_id()`)
ref: the asset every member draws
count: how many (at least 1)
kind: the entity kind (`prop`, or a genre’s, such as `character`)
store: the store the asset lives in (default: the kind’s registered store)
layout: `grid` (rows filled from the back), `row` or `scatter`
area: `(x0, y0, x1, y1)` in scene pixels about the stage centre; a

> member’s stage point stands inside it

scale: every member’s stage scale
scale_jitter: each member’s scale varies by up to this fraction (`0.1`: ±10%)
jitter: each grid or row member moves by up to this fraction of its cell
seed: the scatter and the jitters are drawn from it

```pycon
>>> [m.stage.at for m in crowd("line", ref="dot", count=3, layout="row", area=(0, 0, 300, 100))]
[(50.0, 50.0), (150.0, 50.0), (250.0, 50.0)]
>>> crowd("x", ref="dot", count=0)
Traceback (most recent call last):
...
ValueError: a crowd needs at least one member; got count=0
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`AssetRef`](an.ir.schema.html.md#an.ir.schema.AssetRef)]

### an.delay(duration)

An empty span that consumes time. Useful inside `sequence`.

* **Return type:**
  [`DelayAction`](an.ir.schema.html.md#an.ir.schema.DelayAction)

### an.fan_out(action, members, `*`, crowd_id=None)

A copy of `action` per member, its targets moved from the crowd to the member.

action: any action, leaf or composite; every target naming the crowd
: (`army`, or a node of it, `army/arm_l`) is rewritten

members: the crowd’s members (`AssetRef` s or ids), in order
crowd_id: the crowd’s name (default: read off the first member’s id,

> `army_0` -> `army`)

Pair it with [`an.ir.compose.stagger()`](an.ir.compose.html.md#an.ir.compose.stagger) for a ripple through the ranks,
or [`parallel()`](an.ir.compose.html.md#an.ir.compose.parallel) for the crowd moving as one.

```pycon
>>> from an.ir.compose import tween
>>> [a.target for a in fan_out(tween("army/arm_l", "rotation", to=1.0, duration=0.5), ["army_0", "army_1"])]
['army_0/arm_l', 'army_1/arm_l']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### an.flatten(action, `*`, start=0.0, play_extent=None)

Walk a composition tree, emitting leaf actions with absolute times.

A `play` without `duration` advances a `sequence` by `play_extent`
(default `default_play_extent()`): its natural length, or zero for a
looping animation, which runs to the shot end.

Delays are absorbed into the timeline (they don’t appear in the output).
Loops are unrolled by simple repetition — appropriate at v0.1; the cutout
runtime can re-roll for efficiency later.

Every node is dispatched through its registered kind
([`ActionKind`](an.genres.html.md#an.genres.ActionKind)), so a genre’s kind flattens without an
edit here; a node whose kind nobody registered raises, naming the genre
that provides it, and an `ExtensionAction` read before its genre
loaded is validated by the registered model on the way through.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`FlatAction`](an.ir.compose.html.md#an.ir.compose.FlatAction)]

### an.init(project_dir, `*`, name=None, force=False)

Create a fresh an project at `project_dir`.

Idempotent unless the directory already contains a non-empty `scene.md`;
pass `force=True` to overwrite. Returns the absolute project root. The
project’s `.gitignore` gains `PROJECT_GITIGNORE` (lines it lacks).

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### an.ir_to_markdown(scene)

Render a SceneIR back into the structured Markdown form.

```pycon
>>> from an.ir.schema import SceneIR, Meta, Shot
>>> scene = SceneIR(meta=Meta(title="Demo", duration=5.0),
...                 timeline=[Shot(id="s1", renderer="cutout", duration=5.0)])
>>> md = ir_to_markdown(scene)
>>> "# Demo" in md
True
>>> "## Shot s1 (cutout)" in md
True
```

This writes the WHOLE document in the writer’s own formatting, and keeps no
prose (`meta.notes` is a key of the meta block). Updating an existing
`scene.md` goes through `merge_markdown()`, which keeps the author’s
text wherever the content did not change.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### an.load(project_dir, `*`, check_kinds=True, scene_file='scene.md', sync=True)

Load an existing project. Reconciles scene.md / ir/scene.json first
(unless `sync=False`).

`sync=False` is the read-only load (an#573): the scene is read past a
stale pair with `an.ir.sync.read_scene()` and nothing is written to the
scene files; `project.mall["scenes"]` is then a read-only view of that
scene. For commands that only look (`an cache info`, `an cache gc`, `credits`,
`world show`). `an validate` keeps syncing: it reports the sync’s own
warnings (a tie that disagrees) as findings, which this path does not emit.

`scene_file` names another scene of the project (`scene.studio.md`, its
JSON twin `ir/scene.studio.json`, an#539; resolved by
`an.ir.sync.resolve_scene_file()`, so a bad or missing one raises
`SceneFileError`); the assets are the project’s.

Registers the installed genres first ([`an.genres.load()`](an.genres.html.md#an.genres.load), ADR 0001
decision 3: discovery is explicit, and loading a project is one of the
places it happens), so the scene’s genre kinds — the cut-out genre’s
`play`, `expression` and `character` — read as their own models.

Then refuses a scene that names an action kind, entity kind or renderer
nothing registered ([`an.ir.validate.require_registered_kinds()`](an.ir.validate.html.md#an.ir.validate.require_registered_kinds)): the
schema holds those as `str` (ADR 0001 decision 2), so without this a
typo’d `kind: enviroment` would load and render silently without its
backdrop. `check_kinds=False` is for `an validate`, which reports them
as findings instead.

* **Return type:**
  [`Project`](an.project.html.md#an.project.Project)

### an.loop(action, count)

Repeat `action` `count` times.

* **Return type:**
  [`LoopAction`](an.ir.schema.html.md#an.ir.schema.LoopAction)

### an.markdown_to_ir(md_text)

Parse the structured Markdown form of a scene into a SceneIR.

```pycon
>>> md = '''# Demo
...
... ```yaml meta
... title: Demo
... duration: 5
... ```
...
... ## Shot s1 (cutout)
...
... ```yaml shot
... duration: 5
... ```
...
... ```dialogue
... charlie: hi
... ```
... '''
>>> scene = markdown_to_ir(md)
>>> scene.meta.title
'Demo'
>>> scene.timeline[0].id
's1'
>>> scene.timeline[0].dialogue[0].text
'hi'
```

* **Return type:**
  [`SceneIR`](an.ir.schema.html.md#an.ir.schema.SceneIR)

### an.parallel(\*actions)

Run all children at once. Total duration = max of child durations.

* **Return type:**
  [`ParallelAction`](an.ir.schema.html.md#an.ir.schema.ParallelAction)

### an.save(project)

Persist a Project’s current scene back to disk (md + json).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### an.sequence(\*actions)

Run children one after the other. Total duration = sum of child durations.

* **Return type:**
  [`SequenceAction`](an.ir.schema.html.md#an.ir.schema.SequenceAction)

### an.set_(target, property, value, `*`, at=0.0)

Discrete property set at time `at` (relative to its enclosing scope).

* **Return type:**
  [`SetAction`](an.ir.schema.html.md#an.ir.schema.SetAction)

### an.stagger(lag, \*actions)

Start each action `lag` seconds after the previous one STARTS.

The **stagger** (Manim’s `LaggedStart`, `previz`’s compose, a crowd
entering one by one): the children run in parallel, the `i`-th delayed
by `i * lag`. It is authoring sugar, not a new kind — it builds the
`parallel` of `sequence(delay(i * lag), action)` it means, so the
scene document, `scene.md` and every renderer see only core kinds.
Total duration: the latest child’s end. `scene.md` holds it verbatim (a
`kind: parallel` entry), so it round-trips. (`an.stage.text.reveal_units` —
`an.stage.text.stagger` before an#241 — is the text-block preset: a LIST of
per-unit actions with holds, not a combinator.)

```pycon
>>> flat = flatten(stagger(0.25, tween("a", "x", to=1.0, duration=1.0),
...                              tween("b", "x", to=1.0, duration=1.0),
...                              tween("c", "x", to=1.0, duration=1.0)))
>>> [(f.action.target, f.start, f.end) for f in flat]
[('a', 0.0, 1.0), ('b', 0.25, 1.25), ('c', 0.5, 1.5)]
>>> duration_of(stagger(0.5, delay(1.0), delay(1.0)))
1.5
>>> stagger(0.1).children
[]
>>> stagger(-1.0, delay(1.0))
Traceback (most recent call last):
...
ValueError: stagger lag must be >= 0, got -1.0
```

* **Return type:**
  [`ParallelAction`](an.ir.schema.html.md#an.ir.schema.ParallelAction)

### an.tween(target, property, to, duration, `*`, from_=None, easing=INHERIT)

Animate a property from `from_` (or its current value) to `to`.

`easing` left out inherits the scene’s `meta.default_easing` (else
`"ease_in_out"`); naming one — `"ease_in_out"` included — pins it.

```pycon
>>> "easing" in tween("a", "x", to=1.0, duration=1.0).model_fields_set
False
>>> tween("a", "x", to=1.0, duration=1.0, easing="linear").easing
'linear'
```

* **Return type:**
  [`TweenAction`](an.ir.schema.html.md#an.ir.schema.TweenAction)

### an.validate_schema(doc)

Validate that `doc` (dict, JSON string, or SceneIR) conforms to the schema.

```pycon
>>> validate_schema({"meta": {"title": "x"}, "timeline": []}).passed
True
>>> r = validate_schema({"meta": {"title": "x"}, "timeline": [{"id": "s", "duration": "not-a-number"}]})
>>> r.passed
False
```

* **Return type:**
  [`ValidationReport`](an.ir.validate.html.md#an.ir.validate.ValidationReport)

### an.validate_semantic(scene, `*`, available_voices=None, available_characters=None, available_props=None, available_environments=None, available_sounds=None, available_library_lock=None, available_styles=None, available_recordings=None, available_scenes=None, only=None, fps=None)

Cross-field semantic checks. Pass live stores in for cross-store checks.

Both `available_voices` and `available_characters` accept any mapping;
`available_props` is the same thing for `kind="prop"` entities (an#108),
and `available_environments` lets the flat-pan warning read a stage’s
planes (an#111) —
without it a prop’s swaps are reported as having no descriptor, which is
validate refusing what compile accepts.
Voices are consulted via `__contains__` only; characters additionally
via `__getitem__` (the swap-reference and `play` checks read descriptor
dicts, an#87 / an#7). Pass `None` to skip those checks — and know that
skipping them is what it sounds like: a `play` or a swap the compiler
will refuse passes silently without the store (the CLI, `an validate`,
always passes it).

`available_styles` is the project’s `styles` store: a check reads the
StylePack the scene names (`meta.style_pack`) from `ctx.stores["styles"]`
(a style’s `policy`, an#348).

`available_library_lock` is the project’s asset-library lockfile
(`mall["library_lock"]`): with it, every scene `library:` pin is checked
against the lockfile (`warning` on disagreement) and every pinned
check-out against its library version (`info` when it has been edited).

`available_scenes` is the project’s scenes store (`mall["scenes"]`):
its project folder is where a `continue: <scene file>#<shot>` reads the
sibling scene file from (an#542). Without it, such a continuation is an
error naming the missing folder.

The checks are a REGISTRY ([`an.genres.registry.register_check()`](an.genres.registry.html.md#an.genres.registry.register_check)):
the core’s own register below, a genre’s when it is loaded (the cut-out
genre’s `play`, `expression`, turn and view checks), and they run in
stages — `scene`, then `shot` once per shot, then `finish` — each by
its `order`. An action or entity kind no loaded genre registered is one
error naming the genre that provides it; checks that would trip over it
skip that shot rather than crash.

`only` runs just the registered checks of those names (what `an render`
does after synthesis, `post_synthesis_findings()`), plus the ones in
`ALWAYS_RUN_CHECKS`, which report on whichever checks ran; `fps` is the one
the film is assembled at when it is not the scene’s (`an render --fps`),
which decides how long a dissolve’s overlap is.

* **Return type:**
  [`ValidationReport`](an.ir.validate.html.md#an.ir.validate.ValidationReport)

### Modules

| [`action_anchors`](an.action_anchors.html.md#module-an.action_anchors)   | Actions timed by a hold or topple event (an#814): `at: {when: nap, event: pin, offset: 0}`.                                                             |
|--------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`adapters`](an.adapters.html.md#module-an.adapters)               | Renderer adapters — facades over backends (the stage, Manim, Remotion, whiteboard).                                                                     |
| [`assemble`](an.assemble.html.md#module-an.assemble)               | Film assembly: rendered shots → one film, with transitions and a sound layer.                                                                           |
| [`audio`](an.audio.html.md#module-an.audio)                     | Audio pipeline — TTS and lip-sync providers + orchestration.                                                                                            |
| [`base`](an.base.html.md#module-an.base)                       | Core types, constants, and re-exports for an.                                                                                                           |
| [`bench`](an.bench.html.md#module-an.bench)                     | `an bench` — render a fixed corpus, compute a metrics panel, write one ledger row.                                                                      |
| [`build`](an.build.html.md#module-an.build)                     | Incremental re-processing: content-addressed build stages (ADR 0004).                                                                                   |
| [`capabilities`](an.capabilities.html.md#module-an.capabilities)       | Capabilities: what an asset, an engine or the environment affords, and the one matcher.                                                                 |
| [`captions`](an.captions.html.md#module-an.captions)               | Captions from the word timings the audio pipeline already computes (an#175).                                                                            |
| [`cli_status`](an.cli_status.html.md#module-an.cli_status)           | A command's report that also says how the command ended (an#480).                                                                                       |
| [`conftest`](an.conftest.html.md#module-an.conftest)               | Collection rules for the package's own doctests.                                                                                                        |
| [`continuity`](an.continuity.html.md#module-an.continuity)           | Open a shot from another shot's end state (an#542).                                                                                                     |
| [`credits`](an.credits.html.md#module-an.credits)                 | What a rendered video owes, and to whom.                                                                                                                |
| [`data`](an.data.html.md#module-an.data)                       | Bundled non-Python resources (cutout JS runtime, etc.).                                                                                                 |
| [`determinism`](an.determinism.html.md#module-an.determinism)         | The determinism perimeter: what must stay true for a render to be reproducible.                                                                         |
| [`engines`](an.engines.html.md#module-an.engines)                 | Engines: seekable things the core drives frame by frame, and the renderer that drives them.                                                             |
| [`environments`](an.environments.html.md#module-an.environments)       | Moved to [`an.stage.environments`](an.stage.environments.html.md#module-an.stage.environments) (an#247); this path is a LIVE alias of it. |
| [`formats`](an.formats.html.md#module-an.formats)                 | Numbers as text: a declared subset of d3-format, for counters (an#342).                                                                                 |
| [`frame_clock`](an.frame_clock.html.md#module-an.frame_clock)         | The frame clock: WHEN each output frame samples scene time.                                                                                             |
| [`genres`](an.genres.html.md#module-an.genres)                   | Genres: what a kind of animation adds to the core, declared as one object.                                                                              |
| [`ir`](an.ir.html.md#module-an.ir)                           | Scene IR — the single source of truth for a scene.                                                                                                      |
| [`iterate`](an.iterate.html.md#module-an.iterate)                 | Iterative edit loop — free-text instruction → IR patch via Claude → re-render.                                                                          |
| [`kinematics`](an.kinematics.html.md#module-an.kinematics)           | A deterministic 2D constraint solver: bodies joined at points, driven at a few of them, settled by gravity (an#499, ADR 0008).                          |
| [`library`](an.library.html.md#module-an.library)                 | The asset library: reusable assets that outlive their videos (ADR 0005).                                                                                |
| [`live_api`](an.live_api.html.md#module-an.live_api)               | The one switch that says "yes, this run may spend money".                                                                                               |
| [`mcp`](an.mcp.html.md#module-an.mcp)                         | The `an` MCP server: a curated, generated surface over the vocabulary and the capability registry.                                                      |
| [`measurements`](an.measurements.html.md#module-an.measurements)       | Measured durations: shots whose renderer, not their author, decides their length.                                                                       |
| [`media`](an.media.html.md#module-an.media)                     | Frames to deliverables, engine-independent: the frame stage's resolves and the sinks.                                                                   |
| [`motion`](an.motion.html.md#module-an.motion)                   | Motion presets: a named vocabulary of moves, as authoring macros.                                                                                       |
| [`music_cli`](an.music_cli.html.md#module-an.music_cli)             | `an music …`: acquire a licensed music library from the shell (an#470).                                                                                 |
| [`music_library`](an.music_library.html.md#module-an.music_library)     | Acquire a licensed music library, with provenance: an's bridge to foley (an#470, an#656).                                                               |
| [`orchestrate`](an.orchestrate.html.md#module-an.orchestrate)         | Orchestrator: validate → audio → render → verify.                                                                                                       |
| [`paint`](an.paint.html.md#module-an.paint)                     | Paint: what fills a shape when one flat colour is not enough -- a gradient.                                                                             |
| [`paths`](an.paths.html.md#module-an.paths)                     | Moved to [`an.stage.paths`](an.stage.paths.html.md#module-an.stage.paths) (an#247); this path is a LIVE alias of it.               |
| [`preview`](an.preview.html.md#module-an.preview)                 | Moved to [`an.stage.preview`](an.stage.preview.html.md#module-an.stage.preview) (an#247); this path is a LIVE alias of it.           |
| [`probe`](an.probe.html.md#module-an.probe)                     | `an probe`: a shot's frame at chosen instants, through the very path `render` draws it (an#347).                                                        |
| [`project`](an.project.html.md#module-an.project)                 | Project init/load/save — the on-disk anatomy of an an project.                                                                                          |
| [`props`](an.props.html.md#module-an.props)                     | Moved to [`an.stage.props`](an.stage.props.html.md#module-an.stage.props) (an#247); this path is a LIVE alias of it.               |
| [`props_cli`](an.props_cli.html.md#module-an.props_cli)             | `an props …` — a prop's asset folder from the shell (an#340).                                                                                           |
| [`raster`](an.raster.html.md#module-an.raster)                   | Moved to [`an.stage.raster`](an.stage.raster.html.md#module-an.stage.raster) (an#247); this path is a LIVE alias of it.             |
| [`render`](an.render.html.md#module-an.render)                   | Project-level rendering: per-shot mp4 → final composited mp4 via ffmpeg concat.                                                                         |
| [`semantic`](an.semantic.html.md#module-an.semantic)               | The semantic layer: one versioned vocabulary registry, methods, aspects and the matcher.                                                                |
| [`sound_anchors`](an.sound_anchors.html.md#module-an.sound_anchors)     | Sound cues timed by the picture (an#317): `at: {when: <node>, reaches: {y: px}}` and `until:`.                                                          |
| [`sound_fetch`](an.sound_fetch.html.md#module-an.sound_fetch)         | Add a sound from a URL, with its provenance and the cut taken (an#318).                                                                                 |
| [`sounds`](an.sounds.html.md#module-an.sounds)                   | Sound assets: what the sound layer plays, where it came from, and a synthesizer.                                                                        |
| [`sounds_cli`](an.sounds_cli.html.md#module-an.sounds_cli)           | `an sounds …`: the project's sounds store from the shell (an#318).                                                                                      |
| [`stage`](an.stage.html.md#module-an.stage)                     | The 2D stage: the default engine, shipped with `an` but outside the core (an#247).                                                                      |
| [`stores`](an.stores.html.md#module-an.stores)                   | Project mall: a dict of dol-backed `MutableMapping` stores.                                                                                             |
| [`styles`](an.styles.html.md#module-an.styles)                   | StylePack: art direction as a document, and the first reader the styles store has had.                                                                  |
| [`text`](an.text.html.md#module-an.text)                       | Moved to [`an.stage.text`](an.stage.text.html.md#module-an.stage.text) (an#247); this path is a LIVE alias of it.                 |
| [`timing`](an.timing.html.md#module-an.timing)                   | The timing kernel: what is on screen at time `t`, as a pure function.                                                                                   |
| [`tools`](an.tools.html.md#module-an.tools)                     | User-facing utility functions, plus the SSOT list for CLI dispatch.                                                                                     |
| [`util`](an.util.html.md#module-an.util)                       | Internal helpers: file I/O, hashing, time arithmetic, light path utilities.                                                                             |
| [`verify`](an.verify.html.md#module-an.verify)                   | Verification protocol — same interface for human, lint, vision-LM, MoVer.                                                                               |
| [`world_cli`](an.world_cli.html.md#module-an.world_cli)             | `an world …`: the scene's world from the shell (ADR 0009).                                                                                              |
