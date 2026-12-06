# an.stage

The 2D stage: the default engine, shipped with `an` but outside the core (an#247).

ADR 0001 decisions 5, 9 and 14; core study §5. The stage is a keyframed 2D
scene-graph player – `runtime.js` (PixiJS) in headless Chromium, its JSON
wire contract, and what it draws for every genre: stroked paths, text, raster
and SVG art, planes with parallax, props, the camera, surface treatments. It is
ONE engine among several (Manim draws explainer shots, `previz` engines draw
view states), so the core never imports it: the renderer registry names it by
module and imports it on first use (`an.adapters.register_lazy_renderer`).
Its optional dependency (Playwright) is the `an[stage]` extra.

- [`an.stage.render`](an.stage.render.html.md#module-an.stage.render) – [`StageEngine`](an.stage.render.html.md#an.stage.render.StageEngine) and the
  renderer, which claims both `stage` and the persisted `cutout`;
- [`an.stage.compile`](an.stage.compile.html.md#module-an.stage.compile) – shot -> compiled document, as ordered compile
  passes (`an.stage.passes`); genres register theirs;
- [`an.stage.serialize`](an.stage.serialize.html.md#module-an.stage.serialize) – the wire contract (field names unchanged);
- [`an.stage.timeline`](an.stage.timeline.html.md#module-an.stage.timeline) – the compiled document’s evaluation and screen space;
- drawables: [`paths`](an.stage.paths.html.md#module-an.stage.paths), [`text`](an.stage.text.html.md#module-an.stage.text),
  [`raster`](an.stage.raster.html.md#module-an.stage.raster), [`environments`](an.stage.environments.html.md#module-an.stage.environments), [`props`](an.stage.props.html.md#module-an.stage.props);
  [`path_geometry`](an.stage.path_geometry.html.md#module-an.stage.path_geometry), [`text_layout`](an.stage.text_layout.html.md#module-an.stage.text_layout), [`surface`](an.stage.surface.html.md#module-an.stage.surface);
- [`an.stage.preview`](an.stage.preview.html.md#module-an.stage.preview) (live preview), [`an.stage.fidelity`](an.stage.fidelity.html.md#module-an.stage.fidelity),
  [`an.stage.canvas_capture`](an.stage.canvas_capture.html.md#module-an.stage.canvas_capture), [`an.stage.runtime_files`](an.stage.runtime_files.html.md#module-an.stage.runtime_files) and the bundled
  > runtime under `an/stage/runtime/`.

Every old path (`an.adapters.cutout.render`, `an.paths`, …) is a live alias.
This `__init__` imports nothing, so importing one stage module does not load
the others.

### Module Attributes

| [`STAGE_RENDERER_NAMES`](#an.stage.STAGE_RENDERER_NAMES)   | the persisted `cutout` and the engine's own `stage` (ADR 0001 decision 9).   |
|-------------------------------------------------------------------------|------------------------------------------------------------------------------|

### Functions

| [`draws_on_stage`](#an.stage.draws_on_stage)(shot)   | Whether `shot` is drawn on the stage, so it has a compiled stage document an can read (positions, timelines): THE rule, read off the shot's `renderer` selector (the names the stage's renderer claims).   |
|-------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|

### an.stage.STAGE_RENDERER_NAMES *: [tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), ...]* *= ('cutout', 'stage')*

the persisted `cutout` and
the engine’s own `stage` (ADR 0001 decision 9). The ONE copy.

* **Type:**
  The `Shot.renderer` values the stage draws

### an.stage.draws_on_stage(shot)

Whether `shot` is drawn on the stage, so it has a compiled stage
document an can read (positions, timelines): THE rule, read off the shot’s
`renderer` selector (the names the stage’s renderer claims). A Manim shot
is not.

```pycon
>>> from types import SimpleNamespace as NS
>>> draws_on_stage(NS(renderer="cutout")), draws_on_stage(NS(renderer="manim"))
(True, False)
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### Modules

| [`cache_key`](an.stage.cache_key.html.md#module-an.stage.cache_key)           | What a cut-out shot render reads: the keyer behind its shot-cache key (ADR 0004).                                                                         |
|------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`canvas_capture`](an.stage.canvas_capture.html.md#module-an.stage.canvas_capture) | The canvas capture path: frames read from the page, not photographed off the screen.                                                                      |
| [`compile`](an.stage.compile.html.md#module-an.stage.compile)               | Compile a top-level `Shot` (renderer="cutout") into a `CutoutSceneJSON`.                                                                                  |
| [`counters`](an.stage.counters.html.md#module-an.stage.counters)             | A counter, lowered at compile: a number that reads as text (an#342, T2 of an#331).                                                                        |
| [`easing`](an.stage.easing.html.md#module-an.stage.easing)                 | The stage engine's easing vocabulary — a view of [`an.timing.easing`](an.timing.easing.html.md#module-an.timing.easing).               |
| [`environments`](an.stage.environments.html.md#module-an.stage.environments)     | Environments: a stage made of planes, at declared depths.                                                                                                 |
| [`fidelity`](an.stage.fidelity.html.md#module-an.stage.fidelity)             | How faithfully a compiled scene reproduces the art it was built from.                                                                                     |
| [`gradients`](an.stage.gradients.html.md#module-an.stage.gradients)           | Gradient fills on the stage: a [`Gradient`](an.paint.html.md#an.paint.Gradient) drawn as an inline SVG texture.                |
| [`hold`](an.stage.hold.html.md#module-an.stage.hold)                     | The hold layer: what carries each item, frame by frame, and the hands that move it (an#502, catalogue A4).                                                |
| [`mirror_states`](an.stage.mirror_states.html.md#module-an.stage.mirror_states)   | Mirror states (an#819): the drawing art uses when it is drawn mirrored.                                                                                   |
| [`path_geometry`](an.stage.path_geometry.html.md#module-an.stage.path_geometry)   | Stroked-path geometry — the executable spec of `runtime.js::pathGeometry`.                                                                                |
| [`path_wobble`](an.stage.path_wobble.html.md#module-an.stage.path_wobble)       | A hand-drawn wobble for stroked paths, applied at compile time (an#161).                                                                                  |
| [`paths`](an.stage.paths.html.md#module-an.stage.paths)                   | Stroked paths: routes, invasion arrows, borders, timelines, connectors.                                                                                   |
| [`preview`](an.stage.preview.html.md#module-an.stage.preview)               | Live preview server: render a project's current scene in a browser, reloading on edit.                                                                    |
| [`prop_validate`](an.stage.prop_validate.html.md#module-an.stage.prop_validate)   | Check a prop's asset folder offline, and say what a prop must be (an#340).                                                                                |
| [`props`](an.stage.props.html.md#module-an.stage.props)                   | Props: a rig whose art is not a person.                                                                                                                   |
| [`raster`](an.stage.raster.html.md#module-an.stage.raster)                 | Raster art: what a PNG, JPEG or WebP is, read from its header (an#211).                                                                                   |
| [`render`](an.stage.render.html.md#module-an.stage.render)                 | The 2D stage engine (`runtime.js` in headless Chromium), and the cut-out renderer built on it.                                                            |
| [`rig`](an.stage.rig.html.md#module-an.stage.rig)                       | The rig model the stage draws: bones, slots, skins and attachments.                                                                                       |
| [`rigid`](an.stage.rigid.html.md#module-an.stage.rigid)                   | Rigid falls in the stage plane: a let-go item's flight, landing, tip and bounce; a body toppling about a contact.                                         |
| [`runtime`](an.stage.runtime.html.md#module-an.stage.runtime)               | Cutout JS runtime — see README.md in this directory.                                                                                                      |
| [`runtime_files`](an.stage.runtime_files.html.md#module-an.stage.runtime_files)   | Locate the bundled cutout JS runtime files.                                                                                                               |
| [`serialize`](an.stage.serialize.html.md#module-an.stage.serialize)           | JSON contract between the Python compiler and the (future) JS runtime.                                                                                    |
| [`shadow`](an.stage.shadow.html.md#module-an.stage.shadow)                 | Contact shadows: an ellipse where a supported member meets its surface (an#519 rank 16, catalogue D2).                                                    |
| [`snapshot`](an.stage.snapshot.html.md#module-an.stage.snapshot)             | Rasterise art files to PNG in the browser the stage already uses (an#347).                                                                                |
| [`solve`](an.stage.solve.html.md#module-an.stage.solve)                   | The `solve` compile pass: joints kept at every frame (ADR 0008 decision 6, an#512).                                                                       |
| [`stand_in`](an.stage.stand_in.html.md#module-an.stage.stand_in)             | A prop that stands in for a part of another entity keeps that part's size (an#810).                                                                       |
| [`support`](an.stage.support.html.md#module-an.stage.support)               | Supports: what a body rests on, and how far it is from resting there (an#519, catalogue A1).                                                              |
| [`surface`](an.stage.surface.html.md#module-an.stage.surface)               | Surface treatments, compiled (an#163 gap 5): outline, paper-gap shadow, glow, grain.                                                                      |
| [`surface_line`](an.stage.surface_line.html.md#module-an.stage.surface_line)     | Surface lines: what a thing stands on, as a line on the stage (an#519).                                                                                   |
| [`text`](an.stage.text.html.md#module-an.stage.text)                     | Words on screen: title cards, labels, and text you can animate word by word.                                                                              |
| [`text_layout`](an.stage.text_layout.html.md#module-an.stage.text_layout)       | A text block, compiled: one node per unit, each an SVG sprite (an#155).                                                                                   |
| [`timeline`](an.stage.timeline.html.md#module-an.stage.timeline)             | Stage timeline helpers: the compiled scene as a `Timeline`, and screen space.                                                                             |
| [`topple`](an.stage.topple.html.md#module-an.stage.topple)                 | The `topple` compile pass: rigid bodies falling over, one knocking the next ([`an.ir.topple`](an.ir.html.md#an.ir.topple)). |
| [`tree`](an.stage.tree.html.md#module-an.stage.tree)                     | The scene tree's paths: the ONE Python statement of how `runtime.js` indexes nodes (an#343).                                                              |
| [`world`](an.stage.world.html.md#module-an.stage.world)                   | The stage's side of the scene world (ADR 0009): measuring a member's extent, and lowering a whole scene for the compiler.                                 |
