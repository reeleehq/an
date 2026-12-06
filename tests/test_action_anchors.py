"""Actions timed by a hold or topple event (an#814): ``at: {when: stick, event: land}``.

Built on the hold fixture: a figure lets a stick fall, and a ``set`` of the stand's
scale, a ``release`` and a tween's ``start`` follow the stick's ``land`` event instead
of a second copied from the report. The shot is compiled without the anchored actions
first, so an anchor cannot be the cause of the event it waits on.
"""

from __future__ import annotations

import math
import warnings

import pytest

from tests._hold_fixture import make_project, scene

from an.action_anchors import ActionAnchorError
from an.ir.sync import ir_to_markdown, markdown_to_ir
from an.stage.compile import compile_shot
from an.stage.timeline import evaluate_timeline, timeline_from_scene

W, H = 640, 480
DROP = "- {kind: grasp, by: fig/arm_r, item: stick, start: 0.5}\n- {kind: release, item: stick, at: 2.0}\n"


def _compile(tmp_path, actions):
    project = make_project(tmp_path / "p", scene(actions))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return project, compile_shot(project.scene.timeline[0], project.mall, fps=24, width=W, height=H)


def _land(doc):
    return [e for e in doc.meta.extensions["solve"]["holds"]["events"] if e["event"] == "land" and e["item"] == "stick"][0]["at"]


def _pose(doc, t):
    return evaluate_timeline(timeline_from_scene(doc), t)


def test_a_set_follows_the_event_it_names(tmp_path):
    _, doc = _compile(tmp_path, DROP + "- {kind: set, target: stand, property: scale_x, value: -1.0, at: {when: stick, event: land}}")
    land = _land(doc)
    (report,) = doc.meta.extensions["action_anchors"]
    assert report["seconds"] == pytest.approx(land, abs=1e-3) and report["at"] == "actions/2/at"
    assert _pose(doc, land - 0.1).get(("stand", "scale_x")) != -1.0
    assert _pose(doc, land + 0.1)[("stand", "scale_x")] == -1.0


def test_the_offset_and_a_tween_start_follow_it_too(tmp_path):
    actions = DROP + "- {kind: tween, target: stand, property: rotation, from: 0.0, to: 0.3, duration: 0.5, start: {when: stick, event: land, offset: 0.25}}"
    _, doc = _compile(tmp_path, actions)
    land = _land(doc)
    assert doc.meta.extensions["action_anchors"][0]["seconds"] == pytest.approx(land + 0.25, abs=1e-3)
    assert _pose(doc, land + 0.2).get(("stand", "rotation"), 0.0) == pytest.approx(0.0, abs=1e-6)  # not started yet
    assert _pose(doc, land + 0.25 + 0.5)[("stand", "rotation")] == pytest.approx(0.3, abs=1e-3)


def test_an_event_that_does_not_happen_refuses_and_says_what_the_shot_has(tmp_path):
    with pytest.raises(ActionAnchorError, match="does not happen|no events"):
        _compile(tmp_path, DROP + "- {kind: set, target: stand, property: scale_x, value: -1.0, at: {when: stick, event: pin}}")


def test_an_action_cannot_cause_the_event_it_waits_for(tmp_path):
    # the stick is held until the release that waits for the stick's own landing
    actions = "- {kind: grasp, by: fig/arm_r, item: stick, start: 0.5}\n- {kind: release, item: stick, at: {when: stick, event: land}}"
    with pytest.raises(ActionAnchorError, match="cannot cause the event"):
        _compile(tmp_path, actions)


def test_anchors_chain_in_order_a_release_on_a_grasp_then_a_set_on_its_landing(tmp_path):
    actions = (
        "- {kind: grasp, by: fig/arm_r, item: stick, start: 0.5}\n"
        "- {kind: release, item: stick, at: {when: stick, event: grasp, offset: 1.5}}\n"
        "- {kind: set, target: stand, property: scale_x, value: -1.0, at: {when: stick, event: land}}"
    )
    _, doc = _compile(tmp_path, actions)
    release, land = doc.meta.extensions["action_anchors"]
    assert release["seconds"] < land["seconds"]
    events = {e["event"]: e["at"] for e in doc.meta.extensions["solve"]["holds"]["events"] if e["item"] == "stick"}
    assert release["seconds"] == pytest.approx(events["release"], abs=1 / 24 + 1e-3)  # the hold snaps it to a frame
    assert land["seconds"] == pytest.approx(events["land"], abs=1e-3)


def test_an_event_that_moves_once_the_anchored_actions_run_is_reported_as_feedback():
    from types import SimpleNamespace

    from an.action_anchors import compile_with_anchors
    from an.ir.schema import SetAction, Shot

    def fake(shot):
        moved = any(getattr(a, "anchor", None) is None and a.kind == "set" for a in shot.actions)
        events = [{"item": "a", "event": "pin", "at": 2.0 + (0.5 if moved else 0.0)}]
        return SimpleNamespace(meta=SimpleNamespace(extensions={"topple": {"events": events}}))

    shot = Shot(id="s", actions=[SetAction(target="b", property="p", value=1, anchor={"when": "a", "event": "pin"})])
    with pytest.raises(ActionAnchorError, match="moved from 2.000 s to 2.500 s"):
        compile_with_anchors(shot, fake, fps=24)


