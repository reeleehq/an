"""previz sequences to and from `an.timing` timelines (an#787).

The states are previz's own, computed by its compiler and committed
(`fixtures/previz_vectors.json`; `_previz_cases.py` holds the cases and writes it), so
each direction is held to what the other implementation shows, never to itself.
"""

from __future__ import annotations

import copy
import json
import math
import warnings

import pytest

from an.timing import (
    Channel,
    Clip,
    Keyframe,
    LoopMode,
    PlacedClip,
    PropertySpace,
    FieldDecl,
    Timeline,
    Track,
    evaluate_timeline,
    kind_from_spec,
)
from an.timing.previz import (
    PrevizError,
    PrevizWarning,
    previz_from_timeline,
    previz_state,
    timeline_from_previz,
)

from tests._previz_cases import SEQUENCES, TIMELINES, VECTORS, sequence

#: The timing contract's own tolerance, relative past 1.
TOLERANCE = 1e-9
DATA = json.loads(VECTORS.read_text(encoding="utf-8"))


def assert_same_state(got, expected, where):
    if isinstance(expected, dict):
        assert isinstance(got, dict) and got.keys() == expected.keys(), where
        for key in expected:
            assert_same_state(got[key], expected[key], f"{where}.{key}")
    elif isinstance(expected, list):
        assert len(got) == len(expected), where
        for i, (g, e) in enumerate(zip(got, expected)):
            assert_same_state(g, e, f"{where}[{i}]")
    elif isinstance(expected, (int, float)) and not isinstance(expected, bool):
        scale = max(1.0, abs(got), abs(expected))
        assert abs(got - expected) <= TOLERANCE * scale, (where, got, expected)
    else:
        assert got == expected and type(got) is type(expected), (where, got, expected)


def assert_shows(timeline, samples):
    for t, expected in samples:
        got = previz_state(evaluate_timeline(timeline, t))
        assert_same_state(got, expected, f"t={t!r}")


def test_the_vectors_are_of_these_cases():
    given = {name: case["sequence"] for name, case in DATA["sequences"].items()}
    assert given == SEQUENCES
    assert DATA["timelines"].keys() == TIMELINES.keys()


@pytest.mark.parametrize("name", SEQUENCES)
def test_a_lowered_sequence_shows_what_previz_shows(name):
    before = copy.deepcopy(SEQUENCES[name])
    assert_shows(
        timeline_from_previz(SEQUENCES[name]), DATA["sequences"][name]["samples"]
    )
    assert SEQUENCES[name] == before


@pytest.mark.parametrize("name", TIMELINES)
def test_previz_shows_what_the_timeline_shows(name):
    case = DATA["timelines"][name]
    assert previz_from_timeline(TIMELINES[name]) == case["sequence"]
    assert_shows(TIMELINES[name], case["samples"])


@pytest.mark.parametrize("name", SEQUENCES)
def test_a_sequence_round_trips(name):
    timeline = timeline_from_previz(SEQUENCES[name])
    back = previz_from_timeline(timeline)
    # What previz itself shows for the sequence that came back is the original's.
    assert back == DATA["back"][name]["sequence"]
    assert_shows(timeline, DATA["back"][name]["samples"])
    # And the two forms have settled: another round changes nothing.
    again = timeline_from_previz(back)
    assert previz_from_timeline(again) == back


@pytest.mark.parametrize("name", TIMELINES)
def test_a_timeline_round_trips(name):
    back = timeline_from_previz(previz_from_timeline(TIMELINES[name]))
    assert back.duration == TIMELINES[name].duration
    assert_shows(back, DATA["timelines"][name]["samples"])


def test_the_authored_settings_come_back():
    back = previz_from_timeline(timeline_from_previz(SEQUENCES["field_timings"]))
    assert [kf.get("enter") for kf in back["keyframes"]] == [
        None,
        {
            "duration": 2,
            "timing": "ease-in",
            "fields": {"y": {"timing": "steps(3, start)"}, "z": {"timing": "linear"}},
        },
        {
            "duration": 1,
            "timing": "projective(2.5)",
            "fields": {"y": {"timing": "ease-in"}, "z": {"timing": "linear"}},
        },
    ]
    back = previz_from_timeline(timeline_from_previz(SEQUENCES["switches"]))
    assert back["space"] == SEQUENCES["switches"]["space"]
    assert (
        back["keyframes"][2]["enter"] == SEQUENCES["switches"]["keyframes"][2]["enter"]
    )


def test_a_duration_no_float_sum_reaches_is_off_by_a_rounding_error():
    channel = Channel("v", "x", [Keyframe(0.3, 0.0), Keyframe(0.9, 1.0)])
    timeline = Timeline(0.9, [Track("v", [PlacedClip(Clip("c", 0.9, [channel]))])])
    back = timeline_from_previz(previz_from_timeline(timeline))
    assert back.duration == pytest.approx(0.9, abs=1e-15)
    for t in (0.0, 0.3, 0.45, 0.6, 0.89, 0.9):
        got = evaluate_timeline(back, t)[("view", "x")]
        assert got == pytest.approx(
            evaluate_timeline(timeline, t)[("v", "x")], abs=1e-12
        )


# ---------------------------------------------------------------- refusals


def moved(enter=None, space=None, a=None, b=None, **rest):
    """A two-keyframe sequence of `x`, with the given parts."""
    return sequence(
        {"x": {"kind": "number"}} if space is None else space,
        [
            {"id": "a", "state": a or {"x": 0}},
            {"id": "b", "state": b or {"x": 1}, "enter": enter or {}},
        ],
        **rest,
    )


