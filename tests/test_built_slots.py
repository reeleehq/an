"""``built_slots`` is the set the rig builder draws (an#913)."""

import copy
import json
from pathlib import Path

import pytest

from an.ir.schema import AssetRef
from an.stage.props import PROP_DOCUMENT_KIND, PropDescriptor
from an.stage.rig import build_rig_subtree, built_slots
from an.stage.tree import paths

DOC = (
    Path(__file__).resolve().parents[1]
    / "misc/bench/corpus/rig_chain/assets/props/arm_lamp/prop.json"
)


def _built(node) -> set[str]:
    return {p.rsplit("/", 1)[-1] for p in paths(node)}


@pytest.mark.parametrize("nesting", ["bones", "flat"])
@pytest.mark.parametrize("missing", [None, "base", "upper", "fore", "shade"])
@pytest.mark.parametrize("skip", [(), ("upper",), ("fore",)])
def test_it_agrees_with_the_builder(nesting, missing, skip):
    doc = json.loads(DOC.read_text(encoding="utf-8"))
    doc["nesting"] = nesting
    desc = PropDescriptor.model_validate(copy.deepcopy(doc))
    gone = {
        att.path
        for skin in desc.skins.values()
        for att in skin.slots.get(missing, {}).values()
    }
    node = build_rig_subtree(
        AssetRef(kind="prop", id="lamp", store="props", ref="arm_lamp"),
        doc,
        textures={},
        probe=lambda src: (not any(src.endswith(p) for p in gone), None),
        descriptor_model=PropDescriptor,
        document_kind=PROP_DOCUMENT_KIND,
        skip_slots=skip,
    )
    expected = built_slots(desc, has_art=lambda a: a.path not in gone, skip_slots=skip)
    assert _built(node) == expected


def _rig(**over):
    doc = {
        "bones": [{"name": "arm"}, {"name": "head"}, {"name": "mouth", "parent": "head"}],
        "slots": [
            {"name": n, "bone": "head" if n == "mouth" else n, "attachment": "x"}
            for n in ("arm", "head", "mouth")
        ],
        "skins": {
            "default": {"slots": {n: {"x": {"path": f"{n}.svg"}} for n in ("arm", "head", "mouth")}}
        },
    }
    doc.update(over)
    return PropDescriptor.model_validate(json.loads(DOC.read_text(encoding="utf-8")) | doc)


def test_art_only_in_another_skin_or_on_a_swap_key_does_not_draw_the_part():
    rig = _rig()
    arm = rig.skins["default"].slots["arm"]
    arm["swap"] = arm["x"].model_copy(update={"path": "swap.svg"})
    rig.skins["other"] = rig.skins["default"].model_copy(deep=True)
    rig.skins["other"].slots["arm"]["x"].path = "other.svg"
    assert built_slots(rig, has_art=lambda a: a.path != "arm.svg") == {"head", "mouth"}


def test_an_absent_attachment_name_falls_back_to_the_first_and_no_probe_means_all():
    rig = _rig()
    rig.slots[0].attachment = "nope"
    assert built_slots(rig) == {"arm", "head", "mouth"}
    assert built_slots(rig, has_art=lambda a: a.path != "arm.svg") == {"head", "mouth"}


def test_the_legacy_baked_face_rule_applies_when_no_skip_list_is_given():
    rig = _rig()
    rig = rig.model_copy(update={"face_overlay": False})
    assert built_slots(rig) == {"arm", "head"}
    assert built_slots(rig, skip_slots=()) == {"arm", "head", "mouth"}
