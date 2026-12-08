"""``topple``: a rigid body falling over about its foot, knocking the next (:mod:`an.stage.topple`).

The scene this was built for (the user, 2026-11-10): "he trips over one of the
camera's legs, which then falls on Napoleon, who tips over, his sword ending up
gouging the right eye of Hannibal". Here: stands from the hold fixture (a box
80 x 150 units with a socket above it, holding the stick sideways).
"""

from __future__ import annotations

import math
import warnings

import pytest

from tests._hold_fixture import K, make_project, scene

from an.stage.compile import compile_shot
from an.stage.timeline import evaluate_timeline, screen_position, timeline_from_scene
from an.stage.topple import ToppleError

W, H = 640, 480
FLOOR = 200.0
#: The stand's box, in its node's frame (80 x 150 units, anchored at its foot).
BOX = [(sx * 40.0 * K, -sy * 150.0 * K) for sx in (-1, 1) for sy in (0, 1)]


def _entities(*, b_at=60.0, stick=True, c_at=None):
    lines = [
        "- {kind: prop, id: a, store: props, ref: stand, stage: {at: [-100, 200]}}",
        f"- {{kind: prop, id: b, store: props, ref: stand, stage: {{at: [{b_at}, 200]}}}}",
    ]
    if c_at is not None:
        x, y = c_at
        lines.append(
            f"- {{kind: prop, id: c, store: props, ref: stand, stage: {{at: [{x}, {y}]}}}}"
        )
    if stick:
        lines.append(
            "- {kind: prop, id: stick, store: props, ref: stick, stage: {at: [-100, 0], scale: 0.5, after: a}, overrides: {held_by: a@hand}}"
        )
    return "\n".join(lines) + "\n"


def _compile(tmp_path, actions, **kw):
    project = make_project(
        tmp_path / "p",
        scene(
            actions,
            entities=_entities(**kw),
            shot="duration: 4.0\nsolve: {ground: 200}",
        ),
    )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return compile_shot(
            project.scene.timeline[0], project.mall, fps=24, width=W, height=H
        )


def _stage(doc, path, t, point=(0.0, 0.0)):
    pose = evaluate_timeline(timeline_from_scene(doc), t)
    x, y = screen_position(doc, path, pose=pose, point=point)
    return (x - W / 2.0, y - H / 2.0)


def _events(doc):
    return [(e["event"], e["item"]) for e in doc.meta.extensions["topple"]["events"]]


def test_a_pushed_stand_falls_onto_its_side_and_carries_what_it_holds(tmp_path):
    doc = _compile(
        tmp_path, "- {kind: topple, body: a, toward: right, push: 3.0, start: 0.5}"
    )
    assert _events(doc)[0] == ("topple", "a") and ("land", "a") in _events(doc)
    rot = evaluate_timeline(timeline_from_scene(doc), 3.9)[("a", "rotation")]
    assert rot == pytest.approx(math.pi / 2, abs=0.03)  # on its right side
    lowest = max(_stage(doc, "a", 3.9, point=c)[1] for c in BOX)
    assert lowest == pytest.approx(FLOOR, abs=1.5)
    # Before it starts it has not moved; the stick in its socket turns with it.
    assert _stage(doc, "a", 0.4) == pytest.approx((-100.0, 200.0), abs=1e-3)

    def heading(t):
        (x0, y0), (x1, y1) = _stage(doc, "stick", t), _stage(
            doc, "stick", t, point=(0.0, 10.0)
        )
        return math.atan2(y1 - y0, x1 - x0)

    assert math.remainder(heading(3.9) - heading(0.4), 2 * math.pi) == pytest.approx(
        rot, abs=0.03
    )


def test_a_push_too_weak_to_tip_it_is_refused_with_the_push_it_needs(tmp_path):
    with pytest.raises(ToppleError, match=r"rocks back.*`push:` at least"):
        _compile(
            tmp_path, "- {kind: topple, body: a, toward: right, push: 0.2, start: 0.5}"
        )


def test_one_body_knocks_the_next_over_when_it_reaches_it(tmp_path):
    doc = _compile(
        tmp_path,
        "- {kind: topple, id: first, body: a, toward: right, push: 3.0, start: 0.5}\n"
        "- {kind: topple, body: b, toward: right, after: first, knock: 1.5}",
    )
    events = doc.meta.extensions["topple"]["events"]
    hit = next(e for e in events if e["event"] == "hit")
    start_b = next(e for e in events if e["event"] == "topple" and e["item"] == "b")
    assert hit["on"] == "b" and start_b["at"] == pytest.approx(hit["at"])
    assert evaluate_timeline(timeline_from_scene(doc), 3.9)[("b", "rotation")] > 1.0


