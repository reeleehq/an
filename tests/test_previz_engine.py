"""A previz sequence drawn by a previz engine in a browser page (an#785).

Three tiers, each skipped (and counted) where it cannot run: no browser; a browser with an
engine module invented here, so the page side is tested without previz; and previz itself,
a built copy named by ``AN_PREVIZ_DIR``, whose own compiler and rasteriser, run in Node,
say what the orbit example must look like.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import shutil
import subprocess

import pytest

from an.adapters import list_renderers
from an.adapters._base import RenderContext
from an.adapters import previz_adapter
from an.adapters.previz_adapter import (
    PREVIZ_DIR_ENV_VAR,
    PrevizEngine,
    PrevizNotFoundError,
    PrevizSession,
    find_previz,
)
from an.engines import FrameStageError, describe, frame_stage_renderer
from an.engines.frame_stage import StateDrivenAdapter
from an.ir.schema import Shot
from an.timing.previz import PrevizError

FPS = 4
SIZE = (16, 12)

#: One second of a level rising from 0 to 200, held for half a second.
SEQUENCE = {
    "format": "previz.sequence",
    "version": 1,
    "space": {"lamp.level": {"kind": "number"}},
    "keyframes": [
        {"id": "off", "state": {"lamp": {"level": 0}}},
        {
            "id": "on",
            "state": {"lamp": {"level": 200}},
            "enter": {"duration": 1},
            "dwell": 0.5,
        },
    ],
}

#: Engines invented for the page: red is the state's level, green the column, so a wrong
#: state, a stretched frame and a mirrored one all show.
ENGINE_MODULE = """
const draw = (state, {width, height}, alpha = 255) => {
  const data = new Uint8ClampedArray(width * height * 4);
  for (let i = 0; i < width * height; i++) {
    data.set([state.lamp.level, i % width, 0, alpha], i * 4);
  }
  return {width, height, data};
};
export const lamp = () => ({render: async (state, size) => draw(state, size)});
export const glass = () => ({render: async (state, size) => draw(state, size, 128)});
export const tiny = () => ({render: async (state) => draw(state, {width: 2, height: 2})});
export const broken = () => ({render: async () => { throw new Error('the lamp broke'); }});
export const stuck = () => ({render: () => new Promise(() => {})});
export const prying = () => ({
  render: async (state, size) => {
    const asked = ['./.secret', './.git/config', './', './sub', '../outside.txt', '/%2e%2e/outside.txt',
                   'http://127.0.0.1:9/x', 'https://example.com/x'];
    const got = await Promise.all(asked.map((path) =>
      fetch(new URL(path, import.meta.url), {mode: 'no-cors'}).then((r) => r.ok || r.type === 'opaque', () => false)));
    const own = await fetch(new URL('./engine.js', import.meta.url)).then((r) => r.ok);
    return draw({lamp: {level: own ? got.filter(Boolean).length : 99}}, size);
  },
});
export const live = () => ({apply: async () => {}});
export const echo = (options) => ({
  render: async (state, size) => draw({lamp: {level: options.level + (options.width === size.width ? 0 : 1)}}, size),
});
"""


def make_ctx(work_dir, *, size=SIZE, fps=FPS, **kwargs):
    return RenderContext(mall={}, work_dir=work_dir, fps=fps, resolution=size, **kwargs)


def render(engine, work_dir, **kwargs):
    shot = Shot(id="s", duration=engine.duration, renderer="previz")
    return frame_stage_renderer(engine).render(shot, make_ctx(work_dir, **kwargs))


def pixels(png):
    import numpy as np
    from PIL import Image

    with Image.open(png) as image:
        assert image.mode == "RGB"
        return np.asarray(image)


# -- no browser -------------------------------------------------------------------------


def test_what_the_sequence_conversion_refuses_is_refused_when_the_engine_is_built():
    with pytest.raises(PrevizError, match="loops"):
        PrevizEngine({**SEQUENCE, "loop": True})


def test_a_missing_previz_is_refused_before_anything_launches(tmp_path, monkeypatch):
    monkeypatch.delenv(PREVIZ_DIR_ENV_VAR, raising=False)
    ctx = make_ctx(tmp_path)
    with pytest.raises(PrevizNotFoundError, match=PREVIZ_DIR_ENV_VAR):
        PrevizEngine(SEQUENCE).check(ctx)
    with pytest.raises(PrevizNotFoundError, match="has no dist/engines/demo/index.js"):
        PrevizEngine(SEQUENCE, tmp_path).check(ctx)


def test_the_argument_wins_over_the_environment(tmp_path, monkeypatch):
    for name in ("given", "env"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "engine.js").touch()
    monkeypatch.setenv(PREVIZ_DIR_ENV_VAR, str(tmp_path / "env"))
    assert find_previz(module="engine.js").name == "env"
    assert find_previz(tmp_path / "given", module="engine.js").name == "given"


def test_no_browser_stack_names_the_extra(tmp_path, monkeypatch):
    (tmp_path / "engine.js").touch()
    monkeypatch.setattr(previz_adapter.importlib.util, "find_spec", lambda name: None)
    with pytest.raises(PrevizNotFoundError, match=r"an\[previz\]"):
        PrevizEngine(SEQUENCE, tmp_path, module="engine.js").check(make_ctx(tmp_path))


def test_an_evaluates_the_states_and_the_page_only_draws_them():
    class Page:
        calls = []

        def evaluate(self, script, arg):
            self.calls.append(arg)
            return ["data:image/png;base64,iVBORw=="] * len(arg[0])

    page = Page()
    session = PrevizSession(PrevizEngine(SEQUENCE).timeline, page, SIZE)
    assert describe(session).drive == "state"
    assert describe(session).features == {"batch", "resolve", "provenance"}
    driven = StateDrivenAdapter(session)
    drawn = session.render_states([driven.state(t) for t in (0.0, 0.5, 1.25)])
    assert len(drawn) == 3
    states = [{"lamp": {"level": level}} for level in (0, 100, 200)]
    assert page.calls == [[states, *SIZE]]  # one round trip


def test_a_reply_that_is_no_picture_is_the_frame_stages_error():
    class Page:
        def evaluate(self, script, arg):
            return ["data:,"]

    session = PrevizSession(PrevizEngine(SEQUENCE).timeline, Page(), SIZE)
    with pytest.raises(FrameStageError, match="no picture"):
        session.render({})


@pytest.mark.parametrize("value", [object(), float("nan"), {1, 2}])
def test_engine_options_that_are_not_json_are_refused_when_the_engine_is_built(value):
    with pytest.raises(ValueError, match="engine_options"):
        PrevizEngine(SEQUENCE, engine_options={"x": value})


def test_only_plain_files_inside_the_directory_are_served(tmp_path):
    root = (tmp_path / "root").resolve()
    (root / ".git").mkdir(parents=True)
    for name in ("a.js", ".env", ".git/config", "../out.js"):
        (root / name).touch()
    assert previz_adapter._servable(root, "/a.js") == root / "a.js"
    refused = ["/", "/.env", "/.git/config", "/../out.js", "/../root/a.js", "/none.js"]
    assert [previz_adapter._servable(root, path) for path in refused] == [None] * 6


def test_the_sequence_digest_ignores_key_order_and_sees_a_change():
    digest = PrevizEngine(SEQUENCE).sequence_sha256
    assert PrevizEngine(dict(reversed(SEQUENCE.items()))).sequence_sha256 == digest
    assert PrevizEngine({**SEQUENCE, "meta": {"a": 1}}).sequence_sha256 != digest


def test_a_scene_cannot_name_it_yet():
    assert "previz" not in list_renderers()


# -- a browser, no previz ---------------------------------------------------------------


@pytest.fixture
def engine_dir(tmp_path):
    root = tmp_path / "engines"
    root.mkdir()
    (root / "engine.js").write_text(ENGINE_MODULE, encoding="utf-8")
    return root


def invented(engine_dir, factory, **kwargs):
    return PrevizEngine(
        SEQUENCE, engine_dir, module="engine.js", factory=factory, **kwargs
    )


@pytest.mark.browser
@pytest.mark.ffmpeg
@pytest.mark.parametrize("supersample", [1, 2])
def test_each_frame_shows_the_state_of_its_instant(
    engine_dir, tmp_path, supersample, hermetic_browser
):
    engine = invented(engine_dir, "lamp")
    result = render(engine, tmp_path, supersample=supersample)
    assert result.mp4_path.stat().st_size > 0
    frames = [pixels(p) for p in result.frame_manifest]
    assert [f.shape for f in frames] == [(SIZE[1], SIZE[0], 3)] * 6
    assert [int(f[0, 0, 0]) for f in frames] == [0, 50, 100, 150, 200, 200]
    assert (frames[0][:, 1:, 1] > frames[0][:, :-1, 1]).all()
    assert result.provenance["engine"] == "previz"
    assert result.provenance["previz_factory"] == "lamp"
    assert not hermetic_browser["blocked"]


@pytest.mark.browser
@pytest.mark.ffmpeg
def test_the_factory_gets_the_drawn_size_and_the_engine_options(engine_dir, tmp_path):
    engine = invented(engine_dir, "echo", engine_options={"level": 70})
    result = render(engine, tmp_path, supersample=2)
    assert pixels(result.frame_manifest[0])[0, 0, 0] == 70


@pytest.mark.browser
@pytest.mark.ffmpeg
def test_the_page_reads_its_own_files_and_nothing_else(engine_dir, tmp_path):
    (engine_dir / ".secret").write_text("s", encoding="utf-8")
    (engine_dir / ".git").mkdir()
    (engine_dir / ".git" / "config").write_text("s", encoding="utf-8")
    (engine_dir / "sub").mkdir()
    (tmp_path / "outside.txt").write_text("s", encoding="utf-8")
    result = render(invented(engine_dir, "prying"), tmp_path / "work")
    assert pixels(result.frame_manifest[0])[0, 0, 0] == 0


@pytest.mark.browser
@pytest.mark.ffmpeg
def test_provenance_sees_an_edit_to_a_file_the_module_imports(engine_dir, tmp_path):
    entry = "export {lamp} from './engine.js';"
    (engine_dir / "entry.js").write_text(entry, encoding="utf-8")
    engine = PrevizEngine(SEQUENCE, engine_dir, module="entry.js", factory="lamp")

    def facts():
        return render(engine, tmp_path / "work").provenance

    first, again = facts(), facts()
    assert first["previz_files_sha256"] == again["previz_files_sha256"]
    assert first["previz_sequence_sha256"] == engine.sequence_sha256
    with (engine_dir / "engine.js").open("a", encoding="utf-8") as f:
        f.write("// edited")
    assert facts()["previz_files_sha256"] != first["previz_files_sha256"]


@pytest.mark.browser
@pytest.mark.ffmpeg
def test_a_missing_chromium_says_how_to_get_one(engine_dir, tmp_path, monkeypatch):
    from playwright.sync_api import BrowserType

    launch = BrowserType.launch

    def elsewhere(self, **kwargs):
        return launch(self, executable_path=str(tmp_path / "no-chromium"), **kwargs)

    monkeypatch.setattr(BrowserType, "launch", elsewhere)
    with pytest.raises(PrevizNotFoundError, match="playwright install chromium"):
        render(invented(engine_dir, "lamp"), tmp_path)


@pytest.mark.browser
@pytest.mark.ffmpeg
def test_inside_an_asyncio_loop_it_is_the_frame_stages_error(engine_dir, tmp_path):
    async def inside():
        render(invented(engine_dir, "lamp"), tmp_path)

    with pytest.raises(FrameStageError, match="no browser page"):
        asyncio.run(inside())


@pytest.mark.browser
@pytest.mark.ffmpeg
@pytest.mark.parametrize(
    "factory, message",
    [
        ("glass", "not opaque"),
        ("tiny", "drew 2x2, asked for 16x12"),
        ("broken", "the lamp broke"),
        ("stuck", "took over"),
        ("live", "no render"),
        ("absent", "exports no function 'absent'"),
    ],
)
def test_what_cannot_be_drawn_is_refused(
    engine_dir, tmp_path, factory, message, monkeypatch
):
    monkeypatch.setattr(previz_adapter, "DEFAULT_DEADLINE_MS", 2000)
    with pytest.raises(FrameStageError, match=message):
        render(invented(engine_dir, factory), tmp_path)


# -- previz itself ----------------------------------------------------------------------

#: previz's own compiler and demo engine, with no browser and none of an's code.
NODE_FRAMES = """
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
const { root, sequence, times, width, height } = JSON.parse(readFileSync(0, 'utf8'));
const load = (path) => import(pathToFileURL(`${root}/dist/${path}`).href);
const { compile } = await load('core/compile.js');
const { demoEngine } = await load('engines/demo/index.js');
const reel = compile(sequence);
const engine = demoEngine({ width, height });
const frames = [];
for (const t of times) {
  const { data } = await engine.render(reel.at(t), { width, height });
  frames.push(Buffer.from(data).toString('base64'));
}
console.log(JSON.stringify(frames));
"""


@pytest.fixture
def previz_dir():
    """The previz to test against. Unset is a skip; set and unusable is a failure."""
    if not os.environ.get(PREVIZ_DIR_ENV_VAR):
        pytest.skip(f"{PREVIZ_DIR_ENV_VAR} names no built previz")
    root = find_previz()
    assert (root / "examples" / "orbit.json").is_file(), f"no orbit example in {root}"
    return root


@pytest.mark.browser
@pytest.mark.ffmpeg
def test_the_orbit_example_is_pixel_identical_to_previz_in_node(previz_dir, tmp_path):
    import numpy as np

    if shutil.which("node") is None:
        pytest.skip("needs node, to draw the reference frames")
    orbit = previz_dir / "examples" / "orbit.json"
    sequence = json.loads(orbit.read_text(encoding="utf-8"))
    engine = PrevizEngine(sequence, previz_dir)
    width, height = size = (160, 120)
    result = render(engine, tmp_path, size=size)
    assert engine.duration == 4.5
    assert len(result.frame_manifest) == 4.5 * FPS

    asked = {
        "root": previz_dir.as_posix(),
        "sequence": sequence,
        "times": [i / FPS for i in range(len(result.frame_manifest))],
        "width": width,
        "height": height,
    }
    script = tmp_path / "frames.mjs"
    script.write_text(NODE_FRAMES, encoding="utf-8")
    done = subprocess.run(
        ["node", str(script)],
        input=json.dumps(asked),
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    frames = [pixels(p) for p in result.frame_manifest]
    for i, (got, raw) in enumerate(zip(frames, json.loads(done.stdout), strict=True)):
        rgba = np.frombuffer(base64.b64decode(raw), np.uint8)
        expected = rgba.reshape(height, width, 4)[..., :3]
        assert np.array_equal(got, expected), f"frame {i}"
    assert not np.array_equal(frames[0], frames[-1])
