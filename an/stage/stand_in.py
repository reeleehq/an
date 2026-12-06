"""A prop that stands in for a part of another entity keeps that part's size (an#810).

``stage: {stands_in_for: "nv/face"}`` on a prop: a head on a pillow, a hat that falls
off, a mask taken off a face. Today each is a measure-on-a-probe loop that breaks again
whenever the character's scale changes; here the compiler solves it. After the scene
tree is built, the part's box and the prop's box are read from the compiled shot (in the
same camera view, so the camera cancels out) and the prop's scale is multiplied by what
makes its box equal the part's, times the prop's own explicit ``stage.scale`` (so
``scale: 1.1`` is a stand-in 10% larger than the part).

The box is the union of the visuals' boxes in the node's subtree
(:func:`subtree_box`), the same measure ``an world show`` prints (an#808). The two
axes are matched by their geometric mean, so art of the same aspect matches on both,
and art of another aspect keeps its own.

>>> factor((10.0, 20.0), (5.0, 5.0))
2.8284271247461903
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

#: A box ``(x0, y0, x1, y1)`` on the canvas.
Box = tuple[float, float, float, float]


class StandInError(ValueError):
    """A ``stands_in_for`` that cannot be solved (an unknown entity or part, an unmeasurable box)."""


def split_target(spec: str) -> tuple[str, str]:
    """``("nv", "face")`` from ``"nv/face"``: the entity id, then the part's path below it.

    >>> split_target("nv/head/face")
    ('nv', 'head/face')
    """
    entity, _, part = spec.partition("/")
    if not entity or not part or part.startswith("/") or part.endswith("/"):
        raise StandInError(
            f"`stands_in_for` is {spec!r}: write it as '<entity>/<part>', "
            "the node path of the part (e.g. 'nv/face')."
        )
    return entity, part


def target_problem(shot: Any, prop_id: str, spec: str) -> str | None:
    """What is wrong with ``spec`` before any compile, or ``None``: its form, the entity
    standing in for itself, or an entity the shot does not have."""
    try:
        entity, _part = split_target(spec)
    except StandInError as exc:
        return str(exc)
    if entity == prop_id:
        return f"entity {prop_id!r} cannot stand in for a part of itself."
    if all(e.id != entity for e in shot.entities):
        return (
            f"`stands_in_for: {spec}` names entity {entity!r}, which this shot does "
            "not have: the stand-in's size is read from the compiled shot, so the "
            "entity must be in it (it may be faded out)."
        )
    return None


def subtree_box(doc: Any, path: str) -> Box | None:
    """The union of the boxes of every visual at ``path`` and below it, or ``None``."""
    from an.stage.timeline import node_box
    from an.stage.tree import walk_document

    boxes = [
        box
        for p, _node in walk_document(doc)
        if (p == path or p.startswith(path + "/"))
        and (box := node_box(doc, p)) is not None
    ]
    if not boxes:
        return None
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def _size(box: Box) -> tuple[float, float]:
    return box[2] - box[0], box[3] - box[1]


def factor(part: tuple[float, float], prop: tuple[float, float]) -> float:
    """The multiplier that makes a ``prop``-sized box ``part``-sized: the geometric
    mean of the two axes' ratios (``(width, height)`` pairs)."""
    return math.sqrt((part[0] / prop[0]) * (part[1] / prop[1]))


def entity_path(doc: Any, entity_id: str) -> str | None:
    """The node path of entity ``entity_id``'s root in ``doc``: its id, since the
    runtime indexes an entity by its id as the first path segment (the stage's
    synthetic containers are indexed through, an#344), or ``None`` when it draws
    nothing. Matched whole, never as the end of another path: an entity called
    ``head`` is not another entity's ``head`` part."""
    from an.stage.tree import walk_document

    return next((p for p, _node in walk_document(doc) if p == entity_id), None)


def apply_stand_ins(doc: Any, shot: Any) -> None:
    """Solve every ``stage.stands_in_for`` of ``shot`` in ``doc``, in place.

    ``doc`` is the compiled document (its nodes are the ones the runtime reads); each
    stand-in's node scale is multiplied by the factor above times its explicit
    ``stage.scale``. Raises :class:`StandInError` naming the entity and the part when
    one cannot be solved.
    """
    from an.stage.tree import node_at

    for entity in _stand_ins(shot.entities):
        spec = entity.stage.stands_in_for
        problem = target_problem(shot, entity.id, spec)
        if problem is not None:
            raise StandInError(f"{entity.id!r}: {problem}")
        owner, part = split_target(spec)
        owner_path = entity_path(doc, owner)
        prop_path = entity_path(doc, entity.id)
        if owner_path is None or prop_path is None:
            raise StandInError(
                f"{entity.id!r}: `stands_in_for: {spec}`: the shot's document has no "
                f"node for {(owner if owner_path is None else entity.id)!r}."
            )
        part_box = subtree_box(doc, f"{owner_path}/{part}")
        if part_box is None:
            raise StandInError(
                f"{entity.id!r}: `stands_in_for: {spec}`: {owner!r} has no drawn part "
                f"{part!r} in this shot."
            )
        prop_box = subtree_box(doc, prop_path)
        part_wh, prop_wh = _size(part_box), _size(prop_box) if prop_box else (0.0, 0.0)
        if min(part_wh) <= 0 or min(prop_wh) <= 0:
            raise StandInError(
                f"{entity.id!r}: `stands_in_for: {spec}`: a box measured zero "
                f"(part {part_wh}, prop {prop_wh}); nothing to match."
            )
        # The prop's box already carries its explicit scale; the target is the part's
        # box times that scale, so the explicit scale multiplies the solved size.
        k = float(entity.stage.scale) * factor(part_wh, prop_wh)
        node = node_at(_root_of(doc, prop_path), prop_path)
        node.transform.scale_x *= k
        node.transform.scale_y *= k


def _root_of(doc: Any, path: str) -> Any:
    """The layer (scene or overlay) root that holds ``path``."""
    from an.stage.tree import paths

    for layer in ("scene", "overlay"):
        root = getattr(doc, layer, None)
        if root is not None and path in paths(root):
            return root
    raise StandInError(f"no node at {path!r}")


def _stand_ins(entities: Iterable[Any]) -> list[Any]:
    return [e for e in entities if e.stage is not None and e.stage.stands_in_for]
