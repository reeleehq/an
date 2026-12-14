# an.action_anchors

Actions timed by a hold or topple event (an#814): `at: {when: nap, event: pin, offset: 0}`.

A state change that must happen on the frame of a physical event (a head goes
`gouged` the frame a sabre pins in its eye) used to be typed in seconds,
copied by hand from the compiled shot’s report, and stayed behind when the
chain changed. Here the action names the event:

```yaml
- {kind: set, target: han/head, property: eye, value: gouged, at: {when: nap, event: pin}}
- {kind: release, item: sabre, at: {when: nap, event: land, offset: 0.1}}
- {kind: tween, target: han/head, property: x, to: 4, duration: 0.3, start: {when: nap, event: pin}}
```

The anchor is a [`CueAnchor`](an.ir.schema.html.md#an.ir.schema.CueAnchor) (the form a sound cue uses),
limited to its `event` form, and rides on the action’s `anchor` field
(`at` is ignored while it is set). [`compile_with_anchors()`](#an.action_anchors.compile_with_anchors) resolves it
inside [`an.stage.compile.compile_shot()`](an.stage.compile.html.md#an.stage.compile.compile_shot), so every path that compiles a
shot (render, validate, preview) sees the same times.

**Ordering.** Holds and topples are compiled from the actions, so an anchored
action must not feed back into the event it waits for. The shot is compiled
once WITHOUT its anchored actions, the events are read there, the actions are
given their seconds, and the shot is compiled for real. The events are then
read again: when one moved by more than a frame, the anchored action fed back
into it and the compile refuses, naming the action (a release of the very item
whose `land` it waits on is the plain case). An event the probe never has
(the named item does not fall, the event does not happen) refuses the same way,
which is what `an validate` reports.

Only a top-level action of a shot is anchored (a `set`, a `release`, or a
tween’s `start`, which is a `sequence(delay, tween)` pair): inside a
`parallel` or a `sequence` the scope’s own start would have to be known
before the events are, so it refuses with that said.

### Module Attributes

| [`FEEDBACK_TOLERANCE_FRAMES`](#an.action_anchors.FEEDBACK_TOLERANCE_FRAMES)   | How far (in frames) an event may move between the probe and the final compile before the anchored actions are said to feed back into it.   |
|------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------|
| [`EXTENSION_KEY`](#an.action_anchors.EXTENSION_KEY)               | The key of the report `compile_with_anchors` leaves in `meta.extensions`.                                                                  |

### Functions

| [`compile_with_anchors`](#an.action_anchors.compile_with_anchors)(shot, compile_shot, \*, fps)   | Compile `shot` whose actions are timed by events: read the events from the shot compiled without those actions (`_resolve()`), compile it with their seconds, and check no event moved.   |
|------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`has_action_anchors`](#an.action_anchors.has_action_anchors)(shot)                            | Whether any action of `shot` is timed by an event.                                                                                                                                        |
| [`is_anchored`](#an.action_anchors.is_anchored)(action)                                 | Whether a top-level `action` is timed by an event (its `at` or `start` is a placeholder).                                                                                                 |

### Exceptions

| [`ActionAnchorError`](#an.action_anchors.ActionAnchorError)   | An action's event anchor cannot be resolved: the message says which and why.   |
|----------------------------------------------------------------------|--------------------------------------------------------------------------------|

### *exception* an.action_anchors.ActionAnchorError

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

An action’s event anchor cannot be resolved: the message says which and why.

### an.action_anchors.EXTENSION_KEY *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)* *= 'action_anchors'*

The key of the report `compile_with_anchors` leaves in `meta.extensions`.

### an.action_anchors.FEEDBACK_TOLERANCE_FRAMES *: [float](https://docs.python.org/3/builtins/functions.html#float)* *= 1.0*

How far (in frames) an event may move between the probe and the final
compile before the anchored actions are said to feed back into it.

### an.action_anchors.compile_with_anchors(shot, compile_shot, `*`, fps)

Compile `shot` whose actions are timed by events: read the events from the shot
compiled without those actions (`_resolve()`), compile it with their seconds,
and check no event moved.

The compiled document carries a `meta.extensions["action_anchors"]` list:
each anchored action’s place, its anchor in words and the second it got.

* **Return type:**
  [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)

### an.action_anchors.has_action_anchors(shot)

Whether any action of `shot` is timed by an event.

```pycon
>>> from an.ir.schema import SetAction
>>> has_action_anchors(Shot(id="s"))
False
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### an.action_anchors.is_anchored(action)

Whether a top-level `action` is timed by an event (its `at` or `start` is a placeholder).

A consumer that reads when an action happens, outside the compiler, skips these.

```pycon
>>> from an.ir.schema import SetAction
>>> is_anchored(SetAction(target="a", property="p", value=1))
False
>>> is_anchored(SetAction(target="a", property="p", value=1, anchor={"when": "n", "event": "pin"}))
True
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)
