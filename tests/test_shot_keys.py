"""A key the ```yaml shot block is not read for is reported, not dropped in silence."""

import warnings

import pytest
import yaml

from an.ir.schema import Meta, SceneIR, Shot
from an.ir.sync import SHOT_YAML_KEYS, _md_shot_blocks, ir_to_markdown, markdown_to_ir


def _md(block):
    return f"# T\n\n## Shot s1 (cutout)\n\n```yaml shot\n{block}\n```\n"


@pytest.mark.parametrize(
    "key, hint",
    [
        ("camra", "did you mean `camera`?"),
        ("continue_from", "did you mean `continue`?"),
        ("zzz", "the keys are duration, camera"),
    ],
)
def test_an_unknown_shot_key_is_named_with_the_nearest_known_one(key, hint):
    with pytest.warns(UserWarning, match=f"`{key}`") as caught:
        markdown_to_ir(_md(f"duration: 2\n{key}: x"))
    assert hint in str(caught[0].message)


def test_what_the_writer_writes_is_read_without_a_warning():
    scene = SceneIR(meta=Meta(), timeline=[Shot(id="s1", step_hz=12, options={"a": 1})])
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        markdown_to_ir(ir_to_markdown(scene))


def test_every_shot_key_the_writer_writes_is_on_the_readers_list():
    class Block:
        def model_dump(self, **kwargs):
            return {}

    shot = Shot.model_construct(
        id="s1",
        duration=1.0,
        step_hz=12,
        camera=Block(),
        options={"a": 1},
        transition=Block(),
        sounds=[Block()],
        policy={"a": 1},
        viewpoint="front",
        joints=[Block()],
        solve=Block(),
        continue_from="s0",
        entities=[],
        actions=[],
        dialogue=[],
    )
    written = yaml.safe_load(_md_shot_blocks(shot)[("yaml", "shot")])
    assert set(written) == set(SHOT_YAML_KEYS)


@pytest.mark.parametrize("in_step", [True, False], ids=["json in step", "md newer"])
@pytest.mark.parametrize(
    "block, body",
    [
        ("shot", "duration: [2"),
        ("shot", "duration: 2026-13-45"),
        ("actions", "- {type: set"),
    ],
)
def test_a_block_that_is_not_yaml_is_a_finding(tmp_path, in_step, block, body):
    """an#919: nothing was said of it, or it ended in a traceback."""
    import os

    from an.ir.sync import SceneMarkdownError, markdown_to_ir
    from an.orchestrate import validate_project
    from an.project import init, load

    project = tmp_path / "p"
    init(project)
    load(project)
    md = project / "scene.md"
    text = f"{md.read_text(encoding='utf-8')}\n## Shot sx (cutout)\n\n```yaml {block}\n{body}\n```\n"
    md.write_text(text, encoding="utf-8")
    with pytest.raises(SceneMarkdownError, match=f"'{block}' is not valid YAML"):
        markdown_to_ir(text)
    at = (project / "ir" / "scene.json").stat().st_mtime + (0 if in_step else 10)
    os.utime(md, (at, at))
    report = validate_project(project)
    found = [f for f in report.findings if "is not valid YAML" in f.description]
    if block == "actions" and in_step:
        assert not found  # the shot blocks alone are read again: the JSON is in step
    else:
        assert [(f.severity, f.ir_path) for f in found] == [("error", "scene.md")]


def test_an_validate_reports_the_unknown_key(tmp_path):
    from an.orchestrate import validate_project
    from an.project import init, load

    project = tmp_path / "p"
    init(project)
    md = project / "scene.md"
    md.write_text(md.read_text(encoding="utf-8") + "\n## Shot sx (cutout)\n\n```yaml shot\ncamra: 1\n```\n", encoding="utf-8")
    load(project)  # any earlier command: the JSON twin is in step from here on
    for _ in range(2):
        report = validate_project(project)
        found = [f for f in report.findings if "`camra`" in f.description]
        assert [f.severity for f in found] == ["warning"]
