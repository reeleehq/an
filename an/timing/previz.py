"""previz sequences to and from the timing kernel's timelines (an#787).

`previz <https://github.com/thorwhalen/previz>`_ is the kernel's TypeScript twin.
Its document, a *sequence*, is a list of **keyframes**: captured view states, each
reached by a **transition** and kept for a **dwell**. This module writes one as an
:class:`~an.timing.timeline.Timeline` and reads a timeline back as one, so that
both sides show the same state at every time:

- :func:`timeline_from_previz` — sequence -> timeline (its ``space`` holds the
  sequence's field kinds, so ``evaluate_timeline(timeline, t)`` needs nothing else);
- :func:`previz_from_timeline` — timeline -> sequence;
- :func:`previz_state` — an evaluated pose as previz's nested view state.

========================  ====================================================
previz                    timeline
========================  ====================================================
a field path              a channel of the one target (``view:light.azimuth``)
a transition's timing     the easing of the key the segment leaves, per channel
a field's own ``timing``  that channel's easing
a dwell                   two equal keys, ``step-end`` between them
a cut (``duration: 0``)   two keys at one time (the later one shows)
a transition ``switchAt``  two keys at the switch time (the field's kind keeps its
                          own ``switch_at``)
CSS ``ease``              ``cubic-bezier(0.25, 0.1, 0.25, 1)`` (`an`'s ``ease`` is
                          its own quadratic curve)
========================  ====================================================

**What one side cannot say is refused**, as a :class:`PrevizError` naming the
place, never approximated. Not converted yet: a sliced timing (``{of, slice}``),
hence a timeline whose channels are keyed at different times while they move;
``loop`` and clip loop modes; routes other than ``straight``; overlays; clip
windows, speeds, blends, late starts and priority between writers. A setting previz
itself ignores (a ``timing`` on a discrete field, say) is ignored here too, with a
:class:`PrevizWarning`. Keyframe ids, labels, descriptions and ``meta`` are
annotations with no place on a timeline; reading back numbers the keyframes afresh.

**Times.** previz sums durations, a timeline states instants. A duration read back
is the shortest decimal whose sum lands on the instant exactly. Where no float does
(0.3 to 0.9), a dwell is written as two, and a move arrives one rounding error early
and waits, so the clock is exact again and a swap keyed there shows at its instant. A
``switchAt`` inside a move that no float puts on its instant is one rounding error
early, with a :class:`PrevizWarning`.
A value held by ``step-end`` is read back as a dwell and a cut, which changes at its key
exactly; the curve itself can round up and change one float sooner, on both sides.

**Round trips.** The states come back, not the wording: where nothing moves, a change
is written as a dwell and a cut, whatever transition it came from. A sequence written
by :func:`previz_from_timeline` comes back from its own timeline unchanged.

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
"""

from __future__ import annotations

import json
import math
import warnings
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from an.timing import spaces as _spaces
from an.timing.address import FIELD_SEP, Address, AddressError
from an.timing.channel import Channel, Keyframe
from an.timing.clip import Clip, LoopMode, Pose
from an.timing.easing import CSS_BEZIERS, resolve_easing
from an.timing.kinds import (
    DEFAULT_SWITCH_AT,
    ORBIT_MEMBERS,
    DiscreteKind,
    FieldKind,
    FieldKindError,
    OrbitKind,
    Segment,
    VectorKind,
    kind_from_spec,
)
from an.timing.spaces import FieldDecl, PropertySpace, SpaceLike, space_resolver
from an.timing.timeline import PlacedClip, Timeline, Track

__all__ = [
    "PrevizError",
    "PrevizWarning",
    "timeline_from_previz",
    "previz_from_timeline",
    "previz_state",
]

SEQUENCE_FORMAT: str = "previz.sequence"
SEQUENCE_VERSION: int = 1
#: The target every channel writes: a sequence has one view entity.
DFLT_TARGET: str = "view"
#: The name of the property space, and of the clip, a sequence becomes.
SEQUENCE_NAME: str = "previz.view"
#: previz's own defaults (its ``compile.ts``).
DFLT_TRANSITION_SECONDS: float = 1
DFLT_ROUTE: str = "straight"

#: What each part of the document may hold (previz's schema is strict).
_MEMBERS: dict[str, frozenset[str]] = {
    "sequence": frozenset(
        {"format", "version", "space", "defaults", "keyframes", "loop", "meta"}
    ),
    "defaults": frozenset({"transition", "dwell"}),
    "keyframe": frozenset(
        {"id", "state", "dwell", "enter", "overlays", "label", "description"}
    ),
    "transition": frozenset({"duration", "timing", "route", "fields"}),
    "transition field": frozenset({"timing", "switchAt"}),
}

#: previz's kinds, each with its parameters as ``{previz name: kernel name}``.
_KIND_PARAMS: dict[str, dict[str, str]] = {
    "number": {"space": "space"},
    "angle": {"unit": "unit", "wrap": "wrap"},
    "vector": {},
    "quaternion": {},
    "color": {},
    "orbit": {"unit": "unit"},
    "discrete": {"switchAt": "switch_at"},
}

