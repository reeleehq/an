"""The ``topple`` compile pass: rigid bodies falling over, one knocking the next (:mod:`an.ir.topple`).

Runs after the ``solve`` pass (order :data:`TOPPLE_ORDER`), on the document as
the solve and the hold layer left it, so a figurine falls with the sabre its
hand holds. For each ``topple`` action, in the order they start:

1. **The body** is the entity's drawn ink at the instant it starts (every
   drawn node under it, plus every item a part of it holds then, per the hold
   report), as points on the stage. Its centre of mass is the centroid of
   their convex hull; its moment of inertia comes from the hull
   (:func:`an.stage.rigid.inertia`).
2. **The pivot** is its lowest point on the side it falls ``toward``.
3. **The fall** is :func:`an.stage.rigid.pivot_fall` from ``push`` (or, when
   ``after`` names the topple that knocks it, from that body's speed where it
   first touches this one), until another point of it reaches the floor (then
   a small bounce, :data:`an.stage.rigid.DFLT_BOUNCE`) or ``point`` reaches
   ``until`` (it stays there: nothing is cheated, so a target off the circle
   ``point`` sweeps is a :class:`ToppleError` saying how far to move the body).
4. **The keys**: every frame from its start, the body's entity node and the
   items it holds are turned about the pivot by the fall's angle, written as a
   ``__topple__<entity>`` clip after the solve's (the last clip of a track
   wins its channels).

**A shove** (``slide:``, an#807; a knocked body only): before it tips, the knock slides
the body along its floor at ``shove`` times the knocker's speed along the floor where
they touched, slowing at ``slide`` x gravity (:func:`slide_distance`), so a body that
really stood a few px short of a target is brought to it by one friction number rather
than by moving the scene; the tip then starts from where it stopped (the report's
``slide_px``, a ``slide`` event at the contact). The slide is not stopped by what is
in its way: a prop or character standing on the same floor line that the body would
pass through is named in the report (``slides_into``) and warned about
(:func:`sweeps_into`). So is a slide that carries it off the prop or character it
stands on (``slides_off``): it does not drop.

**A rest** (``rests_on:``, an#807): the fall stops where a point of the body reaches
the top edge of another body that stays put (its ink where the topple starts), not the
floor behind it (:func:`support_height`), or where its underside meets one of that
body's upper corners (:func:`hull_bottom`); its ``land`` event then says ``on:`` the support.

The report, ``meta.extensions.topple``, lists each topple and its ``events``
(``topple``, ``hit``, ``land``, ``pin``, ``bounce``, ``rest``), which a sound
cue can be timed by (``at: {when: cam, event: land}``, :mod:`an.sound_anchors`).
"""

from __future__ import annotations

import math
import warnings
from collections.abc import Mapping, Sequence
from typing import Any

from an.stage.compile import CutoutCompileError, CutoutCompileWarning

__all__ = [
    "TOPPLE_EXTENSION",
    "TOPPLE_ORDER",
    "ToppleError",
    "hull_bottom",
    "slide_distance",
    "support_height",
    "sweeps_into",
    "topple_pass",
]

#: Where the pass runs: after ``solve`` (525), before the camera follows (550).
TOPPLE_ORDER: int = 535
#: The key of the report in the compiled document's ``meta.extensions``.
TOPPLE_EXTENSION: str = "topple"
#: The clip prefix of the keys a topple writes.
TOPPLE_CLIP_PREFIX: str = "__topple__"
#: A point within this many px of the lowest is on the floor with it.
FOOT_BAND_PX: float = 3.0
#: How far (px) ``point`` may pass from ``until`` and still be on it.
PIN_TOLERANCE_PX: float = 4.0
#: Steps per second when looking for the instant one body first touches another.
CONTACT_HZ: float = 480.0

Point = tuple[float, float]


class ToppleError(CutoutCompileError):
    """A topple that cannot happen as written: the message says why and what to change."""


def _rot_about(p: Point, c: Point, a: float) -> Point:
    s, co = math.sin(a), math.cos(a)
    dx, dy = p[0] - c[0], p[1] - c[1]
    return (c[0] + co * dx - s * dy, c[1] + s * dx + co * dy)


def _centroid(hull: Sequence[Point]) -> Point:
    """The area centroid of a convex polygon (its vertices' mean when degenerate)."""
    area = cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(hull, [*hull[1:], hull[0]]):
        cross = x0 * y1 - x1 * y0
        area += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    if abs(area) < 1e-9:
        n = max(1, len(hull))
        return (sum(p[0] for p in hull) / n, sum(p[1] for p in hull) / n)
    return (cx / (3.0 * area), cy / (3.0 * area))


