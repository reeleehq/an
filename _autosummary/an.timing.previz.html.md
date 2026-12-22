# an.timing.previz

previz sequences to and from the timing kernel’s timelines (an#787).

[previz](https://github.com/thorwhalen/previz) is the kernel’s TypeScript twin.
Its document, a *sequence*, is a list of **keyframes**: captured view states, each
reached by a **transition** and kept for a **dwell**. This module writes one as an
[`Timeline`](an.timing.timeline.html.md#an.timing.timeline.Timeline) and reads a timeline back as one, so that
both sides show the same state at every time:

- [`timeline_from_previz()`](#an.timing.previz.timeline_from_previz) — sequence -> timeline (its `space` holds the
  sequence’s field kinds, so `evaluate_timeline(timeline, t)` needs nothing else);
- [`previz_from_timeline()`](#an.timing.previz.previz_from_timeline) — timeline -> sequence;
- [`previz_state()`](#an.timing.previz.previz_state) — an evaluated pose as previz’s nested view state.

**What one side cannot say is refused**, as a [`PrevizError`](#an.timing.previz.PrevizError) naming the
place, never approximated. Not converted yet: a sliced timing (`{of, slice}`),
hence a timeline whose channels are keyed at different times while they move;
`loop` and clip loop modes; routes other than `straight`; overlays; clip
windows, speeds, blends, late starts and priority between writers. A setting previz
itself ignores (a `timing` on a discrete field, say) is ignored here too, with a
[`PrevizWarning`](#an.timing.previz.PrevizWarning). Keyframe ids, labels, descriptions and `meta` are
annotations with no place on a timeline; reading back numbers the keyframes afresh.

**Times.** previz sums durations, a timeline states instants. A duration read back
is the shortest decimal whose sum lands on the instant exactly. Where no float does
(0.3 to 0.9), a dwell is written as two, and a move arrives one rounding error early
and waits, so the clock is exact again and a swap keyed there shows at its instant. A
`switchAt` inside a move that no float puts on its instant is one rounding error
early, with a [`PrevizWarning`](#an.timing.previz.PrevizWarning).
A value held by `step-end` is read back as a dwell and a cut, which changes at its key
exactly; the curve itself can round up and change one float sooner, on both sides.

**Round trips.** The states come back, not the wording: where nothing moves, a change
is written as a dwell and a cut, whatever transition it came from. A sequence written
by [`previz_from_timeline()`](#an.timing.previz.previz_from_timeline) comes back from its own timeline unchanged.

```pycon
>>> sequence = {
...     "format": "previz.sequence", "version": 1,
...     "space": {"zoom": {"kind": "number"}, "color": {"kind": "color"}},
...     "keyframes": [
...         {"id": "wide", "state": {"zoom": 1, "color": "#000000", "label": "A"}, "dwell": 0.5},
...         {"id": "close", "state": {"zoom": 3, "label": "B"},
...          "enter": {"duration": 2, "fields": {"label": {"switchAt": 0.25}}}},
...     ],
... }
>>> from an.timing import evaluate_timeline
>>> timeline = timeline_from_previz(sequence)
>>> previz_state(evaluate_timeline(timeline, 1.0))
{'zoom': 1.5, 'color': '#000000', 'label': 'B'}
>>> back = previz_from_timeline(timeline)
>>> back["keyframes"][1]["enter"]
{'duration': 2.0, 'fields': {'label': {'switchAt': 0.25}}}
```

### Functions

| [`timeline_from_previz`](#an.timing.previz.timeline_from_previz)(sequence, \*[, target])   | The timeline that shows what the previz `sequence` (its JSON document) shows.   |
|-------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------|
| [`previz_from_timeline`](#an.timing.previz.previz_from_timeline)(timeline, \*[, space])    | The previz sequence (a JSON document) that shows what `timeline` shows.         |
| [`previz_state`](#an.timing.previz.previz_state)(pose)                             | A pose of one target, `{(target, path): value}`, as a nested previz view state. |

### Exceptions

| [`PrevizError`](#an.timing.previz.PrevizError)   | A sequence or a timeline holds something the other form cannot say (or not yet).   |
|----------------------------------------------------------------|------------------------------------------------------------------------------------|
| [`PrevizWarning`](#an.timing.previz.PrevizWarning) | A setting previz never reads, or a switch that is a rounding error early.          |

### *exception* an.timing.previz.PrevizError

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

A sequence or a timeline holds something the other form cannot say (or not yet).

### *exception* an.timing.previz.PrevizWarning

Bases: [`UserWarning`](https://docs.python.org/3/builtins/exceptions.html#UserWarning)

A setting previz never reads, or a switch that is a rounding error early.

### an.timing.previz.previz_from_timeline(timeline, `*`, space=None)

The previz sequence (a JSON document) that shows what `timeline` shows.

The timeline writes one target. `space` gives its properties’ kinds, as in
[`evaluate_timeline()`](an.timing.timeline.html.md#an.timing.timeline.evaluate_timeline): the argument, else the
timeline’s own, else the kernel default. Channels that move share their key
times; a discrete one, or one that holds, may be keyed anywhere. Raises
[`PrevizError`](#an.timing.previz.PrevizError) for the rest (see the module docstring).

```pycon
>>> channels = [
...     Channel("cam", "zoom", [Keyframe(0, 1.0, "ease-in-out"), Keyframe(1.5, 2.0)]),
...     Channel("cam", "lens", [Keyframe(0, "wide"), Keyframe(0.75, "tele")])]
>>> timeline = Timeline(2, [Track("cam", [PlacedClip(Clip("push", 2, channels))])])
>>> space = PropertySpace("cam", (FieldDecl("zoom", kind_from_spec("number")),))
>>> for keyframe in previz_from_timeline(timeline, space=space)["keyframes"]:
...     print(keyframe)
{'id': 'k1', 'state': {'zoom': 1.0, 'lens': 'wide'}}
{'id': 'k2', 'state': {'zoom': 2.0, 'lens': 'tele'}, 'enter': {'duration': 1.5, 'timing': 'ease-in-out', 'fields': {'lens': {'switchAt': 0.25}}}, 'dwell': 0.5}
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### an.timing.previz.previz_state(pose)

A pose of one target, `{(target, path): value}`, as a nested previz view state.

```pycon
>>> previz_state({("view", "light.azimuth"): 45.0, ("view", "fov"): 40})
{'light': {'azimuth': 45.0}, 'fov': 40}
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### an.timing.previz.timeline_from_previz(sequence, `*`, target='view')

The timeline that shows what the previz `sequence` (its JSON document) shows.

One clip holding one channel per field, all writing `target`; the timeline’s
`space` is the sequence’s. Raises [`PrevizError`](#an.timing.previz.PrevizError) for an invalid document
and for what is not converted (see the module docstring).

```pycon
>>> spin = {"format": "previz.sequence", "version": 1,
...         "space": {"yaw": {"kind": "angle"}},
...         "keyframes": [{"id": "a", "state": {"yaw": 350}},
...                       {"id": "b", "state": {"yaw": 10}, "enter": {"timing": "ease"}}]}
>>> [channel] = timeline_from_previz(spin).tracks[0].clips[0].clip.channels
>>> channel.keyframes[0]
Keyframe(time=0, value=350, easing='cubic-bezier(0.25, 0.1, 0.25, 1)')
>>> timeline_from_previz({**spin, "loop": True})
Traceback (most recent call last):
 ...
an.timing.previz.PrevizError: the sequence loops, which is not converted yet (an#787)
```

* **Return type:**
  [`Timeline`](an.timing.timeline.html.md#an.timing.timeline.Timeline)