def test_a_knocked_body_out_of_reach_says_how_close_it_came(tmp_path):
    with pytest.raises(ToppleError, match="never touches"):
        _compile(
            tmp_path,
            "- {kind: topple, id: first, body: a, toward: right, push: 3.0, start: 0.5}\n"
            "- {kind: topple, body: b, toward: right, after: first}",
            b_at=400.0,
        )


def test_a_point_stops_on_its_target_or_the_body_is_told_where_to_stand(tmp_path):
    # The top right corner of a's box sweeps a circle about its right foot (x -100 + 40K, y 200).
    foot = (-100.0 + 40.0 * K, FLOOR)
    corner = (-100.0 + 40.0 * K, FLOOR - 150.0 * K)
    radius = math.hypot(corner[0] - foot[0], corner[1] - foot[1])
    angle = math.radians(50.0)
    target = (foot[0] + radius * math.sin(angle), foot[1] - radius * math.cos(angle))
    doc = _compile(
        tmp_path,
        "- {kind: topple, body: a, toward: right, push: 3.0, start: 0.5, "
        f"point: 'a@1.0,0.0', until: 'world@{target[0]:.3f},{target[1]:.3f}'}}",
        stick=False,
    )
    assert ("pin", "a") in _events(doc)
    tip = _stage(doc, "a", 3.9, point=BOX[3])
    assert tip == pytest.approx(target, abs=1.0)
    with pytest.raises(ToppleError, match=r"Move 'a' about \d+ px"):
        _compile(
            tmp_path / "off",
            "- {kind: topple, body: a, toward: right, push: 3.0, start: 0.5, "
            f"point: 'a@1.0,0.0', until: 'world@{target[0] + 30:.3f},{target[1]:.3f}'}}",
            stick=False,
        )


def _hand_after(doc, entity, x, t):
    """Where ``entity``'s ``hand`` bone (250 units above its foot at ``x``) is at ``t``: turned about its right foot."""
    pivot = (x + 40.0 * K, FLOOR)
    hand = (x, FLOOR - 250.0 * K)
    a = evaluate_timeline(timeline_from_scene(doc), t)[(entity, "rotation")]
    dx, dy = hand[0] - pivot[0], hand[1] - pivot[1]
    return (
        pivot[0] + math.cos(a) * dx - math.sin(a) * dy,
        pivot[1] + math.sin(a) * dx + math.cos(a) * dy,
    )


def test_a_point_and_its_target_may_be_bones_of_the_rigs(tmp_path):
    # `a@hand` is a bone no part is drawn on (a landmark), as a figurine's eye is:
    # 250 units above the foot. Standing b at x -100 + 80K puts its own hand on
    # the circle a's hand sweeps about a's right foot (x -100 + 40K).
    b_at = -100.0 + 80.0 * K
    doc = _compile(
        tmp_path,
        "- {kind: topple, body: a, toward: right, push: 3.0, start: 0.5, "
        "point: 'a@hand', until: 'b@hand'}",
        b_at=b_at,
        stick=False,
    )
    assert ("pin", "a") in _events(doc)
    assert _hand_after(doc, "a", -100.0, 3.9) == pytest.approx(
        (b_at, FLOOR - 250.0 * K), abs=1.0
    )
    with pytest.raises(ToppleError, match=r"'nose' is not a bone of 'a'"):
        _compile(
            tmp_path / "unknown",
            "- {kind: topple, body: a, toward: right, push: 3.0, start: 0.5, "
            "point: 'a@nose', until: 'b@hand'}",
            b_at=b_at,
            stick=False,
        )


# --- an#807: the shove (slide) and the rest (rests_on) -------------------------


def _slide_actions(**kw):
    extra = "".join(f", {k}: {v}" for k, v in kw.items())
    return (
        "- {kind: topple, id: first, body: a, toward: right, push: 3.0, start: 0.5}\n"
        f"- {{kind: topple, body: b, toward: right, after: first, knock: 1.5{extra}}}"
    )


def _topple_report(doc, body):
    return next(
        t for t in doc.meta.extensions["topple"]["topples"] if t["body"] == body
    )


def test_slide_distance_is_the_friction_stopping_distance():
    from an.stage.topple import slide_distance

    assert slide_distance(200.0, 0.5, 1000.0) == pytest.approx((40.0, 0.4))
    assert slide_distance(-200.0, 0.5, 1000.0)[0] == pytest.approx(-40.0)