def _inside(p: Point, hull: Sequence[Point]) -> bool:
    """Whether ``p`` is inside the convex polygon ``hull`` (either winding)."""
    sign = 0
    for a, b in zip(hull, [*hull[1:], hull[0]]):
        c = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
        if abs(c) < 1e-9:
            continue
        s = 1 if c > 0 else -1
        if sign == 0:
            sign = s
        elif s != sign:
            return False
    return True


def _touch(a: Sequence[Point], b: Sequence[Point]) -> Point | None:
    """A point where convex polygons ``a`` and ``b`` overlap (a vertex of one inside the other), else ``None``."""
    for p in a:
        if _inside(p, b):
            return p
    for p in b:
        if _inside(p, a):
            return p
    return None


def _overlap(a: Sequence[Point], b: Sequence[Point]) -> bool:
    """Whether convex polygons ``a`` and ``b`` share some area (touching is not
    sharing): no edge of either separates them."""
    for poly in (a, b):
        for (x0, y0), (x1, y1) in zip(poly, [*poly[1:], poly[0]]):
            nx, ny = y0 - y1, x1 - x0
            if math.hypot(nx, ny) < 1e-9:
                continue
            pa = [nx * x + ny * y for x, y in a]
            pb = [nx * x + ny * y for x, y in b]
            if max(pa) <= min(pb) + 1e-9 or max(pb) <= min(pa) + 1e-9:
                return False
    return True


def _beyond(poly: Sequence[Point], x0: float, side: float) -> list[Point]:
    """The part of convex ``poly`` past the vertical line ``x0``, toward ``side``."""
    out: list[Point] = []
    for (ax, ay), (bx, by) in zip(poly, [*poly[1:], poly[0]]):
        a, b = (ax - x0) * side, (bx - x0) * side
        if a > 0:
            out.append((ax, ay))
        if (a > 0) != (b > 0):
            t = a / (a - b)
            out.append((ax + t * (bx - ax), ay + t * (by - ay)))
    return out


def sweeps_into(
    hull: Sequence[Point], dx: float, other: Sequence[Point], *, slack: float = 1.0
) -> bool:
    """Whether convex ``hull``, slid ``dx`` px along the floor, runs into ``other``.

    A body already overlapping ``other`` before it moves counts only if the slide
    carries it on past the other's middle, or into a part of the other lying more
    than ``slack`` px ahead of its front edge: art that touches at the edges is
    staging, pushing further in is not.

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
    """
    from an.stage.rigid import _hull

    if len(hull) < 3 or len(other) < 3:
        return False
    swept = _hull([*hull, *((x + dx, y) for x, y in hull)])
    if _overlap(hull, other):

        def middle(points: Sequence[Point]) -> float:
            xs = [x for x, _ in points]
            return (min(xs) + max(xs)) / 2.0

        ahead = middle(other) - middle(hull)
        if ahead * dx > 0 and abs(dx) > abs(ahead):
            return True
        side = math.copysign(1.0, dx)
        front = max(x * side for x, _ in hull) * side
        deeper = _beyond(other, front + side * slack, side)
        return bool(dx) and len(deeper) >= 3 and _overlap(swept, deeper)
    return _overlap(swept, other)


def _affine(doc: Any, path: str, pose: Any) -> tuple[float, ...]:
    """``path``'s node-to-stage affine ``(a, b, c, d, x, y)`` at ``pose`` (before the camera)."""
    from an.stage.timeline import screen_position

    w, h = doc.meta.width / 2.0, doc.meta.height / 2.0

    def at(p: Point) -> Point:
        x, y = screen_position(doc, path, pose=pose, point=p, camera=False)
        return (x - w, y - h)

    o, ex, ey = at((0.0, 0.0)), at((1.0, 0.0)), at((0.0, 1.0))
    return (ex[0] - o[0], ex[1] - o[1], ey[0] - o[0], ey[1] - o[1], o[0], o[1])


def _nodes_under(doc: Any, root: str) -> list[tuple[str, Any]]:
    """``(path, node)`` of entity ``root`` and every node under it (:func:`an.stage.tree.walk_document`)."""
    from an.stage.tree import walk_document

    return [
        (p, n) for p, n in walk_document(doc) if p == root or p.startswith(root + "/")
    ]


def _ink_by_node(doc: Any, mall: Any, path: str, pose: Any) -> list[list[Point]]:
    """The drawn ink of ``path`` and everything under it, as stage points at ``pose``,
    one list per drawn node."""
    from an.stage.hold import ink_points
    from an.stage.solve import _apply

    out: list[list[Point]] = []
    for sub, node in _nodes_under(doc, path.split("/", 1)[0]):
        if not (sub == path or sub.startswith(path + "/")):
            continue
        if node.visual is None or not (node.visual.width and node.visual.height):
            continue
        m = _affine(doc, sub, pose)
        out.append([_apply(m, p) for p in ink_points(doc, node, mall)])
    return out