#: The timings spelled alike, and meaning the same curve, on both sides.
_SHARED_TIMINGS: frozenset[str] = frozenset(
    {"linear", "ease-in", "ease-out", "ease-in-out", "step-start", "step-end"}
)
_SHARED_CALLS: tuple[str, ...] = ("cubic-bezier(", "steps(", "projective(")
_CSS_EASE: str = "ease"
_CSS_EASE_CALL: str = "cubic-bezier({})".format(
    ", ".join(f"{x:g}" for x in CSS_BEZIERS[_CSS_EASE])
)
_LINEAR: str = "linear"
#: Keeps the first key's value until the second key; ``step`` is `an`'s name for it.
_HOLD: str = "step-end"
_HOLDS: frozenset[str] = frozenset({_HOLD, "step"})

#: How far, in floats, a duration is nudged so that a sum lands on an instant.
_MAX_NUDGES: int = 4
#: Significant digits past which rounding a float says nothing new.
_MAX_DECIMALS: int = 15
#: Where a dwell no single float gives is split: anywhere past half its end time.
_SPLIT_AT: float = 0.75


class PrevizError(ValueError):
    """A sequence or a timeline holds something the other form cannot say (or not yet)."""


class PrevizWarning(UserWarning):
    """A setting previz never reads, or a switch that is a rounding error early."""


# -----------------------------------------------------------------------------
# Shared by both directions
# -----------------------------------------------------------------------------


def _same(a: Any, b: Any) -> bool:
    """Equality of JSON values: ``1 == 1.0``, but ``True`` is not ``1``."""
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(map(_same, a, b))
    return a == b


def _is_finite(value: Any) -> bool:
    """Whether ``value`` is a number a float can hold (``10**400`` is not)."""
    try:
        return not isinstance(value, bool) and math.isfinite(value)
    except (TypeError, OverflowError):
        return False


def _check_json(where: str, value: Any) -> None:
    """Refuse what JSON, read by JavaScript, would lose or change."""
    if isinstance(value, Mapping):
        for key, member in value.items():
            if not isinstance(key, str):
                raise PrevizError(f"{where} is not JSON: its key {key!r} is no string")
            _check_json(f"{where}, {key!r}", member)
    elif isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            _check_json(f"{where}, item {i}", item)
    elif not (
        value is None or isinstance(value, (bool, str)) or _is_finite(value)
    ) or not isinstance(value, (type(None), str, int, float)):
        shown = "a number too large" if isinstance(value, int) else repr(value)
        raise PrevizError(f"{where} is not JSON: {shown}")


def _nested(paths: Iterable[str]) -> tuple[str, str] | None:
    """A path that lies inside another, and that other."""
    known = set(paths)
    for path in sorted(known):
        parts = path.split(FIELD_SEP)
        for n in range(1, len(parts)):
            if (outer := FIELD_SEP.join(parts[:n])) in known:
                return path, outer
    return None


def _check_values(where: str, kind: FieldKind, values: Sequence[Any]) -> None:
    """Refuse values that do not fit ``kind``, or that it cannot take one to the next."""
    for value in values:
        problem = kind.check(value)
        if problem:
            raise PrevizError(f"{where} ({kind.name}): {problem}")
    for a, b in zip(values, values[1:]):
        if isinstance(kind, OrbitKind):
            if a.keys() != b.keys():
                changed = sorted(a.keys() ^ b.keys())
                raise PrevizError(
                    f"{where} (orbit): {', '.join(changed)} is set at one key and "
                    "absent at the next; previz carries a member forward"
                )
            a, b = a.get("target", ()), b.get("target", ())
        elif not isinstance(kind, VectorKind):
            continue
        if len(a) != len(b):
            raise PrevizError(
                f"{where} ({kind.name}): the vector changes length, "
                f"from {len(a)} to {len(b)}"
            )


def _set_path(state: dict[str, Any], path: str, value: Any) -> None:
    *head, last = path.split(FIELD_SEP)
    for part in head:
        state = state.setdefault(part, {})
    state[last] = value


def previz_state(pose: Pose) -> dict[str, Any]:
    """A pose of one target, ``{(target, path): value}``, as a nested previz view state.

    >>> previz_state({("view", "light.azimuth"): 45.0, ("view", "fov"): 40})
    {'light': {'azimuth': 45.0}, 'fov': 40}
    """
    targets = {target for target, _ in pose}
    if len(targets) > 1:
        raise PrevizError(f"a view state has one target, got {sorted(targets)}")
    if nested := _nested(path for _, path in pose):
        raise PrevizError("{!r} lies inside {!r}, also in the pose".format(*nested))
    state: dict[str, Any] = {}
    for (_, path), value in pose.items():
        _set_path(state, path, value)
    return state


# -----------------------------------------------------------------------------
# previz -> timeline
# -----------------------------------------------------------------------------


@dataclass(frozen=True)
class _Transition:
    duration: float
    easing: str
    fields: Mapping[str, Mapping[str, Any]]


def _members(doc: Any, part: str, where: str) -> Mapping[str, Any]:
    if not isinstance(doc, Mapping):
        raise PrevizError(f"{where}: a {part} is an object, got {doc!r}")
    unknown = sorted(set(doc) - _MEMBERS[part])
    if unknown:
        raise PrevizError(
            f"{where}: a {part} has no {', '.join(map(repr, unknown))}; "
            f"known: {sorted(_MEMBERS[part])}"
        )
    return doc


def _seconds(value: Any, what: str) -> float:
    if not (_is_finite(value) and value >= 0):
        raise PrevizError(
            f"{what} must be a finite number of seconds >= 0, got {value!r}"
        )
    return value