SLICE = {"of": "ease-in-out", "slice": [0, 0.5]}


@pytest.mark.parametrize(
    "doc, says",
    [
        (moved({"timing": SLICE}), "sliced timing"),
        (moved({"fields": {"x": {"timing": SLICE}}}), "sliced timing"),
        (moved(defaults={"transition": {"timing": SLICE}}), "sliced timing"),
        (moved({"route": "arc"}), "route 'arc'"),
        (moved(loop=True), "loops"),
        (moved({"timing": "ease_in"}), "'ease_in'"),
        (moved({"timing": "steps(0)"}), "keyframe 'b'"),
        (moved({"duration": -1}), "duration"),
        (moved({"fields": {"x": {"switchAt": 0}}}), "switchAt"),
        (moved({"speed": 2}), "'speed'"),
        (moved(space={"x": {"kind": "spline"}}), "spline"),
        (
            moved(space={"x": {"kind": "color", "space": "srgb"}}),
            "color takes no space",
        ),
        (moved(space={"x": {"kind": "number"}, "x.y": {"kind": "number"}}), "inside"),
        (moved(b={"x": "far"}), "finite number"),
        (moved(b={"x": 1, "y": {"z": 1}}, a={"x": 0, "y": 2}), "declare it 'discrete'"),
        (moved(b={"x.y": 1}), "path"),
        (moved({"duration": 0}), "lasts 0 seconds"),
        (
            moved(space={"x": {"kind": "vector"}}, a={"x": [0]}, b={"x": [0, 1]}),
            "changes length",
        ),
        (
            moved(
                {"fields": {"x": {"switchAt": 0.2}}},
                space={"x": {"kind": "orbit"}},
                a={"x": {"azimuth": 0, "elevation": 0, "distance": 1, "lens": "a"}},
                b={"x": {"lens": "b"}},
            ),
            "lens",
        ),
        ({**moved(), "version": 2}, "version 2"),
    ],
)
def test_a_sequence_it_cannot_say_is_refused(doc, says):
    with pytest.raises(PrevizError, match=says):
        timeline_from_previz(doc)


def test_an_overlay_is_refused():
    doc = moved()
    doc["keyframes"][0]["overlays"] = [{"text": "Hello"}]
    with pytest.raises(PrevizError, match="overlays"):
        timeline_from_previz(doc)


@pytest.mark.parametrize(
    "fields, says",
    [
        ({"x": {"switchAt": 0.2}}, "never switches"),
        ({"note": {"timing": "ease"}}, "reads no timing"),
        ({"nope": {"timing": "ease"}}, "matches no field"),
    ],
)
def test_what_previz_ignores_is_ignored_aloud(fields, says):
    doc = moved({"fields": fields}, a={"x": 0, "note": 1}, b={"x": 1, "note": 2})
    with pytest.warns(PrevizWarning, match=says):
        got = timeline_from_previz(doc)
    del doc["keyframes"][1]["enter"]
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert got == timeline_from_previz(doc)


NUMBERS = PropertySpace("n", (FieldDecl("*", kind_from_spec("number")),))


def view(*channels, duration=2.0, clip=None, placed=None, space=NUMBERS):
    made = Clip("c", duration, list(channels), **(clip or {}))
    return Timeline(duration, [Track("v", [PlacedClip(made, **(placed or {}))])], space)


def line(prop="x", *times, easing=None, target="v"):
    keys = [Keyframe(t, float(i), easing) for i, t in enumerate(times or (0.0, 2.0))]
    return Channel(target, prop, keys)


@pytest.mark.parametrize(
    "timeline, says",
    [
        (view(line("x"), line("y", 0.0, 1.0, 2.0)), "sliced timing"),
        (view(line(easing="ease_in_out")), "own curve"),
        (view(line(easing=(0.1, 0.2, 0.3, 0.4))), "own curve"),
        (view(line(), clip={"loop_mode": LoopMode.LOOP}), "loops"),
        (view(line(), placed={"start_time": 1.0}), "starts at 1.0"),
        (view(line(), placed={"speed": 2.0}), "speed"),
        (view(line(), placed={"duration": 1.0}), "is cut to"),
        (view(line(), placed={"blend_in": 0.1}), "blends"),
        (view(line(), line()), "priority"),
        (view(line("x"), line("x.y")), "inside"),
        (view(line(), line(target="w")), "one view"),
        (view(line("x", 0.0, 3.0)), "outside"),
        (view(line(), space="value-typed"), "declared field kinds"),
        (
            view(
                line(),
                space=PropertySpace(
                    "s",
                    (
                        FieldDecl(
                            "x", kind_from_spec({"kind": "color", "space": "srgb"})
                        ),
                    ),
                ),
            ),
            "srgb",
        ),
        (
            view(
                line(),
                Channel(
                    "v", "s", [Keyframe(t, v) for t, v in ((0, 1), (0.5, 2), (1, 3))]
                ),
                space=PropertySpace("s", (FieldDecl("x", kind_from_spec("number")),)),
            ),
            "changes 2 times",
        ),
        (
            view(
                Channel("v", "s", [Keyframe(0.0, math.nan)]),
                space=PropertySpace("s"),
            ),
            "not JSON",
        ),
    ],
)
def test_a_timeline_it_cannot_say_is_refused(timeline, says):
    with pytest.raises(PrevizError, match=says):
        previz_from_timeline(timeline)


def test_a_state_has_one_target():
    with pytest.raises(PrevizError, match="one target"):
        previz_state({("a", "x"): 1, ("b", "x"): 1})
