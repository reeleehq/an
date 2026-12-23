"""`an validate --fonts-inside` (an#921): every font file is in the project's folder.

One rule at the two places that turn a `font` into a file, so each place that can name one
is covered: a text document, an entity's override, the captions, a scene file continued from.
"""

import os
import shutil

import pytest

from an.cli_status import exit_code_of
from an.ir.schema import AssetRef, Captions, Shot
from an.ir.sync import ir_to_markdown
from an.orchestrate import validate_project
from an.project import init, load
from an.stage.text import font_outside_problem, fonts_kept_inside
from an.tools import validate


@pytest.fixture
def font(tmp_path):
    from tituli import EMBEDDED, resolve_face
    from tituli.fonts import face_bytes

    path = tmp_path / "outside.ttf"
    path.write_bytes(face_bytes(resolve_face(EMBEDDED, size=12)))
    return path


def _project(folder, *, doc_font=None, override=None, captions=None, sibling=None):
    """A project of one shot that shows a title, with its font named where asked."""
    init(folder)
    project = load(folder)
    doc = {"kind": "TextDescriptor", "name": "title", "layer": "overlay", "text": "Hi"}
    project.mall["props"]["title"] = doc | ({"font": doc_font} if doc_font else {})

    def scene(shot_id, override=None, **shot):
        overrides = {"font": override} if override else None
        title = AssetRef(
            kind="prop", id="t", store="props", ref="title", overrides=overrides
        )
        shown = Shot(
            id=shot_id, renderer="cutout", duration=1.0, entities=[title], **shot
        )
        return project.scene.model_copy(update={"timeline": [shown]})

    if sibling:
        text = ir_to_markdown(scene("a", sibling))
        (folder / "scene.first.md").write_text(text, encoding="utf-8")
        own = scene("s", continue_from="scene.first.md#a")
        own.timeline[0].entities.clear()
    else:
        own = scene("s", override)
    if captions:
        meta = own.meta.model_copy(update={"captions": Captions(font=captions)})
        own = own.model_copy(update={"meta": meta})
    project.mall["scenes"]["main"] = own
    return folder


def _errors(project, **options):
    findings = validate_project(project, **options).findings
    return [f.description for f in findings if f.severity == "error"]


PLACES = ["doc_font", "override", "captions", "sibling"]


@pytest.mark.parametrize("place", PLACES)
def test_a_font_outside_the_project_is_an_error_wherever_it_is_named(
    tmp_path, font, place
):
    project = _project(tmp_path / "p", **{place: str(font)})
    assert validate_project(project).passed
    errors = _errors(project, fonts_inside=True)
    assert errors and all("outside the project folder" in e for e in errors)


@pytest.mark.parametrize("place", PLACES)
def test_a_font_inside_it_is_none(tmp_path, font, place):
    inside = tmp_path / "p" / "fonts" / "a.ttf"
    inside.parent.mkdir(parents=True)
    shutil.copy(font, inside)
    project = _project(tmp_path / "p", **{place: str(inside)})
    assert validate_project(project, fonts_inside=True).passed


@pytest.mark.parametrize("there", [True, False])
def test_the_answer_does_not_say_whether_the_file_exists(tmp_path, font, there):
    if not there:
        font.unlink()
    project = _project(tmp_path / "p", doc_font="../../../../outside.ttf")
    [found] = _errors(project, fonts_inside=True)
    assert "'../../../../outside.ttf' is outside the project folder" in found


def test_a_link_out_of_the_folder_and_a_home_folder_are_outside(tmp_path, font):
    (tmp_path / "p").mkdir()
    link = tmp_path / "p" / "a.ttf"
    try:
        os.symlink(font, link)
    except OSError:
        pytest.skip("no symbolic links here")
    with fonts_kept_inside(tmp_path / "p"):
        for name in ("a.ttf", str(link), "~/a.ttf", "~nobody-here/a.ttf", "a\0.ttf"):
            assert font_outside_problem(name, tmp_path / "p"), name
        assert font_outside_problem("b.ttf", tmp_path / "p") is None
    assert font_outside_problem(str(font), None) is None  # the rule ends with the block


def test_the_command_line_has_the_option(tmp_path, font):
    project = str(_project(tmp_path / "p", override=str(font)))
    assert "passed" in validate(project)
    refused = validate(project, fonts_inside=True)
    assert "outside the project folder" in refused and exit_code_of(refused) == 1