def _ink(doc: Any, mall: Any, path: str, pose: Any) -> list[Point]:
    """The drawn ink of ``path`` and everything under it, as stage points at ``pose``."""
    return [p for node in _ink_by_node(doc, mall, path, pose) for p in node]


def _point(doc: Any, ref: str, pose: Any, *, where: str, scope: Any = None) -> Point:
    """A stage point: ``world@x,y``, ``path@u,v`` (fractions of that node's drawing),
    or ``path@<name>``, a bone or landmark of its rig (a figurine's ``eye``), as
    the solve's one resolver reads it (:func:`an.stage.solve.locate_point`, given
    ``scope``)."""
    from an.stage.solve import local_box as _local_box
    from an.stage.solve import NodePoint, _apply, _numbers, locate_point

    name, _, at = ref.partition("@")
    xy = _numbers(at) if at else None
    if xy is None:
        if name == "world" or not at or scope is None:
            raise ToppleError(
                f"{where}: {ref!r} is not a point: say `path@u,v` (fractions of that "
                "node's drawing, 0,0 its top left), `path@<bone>` (a bone or landmark "
                "of its rig) or `world@x,y`"
            )
        found = locate_point(ref, scope, side="b")
        if isinstance(found, str):
            raise ToppleError(f"{where}: {found}")
        if not isinstance(found, NodePoint):
            return (float(found.u), float(found.v))
        return _apply(_affine(doc, found.node, pose), found.on_node(scope.rest))
    u, v = xy
    if name == "world":
        return (u, v)
    node = next(
        (n for p, n in _nodes_under(doc, name.split("/", 1)[0]) if p == name), None
    )
    if node is None:
        raise ToppleError(
            f"{where}: {ref!r} names {name!r}, which the shot does not draw"
        )
    drawn = [
        (p, n)
        for p, n in _nodes_under(doc, name)
        if p.startswith(name) and n.visual is not None
    ]
    if node.visual is None and drawn:
        name, node = drawn[0]
    left, top, w, h = _local_box(node)
    return _apply(_affine(doc, name, pose), (left + u * w, top + v * h))


def _scope(doc: Any, shot: Any, mall: Any) -> Any:
    """The solve's point resolver's view of the compiled shot (:class:`an.stage.solve.PointScope`)."""
    from an.stage.solve import _node_index
    from an.stage.support import _Reader

    return _Reader(doc, shot, mall or {}, _node_index(doc)).scope


def _decompose(m: Sequence[float]) -> tuple[float, float, float, bool]:
    from an.stage.solve import _decompose as dec

    return dec(tuple(m))


def _flat_topples(shot: Any) -> list[tuple[Any, float, str]]:
    from an.ir.compose import flatten

    out = []
    for k, action in enumerate(shot.actions):
        for flat in flatten(action):
            if getattr(flat.action, "kind", None) == "topple":
                out.append((flat.action, float(flat.start), f"actions/{k}"))
    return out


def slide_distance(v0: float, mu: float, g: float) -> tuple[float, float]:
    """``(distance, time)`` a body shoved along its floor at ``v0`` px/s slides before
    friction ``mu`` (times gravity ``g``) stops it: ``v0**2 / (2 mu g)`` px, over
    ``|v0| / (mu g)`` s. The distance is signed like ``v0``.

    >>> d, t = slide_distance(200.0, 0.5, 1000.0)
    >>> round(d, 1), round(t, 2)
    (40.0, 0.4)
    >>> slide_distance(-200.0, 0.5, 1000.0)[0]
    -40.0
    """
    decel = mu * g
    return (math.copysign(v0 * v0 / (2.0 * decel), v0), abs(v0) / decel)


def support_height(x: float, hull: Sequence[Point], floor: float) -> float:
    """The ``y`` (stage, down positive) of the surface a falling point at ``x`` lands on:
    the top edge of the convex ``hull`` where ``x`` is over it, else ``floor``.

    >>> sq = [(0.0, 100.0), (50.0, 100.0), (50.0, 150.0), (0.0, 150.0)]  # a block 50 high on a floor at 150
    >>> support_height(25.0, sq, 150.0), support_height(80.0, sq, 150.0)
    (100.0, 150.0)
    """
    top = None
    for (x0, y0), (x1, y1) in zip(hull, [*hull[1:], hull[0]]):
        if x0 == x1:
            continue
        lo, hi = (x0, x1) if x0 < x1 else (x1, x0)
        if lo <= x <= hi:
            y = y0 + (y1 - y0) * (x - x0) / (x1 - x0)
            top = y if top is None else min(top, y)
    if top is None:
        return floor
    return min(floor, top)


