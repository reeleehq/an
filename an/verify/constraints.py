"""Constraints: declarative statements a lint checks and a solver may enforce (an#497).

A constraint says something about the world the shots show that must stay true:
a node does not jump within a shot, two solids do not pass through each other, a
prop meets the body it is drawn on. It is declared once and has up to two faces
(the constraints catalogue, ``misc/docs/constraints_catalogue.md``):

- a **check**: a lint, run by ``an validate`` through the semantic-check registry
  (:class:`an.genres.SemanticCheck`). It reads a
  :class:`an.ir.validate.ValidationContext` and adds findings to ``ctx.report``;
- a **term**, optional: the residual the kinematic layer's solver drives to zero,
  for a constraint that is enforced as well as checked. ``None`` means lint-only,
  and that is the legitimate default rather than a stub: draw order is derived
  from depth and continuity comes from solving each frame from the previous one,
  so neither has a residual.

Every constraint ships as a lint before it is a term, and a term never replaces
the lint: what the solver produces is checked again by the same ``check``.

The one example a genre or a later batch copies (P2's ``joint_violation``):

>>> def joint_check(ctx):
...     "Every joint of ctx.shot holds at every sampled instant, else ctx.report.add(...)."
>>> def joint_term(state):
...     "The solver's residual for one joint: zero when its two bodies meet there."
...     return 0.0
>>> JOINT = Constraint("joint_violation", joint_check, term=joint_term,
...                    description="a joint's two bodies meet at the joint")
>>> check = JOINT.semantic_check()
>>> check.name, check.stage, check.order == DFLT_ORDER, JOINT.term is joint_term
('joint_violation', 'shot', True, True)

A genre registers it like any check (``Genre(checks=(JOINT.semantic_check(),))``);
the core's own are :data:`CONSTRAINTS`, registered when this module is imported
(``an.ir`` imports it, so ``validate_semantic`` always has them, the way the core's
other checks are registered when ``an.ir.validate`` is).

The core's constraints:

- ``continuity`` (an#508, catalogue B1): a node does not jump within a shot
  unless a ``set`` says so, and a value is not held for less than a frame.
  :func:`discontinuities` is the pure function under it.
- ``solidity`` (an#509, catalogue A2): two solids (characters and props) whose
  boxes overlap, with no ``stage.after`` between them, are drawn through each
  other. :func:`solid_overlaps` is the pure function under it.
- ``draw_order`` (an#510, catalogue A3): two entities painted one way in one
  shot and the other way in a later one, with no change of ``stage.after``
  between them. :func:`order_flips` is the pure function under it. (The
  within-shot half, painted order against world depth for a member in motion, is the
  lowering's: ``an.ir.world.depth_order_problems``, reported as a ``draw_order`` note.)
- ``jump_cut`` (catalogue C4, the 30-degree rule): two consecutive shots of one
  subject from nearly the same angle and size. :func:`jump_cut_between` is the
  pure function under it.
- ``object_permanence`` (catalogue C1): an entity shown, then absent for whole
  shots, then shown again with no ``time_jump`` between and no entrance; and one
  entity drawn twice in a shot. :func:`vanishings` is the pure function under it.
- ``held_item`` (catalogue A4, the weld): an item declared held by a node
  (``Shot.welds``) stays at its offset from the carrier between pick-up and
  release. :func:`weld_drifts` is the pure function under it.
- ``rigidity`` (catalogue A5): an entity that declares ``overrides: {rigid: true}``
  keeps its aspect (``scale_x`` against ``scale_y``) through the shot; one that
  declares ``overrides: {preserve_volume: true}`` keeps ``scale_x * scale_y``.
  :func:`shape_drifts` is the pure function under it. Opt-in, since the
  ``squash_stretch`` preset deforms on purpose.
- ``motion_style`` (catalogue B2, B5): the style pack's ``motion`` targets,
  measured on the compiled shot: ``smoothness`` (the log dimensionless jerk of
  each move) and ``anticipation`` (a big move is preceded by a small counter-move).
  :func:`move_jerk` and :func:`unanticipated` are the pure functions under it.
  Silent when the pack declares no ``motion``. Arcs and overlap are not built.
- ``gravity`` (catalogue B4): under a style pack that declares ``gravity``, an
  entity declaring ``overrides: {airborne: {from, until}}`` follows a parabola
  (constant downward acceleration) and does not hover. :func:`airborne_faults`
  is the pure function under it. Unsupported falls and hangs wait on supports
  (catalogue A1) and joints.
- ``causality`` (catalogue B7): a shot sound cue that names its visible ``cause``
  (a :class:`~an.ir.schema.CueAnchor`) is not ahead of it (error past
  :data:`CAUSE_TOLERANCE`) and sits within the audio-visual sync window
  (warning). :func:`av_offset_fault` is the pure function under it. Dialogue and
  lip-sync consistency are not built.
- ``action_event``: an action timed by a hold or topple event (``at: {when: nap,
  event: pin}``, an#814) names one the shot has and does not feed back into it.
- ``cue_event``: a shot sound cue timed by a hold event (``at: {when: musket,
  event: land}``) names an event the compiled shot has, and one timed by an
  authored change (``at: {when: book/body, changes: state, to: page_l}``,
  an#815) a ``set`` or ``tween`` the shot has (error, listing what there is,
  else an ``info`` line with its second).
- ``light`` (catalogue D1): under the scene's one ``meta.light``, a member whose
  art declares ``metadata.shaded_side`` (or ``overrides.shaded_side``) is shaded
  on the side facing away from it, read where that side faces on screen as the
  shot opens (mirrors and rotations above the art included). :func:`shading_disagrees`
  is the pure function under it. ``flat`` art is exempt; a flip mid-shot is not read.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Callable, Iterator, Mapping

from an.base import STREAM_OVERRIDE, UNSEEN_ALPHA, Z_INDEX_PROPERTY
from an.ir.schema import JUMP_CUT_SIZE_RATIO
from an.genres.registry import (
    CORE_OWNER,
    CheckStage,
    SemanticCheck,
    check_names,
    register_check,
)

__all__ = [
    "Constraint",
    "CONSTRAINTS",
    "CONTINUITY",
    "SOLIDITY",
    "DRAW_ORDER",
    "JUMP_CUT",
    "OBJECT_PERMANENCE",
    "HELD_ITEM",
    "RIGIDITY",
    "LETTERING",
    "MOTION_STYLE",
    "GRAVITY",
    "gravity_of",
    "CAUSALITY",
    "CUE_EVENT",
    "ACTION_EVENT",
    "av_offset_fault",
    "airborne_faults",
    "Move",
    "move_jerk",
    "unanticipated",
    "ShapeDrift",
    "shape_drifts",
    "WeldDrift",
    "weld_drifts",
    "Vanishing",
    "vanishings",
    "Discontinuity",
    "ShortHold",
    "compile_outcome",
    "compiled_shot",
    "check_not_compiled",
    "NOT_COMPILED",
    "continuity_findings",
    "discontinuities",
    "short_holds",
]

#: Where a constraint's check runs within its stage when it says nothing: after
#: the core's own per-shot checks (targets 90, entity refs 100, dialogue 120 and
#: 130), which report the broken shots these would otherwise trip over.
DFLT_ORDER: float = 200.0


@dataclass(frozen=True)
class Constraint:
    """One constraint: a declarative statement with a ``check`` and, optionally, a ``term``.

    ``check(ctx)`` is SemanticCheck-shaped (it adds findings to ``ctx.report``);
    ``stage``, ``order`` and ``description`` are the registry's. ``term`` is the
    solver residual hook the kinematic layer's ``solve`` pass consumes: a callable
    returning the residual(s), zero when the constraint holds, in the units of the
    constrained quantity. ``None`` is lint-only.

    >>> c = Constraint("holds", lambda ctx: None, stage="finish", order=5.0)
    >>> c.semantic_check().stage, c.term
    ('finish', None)
    """

    name: str
    check: Callable[[Any], None]
    stage: CheckStage = "shot"
    order: float = DFLT_ORDER
    description: str = ""
    term: Callable[..., Any] | None = None

    def semantic_check(self) -> SemanticCheck:
        """The registry's view of this constraint: its ``check``, to register."""
        return SemanticCheck(
            self.name,
            self.check,
            stage=self.stage,
            order=self.order,
            description=self.description,
        )


# -----------------------------------------------------------------------------
# The compiled shot, once per validation
# -----------------------------------------------------------------------------

#: The memo key under which the compiled document of shot ``i`` is kept.
COMPILED_KEY: str = "constraints.compiled"


def compile_outcome(ctx: Any) -> tuple[Any | None, Exception | None]:
    """``ctx.shot`` compiled as ``an render`` compiles it
    (:func:`an.stage.compile.compile_as_rendered`), once per validation: the
    stores validate was given stand in for the mall and the frame rate is the
    render's when ``an validate --fps`` says. Every compile-based check reads
    this one document.
    """

    def build():
        from an.stage.compile import compile_as_rendered

        return compile_as_rendered(ctx.shot, ctx.scene, ctx.stores, fps=_fps(ctx))

    return ctx.cached((COMPILED_KEY, ctx.index), build)


def compiled_shot(ctx: Any) -> Any | None:
    """The document of :func:`compile_outcome`, ``None`` for a shot the stage
    does not render or that does not compile. A constraint says nothing about
    a shot it could not see; the ``not_compiled`` check says, once per shot,
    that it could not (:func:`check_not_compiled`)."""
    return compile_outcome(ctx)[0]


#: The memo key under which the action-target check records why it could not
#: check shot ``i`` (its stage did not build either): folded into the one
#: ``not_compiled`` line rather than said separately.
TARGETS_UNCHECKED_KEY: str = "constraints.targets_unchecked"
#: The shortest tail of a compile error's message that counts as "said" when a
#: finding on the shot contains it (shorter tails match by accident).
MIN_SAID_CHARS: int = 20


def _already_said(error: Exception, texts: list[str]) -> bool:
    """Whether one of ``texts`` (the findings on the shot) already carries
    ``error``'s message: the whole of it, or a tail after a ``": "`` or
    ``" — "`` (a compile error prefixes the cause with where it happened, as
    ``play of 'walk' on 'w': <cause>``; the check that owns the cause says
    ``<cause>`` in its own words around it).

    >>> e = ValueError("play of 'walk' on 'w': gait 'hop' does not read 'bob'")
    >>> _already_said(e, ["`play` cannot resolve: gait 'hop' does not read 'bob'."])
    True
    >>> _already_said(e, ["something else entirely"])
    False
    """
    import re

    message = str(error).rstrip(".")
    starts = [0] + [m.end() for m in re.finditer(r": | — ", message)]
    tails = {message[k:] for k in starts if len(message) - k >= MIN_SAID_CHARS}
    return any(tail in text for tail in tails for text in texts)


def _unsupplied(shot: Any, stores: Mapping[str, Any]) -> list[str]:
    """The ids of ``shot``'s entities whose rig store was not supplied (the
    stage builds a stand-in for them, which may not compile): their checks
    were not asked for, so their failure is not news."""
    from an.ir.validate import rig_stores

    store_of = {kind: name for kind, (name, _doc) in rig_stores().items()}
    store_of["environment"] = "environments"
    return [
        e.id
        for e in shot.entities
        if e.kind in store_of and stores.get(store_of[e.kind]) is None
    ]


