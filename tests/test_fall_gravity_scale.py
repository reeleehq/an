"""A scene's scale sets the pull of its falls, and a fall's gravity can be named without a dynamic solve (an#805).

``meta.px_per_metre`` (or a shot's ``solve.px_per_metre``) derives the gravity of a
``release`` and a ``topple`` from earth's g; ``solve.fall_gravity`` names it for falls
alone, so the puppet is not turned dynamic the way ``solve.gravity`` does. Unset, every
document and every fall is what it was.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from an.ir.schema import (
    DFLT_WORLD_GRAVITY,
    Meta,
    Shot,
    SolveSettings,
    gravity_from_scale,
)
from an.stage.compile import compile_args, rendered_compile_args
from an.stage.hold import DFLT_FALL_GRAVITY, _gravity
from an.stage.solve import resolve_settings

PACK = {"gravity": "down 700"}


def _shot(**solve) -> Shot:
    return Shot(id="s", solve=SolveSettings(**solve) if solve else None)


def test_unset_every_fall_keeps_the_bare_default():
    assert _gravity(_shot(), None) == (0.0, DFLT_FALL_GRAVITY)
    assert _gravity(_shot(), None, px_per_metre=None) == (0.0, DFLT_FALL_GRAVITY)


def test_the_scene_scale_derives_the_pull_of_a_fall():
    g = _gravity(_shot(), None, px_per_metre=235.0)
    assert g == (0.0, pytest.approx(DFLT_WORLD_GRAVITY * 235.0))
    assert g[1] > 2.2 * DFLT_FALL_GRAVITY


def test_precedence_fall_gravity_gravity_shot_scale_scene_scale_pack_default():
    scene = 100.0
    every = _shot(gravity="down 1", fall_gravity="down 2", px_per_metre=3.0)
    assert _gravity(every, PACK, px_per_metre=scene) == (0.0, 2.0)  # a fall's own pull wins
    assert _gravity(_shot(gravity="down 1", px_per_metre=3.0), PACK, px_per_metre=scene) == (0.0, 1.0)
    assert _gravity(_shot(px_per_metre=300.0), PACK, px_per_metre=scene)[1] == pytest.approx(gravity_from_scale(300.0))
    # the scene's measured scale is more specific than a pack shared by many scenes
    assert _gravity(_shot(), PACK, px_per_metre=scene)[1] == pytest.approx(gravity_from_scale(scene))
    assert _gravity(_shot(), PACK) == (0.0, 700.0)  # no scale: the pack's, as before
    assert _gravity(_shot(), None, px_per_metre=scene)[1] == pytest.approx(gravity_from_scale(scene))
    assert _gravity(_shot(fall_gravity="none"), None, px_per_metre=scene) is None  # a release stays in the air


def test_a_scale_survives_a_write_to_scene_md_and_back():
    from an.ir.schema import SceneIR
    from an.ir.sync import ir_to_markdown, markdown_to_ir

    scene = SceneIR(meta=Meta(px_per_metre=235.0), timeline=[_shot(px_per_metre=300.0, fall_gravity="down 2200")])
    back = markdown_to_ir(ir_to_markdown(scene))
    assert back.meta.px_per_metre == 235.0
    assert back.timeline[0].solve.px_per_metre == 300.0 and back.timeline[0].solve.fall_gravity == "down 2200"


def test_the_scale_reaches_the_render_context_the_cache_keys():
    from pathlib import Path

    from an.adapters._base import RenderContext
    from an.stage.render import context_compile_args

    ctx = RenderContext(mall={}, work_dir=Path("."), px_per_metre=235.0)
    assert context_compile_args(Shot(id="s"), ctx)["px_per_metre"] == 235.0
    assert context_compile_args(Shot(id="s"), RenderContext(mall={}, work_dir=Path(".")))["px_per_metre"] is None


def test_fall_gravity_does_not_turn_the_puppet_dynamic_but_gravity_does():
    from types import SimpleNamespace

    puppet = SimpleNamespace(rows=[])
    assert resolve_settings(_shot(fall_gravity="down 2200"), None, puppet).mode == "pose"
    assert resolve_settings(_shot(gravity="down 2200"), None, puppet).mode == "dynamic"
    assert resolve_settings(_shot(px_per_metre=235.0), None, puppet).mode == "pose"


def test_the_fields_are_checked_and_leave_no_trace_when_unset():
    with pytest.raises(ValidationError):
        SolveSettings(px_per_metre=0)
    with pytest.raises(ValidationError):
        SolveSettings(fall_gravity="sideways")
    with pytest.raises(ValidationError):
        Meta(px_per_metre=-1)
    assert "px_per_metre" not in Meta().model_dump()
    assert SolveSettings(mode="pose").model_dump() == {"mode": "pose"}
    assert SolveSettings(fall_gravity="down 9", px_per_metre=2).model_dump() == {
        "fall_gravity": "down 9",
        "px_per_metre": 2.0,
    }


def test_the_scale_reaches_the_compiler_from_the_scene_meta():
    shot = Shot(id="s")
    assert rendered_compile_args(shot, Meta(px_per_metre=235.0), {})["px_per_metre"] == 235.0
    assert rendered_compile_args(shot, Meta(), {})["px_per_metre"] is None
    assert compile_args(shot, mall={}, fps=30, width=8, height=6, px_per_metre=9.0)["px_per_metre"] == 9.0
