"""The invented cases that hold `an.timing.previz` to previz, and their vectors' generator.

`tests/fixtures/previz_vectors.json` states what PREVIZ shows: for each sequence below
(`sequences`), and for the sequence `previz_from_timeline` writes for each timeline
below (`timelines`), previz's own `compile(sequence).at(t)` at sampled times. The tests
read that file and never need node. To write it again, with a compiled previz (its
`tsc -p tsconfig.build.json` output, at or after previz `a9b3b67`, where discrete
fields switch on time)::

    PYTHONPATH=$PWD python tests/_previz_cases.py <previz dist directory>
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

from an.timing import (
    Channel,
    Clip,
    FieldDecl,
    Keyframe,
    PlacedClip,
    PropertySpace,
    Timeline,
    Track,
    kind_from_spec,
)
from an.timing.previz import previz_from_timeline, timeline_from_previz

VECTORS = Path(__file__).parent / "fixtures" / "previz_vectors.json"
#: Evenly spaced samples per case, beside those around every key and switch.
EVEN_SAMPLES = 23


def sequence(space, keyframes, **rest):
    head = {"format": "previz.sequence", "version": 1}
    return {**head, "space": space, "keyframes": keyframes, **rest}


SEQUENCES = {
    # Every kind, defaults, carry-forward (k3 omits most) and back-fill (haze).
    "every_kind": sequence(
        {
            "camera": {"kind": "orbit"},
            "lamp.yaw": {"kind": "angle"},
            "lamp.turns": {"kind": "angle", "wrap": False, "unit": "rad"},
            "scale": {"kind": "number", "space": "log"},
            "shift": {"kind": "vector"},
            "pose": {"kind": "quaternion"},
            "tint": {"kind": "color"},
            "haze": {"kind": "number"},
        },
        [
            {
                "id": "door",
                "label": "At the door",
                "state": {
                    "camera": {
                        "azimuth": 340,
                        "elevation": 12,
                        "distance": 6,
                        "target": [0, 1, 0],
                        "lens": "wide",
                    },
                    "lamp": {"yaw": 10, "turns": 0, "on": True},
                    "scale": 1,
                    "shift": [0, 0],
                    "pose": [0, 0, 0, 1],
                    "tint": "#C04",
                },
            },
            {
                "id": "table",
                "state": {
                    "camera": {"azimuth": 25, "distance": 2.5, "lens": "long"},
                    "lamp": {"yaw": 300, "turns": 9.5},
                    "scale": 8,
                    "shift": [30, -12.5],
                    "pose": [0, 0.6, 0, 0.8],
                    "tint": "#1f8f6a",
                    "haze": 0.2,
                },
            },
            {
                "id": "window",
                "dwell": 0,
                "enter": {
                    "duration": 0.75,
                    "timing": "cubic-bezier(0.3, -0.6, 0.6, 1.4)",
                },
                "state": {
                    "camera": {"elevation": 60},
                    "lamp": {"on": False},
                    "haze": 0.9,
                },
            },
        ],
        defaults={"dwell": 0.4, "transition": {"duration": 1.25, "timing": "ease"}},
        meta={"title": "Invented"},
    ),
    # Per-field timings, merged from the defaults and the keyframe.
    "field_timings": sequence(
        {"x": {"kind": "number"}, "y": {"kind": "number"}, "z": {"kind": "number"}},
        [
            {"id": "a", "state": {"x": 0, "y": 0, "z": 0}},
            {
                "id": "b",
                "state": {"x": 10, "y": 10, "z": 10},
                "enter": {
                    "duration": 2,
                    "fields": {"y": {"timing": "steps(3, start)"}},
                },
            },
            {
                "id": "c",
                "state": {"x": -3, "y": 4, "z": 1},
                "dwell": 0.3,
                "enter": {"fields": {"x": {"timing": "projective(2.5)"}}},
            },
        ],
        defaults={
            "transition": {"timing": "ease-in", "fields": {"z": {"timing": "linear"}}}
        },
    ),
    # A switch by the kind, by the transition, on arriving, and undeclared.
    "switches": sequence(
        {
            "x": {"kind": "number"},
            "page": {"kind": "discrete", "switchAt": 1},
            "mode": {"kind": "discrete", "switchAt": 0.2},
        },
        [
            {
                "id": "a",
                "state": {"x": 0, "page": "one", "mode": {"m": 1}, "note": None},
            },
            {
                "id": "b",
                "state": {"x": 5, "page": "two", "mode": {"n": 2}, "note": "hi"},
                "enter": {"duration": 1.1},
            },
            {
                "id": "c",
                "state": {"x": 6, "page": "three", "mode": 3, "note": "yo"},
                "enter": {
                    "duration": 0.7,
                    "fields": {
                        "page": {"switchAt": 0.3},
                        "mode": {"switchAt": 1},
                        "note": {"switchAt": 0.85},
                    },
                },
            },
        ],
    ),
    # Cuts: after a move, after a dwell, twice at one time, and at the very end.
    "cuts": sequence(
        {"x": {"kind": "number"}, "tint": {"kind": "color"}},
        [
            {"id": "a", "state": {"x": 0, "tint": "#102030", "shot": 1}},
            {"id": "b", "state": {"x": 4, "tint": "#405060", "shot": 2}},
            {
                "id": "c",
                "state": {"x": 9, "shot": 3},
                "enter": {"duration": 0},
                "dwell": 0.5,
            },
            {"id": "d", "state": {"x": 1, "shot": 4}, "enter": {"duration": 0}},
            {"id": "e", "state": {"x": 2, "shot": 5}, "enter": {"duration": 0}},
            {"id": "f", "state": {"x": 3}, "enter": {"duration": 0.6}},
            {"id": "g", "state": {"x": 7, "shot": 6}, "enter": {"duration": 0}},
        ],
    ),
}


def _timeline(duration, space, channels):
    clip = Clip("moves", duration, [Channel("cam", p, k) for p, k in channels.items()])
    decls = tuple(FieldDecl(p, kind_from_spec(s)) for p, s in space.items())
    space = PropertySpace("cam", decls)
    return Timeline(duration, [Track("cam", [PlacedClip(clip)])], space=space)


K = Keyframe
TIMELINES = {
    # Late first key, early last key, a property that holds while another moves, a jump.
    "holds_and_jumps": _timeline(
        4.0,
        {"x": "number", "yaw": "angle"},
        {
            "x": [K(0.5, 0, "ease-out"), K(1.25, 3), K(1.25, 8, "step"), K(3, 5)],
            "yaw": [K(1.25, 350.0, "linear"), K(2.0, 20.0)],
        },
    ),
    # Discrete keys that fall inside a move, at its end, and where nothing moves.
    "free_switches": _timeline(
        3.0,
        {
            "x": "number",
            "face": {"kind": "discrete", "switch_at": 1},
        },
        {
            "x": [K(0.0, 0.0, "ease-in-out"), K(1.0, 1.0, "ease-in"), K(2.0, 0.0)],
            "face": [K(0.0, "calm"), K(0.35, "glad"), K(2.0, "sly"), K(2.6, "calm")],
            "card": [K(0.0, "A"), K(2.8, "B")],
        },
    ),
    # Instants no sum of floats reaches (0.3 to 0.9), resting and then moving to a swap.
    "unreachable_instants": _timeline(
        2.5,
        {"x": "number", "face": {"kind": "discrete", "switch_at": 1}},
        {
            "x": [K(1.3, 0.0, "linear"), K(1.9, 6.0), K(2.5, 6.0)],
            "face": [K(0.0, "a"), K(0.3, "b"), K(0.9, "c"), K(1.9, "d")],
        },
    ),
    # A value held by a step, while a sprite swaps twice under it.
    "swaps_under_a_hold": _timeline(
        3.0,
        {"x": "number", "face": {"kind": "discrete", "switch_at": 1}},
        {
            "x": [K(0.0, 1.0, "step"), K(2.0, 4.0, "ease-in"), K(3.0, 5.0)],
            "face": [K(0.0, "a"), K(0.5, "b"), K(1.0, "c")],
        },
    ),
    # A camera whose target is a tuple, which moves like a list.
    "tuple_target": _timeline(
        1.0,
        {"eye": "orbit"},
        {
            "eye": [
                K(0.0, {"azimuth": 0, "elevation": 0, "distance": 1, "target": (0, 0)}),
                K(1.0, {"azimuth": 9, "elevation": 5, "distance": 2, "target": (4, 8)}),
            ]
        },
    ),
    # A stage timeline, in the kernel's default space: a sprite's swaps and slide.
    "stage_node": Timeline(
        1.5,
        [
            Track(
                "hero",
                [
                    PlacedClip(
                        Clip(
                            "slide",
                            1.0,
                            [
                                Channel(
                                    "hero", "x", [K(0.0, 0.0, "linear"), K(1.0, 90.0)]
                                )
                            ],
                        )
                    ),
                    PlacedClip(
                        Clip(
                            "blink",
                            1.5,
                            [Channel("hero", "eye", [K(0.0, "open"), K(0.6, "shut")])],
                        )
                    ),
                ],
            )
        ],
    ),
}


def sample_times(timeline):
    """Evenly spaced times, and every key and switch time with its two neighbours."""
    n, end = EVEN_SAMPLES, timeline.duration
    times = {end * i / n for i in range(n + 1)} | {end + 1.0}
    keys = {
        k.time
        for track in timeline.tracks
        for placed in track.clips
        for ch in placed.clip.channels
        for k in ch.keyframes
    }
    for t in keys:
        times |= {t, math.nextafter(t, math.inf)}
        if t > 0:
            times.add(math.nextafter(t, 0))
    return sorted(times)


_NODE = """
const { compile } = await import(process.argv[1]);
let text = '';
for await (const chunk of process.stdin) text += chunk;
const out = {};
for (const [name, { sequence, times }] of Object.entries(JSON.parse(text))) {
  const reel = compile(sequence);
  out[name] = times.map((t) => [t, reel.at(t)]);
}
console.log(JSON.stringify(out));
"""


def _previz_samples(dist: Path, cases):
    module = (dist / "core" / "compile.js").resolve().as_uri()
    done = subprocess.run(
        ["node", "--input-type=module", "-e", _NODE, module],
        input=json.dumps(cases),
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    return json.loads(done.stdout)


def make_vectors(dist: Path):
    given = {
        name: {"sequence": doc, "times": sample_times(timeline_from_previz(doc))}
        for name, doc in SEQUENCES.items()
    }
    written = {
        name: {"sequence": previz_from_timeline(tl), "times": sample_times(tl)}
        for name, tl in TIMELINES.items()
    }
    back = {
        name: {
            "sequence": previz_from_timeline(timeline_from_previz(doc)),
            "times": given[name]["times"],
        }
        for name, doc in SEQUENCES.items()
    }
    vectors = {}
    for group, cases in (("sequences", given), ("timelines", written), ("back", back)):
        samples = _previz_samples(dist, cases)
        vectors[group] = {
            name: {"sequence": case["sequence"], "samples": samples[name]}
            for name, case in cases.items()
        }
    return vectors


if __name__ == "__main__":
    vectors = make_vectors(Path(sys.argv[1]))
    VECTORS.write_text(json.dumps(vectors) + "\n", encoding="utf-8")
    print(f"wrote {VECTORS} ({VECTORS.stat().st_size} bytes)")