def check_not_compiled(ctx: Any) -> None:
    """Say, once per shot, that the compile-based checks did NOT run on a shot
    that does not compile, at :data:`an.verify.vision.FAILURE_SEVERITY`: a
    check that could not look must never read as a check that passed (an#551).

    Runs at ``finish`` over the compiles the shot checks asked for (the memo
    under :data:`COMPILED_KEY`), so it says nothing when no compile-based check
    ran. Silent for a shot with an entity whose store was not supplied
    (checks not asked for are not broken). The cause is given in full unless
    a finding on the shot already says it (:func:`_already_said`), then
    "reported above". Folds in the action-target check's own skip.

    >>> from an.ir.schema import SceneIR, Shot
    >>> from an.ir.validate import ValidationContext, ValidationReport
    >>> ctx = ValidationContext(SceneIR(timeline=[Shot(id="a"), Shot(id="b")]), ValidationReport(), {})
    >>> ctx.memo[(COMPILED_KEY, 0)] = (None, ValueError("step_hz 1000 is not a divisor of fps"))
    >>> ctx.memo[(COMPILED_KEY, 1)] = (None, ValueError("step_hz 1000 is not a divisor of fps"))
    >>> ctx.report.add("error", "timeline/1/step_hz", "step_hz 1000 is not a divisor of fps.")
    >>> check_not_compiled(ctx)
    >>> [(f.severity, f.ir_path) for f in ctx.report.findings[1:]]
    [('warning', 'timeline/0'), ('warning', 'timeline/1')]
    >>> [f.description.split("(")[-1] for f in ctx.report.findings[1:]]
    ['ValueError: step_hz 1000 is not a divisor of fps).', 'ValueError, reported above).']
    """
    from an.verify.vision import FAILURE_SEVERITY

    shots = ctx.shots
    for (_key, i), outcome in _compiled(ctx):
        _doc, error = outcome
        if error is None or i >= len(shots) or _unsupplied(shots[i], ctx.stores or {}):
            continue
        path = f"timeline/{i}"
        on_shot = [
            f.description
            for f in ctx.report.findings
            if f.ir_path == path or f.ir_path.startswith(path + "/")
        ]
        why = (
            f"{type(error).__name__}, reported above"
            if _already_said(error, on_shot)
            else f"{type(error).__name__}: {error}"
        )
        targets = (
            " and the animation targets"
            if ctx.memo.get((TARGETS_UNCHECKED_KEY, i))
            else ""
        )
        ctx.report.add(
            FAILURE_SEVERITY,
            path,
            "the compile-based checks (the constraints, joints, holds and cut "
            f"placements{targets}) did NOT run on this shot: it does not "
            f"compile ({why}).",
        )


def _compiled(ctx: Any) -> list[tuple[tuple[str, int], Any]]:
    """The memo's compile outcomes, ``((COMPILED_KEY, i), outcome)``, by shot."""
    return sorted(
        (
            (k, v)
            for k, v in ctx.memo.items()
            if isinstance(k, tuple) and len(k) == 2 and k[0] == COMPILED_KEY
        ),
        key=lambda kv: kv[0][1],
    )


def _fps(ctx: Any) -> float:
    """The frame rate the film is assembled at: ``an validate --fps``, else the scene's."""
    from an.ir.validate import _RENDER_FPS

    return float(ctx.memo.get(_RENDER_FPS) or ctx.scene.meta.fps)


# -----------------------------------------------------------------------------
# continuity (an#508): a node does not jump within a shot unless a set says so
# -----------------------------------------------------------------------------

#: How far a numeric value may differ on the two sides of an instant and still be
#: continuous: float noise and the compiler's rounding, never a visible move.
#: Keyed by property; :data:`DFLT_CONTINUITY_TOLERANCE` for the rest.
CONTINUITY_TOLERANCE: dict[str, float] = {
    "x": 0.5, "y": 0.5, "pivot_x": 0.5, "pivot_y": 0.5,
}  # fmt: skip
DFLT_CONTINUITY_TOLERANCE: float = 1e-3
#: The easing that holds a value until the next keyframe: a ``set``'s, and a
#: stepped tween's. A jump it lands is the author's.
STEP_EASING: str = "step"
#: How far either side of an instant the pose is read (seconds).
SIDE_S: float = 1e-6
#: Instants closer than this are one instant (seconds).
SAME_INSTANT_S: float = 1e-9


@dataclass(frozen=True)
class Discontinuity:
    """A numeric channel of ``target`` that jumps at ``at`` (seconds into the shot)."""

    target: str
    property: str
    at: float
    before: float
    after: float
    #: ``start``: an action begins there from a value the node is not at;
    #: ``end``: the action governing the value ends there and another one, running
    #: underneath, takes over; ``loop``: a looping clip restarts there.
    cause: str
    #: A ``set`` (a step-held value equal to what shows) explains it: the author's.
    deliberate: bool


@dataclass(frozen=True)
class ShortHold:
    """A step-held value of ``target``'s ``property`` shown for less than a frame."""

    target: str
    property: str
    at: float
    value: float
    held_s: float


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _numeric_channels(clip: Any) -> list[Any]:
    """The channels of ``clip`` whose every keyframe is a number (a transform, a
    tint component), not a swap key or text."""
    return [
        ch for ch in clip.channels if all(_is_number(k.value) for k in ch.keyframes)
    ]


def _instants(timeline: Any, duration: float) -> list[float]:
    """Where a numeric value can jump: a clip's start, its end, and each restart
    of a looping clip. Never a keyframe inside a clip: between two keyframes the
    curve reaches the next value, and a step-eased keyframe lands a jump the
    author wrote (a ``set``, a stepped tween). Never ``0``: the shot's first
    frame has no previous one (``cut_continuity`` owns the cut)."""
    from an.timing.clip import LoopMode

    out: set[float] = set()

    def add(t: float) -> None:
        if SAME_INSTANT_S < t <= duration + SAME_INSTANT_S:
            out.add(round(min(t, duration), 9))

    for track in timeline.tracks:
        for placed in track.clips:
            if not _numeric_channels(placed.clip):
                continue
            add(placed.start_time)
            add(placed.end_time)
            if placed.clip.loop_mode is LoopMode.LOOP:
                period = placed.clip.duration / placed.speed
                k = 1
                while placed.start_time + k * period < placed.end_time - SAME_INSTANT_S:
                    add(placed.start_time + k * period)
                    k += 1
    return sorted(out)


def _active(timeline: Any, key: tuple[str, str], t: float) -> Iterator[tuple[Any, Any]]:
    """``(placed clip, channel)`` of every clip writing ``key`` at ``t``, in the
    order the evaluator reads them (later wins)."""
    for track in timeline.tracks:
        for placed in track.clips:
            if placed.start_time <= t <= placed.end_time:
                for ch in placed.clip.channels:
                    if (ch.target, ch.property) == key:
                        yield placed, ch


def _local_time(placed: Any, t: float) -> float:
    from an.timing.clip import _wrap_time

    return _wrap_time(
        (t - placed.start_time) * placed.speed,
        placed.clip.duration,
        placed.clip.loop_mode,
    )


def _in_force_easing(channel: Any, local: float) -> Any:
    """The easing of the segment ``local`` lies in: the last keyframe's at or
    before it (``None`` before the first)."""
    easing = None
    for kf in channel.keyframes:
        if kf.time <= local + SAME_INSTANT_S:
            easing = kf.easing
        else:
            break
    return easing


def _value_of(placed: Any, key: tuple[str, str], t: float) -> float | None:
    from an.timing.clip import evaluate

    return evaluate(placed.clip, _local_time(placed, t)).get(key)


def _tolerance(prop: str) -> float:
    return CONTINUITY_TOLERANCE.get(prop, DFLT_CONTINUITY_TOLERANCE)


def _deliberate(timeline: Any, key: tuple[str, str], t: float, shown: float) -> bool:
    """A ``set`` explains what shows at ``t``: some clip writing ``key`` at ``t``
    holds a step-eased value there, and that value is the one shown. A hold
    running underneath a tween that jumps to something else explains nothing."""
    for placed, ch in _active(timeline, key, t):
        if _in_force_easing(ch, _local_time(placed, t)) != STEP_EASING:
            continue
        value = _value_of(placed, key, t)
        if value is not None and abs(value - shown) <= _tolerance(key[1]):
            return True
    return False


def _cause(timeline: Any, key: tuple[str, str], t: float, after_side: float) -> str:
    """Why the value changes across ``t``, read off the clips active after it."""
    from an.timing.clip import LoopMode

    governing = None
    for placed, _ch in _active(timeline, key, after_side):
        governing = placed
    if governing is None:
        return "end"
    if abs(governing.start_time - t) <= SIDE_S:
        return "start"
    if (
        governing.clip.loop_mode is LoopMode.LOOP
        and abs(_local_time(governing, after_side))
        <= SIDE_S * governing.speed + SAME_INSTANT_S
    ):
        return "loop"
    return "end"


def discontinuities(
    timeline: Any, *, rest: Mapping[tuple[str, str], float], duration: float
) -> list[Discontinuity]:
    """Every instant in ``(0, duration]`` where a numeric value of ``timeline``
    jumps: the pose read just before the instant and just after it differ
    beyond :data:`CONTINUITY_TOLERANCE`. ``rest`` is each ``(target, property)``'s
    value while nothing writes it (the node's own transform); a key absent from
    both the pose and ``rest`` is not judged.

    A tween with a ``from`` the node is not at jumps where it starts; two tweens
    on one property jump where the later one starts and again where it ends and
    the earlier one shows through; a loop whose last pose is not its first jumps
    at each restart. A ``set`` is a jump the author wrote: it is reported with
    ``deliberate=True``, for the caller to leave alone.

    >>> from an.timing.channel import Channel, Keyframe
    >>> from an.timing.clip import Clip
    >>> from an.timing.timeline import PlacedClip, Timeline, Track
    >>> rise = Clip("rise", 1.0, [Channel("a", "y", [Keyframe(0.0, 3.0, "linear"), Keyframe(1.0, 10.0)])])
    >>> tl = Timeline(2.0, [Track("a", [PlacedClip(rise, start_time=0.5)])])
    >>> (d,) = discontinuities(tl, rest={("a", "y"): 0.0}, duration=2.0)
    >>> d.at, d.before, d.after, d.cause, d.deliberate
    (0.5, 0.0, 3.0, 'start', False)
    >>> hold = Clip("hold", 1.5, [Channel("a", "y", [Keyframe(0.0, 3.0, "step")])])
    >>> tl = Timeline(2.0, [Track("a", [PlacedClip(hold, start_time=0.5), PlacedClip(rise, start_time=0.5)])])
    >>> discontinuities(tl, rest={("a", "y"): 0.0}, duration=2.0)[0].deliberate
    True
    """
    from an.timing.timeline import evaluate_timeline

    out: list[Discontinuity] = []
    for t in _instants(timeline, duration):
        before_side = max(0.0, t - SIDE_S)
        after_side = min(duration, t + SIDE_S)
        poses = [evaluate_timeline(timeline, s) for s in (before_side, t, after_side)]
        keys = {k for pose in poses for k in pose} | {
            k for k in rest if any(k in pose for pose in poses)
        }
        for key in sorted(keys):
            values = [pose.get(key, rest.get(key)) for pose in poses]
            if not all(_is_number(v) for v in values):
                continue
            tol = _tolerance(key[1])
            for lo, hi, side in ((0, 1, t), (1, 2, after_side)):
                a, b = values[lo], values[hi]
                if abs(b - a) <= tol:
                    continue
                out.append(
                    Discontinuity(
                        key[0],
                        key[1],
                        t,
                        float(a),
                        float(b),
                        _cause(timeline, key, t, side),
                        _deliberate(timeline, key, side, float(b)),
                    )
                )
                break  # one jump per key per instant
    return out


