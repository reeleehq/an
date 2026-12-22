# an.adapters.previz_adapter

`PrevizEngine`: a previz sequence as an `an` shot, drawn in a browser page (an#785).

[previz](https://github.com/thorwhalen/previz) engines (a canvas, a WebGL viewer, a
chart) draw only in a browser, so this [`Engine`](an.engines.protocol.html.md#an.engines.protocol.Engine) loads one
into a Playwright page and asks it for its pixels.

**State-driven.** `an` evaluates the sequence, previz only draws. The sequence becomes
an `an.timing` timeline ([`an.timing.previz.timeline_from_previz()`](an.timing.previz.html.md#an.timing.previz.timeline_from_previz)) when the engine
is built, so what that conversion refuses (a loop, a sliced timing, overlays, …) is
refused there, as a [`PrevizError`](an.timing.previz.html.md#an.timing.previz.PrevizError); the frame stage evaluates it
at every instant and the page draws the states, a batch per round trip.

```python
engine = PrevizEngine(sequence, previz_dir="node_modules/previz")
renderer = frame_stage_renderer(engine)
renderer.render(Shot(id="orbit", duration=engine.duration, renderer="previz"), ctx)
```

**previz is optional and never bundled.** The Python side is the `an[previz]` extra (the
stage’s browser stack); previz itself is a JavaScript package, so `previz_dir` (or the
`AN_PREVIZ_DIR` environment variable) names a BUILT copy: an installed
`node_modules/previz`, or a checkout with its `dist/`.

**Any engine module.** The default is previz’s own demo engine. `module` is a path under
`previz_dir` and `factory` the export that makes the engine: it is called with
`{width, height, ...engine_options}` and returns previz’s `Engine`, which must have
`render(state, {width, height})` (its seekable tier). previz’s `dist/` is not needed
for this drive mode: only `module` is loaded, unbundled, so its imports must be
relative. The page is offline: it can read the files of `previz_dir` (no dotfile, no
directory listing) and nothing else. Provenance records the digest of the sequence and of
every file the page was given.

Not registered as a renderer: a scene cannot name a previz shot yet.

```pycon
>>> spin = {"format": "previz.sequence", "version": 1,
...         "space": {"yaw": {"kind": "angle"}},
...         "keyframes": [{"id": "a", "state": {"yaw": 0}},
...                       {"id": "b", "state": {"yaw": 90}, "enter": {"duration": 2}}]}
>>> engine = PrevizEngine(spin)
>>> engine.name, engine.duration
('previz', 2)
>>> from an.engines import describe
>>> describe(PrevizSession(engine.timeline, page=None, size=(4, 4))).drive
'state'
```

### Module Attributes

| [`PREVIZ_DIR_ENV_VAR`](#an.adapters.previz_adapter.PREVIZ_DIR_ENV_VAR)   | Names a built previz package when `previz_dir` is not given.   |
|-----------------------------------------------------------------------|----------------------------------------------------------------|
| [`DEMO_MODULE`](#an.adapters.previz_adapter.DEMO_MODULE)          | previz's own demo engine, inside its package.                  |

### Functions

| [`find_previz`](#an.adapters.previz_adapter.find_previz)([previz_dir, module])   | The directory holding `module`: `previz_dir`, else `$AN_PREVIZ_DIR`.   |
|--------------------------------------------------------------------------------------|------------------------------------------------------------------------|

### Classes

| [`PrevizEngine`](#an.adapters.previz_adapter.PrevizEngine)(sequence[, previz_dir, module, ...])   | A previz `sequence` (its JSON document) as a state-driven engine.            |
|------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------|
| [`PrevizSession`](#an.adapters.previz_adapter.PrevizSession)(timeline, page, size[, facts, ...])   | One loaded engine: the core evaluates `timeline`, the page draws its states. |

### Exceptions

| [`PrevizNotFoundError`](#an.adapters.previz_adapter.PrevizNotFoundError)   | No built previz (or no browser stack) to draw with; the message says how to get it.   |
|------------------------------------------------------------------------|---------------------------------------------------------------------------------------|

### an.adapters.previz_adapter.DEMO_MODULE *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)* *= 'dist/engines/demo/index.js'*

previz’s own demo engine, inside its package.

### an.adapters.previz_adapter.PREVIZ_DIR_ENV_VAR *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)* *= 'AN_PREVIZ_DIR'*

Names a built previz package when `previz_dir` is not given.

### *class* an.adapters.previz_adapter.PrevizEngine(sequence, previz_dir=None, `*`, module='dist/engines/demo/index.js', factory='demoEngine', engine_options=dict(), name='previz')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A previz `sequence` (its JSON document) as a state-driven engine.

See the module docstring for `previz_dir`, `module` and `factory`.

#### check(ctx)

Refuse a missing previz or browser stack before anything launches.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### *property* duration *: [float](https://docs.python.org/3/builtins/functions.html#float)*

the shot’s natural duration.

* **Type:**
  How long the sequence runs, in seconds

#### engine_options *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [Any](https://docs.python.org/3/library/typing.html#typing.Any)]*

Further options for `factory`, beside the size.

#### factory *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)* *= 'demoEngine'*

The module’s export that makes the engine.

#### module *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)* *= 'dist/engines/demo/index.js'*

The engine module, a path under `previz_dir`.

#### sequence_sha256 *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)*

The sha256 of the sequence’s canonical JSON, taken with the timeline.

#### timeline *: [Timeline](an.timing.timeline.html.md#an.timing.timeline.Timeline)*

The sequence as the core evaluates it.

### *exception* an.adapters.previz_adapter.PrevizNotFoundError

Bases: [`FrameStageError`](an.engines.capture.html.md#an.engines.capture.FrameStageError)

No built previz (or no browser stack) to draw with; the message says how to get it.

### *class* an.adapters.previz_adapter.PrevizSession(timeline, page, size, facts=dict(), served=dict())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One loaded engine: the core evaluates `timeline`, the page draws its states.

#### render_states(states)

PNG bytes per evaluated state, in one round trip.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)]

#### resolve(samples, \*\*kwargs)

The canvas path’s resolve: RGB, and a transparent pixel is refused.

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

#### served *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]*

it grows as the
engine imports or fetches more.

* **Type:**
  The sha256 of every file the page has been given, by path

#### size *: [tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[int](https://docs.python.org/3/builtins/functions.html#int), [int](https://docs.python.org/3/builtins/functions.html#int)]*

the declared size times the supersample.

* **Type:**
  The size drawn, in pixels

### an.adapters.previz_adapter.find_previz(previz_dir=None, `*`, module='dist/engines/demo/index.js')

The directory holding `module`: `previz_dir`, else `$AN_PREVIZ_DIR`.

```pycon
>>> find_previz("/no/such/previz")
Traceback (most recent call last):
  ...
an.adapters.previz_adapter.PrevizNotFoundError: ...
```

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)