def _check_easing(easing: Any, where: str) -> None:
    """Refuse an easing the kernel cannot evaluate."""
    try:
        resolve_easing(easing)
    except (TypeError, ValueError, OverflowError) as e:
        raise PrevizError(f"{where}: {e}") from e


def _easing_from_timing(timing: Any, where: str) -> str:
    if isinstance(timing, Mapping):
        raise PrevizError(
            f"{where}: the sliced timing {dict(timing)!r} is not converted yet: the "
            "timing contract has no slice (an#787)"
        )
    if not isinstance(timing, str):
        raise PrevizError(f"{where}: a timing is a string, got {timing!r}")
    name = timing.strip()
    if name == _CSS_EASE:
        return _CSS_EASE_CALL
    if name not in _SHARED_TIMINGS and not name.startswith(_SHARED_CALLS):
        raise PrevizError(
            f"{where}: the timing {name!r} is not one of previz's own, so it has no "
            f"easing here; known: {sorted(_SHARED_TIMINGS | {_CSS_EASE})}, "
            "cubic-bezier(x1, y1, x2, y2), steps(n[, position]), projective(k)"
        )
    _check_easing(name, where)
    return name


def _kind_from_previz(path: str, spec: Any) -> FieldKind:
    where = f"space field {path!r}"
    name = spec.get("kind") if isinstance(spec, Mapping) else None
    params = _KIND_PARAMS.get(name) if isinstance(name, str) else None
    if params is None:
        raise PrevizError(
            f"{where}: {spec!r} names no built-in previz kind; known: {sorted(_KIND_PARAMS)}"
        )
    given = {k: v for k, v in spec.items() if k != "kind"}
    unknown = sorted(given.keys() - params.keys())
    if unknown:
        raise PrevizError(
            f"{where}: {name} takes no {', '.join(unknown)}; known: {sorted(params)}"
        )
    try:
        return kind_from_spec(
            {"kind": name, **{params[k]: v for k, v in given.items()}}
        )
    except FieldKindError as e:
        raise PrevizError(f"{where}: {e}") from e


def _kinds_of(space: Any) -> dict[str, FieldKind]:
    """The sequence's declared kinds, by path."""
    if not isinstance(space, Mapping):
        raise PrevizError(f"a sequence's space is an object, got {space!r}")
    kinds = {path: _kind_from_previz(path, spec) for path, spec in space.items()}
    for path in kinds:
        if any(c in path for c in "*?["):
            raise PrevizError(
                f"space field {path!r}: a property space reads *, ? and [ as a pattern"
            )
    if nested := _nested(kinds):
        raise PrevizError(
            "the space declares {!r} inside {!r}; declare one or the other".format(
                *nested
            )
        )
    return kinds


def _merge(
    base: Mapping[str, Any],
    patch: Mapping[str, Any],
    *,
    atomic: Callable[[str], bool],
    prefix: str = "",
) -> dict[str, Any]:
    """``patch`` over ``base``, key by key except at the paths that are one value."""
    out = dict(base)
    for key, value in patch.items():
        path = f"{prefix}{key}"
        old = out.get(key)
        if isinstance(old, Mapping) and isinstance(value, Mapping) and not atomic(path):
            value = _merge(old, value, atomic=atomic, prefix=path + FIELD_SEP)
        out[key] = value
    return out


def _resolved_states(
    keyframes: Sequence[Mapping[str, Any]], kinds: Mapping[str, FieldKind]
) -> list[dict[str, Any]]:
    """Each keyframe's complete state: what it omits is carried forward, and what
    first appears later is filled back."""

    def atomic(path: str) -> bool:
        # An orbit merges member by member, as an undeclared object does.
        return path in kinds and not isinstance(kinds[path], OrbitKind)

    states: list[dict[str, Any]] = []
    for kf in keyframes:
        base = states[-1] if states else {}
        states.append(_merge(base, kf["state"], atomic=atomic))
    for i in range(len(states) - 2, -1, -1):
        states[i] = _merge(states[i + 1], states[i], atomic=atomic)
    return states


def _fields(
    state: Mapping[str, Any], kinds: Mapping[str, FieldKind], prefix: str = ""
) -> Iterator[tuple[str, Any]]:
    """``(path, value)`` of every field: a declared path, else a leaf."""
    for key, value in state.items():
        if FIELD_SEP in key:
            raise PrevizError(
                f"state key {prefix + key!r}: a key holding {FIELD_SEP!r} cannot be "
                "told from a path"
            )
        path = f"{prefix}{key}"
        if path not in kinds and isinstance(value, Mapping) and value:
            yield from _fields(value, kinds, path + FIELD_SEP)
        else:
            yield path, value


def _field_values(
    keyframes: Sequence[Mapping[str, Any]],
    kinds: Mapping[str, FieldKind],
    target: str,
) -> dict[str, list[Any]]:
    """Every field's value at every keyframe, checked."""
    rows = [dict(_fields(s, kinds)) for s in _resolved_states(keyframes, kinds)]
    for kf, row in zip(keyframes, rows):
        changed = sorted(rows[0].keys() ^ row.keys())
        if changed:
            raise PrevizError(
                f"keyframe {kf['id']!r}: {', '.join(map(repr, changed))} is an object "
                "in one keyframe and a value in another; declare it 'discrete'"
            )
    values = {path: [row[path] for row in rows] for path in (rows[0] if rows else ())}
    for path, column in values.items():
        try:
            Address.of(target, path)
        except AddressError as e:
            raise PrevizError(f"field {path!r} has no address: {e}") from e
        _check_values(f"field {path!r}", kinds.get(path, DiscreteKind()), column)
    return values


