# an.stage.topple

The `topple` compile pass: rigid bodies falling over, one knocking the next ([`an.ir.topple`](an.ir.html.md#an.ir.topple)).

Runs after the `solve` pass (order [`TOPPLE_ORDER`](#an.stage.topple.TOPPLE_ORDER)), on the document as
the solve and the hold layer left it, so a figurine falls with the sabre its
hand holds. For each `topple` action, in the order they start:

1. **The body** is the entity’s drawn ink at the instant it starts (every
   drawn node under it, plus every item a part of it holds then, per the hold
   report), as points on the stage. Its centre of mass is the centroid of
   their convex hull; its moment of inertia comes from the hull
   ([`an.stage.rigid.inertia()`](an.stage.rigid.html.md#an.stage.rigid.inertia)).
2. **The pivot** is its lowest point on the side it falls `toward`.
3. **The fall** is [`an.stage.rigid.pivot_fall()`](an.stage.rigid.html.md#an.stage.rigid.pivot_fall) from `push` (or, when
   `after` names the topple that knocks it, from that body’s speed where it
   first touches this one), until another point of it reaches the floor (then
   a small bounce, [`an.stage.rigid.DFLT_BOUNCE`](an.stage.rigid.html.md#an.stage.rigid.DFLT_BOUNCE)) or `point` reaches
   `until` (it stays there: nothing is cheated, so a target off the circle
   `point` sweeps is a [`ToppleError`](#an.stage.topple.ToppleError) saying how far to move the body).
4. **The keys**: every frame from its start, the body’s entity node and the
   items it holds are turned about the pivot by the fall’s angle, written as a
   `__topple__<entity>` clip after the solve’s (the last clip of a track
   wins its channels).

**A shove** (`slide:`, an#807; a knocked body only): before it tips, the knock slides
the body along its floor at `shove` times the knocker’s speed along the floor where
they touched, slowing at `slide` x gravity ([`slide_distance()`](#an.stage.topple.slide_distance)), so a body that
really stood a few px short of a target is brought to it by one friction number rather
than by moving the scene; the tip then starts from where it stopped (the report’s
`slide_px`, a `slide` event at the contact). The slide is not stopped by what is
in its way: a prop or character standing on the same floor line that the body would
pass through is named in the report (`slides_into`) and warned about
([`sweeps_into()`](#an.stage.topple.sweeps_into)). So is a slide that carries it off the prop or character it
stands on (`slides_off`): it does not drop.

**A rest** (`rests_on:`, an#807): the fall stops where a point of the body reaches
the top edge of another body that stays put (its ink where the topple starts), not the
floor behind it ([`support_height()`](#an.stage.topple.support_height)), or where its underside meets one of that
body’s upper corners ([`hull_bottom()`](#an.stage.topple.hull_bottom)); its `land` event then says `on:` the support.

The report, `meta.extensions.topple`, lists each topple and its `events`
(`topple`, `hit`, `land`, `pin`, `bounce`, `rest`), which a sound
cue can be timed by (`at: {when: cam, event: land}`, [`an.sound_anchors`](an.sound_anchors.html.md#module-an.sound_anchors)).

### Module Attributes

| [`TOPPLE_ORDER`](#an.stage.topple.TOPPLE_ORDER)     | after `solve` (525), before the camera follows (550).               |
|-------------------------------------------------------------------|---------------------------------------------------------------------|
| [`TOPPLE_EXTENSION`](#an.stage.topple.TOPPLE_EXTENSION) | The key of the report in the compiled document's `meta.extensions`. |

### Functions

| [`hull_bottom`](#an.stage.topple.hull_bottom)(x, hull)                      | The lowest `y` (stage, down positive) of the convex `hull` at `x`, or `None` when `x` is outside it: the underside a support's corner would meet.                      |
|--------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`slide_distance`](#an.stage.topple.slide_distance)(v0, mu, g)                 | `(distance, time)` a body shoved along its floor at `v0` px/s slides before friction `mu` (times gravity `g`) stops it: `v0**2 / (2 mu g)` px, over `|v0| / (mu g)` s. |
| [`support_height`](#an.stage.topple.support_height)(x, hull, floor)            | The `y` (stage, down positive) of the surface a falling point at `x` lands on: the top edge of the convex `hull` where `x` is over it, else `floor`.                   |
| [`sweeps_into`](#an.stage.topple.sweeps_into)(hull, dx, other, \*[, slack]) | Whether convex `hull`, slid `dx` px along the floor, runs into `other`.                                                                                                |
| [`topple_pass`](#an.stage.topple.topple_pass)(state)                        | The `topple` compile pass (order [`TOPPLE_ORDER`](#an.stage.topple.TOPPLE_ORDER)); a no-op for a shot with no `topple`.                                  |

### Exceptions

| [`ToppleError`](#an.stage.topple.ToppleError)   | A topple that cannot happen as written: the message says why and what to change.   |
|----------------------------------------------------------------|------------------------------------------------------------------------------------|

### an.stage.topple.TOPPLE_EXTENSION *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)* *= 'topple'*

The key of the report in the compiled document’s `meta.extensions`.

### an.stage.topple.TOPPLE_ORDER *: [int](https://docs.python.org/3/builtins/functions.html#int)* *= 535*

after `solve` (525), before the camera follows (550).

* **Type:**
  Where the pass runs

### *exception* an.stage.topple.ToppleError

Bases: [`CutoutCompileError`](an.stage.compile.html.md#an.stage.compile.CutoutCompileError)

A topple that cannot happen as written: the message says why and what to change.

### an.stage.topple.hull_bottom(x, hull)

The lowest `y` (stage, down positive) of the convex `hull` at `x`, or `None`
when `x` is outside it: the underside a support’s corner would meet.

```pycon
>>> hull_bottom(1.0, [(0.0, 0.0), (2.0, 0.0), (2.0, 4.0), (0.0, 4.0)]), hull_bottom(5.0, [(0.0, 0.0), (2.0, 0.0), (2.0, 4.0), (0.0, 4.0)])
(4.0, None)
```

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### an.stage.topple.slide_distance(v0, mu, g)

`(distance, time)` a body shoved along its floor at `v0` px/s slides before
friction `mu` (times gravity `g`) stops it: `v0**2 / (2 mu g)` px, over
`|v0| / (mu g)` s. The distance is signed like `v0`.

```pycon
>>> d, t = slide_distance(200.0, 0.5, 1000.0)
>>> round(d, 1), round(t, 2)
(40.0, 0.4)
>>> slide_distance(-200.0, 0.5, 1000.0)[0]
-40.0
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`float`](https://docs.python.org/3/builtins/functions.html#float), [`float`](https://docs.python.org/3/builtins/functions.html#float)]

### an.stage.topple.support_height(x, hull, floor)

The `y` (stage, down positive) of the surface a falling point at `x` lands on:
the top edge of the convex `hull` where `x` is over it, else `floor`.

```pycon
>>> sq = [(0.0, 100.0), (50.0, 100.0), (50.0, 150.0), (0.0, 150.0)]  # a block 50 high on a floor at 150
>>> support_height(25.0, sq, 150.0), support_height(80.0, sq, 150.0)
(100.0, 150.0)
```

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

### an.stage.topple.sweeps_into(hull, dx, other, `*`, slack=1.0)

Whether convex `hull`, slid `dx` px along the floor, runs into `other`.

A body already overlapping `other` before it moves counts only if the slide
carries it on past the other’s middle, or into a part of the other lying more
than `slack` px ahead of its front edge: art that touches at the edges is
staging, pushing further in is not.

```pycon
>>> box = [(0, 0), (10, 0), (10, 10), (0, 10)]
>>> post = [(20, -5), (22, -5), (22, 15), (20, 15)]
>>> sweeps_into(box, 30, post), sweeps_into(box, 10, post), sweeps_into(box, -30, post)
(True, False, False)
>>> near = [(9, -5), (11, -5), (11, 15), (9, 15)]  # overlaps by 1 px
>>> sweeps_into(box, 30, near), sweeps_into(box, 2, near), sweeps_into(box, -30, near)
(True, False, False)
>>> wall = [(9, -5), (109, -5), (109, 15), (9, 15)]
>>> sweeps_into(box, 40, wall), sweeps_into(box, -40, wall)
(True, False)
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### an.stage.topple.topple_pass(state)

The `topple` compile pass (order [`TOPPLE_ORDER`](#an.stage.topple.TOPPLE_ORDER)); a no-op for a shot with no `topple`.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)
