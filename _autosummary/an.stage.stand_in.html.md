# an.stage.stand_in

A prop that stands in for a part of another entity keeps that part’s size (an#810).

`stage: {stands_in_for: "nv/face"}` on a prop: a head on a pillow, a hat that falls
off, a mask taken off a face. Today each is a measure-on-a-probe loop that breaks again
whenever the character’s scale changes; here the compiler solves it. After the scene
tree is built, the part’s box and the prop’s box are read from the compiled shot (in the
same camera view, so the camera cancels out) and the prop’s scale is multiplied by what
makes its box equal the part’s, times the prop’s own explicit `stage.scale` (so
`scale: 1.1` is a stand-in 10% larger than the part).

The box is the union of the visuals’ boxes in the node’s subtree
([`subtree_box()`](#an.stage.stand_in.subtree_box)), the same measure `an world show` prints (an#808). The two
axes are matched by their geometric mean, so art of the same aspect matches on both,
and art of another aspect keeps its own.

```pycon
>>> factor((10.0, 20.0), (5.0, 5.0))
2.8284271247461903
```

### Module Attributes

| [`Box`](#an.stage.stand_in.Box)   | A box `(x0, y0, x1, y1)` on the canvas.   |
|--------------------------------------------------------|-------------------------------------------|

### Functions

| [`apply_stand_ins`](#an.stage.stand_in.apply_stand_ins)(doc, shot)          | Solve every `stage.stands_in_for` of `shot` in `doc`, in place.                                                                                                                                                                       |
|--------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`entity_path`](#an.stage.stand_in.entity_path)(doc, entity_id)         | The node path of entity `entity_id`'s root in `doc`: its id, since the runtime indexes an entity by its id as the first path segment (the stage's synthetic containers are indexed through, an#344), or `None` when it draws nothing. |
| [`factor`](#an.stage.stand_in.factor)(part, prop)                  | The multiplier that makes a `prop`-sized box `part`-sized: the geometric mean of the two axes' ratios (`(width, height)` pairs).                                                                                                      |
| [`solve_order`](#an.stage.stand_in.solve_order)(entities)               | The stand-ins among `entities`, each after the stand-in it takes its size from, so a chain (a badge for a part of a prop that itself stands in) is solved owner first, whatever the order the entities are listed in (an#890).        |
| [`split_target`](#an.stage.stand_in.split_target)(spec)                  | `("nv", "face")` from `"nv/face"`: the entity id, then the part's path below it.                                                                                                                                                      |
| [`subtree_box`](#an.stage.stand_in.subtree_box)(doc, path)              | The union of the boxes of every visual at `path` and below it, or `None`.                                                                                                                                                             |
| [`target_problem`](#an.stage.stand_in.target_problem)(shot, prop_id, spec) | What is wrong with `spec` before any compile, or `None`: its form, the entity standing in for itself, or an entity the shot does not have.                                                                                            |

### Exceptions

| [`StandInError`](#an.stage.stand_in.StandInError)(message, \*[, entity_id])   | A `stands_in_for` that cannot be solved (an unknown entity or part, an unmeasurable box).   |
|-------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------|

### an.stage.stand_in.Box

A box `(x0, y0, x1, y1)` on the canvas.

alias of [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`float`](https://docs.python.org/3/builtins/functions.html#float), [`float`](https://docs.python.org/3/builtins/functions.html#float), [`float`](https://docs.python.org/3/builtins/functions.html#float), [`float`](https://docs.python.org/3/builtins/functions.html#float)]

### *exception* an.stage.stand_in.StandInError(message, `*`, entity_id=None)

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

A `stands_in_for` that cannot be solved (an unknown entity or part, an unmeasurable box).

`entity_id` is the stand-in it is about, so a caller (`an validate`) finds
the entity without reading the message (an#890).

### an.stage.stand_in.apply_stand_ins(doc, shot)

Solve every `stage.stands_in_for` of `shot` in `doc`, in place.

`doc` is the compiled document (its nodes are the ones the runtime reads); each
stand-in’s node scale is multiplied by the factor above times its explicit
`stage.scale`. Raises [`StandInError`](#an.stage.stand_in.StandInError) naming the entity and the part when
one cannot be solved.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### an.stage.stand_in.entity_path(doc, entity_id)

The node path of entity `entity_id`’s root in `doc`: its id, since the
runtime indexes an entity by its id as the first path segment (the stage’s
synthetic containers are indexed through, an#344), or `None` when it draws
nothing. Matched whole, never as the end of another path: an entity called
`head` is not another entity’s `head` part.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### an.stage.stand_in.factor(part, prop)

The multiplier that makes a `prop`-sized box `part`-sized: the geometric
mean of the two axes’ ratios (`(width, height)` pairs).

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

### an.stage.stand_in.solve_order(entities)

The stand-ins among `entities`, each after the stand-in it takes its size
from, so a chain (a badge for a part of a prop that itself stands in) is solved
owner first, whatever the order the entities are listed in (an#890).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### an.stage.stand_in.split_target(spec)

`("nv", "face")` from `"nv/face"`: the entity id, then the part’s path below it.

```pycon
>>> split_target("nv/head/face")
('nv', 'head/face')
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### an.stage.stand_in.subtree_box(doc, path)

The union of the boxes of every visual at `path` and below it, or `None`.

Every visual counts, as built: one hidden by an alpha of 0 and a member attached
below the node too (an#890), and the pose is the built one (`stage.scale`
and the rig’s rest pose), not the shot’s first frame.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`float`](https://docs.python.org/3/builtins/functions.html#float), [`float`](https://docs.python.org/3/builtins/functions.html#float), [`float`](https://docs.python.org/3/builtins/functions.html#float), [`float`](https://docs.python.org/3/builtins/functions.html#float)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### an.stage.stand_in.target_problem(shot, prop_id, spec)

What is wrong with `spec` before any compile, or `None`: its form, the entity
standing in for itself, or an entity the shot does not have.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)