def _transition_into(
    keyframe: Mapping[str, Any], defaults: Mapping[str, Any]
) -> _Transition:
    """The transition arriving at ``keyframe``: the defaults, then its ``enter``."""
    where = f"keyframe {keyframe['id']!r}, transition"
    base = _members(defaults.get("transition", {}), "transition", "defaults")
    own = _members(keyframe.get("enter", {}), "transition", where)
    merged = {**base, **own}
    fields: dict[str, dict[str, Any]] = {}
    for part in (base, own):
        overrides = part.get("fields", {})
        if not isinstance(overrides, Mapping):
            raise PrevizError(f"{where}: fields is an object, got {overrides!r}")
        for path, override in overrides.items():
            _members(override, "transition field", f"{where} field {path!r}")
            fields[path] = {**fields.get(path, {}), **override}
    route = merged.get("route", DFLT_ROUTE)
    if route != DFLT_ROUTE:
        raise PrevizError(
            f"{where}: the route {route!r} is not converted yet, only "
            f"{DFLT_ROUTE!r} (an#787)"
        )
    for path, override in fields.items():
        at = f"{where} field {path!r}"
        if "timing" in override:
            override["timing"] = _easing_from_timing(override["timing"], at)
        if "switchAt" in override:
            try:
                DiscreteKind(override["switchAt"])
            except (FieldKindError, TypeError) as e:
                raise PrevizError(
                    f"{at}: switchAt must lie in (0, 1], got {override['switchAt']!r}"
                ) from e
    return _Transition(
        _seconds(merged.get("duration", DFLT_TRANSITION_SECONDS), f"{where} duration"),
        _easing_from_timing(merged.get("timing", _LINEAR), where),
        fields,
    )


def _check_overrides(
    keyframe_id: str,
    transition: _Transition,
    values: Mapping[str, Sequence[Any]],
    kinds: Mapping[str, FieldKind],
    index: int,
) -> None:
    """Warn of overrides previz ignores; refuse the one it reads and a kind cannot hold."""

    def ignored(path: str, why: str) -> None:
        warnings.warn(
            f"keyframe {keyframe_id!r}, transition field {path!r}: {why}, so it is ignored",
            PrevizWarning,
            stacklevel=4,
        )

    for path, override in transition.fields.items():
        if path not in values:
            ignored(path, "it matches no field")
            continue
        kind = kinds.get(path, DiscreteKind())
        if "timing" in override and isinstance(kind, DiscreteKind):
            ignored(path, "a discrete field switches on time and reads no timing")
        if "switchAt" not in override or isinstance(kind, DiscreteKind):
            continue
        if not kind.switches:
            ignored(path, f"a {kind.name} field never switches")
        elif override["switchAt"] != DEFAULT_SWITCH_AT:
            a, b = values[path][index - 1 : index + 1]
            moved = [k for k in a if k not in ORBIT_MEMBERS and not _same(a[k], b[k])]
            if moved:
                raise PrevizError(
                    f"keyframe {keyframe_id!r}, transition field {path!r}: a switchAt "
                    f"for {', '.join(moved)}, inside the {kind.name}, has no form here "
                    "(a member has no key of its own); declare it as its own field"
                )


def timeline_from_previz(
    sequence: Mapping[str, Any], *, target: str = DFLT_TARGET
) -> Timeline:
    """The timeline that shows what the previz ``sequence`` (its JSON document) shows.

    One clip holding one channel per field, all writing ``target``; the timeline's
    ``space`` is the sequence's. Raises :class:`PrevizError` for an invalid document
    and for what is not converted (see the module docstring).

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
    """
    _members(sequence, "sequence", "the document")
    _check_json("the document", sequence)
    declared = (sequence.get("format"), sequence.get("version"))
    if not _same(declared, (SEQUENCE_FORMAT, SEQUENCE_VERSION)):
        raise PrevizError(
            f"expected a {SEQUENCE_FORMAT!r} document, version {SEQUENCE_VERSION}; "
            f"got format {declared[0]!r}, version {declared[1]!r}"
        )
    if sequence.get("loop"):
        raise PrevizError("the sequence loops, which is not converted yet (an#787)")
    defaults = _members(sequence.get("defaults", {}), "defaults", "defaults")
    keyframes = _checked_keyframes(sequence.get("keyframes"))
    kinds = _kinds_of(sequence.get("space"))
    values = _field_values(keyframes, kinds, target)
    if not values:
        raise PrevizError("no keyframe sets any field, so there is nothing to time")
    if "enter" in keyframes[0]:
        warnings.warn(
            f"keyframe {keyframes[0]['id']!r} is first, so its enter is ignored",
            PrevizWarning,
            stacklevel=2,
        )

    keys: dict[str, list[Keyframe]] = {path: [] for path in values}
    clock: float = 0
    for i, kf in enumerate(keyframes):
        if i > 0:
            transition = _transition_into(kf, defaults)
            _check_overrides(kf["id"], transition, values, kinds, i)
            start, clock = clock, clock + transition.duration
            if clock > start:
                for path, channel_keys in keys.items():
                    a, b = values[path][i - 1 : i + 1]
                    kind = kinds.get(path, DiscreteKind())
                    _leave(channel_keys, a, b, kind, path, transition, start, clock)
        arrival = clock
        dwell = kf.get("dwell", defaults.get("dwell", 0))
        clock += _seconds(dwell, f"keyframe {kf['id']!r}, dwell")
        for path, channel_keys in keys.items():
            value = deepcopy(values[path][i])
            hold = (
                None
                if isinstance(kinds.get(path), (DiscreteKind, type(None)))
                else _HOLD
            )
            if clock > arrival:
                _add_key(channel_keys, Keyframe(arrival, value, hold))
            _add_key(channel_keys, Keyframe(clock, value))
    if not math.isfinite(clock):
        raise PrevizError("the durations add up to more seconds than a float holds")
    if clock <= 0:
        raise PrevizError(
            "the sequence lasts 0 seconds; give a keyframe a dwell or a transition"
        )
    clip = Clip(SEQUENCE_NAME, clock, [Channel(target, p, k) for p, k in keys.items()])
    return Timeline(
        clock,
        [Track(target, [PlacedClip(clip)])],
        space=PropertySpace(
            SEQUENCE_NAME, tuple(FieldDecl(path, kind) for path, kind in kinds.items())
        ),
    )