def short_holds(timeline: Any, *, fps: float) -> list[ShortHold]:
    """Step-held values shown for less than a frame: two ``set``s of one property
    closer than ``1/fps``, so the first may never land on a frame.

    >>> from an.timing.channel import Channel, Keyframe
    >>> from an.timing.clip import Clip
    >>> from an.timing.timeline import PlacedClip, Timeline, Track
    >>> sets = Clip("sets", 1.0, [Channel("a", "x", [Keyframe(0.0, 5.0, "step"), Keyframe(0.01, 0.0, "step")])])
    >>> tl = Timeline(2.0, [Track("a", [PlacedClip(sets, start_time=0.5)])])
    >>> [(h.at, h.value, round(h.held_s, 3)) for h in short_holds(tl, fps=24)]
    [(0.5, 5.0, 0.01)]
    """
    frame = 1.0 / float(fps)
    out: list[ShortHold] = []
    for track in timeline.tracks:
        for placed in track.clips:
            for ch in _numeric_channels(placed.clip):
                kfs = ch.keyframes
                for k in range(len(kfs) - 1):
                    held = (kfs[k + 1].time - kfs[k].time) / placed.speed
                    if (
                        kfs[k].easing == STEP_EASING
                        and held < frame - SAME_INSTANT_S
                        and abs(kfs[k + 1].value - kfs[k].value)
                        > _tolerance(ch.property)
                    ):
                        out.append(
                            ShortHold(
                                ch.target,
                                ch.property,
                                placed.start_time + kfs[k].time / placed.speed,
                                float(kfs[k].value),
                                held,
                            )
                        )
    return out


def _rest_values(doc: Any) -> dict[tuple[str, str], float]:
    """Every node's transform as ``{(path, property): value}``: what a property
    shows while no clip writes it."""
    from an.stage.tree import walk_document

    out: dict[tuple[str, str], float] = {}
    # The layer roots themselves (the camera moves `root`), then every indexed node.
    roots = [
        (layer.name, layer)
        for layer in (getattr(doc, "scene", None), getattr(doc, "overlay", None))
        if layer is not None
    ]
    for path, node in [*roots, *walk_document(doc)]:
        transform = getattr(node, "transform", None)
        if transform is None:
            continue
        for prop, value in transform.model_dump().items():
            if _is_number(value):
                out[(path, prop)] = float(value)
    return out


def _frame(t: float, fps: float) -> int:
    return int(math.floor(t * fps + SAME_INSTANT_S))


def continuity_findings(
    doc: Any, *, duration: float, fps: float, path: str = ""
) -> list[tuple[str, str, str]]:
    """``[(severity, ir path, message)]`` for a compiled shot's jumps and short holds."""
    from an.stage.timeline import timeline_from_scene

    timeline = timeline_from_scene(doc)
    where = f"{path}/actions" if path else "actions"
    out: list[tuple[str, str, str]] = []
    for d in discontinuities(timeline, rest=_rest_values(doc), duration=duration):
        if d.deliberate:
            continue
        head = (
            f"{d.target!r} {d.property} jumps at {d.at:.3f} s (frame {_frame(d.at, fps)}) "
            f"from {d.before:g} to {d.after:g}: "
        )
        if d.cause == "start":
            why = (
                "the action starting there begins from a value the node is not at. "
                "A tween with no `from` starts where the node is; to jump on purpose, "
                f"`set` {d.property} on {d.target!r} to {d.after:g} at {d.at:g}."
            )
        elif d.cause == "loop":
            why = (
                "a loop restarts there and its first pose is not its last. Make the "
                "loop end where it starts, or cut it with a `set`."
            )
        else:
            why = (
                f"the action governing {d.property} ends there and another one running "
                "underneath shows through. End the other action first, or give it the "
                "value this one ends with."
            )
        out.append(("warning", where, head + why))
    for h in short_holds(timeline, fps=fps):
        out.append(
            (
                "warning",
                where,
                f"{h.target!r} {h.property} holds {h.value:g} for only {h.held_s * 1000:.0f} ms "
                f"from {h.at:.3f} s, less than a frame at {fps:g} fps: it may never show. "
                "Hold it for a frame, or drop one of the two changes.",
            )
        )
    return out


def check_continuity(ctx: Any) -> None:
    """The core's ``continuity`` check (an#508) over the compiled shot."""
    doc = compiled_shot(ctx)
    if doc is None:
        return
    for severity, where, message in continuity_findings(
        doc, duration=float(ctx.shot.duration), fps=_fps(ctx), path=ctx.path
    ):
        ctx.report.add(severity, where, message)


CONTINUITY = Constraint(
    "continuity",
    check_continuity,
    description="a node does not jump within a shot unless a set says so (an#508)",
)

# -----------------------------------------------------------------------------
# solidity (an#509): two solids are not drawn through each other
# -----------------------------------------------------------------------------

#: Entity kinds that are not solids: a backdrop and a voice occupy no place a
#: body could be pushed out of.
NON_SOLID_KINDS: frozenset[str] = frozenset({"environment", "voice"})
#: Prop descriptor kinds that are drawings laid over the scene (a route on a map,
#: a title), not things a body could stand in: never solids.
DRAWING_DESCRIPTOR_KINDS: frozenset[str] = frozenset(
    {"PathDescriptor", "TextDescriptor"}
)
#: The ``AssetRef.overrides`` key that opts one entity out (a glow, a balloon).
SOLID_OVERRIDE: str = "solid"
#: How much of the smaller box the other may cover before it is penetration: a
#: fraction of the smaller box's area. Boxes are upper bounds on what is painted
#: (a character's box takes in a swung arm), so a touch is not a finding.
SOLIDITY_TOLERANCE: float = 0.25
#: Seconds between the instants a shot is sampled at (the last frame is always one).
SOLIDITY_SAMPLE_S: float = 0.25


@dataclass(frozen=True)
class Overlap:
    """Two solids ``a`` and ``b`` whose boxes cover ``fraction`` of the smaller
    one at ``at``. ``inverted``: two slots of one stream whose paint order is
    the wrong way round, the farther ``a`` painted over the nearer ``b``."""

    a: str
    b: str
    at: float
    fraction: float
    inverted: bool = False


def _union_box(
    boxes: list[tuple[float, float, float, float]],
) -> tuple[float, float, float, float]:
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def _area(box: tuple[float, ...]) -> float:
    return (box[2] - box[0]) * (box[3] - box[1])