def test_a_shoved_body_slides_along_its_floor_before_it_tips(tmp_path):
    plain = _compile(tmp_path / "plain", _slide_actions())
    slid = _compile(tmp_path / "slid", _slide_actions(slide=0.5, shove=1.0))
    p, s = _topple_report(plain, "b"), _topple_report(slid, "b")
    # The tip starts later, and its pivot (the foot) has moved right by the slide.
    assert s["start"] > p["start"]
    assert s["pivot"][0] > p["pivot"][0] + 1.0
    assert s["pivot"][1] == pytest.approx(p["pivot"][1], abs=0.5)  # along the floor
    events = [(e["event"], e["item"]) for e in slid.meta.extensions["topple"]["events"]]
    assert ("slide", "b") in events and ("land", "b") in events
    assert s["slide_px"] > 1.0 and s["start"] - p["start"] > 0.0
    # Mid-slide it has moved along the floor but not yet turned.
    t_hit = next(
        e["at"]
        for e in slid.meta.extensions["topple"]["events"]
        if e["event"] == "slide"
    )
    mid = (t_hit + s["start"]) / 2.0
    assert _stage(slid, "b", mid)[0] > _stage(slid, "b", t_hit - 0.01)[0] + 0.5
    assert evaluate_timeline(timeline_from_scene(slid), mid)[
        ("b", "rotation")
    ] == pytest.approx(0.0, abs=1e-6)
    # No slide asked: byte-for-byte what it was (no ``slide`` event).
    assert ("slide", "b") not in _events(plain)


def test_more_friction_slides_less(tmp_path):
    grip = _compile(tmp_path / "g", _slide_actions(slide=2.0, shove=1.0))
    ice = _compile(tmp_path / "i", _slide_actions(slide=0.2, shove=1.0))
    assert _topple_report(ice, "b")["pivot"][0] > _topple_report(grip, "b")["pivot"][0]


def test_slide_without_a_knocker_is_refused(tmp_path):
    with pytest.raises(ToppleError, match="`slide` needs `after`"):
        _compile(
            tmp_path,
            "- {kind: topple, body: a, toward: right, push: 3.0, start: 0.5, slide: 0.5}",
        )


def test_the_scene_4_case_a_shove_lands_the_tip_from_where_the_body_stood(tmp_path):
    """The target sits on the circle b's corner sweeps about the foot b is shoved TO, not the one it stood on."""
    shoved = _topple_report(
        _compile(tmp_path / "probe", _slide_actions(slide=0.5, shove=1.0)), "b"
    )
    foot = tuple(shoved["pivot"])  # where the shove left its right foot
    corner = (foot[0], FLOOR - 150.0 * K)  # b's top right corner, still over that foot
    radius = FLOOR - corner[1]
    angle = math.radians(50.0)
    target = (foot[0] + radius * math.sin(angle), foot[1] - radius * math.cos(angle))
    pin = f"point: 'b@1.0,0.0', until: 'world@{target[0]:.3f},{target[1]:.3f}'"
    # Where it stood, the target is off the circle: the old answer was "move the body".
    with pytest.raises(ToppleError, match=r"Move 'b' about \d+ px"):
        _compile(
            tmp_path / "no",
            _slide_actions(
                **{
                    "point": "'b@1.0,0.0'",
                    "until": f"'world@{target[0]:.3f},{target[1]:.3f}'",
                }
            ),
        )
    doc = _compile(
        tmp_path / "yes",
        _slide_actions(slide=0.5, shove=1.0).replace(
            "slide: 0.5", "slide: 0.5, " + pin
        ),
    )
    assert ("pin", "b") in _events(doc)
    assert _stage(doc, "b", 3.9, point=BOX[3]) == pytest.approx(target, abs=1.5)


def test_a_body_comes_to_rest_on_the_one_it_falls_across(tmp_path):
    # a falls right over b, which stays put: a's far end stops on b's top (150K px up), not the floor.
    on_floor = _compile(
        tmp_path / "f",
        "- {kind: topple, body: a, toward: right, push: 3.0, start: 0.5}",
        b_at=-10.0,
    )
    on_b = _compile(
        tmp_path / "b",
        "- {kind: topple, body: a, toward: right, push: 3.0, start: 0.5, rests_on: b}",
        b_at=-10.0,
    )
    land = next(
        e for e in on_b.meta.extensions["topple"]["events"] if e["event"] == "land"
    )
    assert land["on"] == "b"
    angle_floor, angle_b = (
        _topple_report(on_floor, "a")["angle"],
        _topple_report(on_b, "a")["angle"],
    )
    assert 0.0 < angle_b < angle_floor  # it stops short of the floor, resting across b
    # And it really rests ON b: no corner of a is below b's top, and a touches it.
    top = FLOOR - 150.0 * K
    lowest_end = max(_stage(on_b, "a", 3.9, point=c)[1] for c in BOX)
    assert lowest_end > top - 1.0  # a's far end reached b's top level
    assert all(_stage(on_b, "a", 3.9, point=c)[1] <= FLOOR + 1.5 for c in BOX)


