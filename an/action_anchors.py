"""Actions timed by a hold or topple event (an#814): ``at: {when: nap, event: pin, offset: 0}``.

A state change that must happen on the frame of a physical event (a head goes
``gouged`` the frame a sabre pins in its eye) used to be typed in seconds,
copied by hand from the compiled shot's report, and stayed behind when the
chain changed. Here the action names the event:

.. code-block:: yaml

    - {kind: set, target: han/head, property: eye, value: gouged, at: {when: nap, event: pin}}
    - {kind: release, item: sabre, at: {when: nap, event: land, offset: 0.1}}
    - {kind: tween, target: han/head, property: x, to: 4, duration: 0.3, start: {when: nap, event: pin}}

The anchor is a :class:`~an.ir.schema.CueAnchor` (the form a sound cue uses),
limited to its ``event`` form, and rides on the action's ``anchor`` field
(``at`` is ignored while it is set). :func:`compile_with_anchors` resolves it
inside :func:`an.stage.compile.compile_shot`, so every path that compiles a
shot (render, validate, preview) sees the same times.

**Ordering.** Holds and topples are compiled from the actions, so an anchored
action must not feed back into the event it waits for. The shot is compiled
once WITHOUT its anchored actions, the events are read there, the actions are
given their seconds, and the shot is compiled for real. The events are then
read again: when one moved by more than a frame, the anchored action fed back
into it and the compile refuses, naming the action (a release of the very item
whose ``land`` it waits on is the plain case). An event the probe never has
(the named item does not fall, the event does not happen) refuses the same way,
which is what ``an validate`` reports.

Only a top-level action of a shot is anchored (a ``set``, a ``release``, or a
tween's ``start``, which is a ``sequence(delay, tween)`` pair): inside a
``parallel`` or a ``sequence`` the scope's own start would have to be known
before the events are, so it refuses with that said.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from an.ir.schema import DelayAction, SequenceAction, Shot

__all__ = [
    "ActionAnchorError",
    "EXTENSION_KEY",
    "FEEDBACK_TOLERANCE_FRAMES",
    "compile_with_anchors",
    "has_action_anchors",
    "is_anchored",
]

#: How far (in frames) an event may move between the probe and the final
#: compile before the anchored actions are said to feed back into it.
FEEDBACK_TOLERANCE_FRAMES: float = 1.0
#: The key of the report ``compile_with_anchors`` leaves in ``meta.extensions``.
EXTENSION_KEY: str = "action_anchors"


class ActionAnchorError(ValueError):
    """An action's event anchor cannot be resolved: the message says which and why."""


@dataclass(frozen=True)
class _Slot:
    """One anchored top-level action: its index in ``shot.actions``, its anchor, and whether it is a ``delay`` wrapper."""

    index: int
    anchor: Any
    wrapper: bool

    @property
    def where(self) -> str:
        return f"actions/{self.index}/{'start' if self.wrapper else 'at'}"


def _anchor_of(action: Any) -> Any:
    return getattr(action, "anchor", None)


def _wrapper_delay(action: Any) -> Any | None:
    """The anchored ``delay`` of a ``sequence(delay, leaf)`` pair, else ``None``."""
    if (
        isinstance(action, SequenceAction)
        and len(action.children) == 2
        and isinstance(action.children[0], DelayAction)
        and _anchor_of(action.children[0]) is not None
    ):
        return action.children[0]
    return None


def is_anchored(action: Any) -> bool:
    """Whether a top-level ``action`` is timed by an event (its ``at`` or ``start`` is a placeholder).

    A consumer that reads when an action happens, outside the compiler, skips these.

    >>> from an.ir.schema import SetAction
    >>> is_anchored(SetAction(target="a", property="p", value=1))
    False
    >>> is_anchored(SetAction(target="a", property="p", value=1, anchor={"when": "n", "event": "pin"}))
    True
    """
    return _anchor_of(action) is not None or _wrapper_delay(action) is not None


def has_action_anchors(shot: Shot) -> bool:
    """Whether any action of ``shot`` is timed by an event.

    >>> from an.ir.schema import SetAction
    >>> has_action_anchors(Shot(id="s"))
    False
    """
    from an.ir.compose import iter_actions

    return any(
        _anchor_of(node) is not None
        for action in shot.actions
        for node in iter_actions(action)
    )


def _slots(shot: Shot) -> list[_Slot]:
    """The anchored top-level actions of ``shot``; an anchor anywhere else refuses."""
    from an.ir.compose import iter_actions

    slots: list[_Slot] = []
    for i, action in enumerate(shot.actions):
        delay = _wrapper_delay(action)
        if delay is not None:
            slots.append(_Slot(i, delay.anchor, True))
            continue
        if _anchor_of(action) is not None:
            slots.append(_Slot(i, action.anchor, False))
            continue
        for node in iter_actions(action):
            if node is not action and _anchor_of(node) is not None:
                raise ActionAnchorError(
                    f"shot {shot.id!r} actions/{i}: an event anchor (`at: {{when, event}}`) "
                    "is accepted on a top-level action only, not inside a "
                    f"`{getattr(action, 'kind', '?')}` (its own start is not known before the "
                    "events are); move the action to the top level of `actions`"
                )
    for slot in slots:
        if slot.anchor.event is None:
            raise ActionAnchorError(
                f"shot {shot.id!r} {slot.where}: an action is timed by a hold or "
                f"topple event, `{{when: <item>, event: <name>}}`; got {slot.anchor.describe()!r}"
            )
        if slot.anchor.shot is not None:
            raise ActionAnchorError(
                f"shot {shot.id!r} {slot.where}: an action waits for an event of its own "
                f"shot; `shot: {slot.anchor.shot}` is for a sound cue in `meta.sounds`"
            )
    return slots


