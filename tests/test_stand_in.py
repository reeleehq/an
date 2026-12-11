"""A prop that stands in for a part of another entity keeps its size (an#810).

The fixture is the core corpus's desk lamp (``rig_chain``) with its two joints at rest
(so the shade is upright) and a one-part ``badge`` prop that draws the SAME art in a
different ``view_box`` (an#808: a prop's px size follows its view_box height, so by
default the badge is not the shade's size). Compiled only, never rendered.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from an.ir.schema import AssetRef, Meta, SceneIR, Shot, StagePlacement
from an.ir.validate import validate_semantic
from an.stage.compile import CutoutCompileError, compile_shot
from an.stage.stand_in import split_target, StandInError, subtree_box
from an.stores.props import PropsStore

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "misc" / "bench" / "corpus" / "rig_chain" / "assets" / "props"
PART = "lamp/base/upper/fore/shade"
SPEC = "lamp/base/upper/fore/shade"
#: Within a pixel, the issue's acceptance.
PX = 1.0


def _mall(tmp_path):
    props = tmp_path / "props"
    shutil.copytree(FIXTURE, props)
    lamp = json.loads((props / "arm_lamp" / "prop.json").read_text(encoding="utf-8"))
    for bone in lamp["bones"]:
        bone["rotation_deg"] = (
            0.0  # at rest: the shade is upright, its box is its art's
        )
    (props / "arm_lamp" / "prop.json").write_text(json.dumps(lamp), encoding="utf-8")
    # the badge: the shade's art alone, in a view_box that is not the lamp's
    badge = json.loads(json.dumps(lamp))
    badge.update(
        name="badge", view_box=[0, 0, 100, 100], origin=[50.0, 50.0], nesting="flat"
    )
    badge["bones"] = [dict(lamp["bones"][0], name="root", x=50.0, y=50.0)]
    badge["slots"] = [
        {"name": "main", "bone": "root", "draw_order": 0, "attachment": "main"}
    ]
    badge["skins"] = {
        "default": {
            "name": "default",
            "slots": {
                "main": {
                    "main": {
                        "path": "parts/shade.svg",
                        "anchor": [0.5, 0.5],
                        "x": 0.0,
                        "y": 0.0,
                        "width": None,
                        "height": None,
                    }
                }
            },
        }
    }
    (props / "badge" / "parts").mkdir(parents=True)
    shutil.copy(
        props / "arm_lamp" / "parts" / "shade.svg",
        props / "badge" / "parts" / "shade.svg",
    )
    (props / "badge" / "prop.json").write_text(json.dumps(badge), encoding="utf-8")
    return {"props": PropsStore(props)}


def _shot(lamp_scale=1.0, badge_scale=1.0, *, stands_in_for=SPEC) -> Shot:
    return Shot(
        id="s",
        renderer="cutout",
        duration=0.5,
        entities=[
            AssetRef(
                kind="prop",
                id="lamp",
                store="props",
                ref="arm_lamp",
                stage=StagePlacement(at=(-300.0, 0.0), scale=lamp_scale),
            ),
            AssetRef(
                kind="prop",
                id="badge",
                store="props",
                ref="badge",
                stage=StagePlacement(
                    at=(300.0, 0.0), scale=badge_scale, stands_in_for=stands_in_for
                ),
            ),
        ],
    )


def _sizes(doc):
    shade = subtree_box(doc, PART)
    badge = subtree_box(doc, "badge")
    return (shade[2] - shade[0], shade[3] - shade[1]), (
        badge[2] - badge[0],
        badge[3] - badge[1],
    )


def test_without_stands_in_for_the_badge_is_not_the_shades_size(tmp_path):
    """The baseline (an#808): equal art, different view_box, different size."""
    doc = compile_shot(_shot(stands_in_for=None), mall=_mall(tmp_path))
    shade, badge = _sizes(doc)
    assert badge[0] > shade[0] * 2


@pytest.mark.parametrize("lamp_scale", [0.5, 1.0, 1.7])
def test_the_stand_in_matches_its_part_at_every_scale_of_the_entity(
    tmp_path, lamp_scale
):
    doc = compile_shot(_shot(lamp_scale), mall=_mall(tmp_path))
    shade, badge = _sizes(doc)
    assert badge == pytest.approx(shade, abs=PX)
    assert shade[0] == pytest.approx(
        90 * 345 / 400 * lamp_scale, abs=PX
    )  # the part really scaled


def test_an_explicit_scale_multiplies_the_part_size(tmp_path):
    doc = compile_shot(_shot(0.5, badge_scale=1.1), mall=_mall(tmp_path))
    shade, badge = _sizes(doc)
    assert badge == pytest.approx((shade[0] * 1.1, shade[1] * 1.1), abs=PX)


def test_a_shot_without_stands_in_for_is_untouched(tmp_path, monkeypatch):
    """The pass is a no-op, not an identity solve: nothing is assembled or measured."""
    from an.stage import stand_in

    def boom(*a, **k):
        raise AssertionError("the stand-in solver ran for a shot that asks for none")

    monkeypatch.setattr(stand_in, "apply_stand_ins", boom)
    compile_shot(_shot(stands_in_for=None), mall=_mall(tmp_path))
    assert "stands_in_for" not in StagePlacement(at=(1.0, 2.0)).model_dump()
    assert StagePlacement(stands_in_for="a/b").model_dump()["stands_in_for"] == "a/b"


@pytest.mark.parametrize(
    "spec, match",
    [
        ("lamp", "<entity>/<part>"),
        ("nobody/shade", "does not have"),
        ("lamp/base/nothing", "no drawn part"),
        ("badge/main", "itself"),
    ],
)
def test_an_unsolvable_stand_in_raises_naming_the_entity_and_part(
    tmp_path, spec, match
):
    with pytest.raises(CutoutCompileError, match=match):
        compile_shot(_shot(stands_in_for=spec), mall=_mall(tmp_path))


def test_split_target():
    assert split_target("nv/head/face") == ("nv", "head/face")
    with pytest.raises(StandInError):
        split_target("nv/")


def _issues(tmp_path, spec):
    scene = SceneIR(meta=Meta(title="t"), timeline=[_shot(stands_in_for=spec)])
    mall = _mall(tmp_path)
    report = validate_semantic(scene, available_props=mall["props"])
    return [f for f in report.findings if "stands_in_for" in f.ir_path]


@pytest.mark.parametrize(
    "spec", ["nobody/shade", "lamp/base/nothing", "lamp", "badge/main"]
)
def test_validate_flags_an_unknown_entity_or_part(tmp_path, spec):
    (issue,) = _issues(tmp_path, spec)
    assert issue.severity == "error" and issue.ir_path.endswith(
        "/entities/1/stage/stands_in_for"
    )


def test_validate_passes_a_real_stand_in(tmp_path):
    assert _issues(tmp_path, SPEC) == []


def test_a_stand_in_named_like_a_part_of_its_owner_resizes_itself_not_the_part(
    tmp_path,
):
    """An entity called ``shade`` standing in for ``lamp/.../shade``: the node found for
    the stand-in is its own root, never the owner's part of the same name."""
    mall = _mall(tmp_path)
    shot = _shot(0.5)
    shot.entities[1] = shot.entities[1].model_copy(update={"id": "shade"})
    doc = compile_shot(shot, mall=mall)
    part = subtree_box(doc, PART)
    own = subtree_box(doc, "shade")
    assert (own[2] - own[0], own[3] - own[1]) == pytest.approx(
        (part[2] - part[0], part[3] - part[1]), abs=PX
    )
    assert part[2] - part[0] == pytest.approx(
        90 * 345 / 400 * 0.5, abs=PX
    )  # the part untouched


def _badge2(stands_in_for="badge/main"):
    return AssetRef(
        kind="prop",
        id="badge2",
        store="props",
        ref="badge",
        stage=StagePlacement(at=(0.0, 200.0), stands_in_for=stands_in_for),
    )


@pytest.mark.parametrize("badge2_first", [True, False])
def test_a_chained_stand_in_is_solved_owner_first_whatever_the_order(
    tmp_path, badge2_first
):
    """``badge2`` for ``badge/main``, ``badge`` for the lamp's shade (an#890): listed
    before its owner, ``badge2`` came out four times too large."""
    shot = _shot(0.5)
    entities = list(shot.entities)
    entities.insert(0 if badge2_first else len(entities), _badge2())
    doc = compile_shot(
        shot.model_copy(update={"entities": entities}), mall=_mall(tmp_path)
    )
    shade, _badge = _sizes(doc)
    box = subtree_box(doc, "badge2")
    assert (box[2] - box[0], box[3] - box[1]) == pytest.approx(shade, abs=PX)


def test_a_cycle_of_stand_ins_is_refused_by_compile_and_validate(tmp_path):
    """``badge`` for ``badge2/main`` and ``badge2`` for ``badge/main``: neither has a size."""
    shot = _shot(stands_in_for="badge2/main")
    shot = shot.model_copy(update={"entities": [*shot.entities, _badge2()]})
    mall = _mall(tmp_path)
    with pytest.raises(CutoutCompileError, match="cycle"):
        compile_shot(shot, mall=mall)
    scene = SceneIR(meta=Meta(title="t"), timeline=[shot])
    report = validate_semantic(scene, available_props=mall["props"])
    flagged = {f.ir_path for f in report.findings if "cycle" in f.description}
    assert flagged == {
        "timeline/0/entities/1/stage/stands_in_for",
        "timeline/0/entities/2/stage/stands_in_for",
    }


def test_validate_reads_the_refusal_by_entity_not_by_wording(tmp_path, monkeypatch):
    """A compile refusal is matched on ``StandInError.entity_id`` (an#890): a
    message that does not name the entity still lands at its field, and a refusal
    of another entity is not put on this one."""
    import an.stage.stand_in as stand_in

    def refuse(entity_id):
        def apply(doc, shot):
            raise StandInError("reworded", entity_id=entity_id)

        return apply

    monkeypatch.setattr(stand_in, "apply_stand_ins", refuse("badge"))
    (issue,) = _issues(tmp_path / "a", SPEC)
    assert issue.description.startswith("reworded")
    assert issue.ir_path.endswith("/entities/1/stage/stands_in_for")
    monkeypatch.setattr(stand_in, "apply_stand_ins", refuse("someone_else"))
    assert _issues(tmp_path / "b", SPEC) == []


def test_a_malformed_spec_is_not_read_as_a_cycle(tmp_path):
    """``badge`` for ``badge2/main`` and ``badge2`` for ``"badge"`` (no part):
    the fault is ``badge2``'s spec, not a loop."""
    shot = _shot(stands_in_for="badge2/main")
    shot = shot.model_copy(update={"entities": [*shot.entities, _badge2("badge")]})
    scene = SceneIR(meta=Meta(title="t"), timeline=[shot])
    report = validate_semantic(scene, available_props=_mall(tmp_path)["props"])
    assert not any("cycle" in f.description for f in report.findings)