def _checked_keyframes(keyframes: Any) -> list[Mapping[str, Any]]:
    if not isinstance(keyframes, Sequence) or not keyframes:
        raise PrevizError("a sequence needs a list of at least one keyframe")
    seen: set[str] = set()
    for i, kf in enumerate(keyframes):
        _members(kf, "keyframe", f"keyframe {i}")
        kf_id = kf.get("id")
        if not isinstance(kf_id, str) or not kf_id or kf_id in seen:
            raise PrevizError(f"keyframe {i} needs an id of its own, got {kf_id!r}")
        seen.add(kf_id)
        if not isinstance(kf.get("state"), Mapping):
            raise PrevizError(f"keyframe {kf_id!r}: its state must be an object")
        if kf.get("overlays"):
            raise PrevizError(
                f"keyframe {kf_id!r}: overlays are text over the frames, which a "
                "timeline of the view does not hold; remove them to convert the motion"
            )
    return list(keyframes)


def _add_key(keys: list[Keyframe], key: Keyframe) -> None:
    """Append ``key``, in place of an equal value already keyed at its time."""
    if keys and keys[-1].time == key.time and _same(keys[-1].value, key.value):
        keys.pop()
    keys.append(key)


def _leave(
    keys: list[Keyframe],
    a: Any,
    b: Any,
    kind: FieldKind,
    path: str,
    transition: _Transition,
    start: float,
    end: float,
) -> None:
    """Make ``keys`` leave ``a`` at ``start`` as ``transition`` says (the arrival key
    is the caller's): the easing, or the switch where the kind's own does not serve."""
    override = transition.fields.get(path, {})
    if not isinstance(kind, DiscreteKind):
        easing = override.get("timing", transition.easing)
        keys[-1] = Keyframe(start, keys[-1].value, easing)
        return
    switch_at = override.get("switchAt", kind.switch_at)
    if switch_at == kind.switch_at or _same(a, b):
        return
    # The same arithmetic as previz's rule; `switchAt: 1` is the arrival itself.
    at = end if switch_at >= 1 else start + switch_at * (end - start)
    keys.append(Keyframe(at, deepcopy(a)))
    if at < end:
        keys.append(Keyframe(at, deepcopy(b)))


# -----------------------------------------------------------------------------
# timeline -> previz
# -----------------------------------------------------------------------------


@dataclass(frozen=True)
class _Piece:
    """What a moving-kind channel does between two consecutive break times."""

    start: Any
    end: Any
    #: The easing it needs; ``None`` when any gives the same values.
    easing: Any
    #: It shows one value throughout.
    still: bool


@dataclass(frozen=True)
class _Switch:
    """A discrete channel's change of value, at ``time``."""

    time: float
    value: Any


class _Moving:
    """A channel whose kind interpolates."""

    def __init__(self, channel: Channel, kind: FieldKind):
        self.keys, self.kind, self.path = channel.keyframes, kind, channel.property
        self.times = [k.time for k in self.keys]

    def value_at(self, t: float) -> Any:
        """The value shown from ``t`` on, ``t`` being a break time."""
        return self.keys[max(0, bisect_right(self.times, t) - 1)].value

    def piece(self, start: float, end: float) -> _Piece:
        i = bisect_right(self.times, start) - 1
        if i < 0 or i == len(self.keys) - 1:  # before the first key, after the last
            value = self.keys[max(i, 0)].value
            return self._held(value)
        a, b = self.keys[i], self.keys[i + 1]
        # At progress 0 all is held but an orbit's own discrete members, which switch.
        at_the_end = Segment(b.time, a.time, b.time)
        holds = (
            isinstance(a.easing, str)
            and a.easing in _HOLDS
            and _same(self.kind.interpolate(a.value, b.value, 0, at_the_end), a.value)
        )
        if holds or (_same(a.value, b.value) and self._is_fixed(a.value)):
            return self._held(a.value)  # a held value may be split anywhere
        if (a.time, b.time) == (start, end):
            return _Piece(a.value, b.value, a.easing, still=False)
        raise PrevizError(
            f"{self.path!r} moves from {a.time} to {b.time} while another property has a "
            f"key at {start if start > a.time else end}: splitting the move needs previz's "
            "sliced timing, which is not converted yet (an#787); key them at the same times"
        )

    def _held(self, value: Any) -> _Piece:
        easing = None if self._is_fixed(value) else _HOLD
        return _Piece(value, value, easing, still=True)

    def _is_fixed(self, value: Any) -> bool:
        """Whether interpolating ``value`` to itself gives it back unchanged (a colour
        may be respelled, a quaternion normalised)."""
        half = self.kind.interpolate(value, value, 0.5, Segment(0.5, 0.0, 1.0))
        return _same(half, value)