def hull_bottom(x: float, hull: Sequence[Point]) -> float | None:
    """The lowest ``y`` (stage, down positive) of the convex ``hull`` at ``x``, or ``None``
    when ``x`` is outside it: the underside a support's corner would meet.

    >>> hull_bottom(1.0, [(0.0, 0.0), (2.0, 0.0), (2.0, 4.0), (0.0, 4.0)]), hull_bottom(5.0, [(0.0, 0.0), (2.0, 0.0), (2.0, 4.0), (0.0, 4.0)])
    (4.0, None)
    """
    low = None
    for (x0, y0), (x1, y1) in zip(hull, [*hull[1:], hull[0]]):
        if x0 == x1:
            continue
        lo, hi = (x0, x1) if x0 < x1 else (x1, x0)
        if lo <= x <= hi:
            y = y0 + (y1 - y0) * (x - x0) / (x1 - x0)
            low = y if low is None else max(low, y)
    return low


def topple_pass(state: Any) -> None:
    """The ``topple`` compile pass (order :data:`TOPPLE_ORDER`); a no-op for a shot with no ``topple``."""
    shot = state.shot
    topples = _flat_topples(shot)
    if not topples:
        return
    from an.ir.schema import gravity_vector
    from an.stage.compile import _assemble_document
    from an.stage.hold import DFLT_FALL_GRAVITY, _gravity
    from an.stage.rigid import (
        DFLT_BOUNCE,
        MAX_BOUNCES,
        MIN_ROCK,
        _hull,
        inertia,
        pivot_fall,
    )
    from an.stage.solve import _compose, _invert, frame_times
    from an.stage.timeline import evaluate_timeline, timeline_from_scene

    doc = _assemble_document(state, background="#000000")
    timeline = timeline_from_scene(doc)
    times = frame_times(shot.duration, fps=state.fps, step_hz=None)
    # Gravity is the falls' (shot, else style pack, else the hold layer's
    # default). The floor is each body's own foot line, not `solve.ground`: in
    # a 2.5D set a body standing farther back falls onto its own line.
    g = (
        _gravity(shot, state.style_pack, px_per_metre=state.px_per_metre)
        or (0.0, DFLT_FALL_GRAVITY)
    )[1]
    holders = (
        (state.meta_extensions.get("solve") or {}).get("holds", {}).get("holders", {})
    )
    named = {a.id: a for a, _t, _w in topples if a.id}
    bodies = [a.body for a, _t, _w in topples]
    for a, _t, where in topples:
        if bodies.count(a.body) > 1 and not a.id:
            raise ToppleError(
                f"{where}: {a.body!r} topples more than once: give each topple an `id:`"
            )
    for a, _t, where in topples:
        if a.slide is not None and a.after is None:
            raise ToppleError(
                f"{where}: `slide` needs `after`: the shove comes from the knocker's "
                f"speed, and {a.body!r} is not knocked"
            )
        if a.rests_on is not None and a.rests_on in bodies:
            raise ToppleError(
                f"{where}: `rests_on: {a.rests_on}` is a body that topples itself; a "
                "support has to stay put (resting on a body that falls is a later slice)"
            )
        if a.after is not None and a.after not in named:
            raise ToppleError(
                f"{where}: `after: {a.after}` names no topple of this shot (their ids: {sorted(named)})"
            )
    pose_cache: dict[float, Any] = {}

    def pose(t: float) -> Any:
        if t not in pose_cache:
            pose_cache[t] = evaluate_timeline(timeline, t)
        return pose_cache[t]

    def carried(body: str, t: float) -> list[str]:
        """The items a part of ``body`` holds at ``t`` (per the hold report)."""
        out = []
        for item, timeline_ in holders.items():
            current = None
            for at, holder in timeline_:
                if at <= t + 1e-9:
                    current = holder
            if current and (
                current == body or current.startswith((body + "/", body + "@"))
            ):
                out.append(item)
        return out

    def _unseen(entity_id: str, pose_at: Any) -> bool:
        """Faded out: nothing there to stand on or run into."""
        from an.stage.timeline import entity_alpha

        try:
            return entity_alpha(doc, pose_at, entity_id) <= 0.0
        except KeyError:  # not drawn: it has no ink either
            return True

    def _slid_off(
        hull: Sequence[Point], dx: float, *, skip: set[str], pose_at: Any
    ) -> str | None:
        """The prop or character ``hull`` stands on and slides off: one whose top is
        at its floor line under the middle of its feet before the slide, when no such
        top is under them after."""
        floor = max(p[1] for p in hull)
        feet = [p[0] for p in hull if p[1] >= floor - FOOT_BAND_PX]
        mid = (min(feet) + max(feet)) / 2.0
        tops = []  # (entity id, left, right) of each part level with its floor
        for entity in shot.entities:
            if entity.id in skip or entity.kind not in ("prop", "character"):
                continue
            if _unseen(entity.id, pose_at):
                continue
            for part in _ink_by_node(doc, state.mall, entity.id, pose_at):
                if part and abs(min(p[1] for p in part) - floor) <= FOOT_BAND_PX:
                    xs = [p[0] for p in part]
                    tops.append((entity.id, min(xs), max(xs)))
        under = [name for name, left, right in tops if left <= mid <= right]
        if not under or any(left <= mid + dx <= right for _, left, right in tops):
            return None
        return under[0]

    def _in_the_way(
        hull: Sequence[Point], dx: float, *, skip: set[str], pose_at: Any
    ) -> list[str]:
        """The props and characters standing on ``hull``'s floor line that it would
        slide through (a body farther back stands on another line: not in the way).

        Each drawn part is tested on its own, so passing under an outstretched one is
        not a hit. Others are read where ``pose_at`` has them: one that moves during
        the slide, or toppled earlier in the shot, is judged standing."""
        floor = max(p[1] for p in hull)
        out = []
        for entity in shot.entities:
            if entity.id in skip or entity.kind not in ("prop", "character"):
                continue
            if _unseen(entity.id, pose_at):
                continue
            parts = _ink_by_node(doc, state.mall, entity.id, pose_at)
            low = max((p[1] for part in parts for p in part), default=None)
            if low is None or abs(low - floor) > FOOT_BAND_PX:
                continue
            if any(sweeps_into(hull, dx, _hull(part)) for part in parts):
                out.append(entity.id)
        return out

    report: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    plans: dict[str, dict[str, Any]] = {}  # topple id or body -> its fall
    order = sorted(topples, key=lambda x: (x[0].after is not None, x[1]))
    pending = list(order)
    while pending:
        progressed = False
        for entry in list(pending):
            a, t_start, where = entry
            if a.after is not None:
                knocker = plans.get(a.after)
                if knocker is None:
                    continue
                hit = knocker["hits"].get(a.body)
                if hit is None:
                    raise ToppleError(
                        f"{where}: {a.after!r}'s {knocker['body']!r} never touches "
                        f"{a.body!r} as it falls (it comes within {knocker['near'].get(a.body, float('nan')):.0f} px): "
                        f"move {a.body!r} into its path, or start it with `start:` and a `push`"
                    )
                t_start, omega = hit["at"], a.knock * hit["speed"]
                shove = hit["along"]
            else:
                omega, shove = a.push, 0.0
            sign = 1.0 if a.toward == "right" else -1.0
            omega = sign * abs(omega)
            t_hit = t_start  # the knock; the tip starts after any slide
            slid, slide_s = (
                slide_distance(a.shove * shove, a.slide, g)
                if a.slide is not None
                else (0.0, 0.0)
            )
            t_start = t_hit + slide_s
            p0 = pose(t_hit)
            items = carried(a.body, t_hit)
            for item in items:
                later = [at for at, _h in holders.get(item, ()) if at > t_hit + 1e-6]
                if later:
                    raise ToppleError(
                        f"{where}: {item!r} is held by {a.body!r} when it topples at "
                        f"{t_hit:.2f} s, and its holder changes again at {later[0]:.2f} s: "
                        "the hold layer does not see the topple yet, so an item a toppled "
                        "body holds stays with it to the end of the shot (move the later "
                        "gesture before the topple, or into the next shot)"
                    )
            pts = _ink(doc, state.mall, a.body, p0)
            for item in items:
                pts.extend(_ink(doc, state.mall, item, p0))
            if not pts:
                raise ToppleError(f"{where}: {a.body!r} draws nothing to topple")
            struck, left_behind = [], None
            if slid:
                # Not itself, what knocks it, or what either carries.
                own = {
                    p.split("/", 1)[0]
                    for p in [
                        a.body,
                        *items,
                        knocker["body"],
                        *carried(knocker["body"], t_hit),
                    ]
                }
                struck = _in_the_way(_hull(pts), slid, skip=own, pose_at=p0)
                left_behind = _slid_off(_hull(pts), slid, skip=own, pose_at=p0)
            if left_behind:
                warnings.warn(
                    f"{where}: {a.body!r} slides {abs(slid):.0f} px off "
                    f"{left_behind!r}, which it stands on, and does not drop: "
                    "raise `slide`, lower `shove`, or end the shot before it",
                    CutoutCompileWarning,
                    stacklevel=2,
                )
            if struck:
                warnings.warn(
                    f"{where}: {a.body!r} slides {abs(slid):.0f} px through "
                    f"{', '.join(map(repr, struck))}, standing on the same floor line "
                    "(a slide is not stopped by a body): move them apart, raise "
                    "`slide` or lower `shove`",
                    CutoutCompileWarning,
                    stacklevel=2,
                )
            pts = [(x + slid, y) for x, y in pts]  # where the shove left it
            hull = _hull(pts)
            com = _centroid(hull)
            low = max(p[1] for p in hull)
            feet = [p for p in hull if p[1] >= low - FOOT_BAND_PX]
            pivot = max(feet, key=lambda p: sign * p[0])
            # It falls onto the floor it stands on (in a 2.5D set, the line of its own feet).
            floor = low
            i_cm = inertia([(p[0] - com[0], p[1] - com[1]) for p in hull])
            r = (com[0] - pivot[0], com[1] - pivot[1])
            if sign * r[0] < 0:
                # Its centre is inside its feet: it tips over only if it turns
                # far enough to bring the centre over the foot.
                rise = (
                    math.hypot(*r) + r[1]
                )  # how far the centre must rise (r[1] < 0: above)
                need = math.sqrt(2.0 * g * rise / (i_cm + r[0] ** 2 + r[1] ** 2))
                if abs(omega) < need * 1.02:
                    how = (
                        f"`knock:` at least {a.knock * need * 1.05 / max(1e-9, abs(omega)):.2f}"
                        if a.after is not None
                        else f"`push:` at least {need * 1.05:.2f}"
                    )
                    raise ToppleError(
                        f"{where}: {a.body!r} rocks back onto its feet: it starts at "
                        f"{abs(omega):.2f} rad/s, and tipping over its {a.toward} foot takes "
                        f"{need:.2f} (its centre is {abs(r[0]):.0f} px inside that foot). Give it {how}"
                    )
            # The points that can come down onto the floor: not the feet it stands on.
            others = [p for p in hull if floor - p[1] > FOOT_BAND_PX]
            support, corners = None, []
            if a.rests_on is not None:
                if not _nodes_under(doc, a.rests_on.split("/", 1)[0]):
                    raise ToppleError(
                        f"{where}: `rests_on: {a.rests_on}` names no entity of the shot"
                    )
                rest_pts = _ink(doc, state.mall, a.rests_on, p0)
                if not rest_pts:
                    raise ToppleError(
                        f"{where}: `rests_on: {a.rests_on}` draws nothing to rest on"
                    )
                support = _hull(rest_pts)
                # The support's own upper corners: what a body falling ACROSS it meets
                # with its underside, between the body's corners.
                corners = [q for q in support if floor - q[1] > FOOT_BAND_PX]
                if any(
                    support_height(p[0], support, floor) - p[1] <= 0.0 for p in others
                ) or any(
                    (b := hull_bottom(q[0], hull)) is not None and q[1] - b <= 0.0
                    for q in corners
                ):
                    raise ToppleError(
                        f"{where}: {a.body!r} already overlaps {a.rests_on!r}: stand "
                        "them apart, or drop `rests_on`"
                    )
            pin = None
            if a.until is not None:
                if a.point is None:
                    raise ToppleError(
                        f"{where}: `until` needs the `point` of the body that reaches it"
                    )
                scope = _scope(doc, shot, state.mall)
                q = _point(doc, a.point, p0, where=where, scope=scope)
                q = (q[0] + slid, q[1])  # a point of the body moves with it
                target = _point(doc, a.until, p0, where=where, scope=scope)
                r_q = math.hypot(q[0] - pivot[0], q[1] - pivot[1])
                r_t = math.hypot(target[0] - pivot[0], target[1] - pivot[1])
                if abs(r_q - r_t) > PIN_TOLERANCE_PX:
                    dy = target[1] - pivot[1]
                    if r_q < abs(dy):
                        raise ToppleError(
                            f"{where}: {a.point!r} sweeps a circle of radius {r_q:.0f} px about "
                            f"{a.body!r}'s foot, and {a.until!r} is {abs(dy):.0f} px "
                            f"{'above' if dy < 0 else 'below'} that foot: it can never reach it. "
                            "Lower the target, or topple a taller body"
                        )
                    root = math.sqrt(r_q * r_q - dy * dy)
                    shifts = [target[0] - pivot[0] - root, target[0] - pivot[0] + root]
                    dx = min(shifts, key=abs)
                    raise ToppleError(
                        f"{where}: {a.point!r} passes {abs(r_q - r_t):.0f} px "
                        f"{'short of' if r_q < r_t else 'beyond'} {a.until!r} as {a.body!r} falls "
                        f"(it sweeps {r_q:.0f} px about its foot, the target is {r_t:.0f} px away). "
                        f"Move {a.body!r} about {abs(dx):.0f} px to the {'right' if dx > 0 else 'left'}"
                    )
                want = math.atan2(
                    target[1] - pivot[1], target[0] - pivot[0]
                ) - math.atan2(q[1] - pivot[1], q[0] - pivot[0])
                want = math.remainder(want, 2 * math.pi)
                if want * sign <= 0:
                    raise ToppleError(
                        f"{where}: {a.until!r} is behind {a.point!r} for a fall to the "
                        f"{a.toward}: topple `toward: {'left' if sign > 0 else 'right'}`"
                    )
                pin = (want, target)

            def floor_gap(
                angle: float,
                others=others,
                pivot=pivot,
                floor=floor,
                support=support,
                corners=corners,
                hull=hull,
            ) -> float:
                if not others:
                    return 1.0
                moved = [_rot_about(p, pivot, angle) for p in others]
                if support is None:
                    return min(floor - p[1] for p in moved)
                gap = min(support_height(p[0], support, floor) - p[1] for p in moved)
                if corners:
                    turned = [_rot_about(p, pivot, angle) for p in hull]
                    for q in corners:
                        b = hull_bottom(q[0], turned)
                        if b is not None:
                            gap = min(gap, q[1] - b)
                return gap

            def stop(angle: float, pin=pin) -> float:
                gap = floor_gap(angle)
                if pin is not None:
                    gap = min(gap, sign * (pin[0] - angle))
                return gap

            fall = pivot_fall(
                com, pivot, gravity=g, omega=omega, inertia_cm=i_cm, stop=stop
            )
            segments = [(t_start, fall, 0.0)]
            end_t = t_start + fall.duration
            end_angle = fall.turn(fall.duration)
            pinned = pin is not None and abs(end_angle - pin[0]) < 1e-3
            kind = "pin" if pinned else "land"
            if a.slide is not None:
                events.append({"event": "slide", "item": a.body, "at": round(t_hit, 4)})
            events.append({"event": "topple", "item": a.body, "at": round(t_start, 4)})
            events.append(
                {
                    "event": kind,
                    "item": a.body,
                    "at": round(end_t, 4),
                    **(
                        {"on": a.rests_on} if support is not None and not pinned else {}
                    ),
                }
            )
            bounces = []
            if not pinned and fall.stopped:
                e = DFLT_BOUNCE if a.bounce is None else a.bounce
                w = -e * fall.omega_end
                com_end = _rot_about(com, pivot, end_angle)
                for _ in range(MAX_BOUNCES):
                    # Its far end bounces up about the foot and falls back.
                    rock = pivot_fall(
                        com_end,
                        pivot,
                        gravity=g,
                        omega=w,
                        inertia_cm=i_cm,
                        stop=lambda ang: 1e-9 - sign * ang,
                    )
                    if not rock.stopped or max(abs(x) for x in rock.turns) < MIN_ROCK:
                        break
                    segments.append((end_t, rock, end_angle))
                    end_t += rock.duration
                    bounces.append(end_t)
                    w = -e * rock.omega_end
            for b in bounces:
                events.append({"event": "bounce", "item": a.body, "at": round(b, 4)})
            events.append({"event": "rest", "item": a.body, "at": round(end_t, 4)})

            def angle_at(t: float, segments=segments, final=end_angle) -> float:
                if t <= segments[0][0]:
                    return 0.0
                for start, f, base in segments:
                    if t <= start + f.duration:
                        return base + f.turn(t - start)
                return final

            # Who it touches on the way down (for the topples it knocks).
            hits: dict[str, dict[str, float]] = {}
            near: dict[str, float] = {}
            victims = [b.body for b, _t, _w in topples if b.after == (a.id or "")]
            sign_k = sign  # the side this body falls toward, for the shove it gives
            if victims:
                steps = max(2, int(fall.duration * CONTACT_HZ))
                for body in victims:
                    other = _hull(_ink(doc, state.mall, body, p0))
                    for n in range(1, steps + 1):
                        u = fall.duration * n / steps
                        ang = fall.turn(u)
                        moved = [_rot_about(p, pivot, ang) for p in hull]
                        c = _touch(moved, other)
                        near[body] = min(
                            near.get(body, math.inf),
                            min(
                                math.hypot(p[0] - o[0], p[1] - o[1])
                                for p in moved
                                for o in other
                            ),
                        )
                        if c is not None:
                            du = fall.duration / steps
                            w_now = (ang - fall.turn(max(0.0, u - du))) / du
                            speed = abs(w_now) * math.hypot(
                                c[0] - pivot[0], c[1] - pivot[1]
                            )
                            # Its own turn rate: the knocker's tip speed over the struck body's height.
                            height = max(
                                1.0, max(p[1] for p in other) - min(p[1] for p in other)
                            )
                            hits[body] = {
                                "at": t_start + u,
                                "speed": speed / height,
                                # px/s along the floor, signed (+: to the right)
                                "along": sign_k * abs(w_now) * abs(c[1] - pivot[1]),
                            }
                            events.append(
                                {
                                    "event": "hit",
                                    "item": a.body,
                                    "at": round(t_start + u, 4),
                                    "on": body,
                                }
                            )
                            break
            plans[a.id or a.body] = {"body": a.body, "hits": hits, "near": near}
            # The keys: the entity and what it carries, turned about the pivot.
            from an.stage.serialize import (
                AnimationClipJSON,
                ChannelJSON,
                KeyframeJSON,
                PlacedClipJSON,
                TrackJSON,
            )

            channels = []
            for path in [a.body, *items]:
                parent = path.rsplit("/", 1)[0] if "/" in path else None
                values: dict[str, list[tuple[float, float]]] = {
                    p: [] for p in ("x", "y", "rotation", "scale_x", "scale_y")
                }
                node = next(
                    n for p, n in _nodes_under(doc, path.split("/", 1)[0]) if p == path
                )
                piv = (
                    (node.transform.pivot_x or 0.0, node.transform.pivot_y or 0.0)
                    if node.transform
                    else (0.0, 0.0)
                )
                prev_rot = None
                # A key at its start (the pose it has then), then one per frame.
                for tk in [t_hit, *(t for t in times if t > t_hit + 1e-6)]:
                    ang = angle_at(tk)
                    # The shove: the body slides ``slid`` px along the floor, slowing evenly
                    # to rest at ``t_start`` (constant friction: x = slid * (2u - u**2)).
                    u = min(1.0, (tk - t_hit) / slide_s) if slide_s > 0 else 1.0
                    shift = slid * (2.0 * u - u * u)
                    c, s = math.cos(ang), math.sin(ang)
                    d = (
                        c,
                        s,
                        -s,
                        c,
                        pivot[0] - c * pivot[0] + s * pivot[1],
                        pivot[1] - s * pivot[0] - c * pivot[1],
                    )
                    world = _compose(
                        d,
                        _compose(
                            (1.0, 0.0, 0.0, 1.0, shift, 0.0),
                            _affine(doc, path, pose(tk)),
                        ),
                    )
                    par = (
                        _affine(doc, parent, pose(tk))
                        if parent
                        else (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
                    )
                    local = _compose(_invert(par), world)
                    theta, sx, sy, mirrored = _decompose(local)
                    if prev_rot is not None:
                        theta = prev_rot + math.remainder(theta - prev_rot, 2 * math.pi)
                    prev_rot = theta
                    x = local[0] * piv[0] + local[2] * piv[1] + local[4]
                    y = local[1] * piv[0] + local[3] * piv[1] + local[5]
                    for prop, v in (
                        ("x", x),
                        ("y", y),
                        ("rotation", theta),
                        ("scale_x", -sx if mirrored else sx),
                        ("scale_y", sy),
                    ):
                        values[prop].append((tk - t_hit, v))
                for prop, keys in values.items():
                    if keys:
                        channels.append(
                            ChannelJSON(
                                target=path,
                                property=prop,
                                keyframes=[
                                    KeyframeJSON(time=t, value=v, easing="linear")
                                    for t, v in keys
                                ],
                            )
                        )
            name = f"{TOPPLE_CLIP_PREFIX}{a.id or a.body}"
            # Placed from its start: before it, the body and what it carries move as they did.
            duration = max(0.001, float(shot.duration) - t_hit)
            state.animations[name] = AnimationClipJSON(
                name=name, duration=duration, channels=channels
            )
            for root in sorted({p.split("/", 1)[0] for p in [a.body, *items]}):
                placed = PlacedClipJSON(
                    animation_id=name, start_time=t_hit, duration=duration
                )
                track = next(
                    (tr for tr in state.tracks if tr.target_root == root), None
                )
                if track is None:
                    state.tracks.append(TrackJSON(target_root=root, clips=[placed]))
                else:
                    track.clips.append(placed)
            report.append(
                {
                    "body": a.body,
                    "where": where,
                    "start": round(t_start, 4),
                    "pivot": [round(pivot[0], 2), round(pivot[1], 2)],
                    "angle": round(math.degrees(end_angle), 2),
                    "ends": kind,
                    "carries": items,
                    **({"after": a.after} if a.after else {}),
                    **({"slide_px": round(slid, 2)} if a.slide is not None else {}),
                    **({"slides_into": struck} if struck else {}),
                    **({"slides_off": left_behind} if left_behind else {}),
                    **({"rests_on": a.rests_on} if a.rests_on else {}),
                }
            )
            pending.remove(entry)
            progressed = True
        if not progressed:
            stuck = ", ".join(f"{a.body} (after {a.after})" for a, _t, _w in pending)
            raise ToppleError(
                f"topples that wait on each other and never start: {stuck}"
            )
    state.meta_extensions[TOPPLE_EXTENSION] = {
        "topples": report,
        "events": sorted(events, key=lambda e: e["at"]),
    }