def test_an_anchor_inside_a_composite_refuses_and_says_why(tmp_path):
    actions = DROP + "- {kind: parallel, children: [{kind: set, target: stand, property: scale_x, value: -1.0, at: 0.0, anchor: {when: stick, event: land}}]}"
    with pytest.raises(ActionAnchorError, match="top-level"):
        _compile(tmp_path, actions)


def test_a_crossing_anchor_is_for_sound_cues_not_actions(tmp_path):
    from an.ir.sync import SceneMarkdownError

    with pytest.raises(SceneMarkdownError, match="hold or topple event"):
        make_project(tmp_path / "p", scene(DROP + "- {kind: set, target: stand, property: scale_x, value: -1.0, at: {when: stand, reaches: {y: 5}}}"))


def test_the_anchor_survives_a_write_to_scene_md_and_back(tmp_path):
    actions = (
        DROP
        + "- {kind: set, target: stand, property: scale_x, value: -1.0, at: {when: stick, event: land, offset: 0.1}}\n"
        + "- {kind: tween, target: stand, property: rotation, from: 0.0, to: 0.3, duration: 0.5, start: {when: stick, event: land}}"
    )
    project = make_project(tmp_path / "p", scene(actions))
    again = markdown_to_ir(ir_to_markdown(project.scene))
    assert again.timeline[0].model_dump() == project.scene.timeline[0].model_dump()
    text = ir_to_markdown(project.scene)
    assert "event: land" in text and "offset: 0.1" in text


def test_a_shot_with_no_anchor_compiles_exactly_as_before(tmp_path):
    _, doc = _compile(tmp_path, DROP)
    assert "action_anchors" not in doc.meta.extensions
    assert math.isfinite(_land(doc))


def test_validate_says_an_event_that_never_happens_is_an_error(tmp_path):
    from an.ir.validate import validate_semantic

    project = make_project(tmp_path / "p", scene(DROP + "- {kind: set, target: stand, property: scale_x, value: -1.0, at: {when: stick, event: pin}}"))
    report = validate_semantic(
        project.scene,
        available_props=project.mall["props"],
        available_environments=project.mall["environments"],
        only={"action_event"},
    )
    errors = [f.description for f in report.findings if f.severity == "error"]
    assert any("pin" in e and "actions/2/at" in e for e in errors), errors


def test_a_set_lands_on_the_frame_a_topple_pins(tmp_path):
    """The issue's scene: a state change on the frame a toppled body's point pins."""
    from tests.test_topple import FLOOR, K, _entities

    b_at = -100.0 + 80.0 * K
    topple = "- {kind: topple, body: a, toward: right, push: 3.0, start: 0.5, point: 'a@hand', until: 'b@hand'}\n"
    anchored = "- {kind: set, target: b, property: scale_x, value: -1.0, at: {when: a, event: pin}}"
    project = make_project(
        tmp_path / "p",
        scene(topple + anchored, entities=_entities(b_at=b_at, stick=False), shot="duration: 4.0\nsolve: {ground: 200}"),
    )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        doc = compile_shot(project.scene.timeline[0], project.mall, fps=24, width=W, height=H)
    pin = [e for e in doc.meta.extensions["topple"]["events"] if e["event"] == "pin" and e["item"] == "a"][0]["at"]
    assert doc.meta.extensions["action_anchors"][0]["seconds"] == pytest.approx(pin, abs=1e-3)
    assert _pose(doc, pin - 0.1).get(("b", "scale_x")) != -1.0
    assert _pose(doc, pin + 0.1).get(("b", "scale_x")) == -1.0


def test_only_a_tweens_start_and_a_sets_or_releases_at_take_an_event(tmp_path):
    from an.ir.sync import SceneMarkdownError

    for n, line in enumerate((
        "- {kind: grasp, by: fig/arm_r, item: stick, start: {when: stick, event: land}}",
        "- {kind: set, target: stand, property: scale_x, value: -1.0, at: {when: stick, event: land, shot: other}}",
    )):
        with pytest.raises(SceneMarkdownError):
            make_project(tmp_path / str(n) / "p", scene(DROP + line))


def test_an_anchored_action_opens_nothing_in_the_first_frame():
    from an.continuity import opened_channels
    from an.ir.schema import SetAction, Shot

    anchored = SetAction(target="b", property="scale_x", value=1, anchor={"when": "a", "event": "pin"})
    plain = SetAction(target="b", property="scale_x", value=1)
    assert opened_channels(Shot(id="s", actions=[anchored]), fps=24) == set()
    assert opened_channels(Shot(id="s", actions=[plain]), fps=24) != set()
