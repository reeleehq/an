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