def _covered_fraction(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    """The share of the smaller box's area the other covers (0 when they miss).

    >>> _covered_fraction((0, 0, 10, 10), (5, 0, 15, 10))
    0.5
    >>> _covered_fraction((0, 0, 10, 10), (20, 0, 30, 10))
    0.0
    >>> _covered_fraction((0, 0, 10, 10), (2, 2, 4, 4))
    1.0
    """
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    smaller = min(_area(a), _area(b))
    return w * h / smaller if smaller > 0 else 0.0


def _is_solid(entity: Any) -> bool:
    overrides = entity.overrides or {}
    return (
        entity.kind not in NON_SOLID_KINDS
        and overrides.get(SOLID_OVERRIDE) is not False
    )


def _is_ordered(a: Any, b: Any) -> bool:
    """Either one is drawn after something (``stage.after``): an overlap is occlusion."""
    return any(e.stage is not None and e.stage.after is not None for e in (a, b))


def _is_slot(entity: Any) -> bool:
    """A slot entity a travel's lowering made (``overrides.stream``)."""
    return STREAM_OVERRIDE in (entity.overrides or {})


def _sample_times(duration: float) -> list[float]:
    n = int(duration / SOLIDITY_SAMPLE_S)
    times = [i * SOLIDITY_SAMPLE_S for i in range(n + 1)]
    if duration - times[-1] > SAME_INSTANT_S:
        times.append(duration)
    return times


def drawn_paths(doc: Any, ids: list[str]) -> dict[str, list[str]]:
    """Per entity id, the paths of the nodes under it that draw something: what
    its box is the union of (:func:`seen_boxes`)."""
    from an.stage.tree import walk_document

    return {
        eid: [
            path
            for path, node in walk_document(doc)
            if node.visual is not None and (path == eid or path.startswith(f"{eid}/"))
        ]
        for eid in ids
    }


def seen_boxes(
    doc: Any, drawn: Mapping[str, list[str]], pose: Mapping
) -> dict[str, tuple[float, float, float, float]]:
    """Per entity of ``drawn`` (:func:`drawn_paths`) seen under ``pose``, the
    union of its visuals' boxes (:func:`an.stage.timeline.node_box`, through the
    pose and the camera). An entity unseen (alpha at most
    :data:`an.base.UNSEEN_ALPHA`: a slot between passes, a fade) or not drawn
    has no box: the ``solidity`` check's rule, shared by the checks that read
    its boxes."""
    from an.stage.timeline import entity_alpha, node_box

    boxes = {}
    for eid, paths in drawn.items():
        try:
            if entity_alpha(doc, pose, eid) <= UNSEEN_ALPHA:
                continue
        except KeyError:
            continue
        found = [b for p in paths if (b := node_box(doc, p, pose=pose)) is not None]
        if found:
            boxes[eid] = _union_box(found)
    return boxes


def paint_order(doc: Any) -> Callable[[str, Mapping], tuple[tuple[float, int], ...]]:
    """``painted_at(entity_id, pose)``: where an entity is painted under ``pose``,
    a key that sorts back to front: its place (:func:`an.stage.tree.paint_places`),
    with its own container's sort key read off its ``z_index`` channel where one
    writes it (an#634)."""
    from an.stage.tree import paint_places

    places = paint_places(doc.scene)

    def painted_at(eid: str, pose: Mapping) -> tuple[tuple[float, int], ...]:
        *outer, (z, i) = places.get(eid, ((0.0, 0),))
        return (*outer, (float(pose.get((eid, Z_INDEX_PROPERTY), z)), i))

    return painted_at


def solid_overlaps(
    doc: Any,
    entities: list[Any],
    *,
    duration: float,
    tolerance: float = SOLIDITY_TOLERANCE,
    depth_sorted: frozenset[str] = frozenset(),
) -> list[Overlap]:
    """Per unordered pair of solids among ``entities`` (AssetRefs), the first
    sampled instant their boxes overlap by more than ``tolerance``, with the
    worst overlap seen up to the end of the shot as ``fraction``. An entity
    unseen at an instant (alpha ≤ :data:`an.base.UNSEEN_ALPHA`) overlaps
    nothing then.

    ``depth_sorted``: entities the world paints by depth (its members and its
    streams' slots, an#632). Two of them overlapping is occlusion, unless they
    are two slots of one stream (one art, so the larger is the nearer) and the
    one painted later is the farther at that instant: a slot reused for a
    farther instance keeps its paint order, an ``inverted`` overlap.

    An entity's box is the union of its visuals' boxes (:func:`an.stage.timeline.node_box`,
    through the pose and the camera at that instant).
    """
    from an.stage.timeline import timeline_from_scene
    from an.timing.timeline import evaluate_timeline

    solids = [e for e in entities if _is_solid(e)]
    if len(solids) < 2:
        return []
    drawn = drawn_paths(doc, [e.id for e in solids])
    painted_at = paint_order(doc)
    timeline = timeline_from_scene(doc)
    first: dict[tuple[str, str], Overlap] = {}
    worst: dict[tuple[str, str], float] = {}
    for t in _sample_times(duration):
        pose = evaluate_timeline(timeline, t)
        boxes = seen_boxes(doc, drawn, pose)
        for i, a in enumerate(solids):
            for b in solids[i + 1 :]:
                if a.id not in boxes or b.id not in boxes or _is_ordered(a, b):
                    continue
                inverted = False
                if a.id in depth_sorted and b.id in depth_sorted:
                    one_art = _is_slot(a) and _is_slot(b) and a.ref == b.ref
                    if not one_art:
                        continue  # the world painted them by depth
                    front, back = (
                        (a, b)
                        if painted_at(a.id, pose) > painted_at(b.id, pose)
                        else (b, a)
                    )
                    if _area(boxes[front.id]) >= _area(boxes[back.id]):
                        continue  # the nearer one in front: occlusion
                    a, b, inverted = front, back, True
                frac = _covered_fraction(boxes[a.id], boxes[b.id])
                key = (a.id, b.id)
                if frac > tolerance:
                    worst[key] = max(worst.get(key, 0.0), frac)
                    first.setdefault(key, Overlap(a.id, b.id, t, frac, inverted))
    return [
        Overlap(o.a, o.b, o.at, worst[(o.a, o.b)], o.inverted) for o in first.values()
    ]


def solid_candidates(ctx: Any) -> tuple[list[Any], frozenset[str]]:
    """``(entities, depth_sorted)`` of ``ctx.shot`` for the checks that compare
    solids: its entities less the drawings laid over the scene (a prop whose
    descriptor is a :data:`DRAWING_DESCRIPTOR_KINDS`), and the ids the world
    paints by depth (its members and its streams' slots, an#632)."""
    props = (ctx.stores or {}).get("props")

    def is_drawing(entity: Any) -> bool:
        if entity.kind != "prop" or props is None:
            return False
        try:
            return (props[entity.ref] or {}).get("kind") in DRAWING_DESCRIPTOR_KINDS
        except Exception:  # noqa: BLE001 - a prop the store cannot read is reported elsewhere
            return False

    entities = [e for e in ctx.shot.entities if not is_drawing(e)]
    world = ctx.scene.world
    depth_sorted = frozenset(
        {e.id for e in entities if _is_slot(e)}
        | ({m.id for m in world.members} if world is not None else set())
    )
    return entities, depth_sorted


def check_solidity(ctx: Any) -> None:
    """The core's ``solidity`` check (an#509) over the compiled shot."""
    doc = compiled_shot(ctx)
    if doc is None:
        return
    entities, depth_sorted = solid_candidates(ctx)
    for o in solid_overlaps(
        doc, entities, duration=float(ctx.shot.duration), depth_sorted=depth_sorted
    ):
        if o.inverted:
            ctx.report.add(
                "warning",
                f"{ctx.path}/entities",
                f"{o.a!r} is painted over {o.b!r} from {o.at:.2f} s though it is the "
                f"farther of the two, covering up to {o.fraction:.0%} of the smaller: "
                "the stream's slots are painted out of depth order (an#634: a slot "
                "reused for a farther instance drops behind the nearer ones).",
            )
            continue
        ctx.report.add(
            "warning",
            f"{ctx.path}/entities",
            f"{o.a!r} and {o.b!r} overlap from {o.at:.2f} s, covering up to "
            f"{o.fraction:.0%} of the smaller: two solids drawn through each other. "
            f"Keep them apart, say which is in front with `stage.after`, or mark one "
            f"`overrides: {{{SOLID_OVERRIDE}: false}}` if it is not a solid.",
        )


SOLIDITY = Constraint(
    "solidity",
    check_solidity,
    description="two solids are not drawn through each other unless one is placed after (an#509)",
)


# -----------------------------------------------------------------------------
# draw order (an#510): the same two things are painted in the same order
# -----------------------------------------------------------------------------


@dataclass(frozen=True)
class OrderFlip:
    """``front`` was painted over ``back`` in shot ``before`` and under it in shot ``after``."""

    back: str
    front: str
    before: int
    after: int


def painted_order(doc: Any, ids: Any) -> list[str]:
    """The entities among ``ids`` in the order the compiled scene paints them
    (back to front) as the shot opens (:func:`an.stage.tree.paint_places`).

    >>> from an.stage.serialize import CutoutSceneJSON, NodeJSON, TimelineJSON
    >>> doc = CutoutSceneJSON(
    ...     scene=NodeJSON(name="root", children=[NodeJSON(name="b"), NodeJSON(name="a", z_index=-1.0)]),
    ...     timeline=TimelineJSON(duration=1.0),
    ... )
    >>> painted_order(doc, {"a", "b"})
    ['a', 'b']
    """
    from an.stage.tree import paint_places

    places = paint_places(doc.scene)
    return sorted((n for n in places if n in ids), key=places.__getitem__)


def order_flips(
    orders: list[list[str]], afters: list[Mapping[str, str | None]]
) -> list[OrderFlip]:
    """Pairs whose painted order differs from the last shot that had both.

    ``orders[i]`` is shot ``i``'s painted order, back to front; ``afters[i]`` maps
    its entities to their ``stage.after``. A flip is not reported when either
    entity's ``after`` changed between the two shots: the author said so.

    >>> order_flips([["a", "b"], ["b", "a"]], [{}, {}])
    [OrderFlip(back='a', front='b', before=0, after=1)]
    >>> order_flips([["a", "b"], ["b", "a"]], [{}, {"a": "b"}])
    []
    """
    out: list[OrderFlip] = []
    seen: dict[frozenset[str], tuple[int, str]] = {}  # pair -> (shot, the back one)
    for i, order in enumerate(orders):
        for pos, front in enumerate(order):
            for back in order[:pos]:
                pair = frozenset((back, front))
                if pair in seen:
                    j, was_back = seen[pair]
                    changed = any(afters[j].get(e) != afters[i].get(e) for e in pair)
                    if was_back != back and not changed:
                        out.append(OrderFlip(was_back, back, j, i))
                seen[pair] = (i, back)
    return out


def check_draw_order(ctx: Any) -> None:
    """The core's ``draw_order`` check (an#510): painted order across the shots."""
    orders: list[list[str]] = []
    afters: list[dict[str, str | None]] = []
    world_ids = {m.id for m in ctx.scene.world.members} if ctx.scene.world else set()
    shots = ctx.shots
    for i, shot in enumerate(shots):
        ctx.shot, ctx.index = shot, i
        doc = compiled_shot(ctx)
        ctx.shot = ctx.index = None
        # a world derives its members' and its streams' order from depth (ADR
        # 0009), so it may flip (an#632)
        ids = {
            e.id
            for e in shot.entities
            if e.kind not in NON_SOLID_KINDS and not _is_slot(e)
        } - world_ids
        orders.append(painted_order(doc, ids) if doc is not None else [])
        afters.append({e.id: e.stage.after if e.stage else None for e in shot.entities})
    for f in order_flips(orders, afters):
        ctx.report.add(
            "warning",
            f"timeline/{f.after}/entities",
            f"{f.front!r} is painted over {f.back!r} in shot {shots[f.before].id!r} "
            f"(timeline/{f.before}) and under it in shot {shots[f.after].id!r}: the order "
            f"flips with nothing saying so. Say which is in front with `stage.after` in the "
            f"shot that changes, or keep one order.",
        )


DRAW_ORDER = Constraint(
    "draw_order",
    check_draw_order,
    stage="finish",
    description="two entities are painted in the same order in every shot unless `after` changes (an#510)",
)


# -----------------------------------------------------------------------------
# jump_cut (catalogue C4): the 30-degree rule over viewpoints
# -----------------------------------------------------------------------------

#: Two views of one subject that differ by less than this in look direction are
#: close enough to be a jump cut when the size does not change either (degrees).
JUMP_CUT_ANGLE_DEG: float = 30.0
# ... and by less than JUMP_CUT_SIZE_RATIO in the subject's apparent size: defined
# with the shot sizes in an.ir.schema, whose framing keeps it (an#769).


def _centroid(points: list[tuple[float, float, float]]) -> tuple[float, float, float]:
    n = len(points)
    return tuple(sum(p[i] for p in points) / n for i in range(3))  # type: ignore[return-value]


def jump_cut_between(
    a: Any, b: Any, subject: list[tuple[float, float, float]]
) -> tuple[float, float] | None:
    """``(angle in degrees, size ratio)`` between two :class:`an.ir.world.Projection`
    views of ``subject`` (world points), when it is a jump cut: both under the
    limits. ``None`` otherwise, and when the subject is not in front of both.

    >>> from an.ir.world import Projection
    >>> def eye(x, z=0.0):
    ...     return Projection(at=(x, 0.0, z), forward=(0.0, 0.0, 1.0), right=(1.0, 0.0, 0.0), down=(0.0, 1.0, 0.0), focal=1000.0)
    >>> jump_cut_between(eye(0.0), eye(0.0, z=1.0), [(0.0, 0.0, 10.0)])
    (0.0, 1.1111111111111112)
    >>> jump_cut_between(eye(0.0), eye(0.0, z=6.0), [(0.0, 0.0, 10.0)]) is None   # 2.5x closer
    True
    """
    import math

    c = _centroid(subject)
    # A size frames a band of the subject, so each view is measured where it is
    # aimed (the band's centre), not at the footing: with a pitched camera the two
    # move differently from size to size (an#853).
    va, vb = a.view(a.aim or c), b.view(b.aim or c)
    if va[2] <= 0 or vb[2] <= 0:
        return None
    dot = sum(x * y for x, y in zip(a.forward, b.forward))
    angle = math.degrees(math.acos(max(-1.0, min(1.0, dot))))
    sa, sb = a.focal / va[2], b.focal / vb[2]
    ratio = max(sa, sb) / min(sa, sb)
    return (
        (angle, ratio)
        if angle < JUMP_CUT_ANGLE_DEG and ratio < JUMP_CUT_SIZE_RATIO
        else None
    )


def check_jump_cut(ctx: Any) -> None:
    """The core's ``jump_cut`` check: consecutive shots framing the same subject."""
    world = ctx.scene.world
    if world is None:
        return
    from an.ir.world import resolve_viewpoint, viewpoint_of
    from an.stage.world import member_extents, member_shot_sizes

    res = ctx.scene.meta.resolution
    width, height = int(res.width), int(res.height)
    extents = ctx.cached(
        "constraints.extents",
        lambda: member_extents(
            world, ctx.stores, width=width, height=height, problems={}
        ),
    )
    bands = ctx.cached(
        "constraints.bands",
        lambda: member_shot_sizes(world, ctx.stores, extents=extents),
    )
    at = {m.id: m.at for m in world.members if m.at is not None}
    views: list[tuple[frozenset[str], Any] | None] = []
    for shot in ctx.scene.timeline:
        try:
            vp = viewpoint_of(world, shot.viewpoint)
            if vp is None or vp.subject is None:
                views.append(None)
                continue
            subject = frozenset(
                [vp.subject] if isinstance(vp.subject, str) else vp.subject
            )
            if not subject <= at.keys():
                views.append(None)
                continue
            views.append(
                (
                    subject,
                    resolve_viewpoint(
                        world,
                        vp,
                        extents=extents,
                        width=width,
                        height=height,
                        bands=bands,
                    ),  # fmt: skip
                )
            )
        except Exception:  # noqa: BLE001 - an unresolvable viewpoint is reported by the world check
            views.append(None)
    for i in range(1, len(views)):
        before, after = views[i - 1], views[i]
        if before is None or after is None or before[0] != after[0]:
            continue
        hit = jump_cut_between(before[1], after[1], [at[m] for m in sorted(after[0])])
        if hit is None:
            continue
        angle, ratio = hit
        prev, shot = ctx.scene.timeline[i - 1], ctx.scene.timeline[i]
        ctx.report.add(
            "warning",
            f"timeline/{i}/viewpoint",
            f"shots {prev.id!r} and {shot.id!r} frame {', '.join(sorted(after[0]))} from nearly the "
            f"same view ({angle:.0f}° apart, size x{ratio:.2f}): a jump cut. Move the camera "
            f"at least {JUMP_CUT_ANGLE_DEG:.0f}° or change the size by x{JUMP_CUT_SIZE_RATIO:g} or more.",
        )


JUMP_CUT = Constraint(
    "jump_cut",
    check_jump_cut,
    stage="finish",
    description="consecutive shots of one subject differ by 30 degrees or a shot size",
)


# -----------------------------------------------------------------------------
# object_permanence (catalogue C1): presence across shots, uniqueness in a shot
# -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Vanishing:
    """``entity`` is in shot ``before`` and again in shot ``after`` (timeline
    indices) but in none of the shots between."""

    entity: str
    before: int
    after: int


def vanishings(
    presence: list[frozenset[str]],
    time_jumps: list[bool],
    entrances: list[frozenset[str]] | None = None,
) -> list[Vanishing]:
    """The entities that vanish and return with nothing to explain it.

    ``presence[i]`` is the ids drawn in shot ``i``; ``time_jumps[i]`` says the
    transition into shot ``i`` passes time; ``entrances[i]`` is the ids shot ``i``
    opens by acting on. A return after absent shots is explained by a time jump
    into any shot from the first absent one to the returning one, or by an entrance.

    >>> shots = [frozenset({"a"}), frozenset(), frozenset({"a"})]
    >>> vanishings(shots, [False] * 3)
    [Vanishing(entity='a', before=0, after=2)]
    >>> vanishings(shots, [False, False, True])
    []
    >>> vanishings(shots, [False] * 3, [frozenset(), frozenset(), frozenset({"a"})])
    []
    >>> vanishings([frozenset({"a"}), frozenset({"a"})], [False] * 2)
    []
    """
    entrances = entrances or [frozenset()] * len(presence)
    out: list[Vanishing] = []
    last: dict[str, int] = {}
    for i, here in enumerate(presence):
        for entity in sorted(here):
            j = last.get(entity)
            if (
                j is not None
                and j < i - 1
                and not any(time_jumps[j + 1 : i + 1])
                and entity not in entrances[i]
            ):
                out.append(Vanishing(entity, j, i))
            last[entity] = i
    return out


def check_object_permanence(ctx: Any) -> None:
    """The core's ``object_permanence`` check: presence across shots, uniqueness in one."""
    from an.ir.validate import _opened

    shots = ctx.shots
    fps = ctx.scene.meta.fps
    presence: list[frozenset[str]] = []
    entrances: list[frozenset[str]] = []
    for i, shot in enumerate(shots):
        ids = [e.id for e in shot.entities if e.kind not in NON_SOLID_KINDS]
        for entity_id in sorted({x for x in ids if ids.count(x) > 1}):
            ctx.report.add(
                "error",
                f"timeline/{i}/entities",
                f"{entity_id!r} is drawn {ids.count(entity_id)} times in shot {shot.id!r}: "
                "one entity is one thing on screen. Give the second its own id.",
            )
        presence.append(frozenset(ids))
        entrances.append(frozenset(x for x in ids if _opened(shot, x, fps=fps)))
    jumps = [bool(s.transition and s.transition.time_jump) for s in shots]
    for v in vanishings(presence, jumps, entrances):
        ctx.report.add(
            "warning",
            f"timeline/{v.after}/entities",
            f"{v.entity!r} is in shot {shots[v.before].id!r}, absent from the shots "
            f"between and back in shot {shots[v.after].id!r} with no exit or entrance: "
            "it vanishes and reappears. Show it, open the shot with an action on it "
            "(an entrance), or set `transition.time_jump` on the cut that skips time.",
        )


OBJECT_PERMANENCE = Constraint(
    "object_permanence",
    check_object_permanence,
    stage="finish",
    description="an entity does not vanish and return across shots, nor appear twice in one (catalogue C1)",
)


# -----------------------------------------------------------------------------
# held_item (catalogue A4): a held item goes where its carrier goes
# -----------------------------------------------------------------------------

#: How far (scene px) an item may sit from its offset to the carrier and still be held.
WELD_TOLERANCE_PX: float = 4.0


@dataclass(frozen=True)
class WeldDrift:
    """The item of weld ``index`` is ``distance`` px from where it is held, at ``at`` s."""

    index: int
    at: float
    distance: float


def weld_drifts(
    samples: list[tuple[float, tuple[float, float], tuple[float, float]]],
    *,
    index: int = 0,
    offset: tuple[float, float] | None = None,
    tolerance: float = WELD_TOLERANCE_PX,
) -> list[WeldDrift]:
    """The first instant of ``samples`` ``(t, carrier centre, item centre)`` at which
    the item is more than ``tolerance`` from its ``offset`` to the carrier (the
    first sample's offset when ``offset`` is ``None``), as one drift: the worst
    distance seen from then on.

    >>> held = [(0.0, (0, 0), (10, 0)), (1.0, (50, 0), (60, 0))]
    >>> weld_drifts(held)
    []
    >>> weld_drifts([*held, (2.0, (90, 0), (60, 0))])
    [WeldDrift(index=0, at=2.0, distance=40.0)]
    >>> weld_drifts(held, offset=(0, 0))[0].distance
    10.0
    """
    if not samples:
        return []
    if offset is None:
        _, c0, i0 = samples[0]
        offset = (i0[0] - c0[0], i0[1] - c0[1])
    first, worst = None, 0.0
    for t, c, i in samples:
        d = math.hypot(i[0] - c[0] - offset[0], i[1] - c[1] - offset[1])
        if d > tolerance:
            first = first or t
            worst = max(worst, d)
    return [] if first is None else [WeldDrift(index, first, worst)]


def _centre(box: tuple[float, float, float, float]) -> tuple[float, float]:
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def check_held_item(ctx: Any) -> None:
    """The core's ``held_item`` check: each ``Shot.welds`` entry holds through its span."""
    shot = ctx.shot
    welds = shot.welds
    if not welds:
        return
    ids = {e.id for e in shot.entities}
    doc = compiled_shot(ctx)
    from an.stage.timeline import node_box, timeline_from_scene
    from an.stage.tree import walk_document
    from an.timing.timeline import evaluate_timeline

    paths = [path for path, node in walk_document(doc)] if doc is not None else []
    timeline = timeline_from_scene(doc) if doc is not None else None

    def visuals(root: str) -> list[str]:
        return [
            p
            for p, node in walk_document(doc)
            if node.visual is not None and (p == root or p.startswith(f"{root}/"))
        ]

    for k, w in enumerate(welds):
        where = f"{ctx.path}/welds/{k}"
        until = float(shot.duration) if w.until is None else float(w.until)
        if w.item not in ids:
            ctx.report.add(
                "error",
                where,
                f"the held item {w.item!r} is not an entity of shot {shot.id!r}.",
            )
            continue
        if w.by.split("/")[0] not in ids:
            ctx.report.add(
                "error",
                where,
                f"{w.item!r} is held by {w.by!r}, which is not in shot {shot.id!r}.",
            )
            continue
        if until <= w.start:
            ctx.report.add(
                "error",
                where,
                f"{w.item!r} is released ({until:g} s) before it is picked up ({w.start:g} s).",
            )
            continue
        if doc is None or w.by not in paths:
            continue  # the shot did not compile, or the carrier is a node it does not draw
        carrier, item = visuals(w.by), visuals(w.item)
        samples = []
        for t in (
            x for x in _sample_times(float(shot.duration)) if w.start <= x <= until
        ):
            pose = evaluate_timeline(timeline, t)
            cb = [b for p in carrier if (b := node_box(doc, p, pose=pose))]
            ib = [b for p in item if (b := node_box(doc, p, pose=pose))]
            if cb and ib:
                samples.append((t, _centre(_union_box(cb)), _centre(_union_box(ib))))
        for d in weld_drifts(
            samples, index=k, offset=tuple(w.offset) if w.offset else None
        ):
            ctx.report.add(
                "warning",
                where,
                f"{w.item!r} is not held by {w.by!r} from {d.at:.2f} s: it is up to "
                f"{d.distance:.0f} px from where it is held. Move them together, "
                f"or end the weld (`until`) when the item is released.",
            )


HELD_ITEM = Constraint(
    "held_item",
    check_held_item,
    description="an item declared held stays at its offset from its carrier between pick-up and release (catalogue A4)",
)


# -----------------------------------------------------------------------------
# rigidity (catalogue A5): shape and volume under scale
# -----------------------------------------------------------------------------

#: The ``AssetRef.overrides`` keys that declare what a scale may not change.
RIGID_OVERRIDE: str = "rigid"
VOLUME_OVERRIDE: str = "preserve_volume"
#: How far (as a fraction) the aspect ``|sx / sy|`` may leave its starting value.
RIGID_TOLERANCE: float = 0.02
#: How far (as a fraction) the area ``|sx * sy|`` may leave its starting value:
#: the ``squash_stretch`` preset keeps it within about 4%.
VOLUME_TOLERANCE: float = 0.1


@dataclass(frozen=True)
class ShapeDrift:
    """The ``quantity`` (``aspect`` or ``volume``) of ``entity`` is ``ratio`` times its start at ``at`` s."""

    entity: str
    quantity: str
    at: float
    ratio: float


def shape_drifts(
    entity: str,
    samples: list[tuple[float, float, float]],
    *,
    quantity: str,
    tolerance: float | None = None,
) -> list[ShapeDrift]:
    """The first of ``samples`` ``(t, scale_x, scale_y)`` whose ``quantity`` has left
    its starting value by more than ``tolerance`` (a fraction), as one drift
    carrying the worst ratio seen from then on.

    >>> squash = [(0.0, 1.0, 1.0), (0.5, 1.2, 0.8), (1.0, 1.0, 1.0)]
    >>> shape_drifts("ball", squash, quantity="volume")
    []
    >>> [round(d.ratio, 3) for d in shape_drifts("ball", squash, quantity="aspect")]
    [1.5]
    >>> shape_drifts("ball", [(0.0, 1.0, 1.0), (1.0, 1.5, 1.0)], quantity="volume")[0].ratio
    1.5
    """
    if tolerance is None:
        tolerance = RIGID_TOLERANCE if quantity == "aspect" else VOLUME_TOLERANCE

    def measure(sx: float, sy: float) -> float:
        return abs(sx / sy) if quantity == "aspect" else abs(sx * sy)

    if not samples or any(s[2] == 0 for s in samples) or measure(*samples[0][1:]) == 0:
        return []
    start = measure(*samples[0][1:])
    first, worst = None, 1.0
    for t, sx, sy in samples:
        ratio = measure(sx, sy) / start
        if abs(ratio - 1.0) > tolerance:
            first = t if first is None else first
            if abs(ratio - 1.0) > abs(worst - 1.0):
                worst = ratio
    return [] if first is None else [ShapeDrift(entity, quantity, first, worst)]


def check_rigidity(ctx: Any) -> None:
    """The core's ``rigidity`` check over the entities that declare a shape to keep."""
    declared = [
        (e, q)
        for e in ctx.shot.entities
        for key, q in ((RIGID_OVERRIDE, "aspect"), (VOLUME_OVERRIDE, "volume"))
        if (e.overrides or {}).get(key) is True
    ]
    if not declared:
        return
    doc = compiled_shot(ctx)
    if doc is None:
        return
    from an.stage.timeline import (
        _node_chain,
        _pose_for,
        evaluate_timeline,
        timeline_from_scene,
        transform_of,
    )

    timeline = timeline_from_scene(doc)
    height = ctx.scene.meta.resolution.height
    times = _sample_times(float(ctx.shot.duration))
    poses = [evaluate_timeline(timeline, t) for t in times]
    for entity, quantity in declared:
        try:
            node, path = _node_chain(doc.scene, entity.id)[-1]
        except Exception:  # noqa: BLE001 - not drawn on the stage (a voice)
            continue
        samples = []
        for t, pose in zip(times, poses):
            tr = transform_of(node, _pose_for(pose, path), frame_height=height)
            samples.append((t, tr.scale_x, tr.scale_y))
        for d in shape_drifts(entity.id, samples, quantity=quantity):
            key = RIGID_OVERRIDE if quantity == "aspect" else VOLUME_OVERRIDE
            what = "its proportions" if quantity == "aspect" else "its volume"
            ctx.report.add(
                "warning",
                f"{ctx.path}/entities",
                f"{d.entity!r} declares {key} but {what} change from {d.at:.2f} s "
                f"(x{d.ratio:.2f} of the start): scale `scale_x` and `scale_y` "
                "together (for volume, one up by what the other loses), or drop "
                "the declaration if it is meant to deform.",
            )


RIGIDITY = Constraint(
    "rigidity",
    check_rigidity,
    description="an entity declared rigid keeps its proportions, one declared volume-preserving keeps its area (catalogue A5)",
)


# -----------------------------------------------------------------------------
# motion_style (catalogue B2, B5): smoothness and anticipation as style targets
# -----------------------------------------------------------------------------

#: The key of a style pack under which its motion targets are declared (the pack
#: allows extra keys): ``motion: {smoothness: {max: 9.5}, anticipation: {frames: [2, 8], min_move: 40}}``.
MOTION_KEY: str = "motion"
#: A move shorter than this many frames, or travelling less than this (in the
#: channel's units), has no shape worth measuring.
MIN_MOVE_FRAMES: int = 4
MIN_MOVE_AMPLITUDE: float = 1e-3
#: A counter-move is anticipation when it is at most this fraction of the move it prepares.
ANTICIPATION_MAX_FRACTION: float = 0.5


def move_jerk(values: list[float], dt: float) -> float | None:
    """The log dimensionless jerk ``ln(T^5 / A^2 * integral |jerk|^2 dt)`` of a move
    sampled every ``dt`` s: lower is smoother. A minimum-jerk move scores about ``ln 720``
    (6.6) whatever its size and duration; corners score far higher. ``None`` for a
    move too short or too small to measure.

    >>> import math
    >>> s = [10 * u**3 - 15 * u**4 + 6 * u**5 for u in (i / 60 for i in range(61))]
    >>> 6.0 < move_jerk(s, 1 / 30) < 7.0
    True
    >>> linear = [i / 60 for i in range(61)]
    >>> move_jerk(linear, 1 / 30) > 9
    True
    """
    import math

    n = len(values)
    amplitude = max(values) - min(values) if values else 0.0
    if n < MIN_MOVE_FRAMES or amplitude < MIN_MOVE_AMPLITUDE:
        return None
    # a move starts and ends at rest, so the corner a linear ramp makes there counts
    v = [values[0]] * 3 + list(values) + [values[-1]] * 3
    jerk = [
        (v[i + 3] - 3 * v[i + 2] + 3 * v[i + 1] - v[i]) / dt**3
        for i in range(len(v) - 3)
    ]
    duration = (n - 1) * dt
    integral = sum(j * j for j in jerk) * dt
    if integral <= 0:
        return None
    return math.log(duration**5 / amplitude**2 * integral)


@dataclass(frozen=True)
class Move:
    """One clip's change of one channel: from ``start`` to ``end`` s, by ``delta``."""

    key: tuple[str, str]
    start: float
    end: float
    delta: float


def unanticipated(
    moves: list[Move],
    *,
    min_move: float,
    frames: tuple[float, float],
    fps: float,
) -> list[Move]:
    """The moves of at least ``min_move`` with no anticipation: a move of the same
    channel, the other way, at most half as far, lasting ``frames`` frames, that
    ends at the big move's start (to within a frame).

    >>> big = Move(("a", "x"), 1.0, 2.0, 100.0)
    >>> wind = Move(("a", "x"), 0.8, 1.0, -20.0)
    >>> unanticipated([wind, big], min_move=50.0, frames=(3, 10), fps=24.0)
    []
    >>> unanticipated([big], min_move=50.0, frames=(3, 10), fps=24.0) == [big]
    True
    """
    out = []
    for m in moves:
        if abs(m.delta) < min_move:
            continue
        ok = any(
            p.key == m.key
            and p is not m
            and abs(p.end - m.start) <= 1.0 / fps
            and p.delta * m.delta < 0
            and abs(p.delta) <= ANTICIPATION_MAX_FRACTION * abs(m.delta)
            and frames[0] <= (p.end - p.start) * fps <= frames[1]
            for p in moves
        )
        if not ok:
            out.append(m)
    return out


def _motion_targets(ctx: Any) -> dict[str, Any]:
    """The ``motion`` block of the style pack the scene names (``{}`` when none)."""
    name = ctx.scene.meta.style_pack
    styles = (ctx.stores or {}).get("styles")
    if not name or styles is None:
        return {}
    try:
        pack = styles[name]
    except Exception:  # noqa: BLE001 - a missing pack is reported by the style check
        return {}
    block = (
        pack.get(MOTION_KEY)
        if isinstance(pack, Mapping)
        else getattr(pack, MOTION_KEY, None)
    )
    return dict(block) if isinstance(block, Mapping) else {}


def _moves(timeline: Any, fps: float) -> list[tuple[Move, list[float]]]:
    """Every clip's numeric, non-stepped channel as a :class:`Move` with its samples."""
    out = []
    dt = 1.0 / fps
    for track in timeline.tracks:
        for placed in track.clips:
            length = placed.end_time - placed.start_time
            for ch in _numeric_channels(placed.clip):
                if any(k.easing == STEP_EASING for k in ch.keyframes):
                    continue
                key = (ch.target, ch.property)
                n = int(round(length * fps))
                times = [placed.start_time + i * dt for i in range(n)] + [
                    placed.end_time
                ]
                values = [_value_of(placed, key, t) for t in times]
                if any(v is None for v in values):
                    continue
                out.append(
                    (
                        Move(
                            key,
                            placed.start_time,
                            placed.end_time,
                            values[-1] - values[0],
                        ),
                        values,
                    )
                )
    return out


def check_motion_style(ctx: Any) -> None:
    """The core's ``motion_style`` check: the shot's moves against the pack's targets."""
    targets = _motion_targets(ctx)
    if not targets:
        return
    doc = compiled_shot(ctx)
    if doc is None:
        return
    from an.stage.timeline import timeline_from_scene

    fps = _fps(ctx)
    measured = _moves(timeline_from_scene(doc), fps)
    smooth = targets.get("smoothness")
    if isinstance(smooth, Mapping) and "max" in smooth:
        for move, values in measured:
            jerk = move_jerk(values, 1.0 / fps)
            if jerk is not None and jerk > float(smooth["max"]):
                ctx.report.add(
                    "warning",
                    f"{ctx.path}/actions",
                    f"{move.key[0]}:{move.key[1]} moves from {move.start:.2f} s with "
                    f"jerk {jerk:.1f}, over the style's {float(smooth['max']):g}: it "
                    "has corners. Ease it (a slower in and out), or split it at a rest.",
                )
    anticipation = targets.get("anticipation")
    if isinstance(anticipation, Mapping) and "frames" in anticipation:
        lo, hi = anticipation["frames"]
        for m in unanticipated(
            [m for m, _ in measured],
            min_move=float(anticipation.get("min_move", 0.0)),
            frames=(float(lo), float(hi)),
            fps=fps,
        ):
            ctx.report.add(
                "warning",
                f"{ctx.path}/actions",
                f"{m.key[0]}:{m.key[1]} moves {m.delta:+g} from {m.start:.2f} s with no "
                f"anticipation: the style wants a counter-move of {lo:g} to {hi:g} frames "
                "ending where it starts.",
            )


MOTION_STYLE = Constraint(
    "motion_style",
    check_motion_style,
    description="moves are as smooth, and big moves as anticipated, as the style pack declares (catalogue B2, B5)",
)


# -----------------------------------------------------------------------------
# gravity (catalogue B4): hover and ballistic flight
# -----------------------------------------------------------------------------

#: The ``AssetRef.overrides`` key that declares a flight: ``{from: s, until: s}``.
AIRBORNE_OVERRIDE: str = "airborne"
#: The key of a style pack under which its gravity is declared: ``"none"``, or
#: ``{strength: px/s^2}`` (the direction is down the screen, +y).
GRAVITY_KEY: str = "gravity"
#: Frames a flying entity may stay level before it is hovering.
HOVER_FRAMES: int = 6
#: A vertical speed under this (px per frame) is level.
LEVEL_PX_PER_FRAME: float = 0.5
#: How far (as a fraction of the mean) the acceleration of a flight may vary.
BALLISTIC_TOLERANCE: float = 0.25
#: How far (as a fraction) the measured acceleration may differ from a declared ``strength``.
STRENGTH_TOLERANCE: float = 0.35


def airborne_faults(
    ys: list[float], dt: float, *, strength: float | None = None
) -> list[str]:
    """What is wrong with a flight sampled as ``ys`` (screen y, down is positive)
    every ``dt`` s: ``hover`` (level for more than :data:`HOVER_FRAMES`),
    ``straight`` (no downward acceleration: not a throw), ``not_parabolic``
    (the acceleration is not constant), ``strength`` (not the declared pull).

    >>> g = 1200.0
    >>> arc = [-300 * (i / 30) + 0.5 * g * (i / 30) ** 2 for i in range(20)]
    >>> airborne_faults(arc, 1 / 30)
    []
    >>> airborne_faults([i * 5.0 for i in range(20)], 1 / 30)
    ['straight']
    >>> airborne_faults([40.0] * 20, 1 / 30)
    ['hover']
    >>> airborne_faults(arc, 1 / 30, strength=300.0)
    ['strength']
    """
    if len(ys) < 4:
        return []
    faults = []
    speeds = [abs(b - a) for a, b in zip(ys, ys[1:])]
    run = longest = 0
    for s in speeds:
        run = run + 1 if s < LEVEL_PX_PER_FRAME else 0
        longest = max(longest, run)
    if longest > HOVER_FRAMES:
        return ["hover"]
    acc = [(ys[i + 2] - 2 * ys[i + 1] + ys[i]) / dt**2 for i in range(len(ys) - 2)]
    mean = sum(acc) / len(acc)
    if mean <= LEVEL_PX_PER_FRAME / dt**2 * 0.1:
        return ["straight"]
    if max(abs(a - mean) for a in acc) > BALLISTIC_TOLERANCE * mean:
        faults.append("not_parabolic")
    if strength is not None and abs(mean - strength) > STRENGTH_TOLERANCE * strength:
        faults.append("strength")
    return faults


_FAULT_TEXT: dict[str, str] = {
    "hover": "hangs in the air: it stays level for more than a few frames",
    "straight": "moves in a straight line: a throw falls in an arc",
    "not_parabolic": "does not fall at a steady rate: a flight is a parabola",
    "strength": "falls at a rate other than the style's gravity",
}


def gravity_of(ctx: Any) -> dict[str, Any] | None:
    """The style pack's gravity (``None`` when it declares none or says ``none``):
    what the ``gravity`` check holds a flight to, and what makes the ``skate``
    check judge an inferred stance (:mod:`an.verify.support`)."""
    name = ctx.scene.meta.style_pack
    styles = (ctx.stores or {}).get("styles")
    if not name or styles is None:
        return None
    try:
        pack = styles[name]
    except Exception:  # noqa: BLE001 - a missing pack is reported by the style check
        return None
    g = (
        pack.get(GRAVITY_KEY)
        if isinstance(pack, Mapping)
        else getattr(pack, GRAVITY_KEY, None)
    )
    return dict(g) if isinstance(g, Mapping) else None


def check_gravity(ctx: Any) -> None:
    """The core's ``gravity`` check over the entities that declare a flight."""
    flights = [
        (e, e.overrides[AIRBORNE_OVERRIDE])
        for e in ctx.shot.entities
        if isinstance((e.overrides or {}).get(AIRBORNE_OVERRIDE), Mapping)
    ]
    gravity = gravity_of(ctx) if flights else None
    if gravity is None:
        return
    doc = compiled_shot(ctx)
    if doc is None:
        return
    from an.stage.timeline import (
        _node_chain,
        _pose_for,
        evaluate_timeline,
        timeline_from_scene,
        transform_of,
    )

    fps = _fps(ctx)
    timeline = timeline_from_scene(doc)
    height = ctx.scene.meta.resolution.height
    strength = gravity.get("strength")
    for entity, span in flights:
        start = float(span.get("from", 0.0))
        until = float(span.get("until", ctx.shot.duration))
        try:
            node, path = _node_chain(doc.scene, entity.id)[-1]
        except Exception:  # noqa: BLE001 - not drawn on the stage (a voice)
            continue
        n = int((until - start) * fps)
        ys = [
            transform_of(
                node,
                _pose_for(evaluate_timeline(timeline, start + i / fps), path),
                frame_height=height,
            ).y
            for i in range(n + 1)
        ]
        for fault in airborne_faults(
            ys, 1.0 / fps, strength=float(strength) if strength else None
        ):
            ctx.report.add(
                "warning",
                f"{ctx.path}/entities",
                f"{entity.id!r} is airborne from {start:.2f} s to {until:.2f} s and "
                f"{_FAULT_TEXT[fault]}. Tween its y with a falling ease, or end the "
                f"flight (`{AIRBORNE_OVERRIDE}.until`) where it lands.",
            )


GRAVITY = Constraint(
    "gravity",
    check_gravity,
    description="an entity declared airborne follows a parabola and does not hover under a style that declares gravity (catalogue B4)",
)


# -----------------------------------------------------------------------------
# causality (catalogue B7): a sound does not precede, or lag far behind, its cause
# -----------------------------------------------------------------------------

#: The detectability window of audio-visual asynchrony, seconds, as sound minus
#: picture: a sound up to this far AHEAD of its visible cause goes unnoticed
#: (ITU-R BT.1359: +45 ms sound-ahead).
AV_AHEAD_S: float = 0.045
#: ... and up to this far BEHIND it (BT.1359: -125 ms sound-behind).
AV_BEHIND_S: float = 0.125
#: A sound ahead of its cause by more than this is an effect before its cause: an error.
CAUSE_TOLERANCE: float = 0.25


def av_offset_fault(sound_t: float, cause_t: float) -> str | None:
    """How a sound at ``sound_t`` sits against its visible cause at ``cause_t`` (seconds): ``None`` inside the window, else ``"early"`` (sound ahead, past the window), ``"late"`` (behind), or ``"before_cause"`` (ahead by more than :data:`CAUSE_TOLERANCE`).

    >>> av_offset_fault(1.0, 1.02), av_offset_fault(1.1, 1.0)
    (None, None)
    >>> av_offset_fault(1.0, 1.1), av_offset_fault(1.2, 1.0)
    ('early', 'late')
    >>> av_offset_fault(0.5, 1.0)
    'before_cause'
    """
    lead = cause_t - sound_t  # positive: the sound is ahead
    if lead > CAUSE_TOLERANCE:
        return "before_cause"
    if lead > AV_AHEAD_S:
        return "early"
    if -lead > AV_BEHIND_S:
        return "late"
    return None


def check_causality(ctx: Any) -> None:
    """The core's ``causality`` check: each shot cue that names a ``cause`` lands in its window."""
    from an.ir.schema import CueAnchor

    cues = [
        (j, c)
        for j, c in enumerate(ctx.shot.sounds)
        if c.cause is not None and not isinstance(c.at, CueAnchor)
    ]
    if not cues:
        return
    from an.stage import draws_on_stage

    doc = compiled_shot(ctx)
    if doc is None and draws_on_stage(ctx.shot):
        return  # a stage shot that did not compile: `not_compiled` says so
    from an.sound_anchors import SoundAnchorError, anchor_in_document

    for j, cue in cues:
        where = f"{ctx.path}/sounds/{j}"
        if doc is None and cue.cause.changes is None:
            continue  # a crossing or an event needs the picture
        try:
            cause_t = anchor_in_document(
                doc,
                cue.cause,
                shot_id=ctx.shot.id,
                fps=_fps(ctx),
                duration=ctx.shot.duration,
                where=where,
                shot=ctx.shot,
                mall=ctx.stores,
            )
        except SoundAnchorError as e:
            ctx.report.add("error", f"{where}/cause", str(e))
            continue
        cause_t += cue.cause.offset
        fault = av_offset_fault(float(cue.at), cause_t)
        if fault is None:
            continue
        delta = float(cue.at) - cause_t
        ctx.report.add(
            "error" if fault == "before_cause" else "warning",
            f"{where}/at",
            f"{cue.sound!r} at {float(cue.at):.2f} s is {abs(delta) * 1000:.0f} ms "
            f"{'ahead of' if delta < 0 else 'behind'} its cause ({cue.cause.describe()} "
            f"at {cause_t:.2f} s)"
            + (
                ": an effect cannot precede its cause. "
                if fault == "before_cause"
                else f": outside the {AV_AHEAD_S * 1000:.0f} ms ahead / "
                f"{AV_BEHIND_S * 1000:.0f} ms behind window viewers accept. "
            )
            + f"Move the cue to {cause_t:.2f} s, or anchor it to its cause: `at: "
            + (
                f"{{when: {cue.cause.when}, event: {cue.cause.event}}}`."
                if cue.cause.event is not None
                else _change_text(cue.cause)
                if cue.cause.changes is not None
                else "{when: ..., reaches: ...}`."
            ),
        )


CAUSALITY = Constraint(
    "causality",
    check_causality,
    description="a sound cue that names its visible cause is not ahead of it, and is within the audio-visual sync window (catalogue B7)",
)


def _change_text(anchor: Any) -> str:
    """A ``changes`` anchor as the YAML a cue's ``at`` would say (``to``
    quoted, so ``on`` stays a string when pasted back)."""
    import json

    to = f", to: {json.dumps(anchor.to)}" if anchor.to is not None else ""
    nth = f", nth: {anchor.nth}" if anchor.nth != 1 else ""
    return f"{{when: {anchor.when}, changes: {anchor.changes}{to}{nth}}}`."


def check_cue_event(ctx: Any) -> None:
    """The core's ``cue_event`` check: each shot cue timed by a hold event
    (``at: {when: musket, event: land}``) or by an authored change
    (``at: {when: book/body, changes: state, to: page_l}``, an#815) names one
    the shot has; it says when."""
    from an.ir.schema import CueAnchor

    cues = [
        (j, c)
        for j, c in enumerate(ctx.shot.sounds)
        if isinstance(c.at, CueAnchor)
        and (c.at.event is not None or c.at.changes is not None)
    ]
    if not cues:
        return
    # An authored change is read from the shot's actions: it needs the compiled
    # document only for its play extent (none, in a shot no stage draws: the
    # default extent). A stage shot that did not compile: `not_compiled` says so.
    from an.stage import draws_on_stage

    doc = compiled_shot(ctx)
    if doc is None and draws_on_stage(ctx.shot):
        return
    from an.sound_anchors import SoundAnchorError, anchor_in_document

    for j, cue in cues:
        where = f"{ctx.path}/sounds/{j}/at"
        if doc is None and cue.at.event is not None:
            continue  # a shot that did not compile: `not_compiled` says so
        try:
            t = anchor_in_document(
                doc,
                cue.at,
                shot_id=ctx.shot.id,
                fps=_fps(ctx),
                duration=ctx.shot.duration,
                where=where,
                shot=ctx.shot,
                mall=ctx.stores,
            )
        except SoundAnchorError as e:
            ctx.report.add("error", where, str(e))
            continue
        ctx.report.add(
            "info",
            where,
            f"{cue.sound!r} sounds at {t + cue.at.offset:.2f} s ({cue.at.describe()})",
        )


CUE_EVENT = Constraint(
    "cue_event",
    check_cue_event,
    description="a sound cue timed by a hold event (`at: {when: item, event: land}`) or an authored change (`at: {when: node, changes: state}`) names one the shot has",
)


def check_action_event(ctx: Any) -> None:
    """The core's ``action_event`` check: an action timed by a hold or topple
    event (``at: {when: nap, event: pin}``, an#814) names one the shot has, and
    does not feed back into it; it says when."""
    from an.action_anchors import EXTENSION_KEY, ActionAnchorError, has_action_anchors

    if not has_action_anchors(ctx.shot):
        return
    doc, error = compile_outcome(ctx)
    if isinstance(error, ActionAnchorError):
        ctx.report.add("error", f"{ctx.path}/actions", str(error))
        return
    extensions = getattr(getattr(doc, "meta", None), "extensions", None) or {}
    for entry in extensions.get(EXTENSION_KEY) or []:
        ctx.report.add(
            "info",
            f"{ctx.path}/{entry['at']}",
            f"happens at {entry['seconds']:.2f} s ({entry['anchor']})",
        )


ACTION_EVENT = Constraint(
    "action_event",
    check_action_event,
    description="an action timed by a hold or topple event (`at: {when: item, event: pin}`) names one the shot has and does not feed back into it",
)


# -----------------------------------------------------------------------------
# light (catalogue D1, an#519 rank 7): one light per scene; shading agrees
# -----------------------------------------------------------------------------

#: Where art says which side it is shaded on: ``metadata.shaded_side`` in its
#: store document, next to ``body_attachment`` (catalogue D1), or the entity's
#: own ``overrides.shaded_side``; and the sides it may name, as directions in
#: the art's own frame (x right, y down).
SHADED_SIDE_KEY: str = "shaded_side"
ART_METADATA_KEY: str = "metadata"
SHADED_SIDES: dict[str, tuple[float, float]] = {
    "left": (-1.0, 0.0),
    "right": (1.0, 0.0),
    "top": (0.0, -1.0),
    "bottom": (0.0, 1.0),
}
#: Unlit-by-design art: exempt.
FLAT_SHADING: str = "flat"
#: A side agrees when it lies in the quadrant facing away from the light: within
#: this angle of the direction away from it (an exact diagonal light agrees
#: with both sides beside it).
LIGHT_HALF_ANGLE_DEG: float = 45.0
#: The length (px of the art's frame) of the probe that finds where a side faces on screen.
_SIDE_PROBE: float = 10.0
#: The channels whose change turns a side on screen: a mirror or a turn of the
#: art or of anything above it (an#719). The camera's are not among them: the
#: light belongs to the set, so a side is read before the camera, and a roll
#: turns the set's shading and its light alike.
ORIENTATION_PROPERTIES: frozenset[str] = frozenset({"scale_x", "scale_y", "rotation"})
#: How closely the light check pins down when a side starts facing the light:
#: it bisects the pose (a function of time alone) down to this, finer than the
#: hundredth of a second its warning prints (an#719).
LIGHT_ONSET_TOLERANCE_S: float = 1e-3
#: A side probe shorter than this (px on the set) has no direction: the art is
#: squashed flat (a mirror tween passing through zero), and says nothing.
_FLAT_PROBE_PX: float = 1e-9


def shading_disagrees(
    side: tuple[float, float], light: tuple[float, float]
) -> tuple[str, ...]:
    """The sides the light implies, when art whose shaded side faces ``side``
    ON SCREEN does not face away from ``light`` (where the light comes from)
    within the quadrant centred on that direction; ``()`` when it agrees.

    >>> shading_disagrees((1.0, 0.0), (-1.0, -1.0)), shading_disagrees((-1.0, 0.0), (-1.0, -1.0))
    ((), ('bottom', 'right'))
    >>> shading_disagrees((-1.0, 0.0), (1.0, 0.0))
    ()
    """
    away = (-light[0], -light[1])
    norm = math.hypot(*away) * (math.hypot(*side) or 1.0)
    limit = math.cos(math.radians(LIGHT_HALF_ANGLE_DEG)) - 1e-9
    if (side[0] * away[0] + side[1] * away[1]) / norm >= limit:
        return ()
    return tuple(
        sorted(
            n
            for n, (x, y) in SHADED_SIDES.items()
            if (x * away[0] + y * away[1]) / math.hypot(*away) >= limit
        )
    )


def _shaded_side(entity: Any, stores: Any) -> Any:
    """What ``entity``'s art declares (``metadata.shaded_side`` in its store
    document), an override of the entity's own winning; ``None`` for nothing."""
    side = (entity.overrides or {}).get(SHADED_SIDE_KEY)
    if side is None:
        doc = ((stores or {}).get(entity.store) or {}).get(entity.ref)
        meta = doc.get(ART_METADATA_KEY) if isinstance(doc, Mapping) else None
        side = meta.get(SHADED_SIDE_KEY) if isinstance(meta, Mapping) else None
    return side


def check_light(ctx: Any) -> None:
    """The core's ``light`` check (catalogue D1): every drawn member whose art
    says which side it is shaded on agrees with the scene's one light, read
    where that side faces on the set (its own and every parent's mirror and
    rotation, before the camera) as the shot opens, at every key of its
    orientation and on every frame where it moves (an#719): one warning per
    member, saying when it starts facing the light. Declarations only; a shot the stage does not draw, or that does
    not compile, is not judged."""
    light = ctx.scene.meta.light
    if light is None:
        return
    declared = [
        (e, side)
        for e in ctx.shot.entities
        if (side := _shaded_side(e, ctx.stores)) is not None
    ]
    if not declared:
        return
    judged = []
    for e, side in declared:
        if side == FLAT_SHADING:
            continue
        if not isinstance(side, str) or side not in SHADED_SIDES:
            ctx.report.add(
                "warning",
                f"{ctx.path}/entities",
                f"{e.id!r} says its art is shaded on {side!r}; the sides are "
                f"{sorted(SHADED_SIDES)} or {FLAT_SHADING!r}",
            )
            continue
        judged.append((e, side))
    if not judged:
        return
    onsets = _light_onsets(ctx, judged, light.vector)
    if onsets is None:
        return
    for e, side in judged:
        if e.id not in onsets:
            continue
        t, implied = onsets[e.id]
        when = f" from {t:.2f} s" if t > SAME_INSTANT_S else ""
        ctx.report.add(
            "warning",
            f"{ctx.path}/entities",
            f"{e.id!r} is shaded on its {side}, which faces the light as it is "
            f"drawn{when} (light from {light.key or list(light.vector)}; it shades "
            f"the {' or '.join(implied)}): regenerate or flip the art, or say "
            "`shaded_side: flat` for art drawn without a light.",
        )


def _light_onsets(
    ctx: Any, judged: list[tuple[Any, str]], light: tuple[float, float]
) -> dict[str, tuple[float, tuple[str, ...]]] | None:
    """``{entity id: (when its shaded side first faces the light, the sides the
    light implies)}`` for the members that ever do, read on the compiled shot
    through every transform above the art but the camera; ``None`` when the
    shot does not compile.

    Sampled at :func:`_orientation_times`; the first sample facing the light is
    bisected back toward the last one that did not, to
    :data:`LIGHT_ONSET_TOLERANCE_S`, so the time is when the side turns, not
    when it was sampled."""
    doc = compiled_shot(ctx)
    if doc is None:
        return None
    from an.stage.timeline import _node_chain, timeline_from_scene
    from an.timing.timeline import cut_timeline, evaluate_timeline

    chains = {}
    for e, side in judged:
        try:
            chain = [p for _n, p in _node_chain(doc.scene, e.id)[1:]]
        except Exception:  # noqa: BLE001 - not drawn on the stage
            continue
        if chain:
            chains[e.id] = (chain, side)
    above = {p for chain, _side in chains.values() for p in chain}
    timeline = cut_timeline(
        timeline_from_scene(doc), where=lambda target, _prop: target in above
    )
    times = _orientation_times(
        timeline, above, duration=float(doc.timeline.duration), fps=_fps(ctx)
    )

    @lru_cache(maxsize=None)
    def pose_at(t: float) -> Any:  # one evaluation per instant, shared by the members
        return evaluate_timeline(timeline, t)

    def facing(eid: str, t: float) -> tuple[str, ...]:
        chain, side = chains[eid]
        on_set = _side_on_set(doc, pose_at(t), chain[-1], side=side)
        return () if on_set is None else shading_disagrees(on_set, light)

    out = {}
    for eid in chains:
        before = None
        for t in times:
            if implied := facing(eid, t):
                if before is not None:
                    t = _first_true(
                        lambda u: bool(facing(eid, u)),
                        before,
                        t,
                        tolerance=LIGHT_ONSET_TOLERANCE_S,
                    )
                out[eid] = (t, implied)
                break
            before = t
    return out


def _orientation_times(
    timeline: Any, paths: Any, *, duration: float, fps: float
) -> list[float]:
    """When to read the sides of the nodes at ``paths`` over ``[0, duration]``:
    the start, every key of an orientation channel
    (:data:`ORIENTATION_PROPERTIES`) of one of them
    (:func:`an.timing.timeline.key_times`), and, between two consecutive keys
    where one of those channels moves, every frame of the ``fps`` grid and the
    midpoint.

    Between two consecutive keys each such channel is inside one easing segment:
    it holds (a step, or two equal keys), and the sides cannot turn, or it moves,
    and a turn can come and go between the keys (0 to 4 pi ends where it began;
    an overshooting easing passes its end value). What the film shows of a move
    is its frames, so reading every frame sees every turn the film shows; the
    midpoint covers an interval no frame falls in. An interval moves when the
    orientation at its thirds is not its value at its start (a step's segment
    keeps the value it leaves)."""
    from an.timing.timeline import evaluate_timeline, key_times

    def orients(target: str, prop: str) -> bool:
        return target in paths and prop in ORIENTATION_PROPERTIES

    def orientation(t: float) -> dict:
        return {k: v for k, v in evaluate_timeline(timeline, t).items() if orients(*k)}

    keys = sorted(  # the shot's end too: a move may outlast it
        {
            0.0,
            float(duration),
            *(t for t in key_times(timeline, where=orients) if 0.0 <= t <= duration),
        }
    )
    times = set(keys)
    for a, b in zip(keys, keys[1:]):
        at_a = orientation(a)
        if all(orientation(a + (b - a) * i / 3.0) == at_a for i in (1, 2)):
            continue
        first, last = math.floor(a * fps) + 1, math.ceil(b * fps) - 1
        times.update(f / fps for f in range(first, last + 1) if a < f / fps < b)
        times.add((a + b) / 2.0)
    return sorted(times)


def _side_on_set(
    doc: Any, pose: Any, path: str, *, side: str
) -> tuple[float, float] | None:
    """Where ``side`` of the art at ``path`` faces on the set in ``pose``:
    every transform above it but the camera's (the light belongs to the set);
    ``None`` when the art is squashed flat (no direction)."""
    from an.stage.timeline import screen_position

    sx, sy = SHADED_SIDES[side]
    x0, y0 = screen_position(doc, path, pose=pose, camera=False)
    x1, y1 = screen_position(
        doc, path, pose=pose, point=(_SIDE_PROBE * sx, _SIDE_PROBE * sy), camera=False
    )
    if math.hypot(x1 - x0, y1 - y0) <= _FLAT_PROBE_PX:
        return None
    return (x1 - x0, y1 - y0)


def _first_true(
    holds: Callable[[float], bool], lo: float, hi: float, *, tolerance: float
) -> float:
    """The earliest time in ``(lo, hi]`` found to satisfy ``holds``, which fails
    at ``lo`` and holds at ``hi``, bisected until the two are within
    ``tolerance``: a crossing, to within ``tolerance`` after it.

    >>> round(_first_true(lambda t: t > 0.3, 0.0, 1.0, tolerance=1e-3), 2)
    0.3
    """
    while hi - lo > tolerance:
        mid = (lo + hi) / 2.0
        if holds(mid):
            hi = mid
        else:
            lo = mid
    return hi


LIGHT = Constraint(
    "light",
    check_light,
    description="every member's art is shaded on the side the scene's one light implies (catalogue D1)",
)


# -----------------------------------------------------------------------------
# lettering (an#819): art with lettering never reads backwards
# -----------------------------------------------------------------------------


def check_lettering(ctx: Any) -> None:
    """The core's ``lettering`` check (an#819): a member whose art declares
    ``metadata.lettering: true`` and is drawn mirrored on the set (its own or a
    parent's mirror: carried, placed, fallen, flipped by hand) reads backwards
    unless the ``mirror_states`` pass swapped that drawing to its mirror state:
    one warning per member, saying from when. The drawings judged are those a
    declared mirror state applies to (its lettered ones), or every drawing of
    art that declares none (a one-drawing sign included). A shot the stage
    does not draw, or that does not compile, is not judged."""
    from an.stage.mirror_states import (
        applicable_pairs,
        declares_lettering,
        drawing_states,
        mirror_channel_targets,
        mirror_states_of,
    )
    from an.stage.solve import _node_index, frame_times

    def store_doc(e):
        return ((ctx.stores or {}).get(e.store) or {}).get(e.ref) if e.store else None

    declared = [
        (e, doc) for e in ctx.shot.entities if declares_lettering(doc := store_doc(e))
    ]
    if not declared:
        return
    doc = compiled_shot(ctx)
    if doc is None:
        return
    times = frame_times(ctx.shot.duration, fps=doc.meta.fps, step_hz=doc.meta.step_hz)
    swapped = mirror_channel_targets(doc)
    nodes = _node_index(doc)
    for e, art in declared:
        try:
            states = mirror_states_of(art)
        except ValueError:
            continue  # malformed: the compile refused it, `not_compiled` says so

        def pairs(s):
            sets = nodes[s.path].visual.asset_sets or {}
            return applicable_pairs(states, sets.get(s.swap_set, ()))

        def lettered(s):
            if not states:
                return True
            sets = nodes[s.path].visual.asset_sets or {}
            return any(applicable_pairs(states, keys) for keys in sets.values())

        def reads(s):  # swapped by the pass to a mirror drawing
            return (s.path, s.swap_set) in swapped and s.key in pairs(s).values()

        backwards = next(
            (
                s
                for s in drawing_states(doc, e.id, times, swap_sets_only=False)
                if s.mirrored and lettered(s) and not reads(s)
            ),
            None,
        )
        if backwards is None:
            continue
        shown = (
            f"drawing {backwards.key!r}"
            if backwards.key
            else f"drawing {backwards.path!r}"
        )
        ctx.report.add(
            "warning",
            f"{ctx.path}/entities",
            f"{e.id!r} has lettering and is drawn mirrored from {backwards.t:.2f} s "
            f"showing {shown}, with no mirror state swapped in: it reads backwards. "
            "Give the art a drawing with the lettering flipped back, in the same swap "
            f"set, and declare it (`metadata.mirror_states: {{{backwards.key or '<key>'}: "
            "<its mirror key>}`), or keep the member from being mirrored.",
        )


LETTERING = Constraint(
    "lettering",
    check_lettering,
    description="art that declares lettering is never drawn mirrored without its mirror drawing (an#819)",
)


#: The core's constraints, in the order their checks run within a stage.
CONSTRAINTS: tuple[Constraint, ...] = (
    CONTINUITY,
    SOLIDITY,
    DRAW_ORDER,
    JUMP_CUT,
    OBJECT_PERMANENCE,
    HELD_ITEM,
    RIGIDITY,
    MOTION_STYLE,
    GRAVITY,
    CAUSALITY,
    CUE_EVENT,
    ACTION_EVENT,
    LIGHT,
    LETTERING,
)


#: Where ``not_compiled`` runs in ``finish``: last, after every check that
#: compiles a shot there too (the cut checks, the constraints' finish checks).
NOT_COMPILED_ORDER: float = 1000.0
#: The one line a shot that does not compile gets (an#551): always on, since
#: it reports on whichever compile-based checks ran (``only`` included).
NOT_COMPILED: SemanticCheck = SemanticCheck(
    "not_compiled",
    check_not_compiled,
    stage="finish",
    order=NOT_COMPILED_ORDER,
    description="a shot the compile-based checks could not compile says they did not run",
)


def _register(constraints: tuple[Constraint, ...] = CONSTRAINTS) -> None:
    """Register the core's constraint checks once (the core's other checks are
    registered the same way when ``an.ir.validate`` loads), and the
    ``not_compiled`` line that reports the shots they could not compile."""
    for constraint in constraints:
        if constraint.name not in check_names(owner=CORE_OWNER):
            register_check(constraint.semantic_check(), owner=CORE_OWNER)
    if NOT_COMPILED.name not in check_names(owner=CORE_OWNER):
        register_check(NOT_COMPILED, owner=CORE_OWNER)


_register()