class _Switching:
    """A channel of a discrete kind, as the list of its changes."""

    def __init__(self, channel: Channel, kind: DiscreteKind):
        self.keys, self.kind, self.path = channel.keyframes, kind, channel.property
        self.first = self.keys[0].value
        self.switches: list[_Switch] = []
        for a, b in zip(self.keys, self.keys[1:]):
            if _same(a.value, b.value):
                continue
            if a.time == b.time:
                switch = _Switch(b.time, b.value)
            else:
                k = kind.switch_at
                at = b.time if k >= 1 else a.time + k * (b.time - a.time)
                switch = _Switch(at, b.value)
            if self.switches and self.switches[-1].time == switch.time:
                self.switches.pop()  # two changes at one time: the later one shows
            if not _same(self._last(), switch.value):
                self.switches.append(switch)

    def _last(self) -> Any:
        return self.switches[-1].value if self.switches else self.first

    def value_at(self, t: float) -> Any:
        n = bisect_right([s.time for s in self.switches], t)
        return self.switches[n - 1].value if n else self.first

    def inside(self, start: float, end: float) -> _Switch | None:
        """The one change strictly between ``start`` and ``end``."""
        found = [s for s in self.switches if start < s.time < end]
        if len(found) > 1:
            raise PrevizError(
                f"{self.path!r} changes {len(found)} times between {start} and {end}, "
                "while another property moves: splitting the move needs previz's sliced "
                "timing, which is not converted yet (an#787)"
            )
        return found[0] if found else None


def _timing_from_easing(easing: Any, where: str) -> str:
    if easing is None:
        return _LINEAR
    _check_easing(easing, where)
    if isinstance(easing, str):
        name = easing.strip()
        if name in _HOLDS:
            return _HOLD
        if name == _CSS_EASE_CALL:
            return _CSS_EASE
        if name in _SHARED_TIMINGS or name.startswith(_SHARED_CALLS):
            return name
    raise PrevizError(
        f"{where}: the easing {easing!r} is an's own curve, which previz does not have; "
        f"use one of {sorted(_SHARED_TIMINGS)}, cubic-bezier(x1, y1, x2, y2), "
        "steps(n[, position]) or projective(k)"
    )


def _spec_to_previz(kind: FieldKind, where: str) -> dict[str, Any]:
    spec = kind.to_spec()
    name = spec.pop("kind")
    if name not in _KIND_PARAMS:
        raise PrevizError(
            f"{where}: previz has no field kind {name!r}; known: {sorted(_KIND_PARAMS)}"
        )
    names = {ours: theirs for theirs, ours in _KIND_PARAMS[name].items()}
    unknown = sorted(spec.keys() - names.keys())
    if unknown:
        raise PrevizError(
            f"{where}: a previz {name} has no {unknown[0]!r} (got {spec[unknown[0]]!r})"
        )
    return {"kind": name, **{names[k]: v for k, v in spec.items()}}


def _view_channels(timeline: Timeline) -> list[Channel]:
    """The channels of a timeline whose clips each play once, whole, from 0."""
    if not (_is_finite(timeline.duration) and timeline.duration > 0):
        raise PrevizError(f"the timeline lasts {timeline.duration} seconds")
    channels: list[Channel] = []
    for placed in (p for track in timeline.tracks for p in track.clips):
        clip = placed.clip
        window = placed.duration
        problem = None
        if clip.loop_mode is not LoopMode.ONCE:
            problem = f"plays as {clip.loop_mode.value!r}: loops are not converted yet"
        elif placed.start_time != 0:
            problem = (
                f"starts at {placed.start_time}, before which its properties are "
                "absent: a previz state is always complete"
            )
        elif placed.speed != 1:
            problem = f"plays at speed {placed.speed}: write its keys at real times"
        elif window is not None and window != clip.duration:
            problem = f"is cut to {window} of its {clip.duration} seconds"
        elif placed.blend_in or placed.blend_out:
            problem = "blends in or out, which previz has no form for"
        if problem:
            raise PrevizError(f"clip {clip.name!r} {problem} (an#787)")
        end = min(clip.duration, timeline.duration)
        for ch in clip.channels:
            where = f"{ch.target}:{ch.property}"
            for a, b in zip(ch.keyframes, ch.keyframes[1:]):
                if a.time < b.time:  # evaluation refuses it on any kind of channel
                    _check_easing(a.easing, f"{where}, the key at {a.time}")
            if not all(_is_finite(k.time) for k in ch.keyframes):
                raise PrevizError(f"{where} has a key at no finite time")
            if ch.keyframes[0].time < 0 or ch.keyframes[-1].time > end:
                raise PrevizError(f"{where} has a key outside what plays, [0, {end}]")
        channels += clip.channels
    targets = sorted({ch.target for ch in channels})
    if len(targets) != 1:
        raise PrevizError(
            f"a previz sequence has one view, this timeline writes {targets or 'nothing'}; "
            "select a target with an.timing.timeline.cut_timeline"
        )
    return channels