def test_a_narrow_support_under_the_middle_of_the_falling_side_stops_it_too(tmp_path):
    # b stands under the middle of a's falling side, farther than a's top corner would reach it.
    doc = _compile(
        tmp_path,
        "- {kind: topple, body: a, toward: right, push: 3.0, start: 0.5, rests_on: b}",
        b_at=-100.0 + 40.0 * K + 75.0 * K,
    )
    angle = _topple_report(doc, "a")["angle"]
    assert 0.0 < angle < 85.0  # it did not lie through b (a flat fall is 90)


def test_a_support_that_is_not_in_the_shot_is_refused(tmp_path):
    with pytest.raises(ToppleError, match="names no entity"):
        _compile(
            tmp_path,
            "- {kind: topple, body: a, toward: right, push: 3.0, start: 0.5, rests_on: ghost}",
        )


def test_rests_on_a_body_that_topples_or_overlaps_is_refused(tmp_path):
    with pytest.raises(ToppleError, match="topples itself"):
        _compile(
            tmp_path / "t",
            "- {kind: topple, id: first, body: a, toward: right, push: 3.0, start: 0.5, rests_on: b}\n"
            "- {kind: topple, body: b, toward: right, after: first}",
        )
    with pytest.raises(ToppleError, match="already overlaps"):
        _compile(
            tmp_path / "o",
            "- {kind: topple, body: a, toward: right, push: 3.0, start: 0.5, rests_on: b}",
            b_at=-100.0,
        )


def test_support_height_is_the_top_edge_over_x_else_the_floor():
    from an.stage.topple import support_height

    block = [(0.0, 100.0), (50.0, 100.0), (50.0, 150.0), (0.0, 150.0)]
    assert support_height(25.0, block, 150.0) == 100.0
    assert support_height(80.0, block, 150.0) == 150.0


# --- an#807: a slide through a body in its way ---------------------------------


@pytest.mark.parametrize(
    "gap, depth, struck",
    [
        (0.5, 0.0, True),  # c stands half the slide beyond b's side, on its floor
        (3.0, 0.0, False),  # out of reach
        (0.5, -60.0, False),  # farther back: another floor line
    ],
)
def test_a_slide_through_a_body_on_the_same_floor_is_reported(
    tmp_path, gap, depth, struck
):
    actions = _slide_actions(slide=0.2, shove=1.0)
    slid = _topple_report(_compile(tmp_path / "probe", actions), "b")["slide_px"]
    c_at = (60.0 + 80.0 * K + gap * slid, 200.0 + depth)
    doc = _compile(tmp_path / "c", actions, c_at=c_at)
    assert _topple_report(doc, "b").get("slides_into", []) == (["c"] if struck else [])
    assert _topple_report(doc, "b")["slide_px"] == slid  # reported, not stopped


def test_the_slide_through_warning_names_both_bodies(tmp_path):
    actions = _slide_actions(slide=0.2, shove=1.0)
    slid = _topple_report(_compile(tmp_path / "probe", actions), "b")["slide_px"]
    project = make_project(
        tmp_path / "p",
        scene(
            actions,
            entities=_entities(c_at=(60.0 + 80.0 * K + 0.5 * slid, 200.0)),
            shot="duration: 4.0\nsolve: {ground: 200}",
        ),
    )
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always")
        compile_shot(
            project.scene.timeline[0], project.mall, fps=24, width=W, height=H
        )
    (msg,) = [str(w.message) for w in seen if "slides" in str(w.message)]
    assert "'b' slides" in msg and "'c'" in msg


# --- an#807: a slide off what it stands on -------------------------------------


@pytest.mark.parametrize(
    "offset, off",
    [
        (0.0, True),  # the support is only as wide as a stand, and b slides past it
        (None, False),  # no support drawn: b stands on the floor
    ],
)
def test_a_slide_off_the_body_it_stands_on_is_reported(tmp_path, offset, off):
    actions = _slide_actions(slide=0.2, shove=1.0)
    slid = _topple_report(_compile(tmp_path / "probe", actions), "b")["slide_px"]
    assert slid > 40.0 * K  # farther than half the support's width
    # c is a stand placed so that its top is b's floor line
    c_at = None if offset is None else (60.0 + offset, 200.0 + 150.0 * K)
    doc = _compile(tmp_path / "c", actions, c_at=c_at)
    report = _topple_report(doc, "b")
    assert report.get("slides_off") == ("c" if off else None)
    assert "slides_into" not in report
    assert report["slide_px"] == slid