def _shot_with(shot: Shot, slots: list[_Slot], times: dict[int, float]) -> Shot:
    """``shot`` with each of ``slots`` that has a time in ``times`` given its seconds
    (anchor cleared) and each that has none left out, the other actions as they were."""
    by_index = {s.index: s for s in slots}
    actions: list[Any] = []
    for i, action in enumerate(shot.actions):
        slot = by_index.get(i)
        if slot is None:
            actions.append(action)
        elif i in times:
            if slot.wrapper:
                delay = action.children[0].model_copy(
                    update={"duration": times[i], "anchor": None}
                )
                action = action.model_copy(
                    update={"children": [delay, *action.children[1:]]}
                )
            else:
                action = action.model_copy(update={"at": times[i], "anchor": None})
            actions.append(action)
    return shot.model_copy(update={"actions": actions})


def _event_time(doc: Any, shot: Shot, slot: _Slot) -> float:
    """Shot-local seconds the event ``slot`` waits for happens at (its offset applied)."""
    from an.sound_anchors import SoundAnchorError, event_in_document

    where = f"shot {shot.id!r} {slot.where}"
    try:
        t = event_in_document(doc, slot.anchor, shot_id=shot.id, where=where)
    except SoundAnchorError as e:
        raise ActionAnchorError(str(e)) from e
    return max(0.0, t + slot.anchor.offset)


def _resolve(
    shot: Shot, slots: list[_Slot], compile_shot: Callable[[Shot], Any]
) -> dict[int, float]:
    """Each slot's seconds, in passes: compile the shot with the actions resolved so
    far (the rest left out), read what the probe has, and repeat until all are
    resolved. An anchor on an event an earlier anchored action causes (a release
    anchored on a topple, then a set anchored on its landing) resolves in a later pass.
    """
    import warnings

    times: dict[int, float] = {}
    pending = list(slots)
    while pending:
        probe_shot = _shot_with(shot, slots, times)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # the final compile says them, once
                probe = compile_shot(probe_shot)
        except ActionAnchorError:
            raise
        except Exception as e:
            raise ActionAnchorError(
                f"shot {shot.id!r}: compiling it without its event-timed actions "
                f"({', '.join(s.where for s in pending)}) failed, so their events cannot "
                f"be read: {type(e).__name__}: {e}. Time those actions in seconds."
            ) from e
        progress: list[_Slot] = []
        first_error: ActionAnchorError | None = None
        for slot in pending:
            try:
                times[slot.index] = _event_time(probe, shot, slot)
                progress.append(slot)
            except ActionAnchorError as e:
                first_error = first_error or e
        if not progress:
            raise ActionAnchorError(
                f"{first_error} (an event-timed action is not in the shot the events are "
                "read from, so it cannot cause the event it waits for; chained anchors "
                "resolve in order, an anchor on an event no earlier action causes does not)"
            )
        pending = [s for s in pending if s.index not in times]
    return times


def compile_with_anchors(
    shot: Shot, compile_shot: Callable[[Shot], Any], *, fps: float
) -> Any:
    """Compile ``shot`` whose actions are timed by events: read the events from the shot
    compiled without those actions (:func:`_resolve`), compile it with their seconds,
    and check no event moved.

    The compiled document carries a ``meta.extensions["action_anchors"]`` list:
    each anchored action's place, its anchor in words and the second it got.
    """
    slots = _slots(shot)
    times = _resolve(shot, slots, compile_shot)
    doc = compile_shot(_shot_with(shot, slots, times))
    tolerance = FEEDBACK_TOLERANCE_FRAMES / float(fps)
    for slot in slots:
        after = _event_time(doc, shot, slot)
        if abs(after - times[slot.index]) > tolerance:
            raise ActionAnchorError(
                f"shot {shot.id!r} {slot.where}: {slot.anchor.describe()!r} moved from "
                f"{times[slot.index]:.3f} s to {after:.3f} s once the anchored actions "
                "ran: one of them feeds back into the event it waits for (a state "
                "change that alters the body that falls). Time that action in seconds."
            )
    report = [
        {
            "at": slot.where,
            "anchor": slot.anchor.describe(),
            "seconds": round(times[slot.index], 4),
        }
        for slot in slots
    ]
    extensions = getattr(getattr(doc, "meta", None), "extensions", None)
    if isinstance(extensions, dict):
        extensions[EXTENSION_KEY] = report
    return doc