def _check_writers(channels: Sequence[Channel], space: PropertySpace) -> None:
    writers: dict[str, str] = {}
    for ch in channels:
        group = space.write_group(ch.property)
        if group in writers:
            raise PrevizError(
                f"{writers[group]!r} is written again, by {ch.property!r}, and previz "
                "has no priority between writers"
            )
        writers[group] = ch.property
    if nested := _nested(ch.property for ch in channels):
        raise PrevizError("{!r} lies inside {!r}, also written".format(*nested))


def _landing(plain: float, reaches: Callable[[float], bool]) -> float | None:
    """The shortest decimal near ``plain`` that ``reaches`` accepts, else a neighbouring
    float it accepts, else ``None``."""
    for digits in range(_MAX_DECIMALS + 1):
        if reaches(rounded := round(plain, digits)):
            return rounded
    up = down = plain
    for _ in range(_MAX_NUDGES):
        for candidate in (up, down):
            if reaches(candidate):
                return candidate
        up, down = math.nextafter(up, math.inf), math.nextafter(down, 0)
    return None


def _duration(start: float, end: float) -> float | None:
    """The seconds that, added to ``start``, give ``end`` exactly, if any do."""
    return _landing(end - start, lambda d: start + d == end)


def _dwells(start: float, end: float) -> list[float]:
    """One dwell from ``start`` to ``end`` exactly, or two where no one float does it.

    >>> _dwells(0.5, 2.0)
    [1.5]
    >>> first, second = _dwells(0.3, 0.9)
    >>> 0.3 + (0.9 - 0.3), (0.3 + first) + second
    (0.9000000000000001, 0.9)
    """
    whole = _duration(start, end)
    if whole is not None:
        return [whole]
    # Past half of ``end``, the rest is a difference floats hold exactly (Sterbenz).
    first = (end - start) * _SPLIT_AT
    return [first, end - (start + first)]


def _early(plain: float, reached: Callable[[float], float], at: float) -> float:
    """The largest float near ``plain`` for which ``reached`` falls short of ``at``."""
    while reached(plain) >= at:
        plain = math.nextafter(plain, 0)
    return plain


def previz_from_timeline(
    timeline: Timeline, *, space: SpaceLike | None = None
) -> dict[str, Any]:
    """The previz sequence (a JSON document) that shows what ``timeline`` shows.

    The timeline writes one target. ``space`` gives its properties' kinds, as in
    :func:`~an.timing.timeline.evaluate_timeline`: the argument, else the
    timeline's own, else the kernel default. Channels that move share their key
    times; a discrete one, or one that holds, may be keyed anywhere. Raises
    :class:`PrevizError` for the rest (see the module docstring).

    >>> channels = [
    ...     Channel("cam", "zoom", [Keyframe(0, 1.0, "ease-in-out"), Keyframe(1.5, 2.0)]),
    ...     Channel("cam", "lens", [Keyframe(0, "wide"), Keyframe(0.75, "tele")])]
    >>> timeline = Timeline(2, [Track("cam", [PlacedClip(Clip("push", 2, channels))])])
    >>> space = PropertySpace("cam", (FieldDecl("zoom", kind_from_spec("number")),))
    >>> for keyframe in previz_from_timeline(timeline, space=space)["keyframes"]:
    ...     print(keyframe)
    {'id': 'k1', 'state': {'zoom': 1.0, 'lens': 'wide'}}
    {'id': 'k2', 'state': {'zoom': 2.0, 'lens': 'tele'}, 'enter': {'duration': 1.5, 'timing': 'ease-in-out', 'fields': {'lens': {'switchAt': 0.25}}}, 'dwell': 0.5}
    """
    channels = _view_channels(timeline)
    declared = _space_of(timeline, space, channels[0].target)
    _check_writers(channels, declared)

    specs: dict[str, dict[str, Any]] = {}
    moving: dict[str, _Moving] = {}
    switching: dict[str, _Switching] = {}
    for ch in channels:
        path, kind = ch.property, declared.kind_of(ch.property)
        values = [k.value for k in ch.keyframes]
        spec = _spec_to_previz(kind, repr(path))
        for value in values:
            _check_json(repr(path), value)
        _check_values(repr(path), kind, values)
        # An undeclared object would merge key by key: declared, it is one value.
        if declared.declaration(path) or kind != DiscreteKind():
            specs[path] = spec
        elif any(isinstance(v, Mapping) for v in values):
            specs[path] = spec
        if isinstance(kind, DiscreteKind):
            switching[path] = _Switching(ch, kind)
        else:
            moving[path] = _Moving(ch, kind)

    # The order a state nests them in, so that writing the result again changes nothing.
    nested: dict[str, Any] = {}
    for ch in channels:
        _set_path(nested, ch.property, None)
    order = [path for path, _ in _fields(nested, {})]
    keyframes = _keyframes(moving, switching, timeline.duration, order=order)
    document = {
        "format": SEQUENCE_FORMAT,
        "version": SEQUENCE_VERSION,
        "space": specs,
        "keyframes": keyframes,
    }
    try:  # a deep copy, in JSON's own types (a tuple becomes a list)
        return json.loads(json.dumps(document, allow_nan=False))
    except (TypeError, ValueError) as e:
        raise PrevizError(f"a value of the timeline is not JSON: {e}") from e


def _space_of(
    timeline: Timeline, space: SpaceLike | None, target: str
) -> PropertySpace:
    if space is None:
        space = timeline.space
    if space is None:
        space = _spaces.DFLT_TIMELINE_SPACE  # by name, at call time
    if space is None or (isinstance(space, str) and space == _spaces.VALUE_TYPED):
        raise PrevizError(
            "previz interpolates by declared field kinds: pass the property space"
        )
    try:
        return space_resolver(space)(target)
    except _spaces.SpaceError as e:
        raise PrevizError(f"the property space of {target!r}: {e}") from e


def _break_times(
    moving: Mapping[str, _Moving],
    switching: Mapping[str, _Switching],
    duration: float,
) -> list[float]:
    """The times that delimit the segments: every key of a moving kind, and the changes
    of a discrete one that fall where nothing moves."""
    times = sorted({0, duration, *(t for ch in moving.values() for t in ch.times)})
    out = set(times)
    changes = {s.time for ch in switching.values() for s in ch.switches}
    for start, end in zip(times, times[1:]):
        if all(ch.piece(start, end).still for ch in moving.values()):
            out |= {t for t in changes if start < t < end}
    return sorted(out)


def _keyframes(
    moving: Mapping[str, _Moving],
    switching: Mapping[str, _Switching],
    duration: float,
    *,
    order: Sequence[str],
) -> list[dict[str, Any]]:
    everything = {**moving, **switching}

    def shown_from(t: float) -> dict[str, Any]:
        return {path: everything[path].value_at(t) for path in order}

    def keyframe(values: Mapping[str, Any], **enter: Any) -> dict[str, Any]:
        state: dict[str, Any] = {}
        for path, value in values.items():
            _set_path(state, path, value)
        kf = {"id": f"k{len(out) + 1}", "state": state}
        return {**kf, "enter": enter} if enter else kf

    def rest(until: float) -> None:
        """Dwell on the last keyframe, reached at ``arrival``, up to ``until``."""
        nonlocal arrival
        if until > arrival:
            first, *more = _dwells(arrival, until)
            out[-1]["dwell"] = first
            for dwell in more:
                arrival += first
                out.append({**keyframe(shown, duration=0), "dwell": dwell})

    out: list[dict[str, Any]] = []
    shown = shown_from(0)
    out.append(keyframe(shown))
    arrival: float = 0  # when previz's sum of durations reaches the last keyframe
    times = _break_times(moving, switching, duration)
    for start, end in zip(times, times[1:]):
        pieces = {
            path: moving[path].piece(start, end) for path in order if path in moving
        }
        after = shown_from(end)
        if not all(p.still for p in pieces.values()):
            rest(start)
            inside = {p: ch.inside(start, end) for p, ch in switching.items()}
            span = _duration(start, end)
            if span is None:  # arrive just before, and wait: the clock is exact again
                span = _early(end - start, lambda d: start + d, end)
            arrival = start + span
            shown = {
                **shown,
                **{path: piece.end for path, piece in pieces.items()},
                **{path: s.value for path, s in inside.items() if s},
            }
            fields = _switch_fields(switching, inside, start, arrival)
            late = [path for path in order if not _same(shown[path], after[path])]
            if arrival == end and all(p in switching and not inside[p] for p in late):
                # Only values that switch on arriving: no cut is needed for them.
                for path in late:
                    shown[path] = after[path]
                    if switching[path].kind.switch_at < 1:
                        fields[path] = {"switchAt": 1}
            enter: dict[str, Any] = {"duration": span}
            timing, own = _timings(pieces, f"between {start} and {end}")
            if timing != _LINEAR:
                enter["timing"] = timing
            if fields := {**own, **fields}:
                enter["fields"] = fields
            out.append(keyframe(shown, **enter))
        if not _same(shown, after):  # a jump: a cut
            rest(end)
            shown, arrival = after, end
            out.append(keyframe(shown, duration=0))
    rest(duration)
    return out


def _switch_fields(
    switching: Mapping[str, _Switching],
    inside: Mapping[str, _Switch | None],
    start: float,
    end: float,
) -> dict[str, dict[str, Any]]:
    """The ``switchAt`` of each change inside the transition previz plays from ``start``
    to ``end``; none where the field's kind already switches there."""

    def reached(switch_at: float) -> float:
        return start + switch_at * (end - start)

    out = {}
    for path, switch in inside.items():
        if switch is None:
            continue
        at, own = switch.time, switching[path].kind.switch_at
        if own < 1 and reached(own) == at:
            continue
        plain = min((at - start) / (end - start), math.nextafter(1, 0))
        switch_at = _landing(plain, lambda s: 0 < s < 1 and reached(s) == at)
        if switch_at is None:
            switch_at = _early(plain, reached, at)
            warnings.warn(
                f"{path!r} changes at {at}, which no switchAt of the move from {start} to "
                f"{end} gives exactly: it changes at {reached(switch_at)}",
                PrevizWarning,
                stacklevel=4,
            )
        out[path] = {"switchAt": switch_at}
    return out


def _timings(
    pieces: Mapping[str, _Piece], where: str
) -> tuple[str, dict[str, dict[str, Any]]]:
    """The timing most pieces share, and the fields that have their own."""
    timings = {
        path: _timing_from_easing(piece.easing, f"{path!r} {where}")
        for path, piece in pieces.items()
        if not piece.still or piece.easing is not None
    }
    if not timings:
        return _LINEAR, {}
    [(common, _)] = Counter(timings.values()).most_common(1)
    return common, {p: {"timing": t} for p, t in timings.items() if t != common}
