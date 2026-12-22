"""``PrevizEngine``: a previz sequence as an ``an`` shot, drawn in a browser page (an#785).

`previz <https://github.com/thorwhalen/previz>`_ engines (a canvas, a WebGL viewer, a
chart) draw only in a browser, so this :class:`~an.engines.protocol.Engine` loads one
into a Playwright page and asks it for its pixels.

**State-driven.** ``an`` evaluates the sequence, previz only draws. The sequence becomes
an ``an.timing`` timeline (:func:`an.timing.previz.timeline_from_previz`) when the engine
is built, so what that conversion refuses (a loop, a sliced timing, overlays, ...) is
refused there, as a :class:`~an.timing.previz.PrevizError`; the frame stage evaluates it
at every instant and the page draws the states, a batch per round trip.

.. code-block:: python

    engine = PrevizEngine(sequence, previz_dir="node_modules/previz")
    renderer = frame_stage_renderer(engine)
    renderer.render(Shot(id="orbit", duration=engine.duration, renderer="previz"), ctx)

**previz is optional and never bundled.** The Python side is the ``an[previz]`` extra (the
stage's browser stack); previz itself is a JavaScript package, so ``previz_dir`` (or the
``AN_PREVIZ_DIR`` environment variable) names a BUILT copy: an installed
``node_modules/previz``, or a checkout with its ``dist/``.

**Any engine module.** The default is previz's own demo engine. ``module`` is a path under
``previz_dir`` and ``factory`` the export that makes the engine: it is called with
``{width, height, ...engine_options}`` and returns previz's ``Engine``, which must have
``render(state, {width, height})`` (its seekable tier). previz's ``dist/`` is not needed
for this drive mode: only ``module`` is loaded, unbundled, so its imports must be
relative.

Not registered as a renderer: a scene cannot name a previz shot yet.

>>> spin = {"format": "previz.sequence", "version": 1,
...         "space": {"yaw": {"kind": "angle"}},
...         "keyframes": [{"id": "a", "state": {"yaw": 0}},
...                       {"id": "b", "state": {"yaw": 90}, "enter": {"duration": 2}}]}
>>> engine = PrevizEngine(spin)
>>> engine.name, engine.duration
('previz', 2)
>>> from an.engines import describe
>>> describe(PrevizSession(engine.timeline, page=None, size=(4, 4))).drive
'state'
"""

from __future__ import annotations

import importlib.util
import json
import os
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from an.engines.capture import FrameStageError
from an.timing.previz import previz_state, timeline_from_previz

if TYPE_CHECKING:  # pragma: no cover - types only
    from an.adapters._base import RenderContext
    from an.engines.protocol import FrameJob
    from an.timing.timeline import Timeline

__all__ = [
    "DEMO_FACTORY",
    "DEMO_MODULE",
    "PREVIZ_DIR_ENV_VAR",
    "PrevizEngine",
    "PrevizNotFoundError",
    "PrevizSession",
    "find_previz",
]

#: Names a built previz package when ``previz_dir`` is not given.
PREVIZ_DIR_ENV_VAR: str = "AN_PREVIZ_DIR"
#: previz's own demo engine, inside its package.
DEMO_MODULE: str = "dist/engines/demo/index.js"
DEMO_FACTORY: str = "demoEngine"

#: How long the page may take to load an engine, or to draw ONE state. A promise that
#: never settles would otherwise hang the render (``page.evaluate`` has no timeout).
DEFAULT_DEADLINE_MS: int = 60_000

#: The page the engine lives in: blank, at the module server's own origin.
_PAGE_PATH: str = "/__an_previz__.html"
_PAGE_HTML: str = (
    '<!doctype html><meta charset="utf-8"><style>body{margin:0}</style><body></body>'
)

_LOAD_JS: str = """async ({url, factory, options, deadlineMs}) => {
  const within = (promise, what) => {
    let timer;
    const late = new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error(`${what} took over ${deadlineMs} ms`)), deadlineMs);
    });
    return Promise.race([promise, late]).finally(() => clearTimeout(timer));
  };
  const module = await within(import(url), 'importing the module');
  if (typeof module[factory] !== 'function') {
    throw new Error(`the module exports no function '${factory}'; it exports: ${Object.keys(module).join(', ')}`);
  }
  const engine = await within(module[factory](options), `${factory}()`);
  if (typeof engine?.render !== 'function') {
    throw new Error('the engine has no render(state, {width, height}), so it cannot be driven by state');
  }
  const canvas = document.createElement('canvas');
  const context = canvas.getContext('2d');
  window.anPreviz = {
    async draw(states, width, height) {
      const urls = [];
      for (const state of states) {
        const frame = await within(engine.render(state, {width, height}), 'drawing a state');
        if (frame.width !== width || frame.height !== height) {
          throw new Error(`the engine drew ${frame.width}x${frame.height}, asked for ${width}x${height}`);
        }
        canvas.width = width;
        canvas.height = height;
        const colorSpace = frame.colorSpace ?? 'srgb';
        context.putImageData(new ImageData(frame.data, width, height, {colorSpace}), 0, 0);
        urls.push(canvas.toDataURL('image/png'));
      }
      return urls;
    },
  };
}"""

_DRAW_JS: str = (
    "([states, width, height]) => window.anPreviz.draw(states, width, height)"
)


class PrevizNotFoundError(FrameStageError):
    """No built previz (or no browser stack) to draw with; the message says how to get it."""


def find_previz(
    previz_dir: str | os.PathLike[str] | None = None, *, module: str = DEMO_MODULE
) -> Path:
    """The directory holding ``module``: ``previz_dir``, else ``$AN_PREVIZ_DIR``.

    >>> find_previz("/no/such/previz")
    Traceback (most recent call last):
      ...
    an.adapters.previz_adapter.PrevizNotFoundError: ...
    """
    given = previz_dir if previz_dir is not None else os.environ.get(PREVIZ_DIR_ENV_VAR)
    how = (
        f"Pass previz_dir=, or set {PREVIZ_DIR_ENV_VAR}, to a built previz: "
        "an installed `node_modules/previz`, or a checkout after its `build` script "
        "(https://github.com/thorwhalen/previz)."
    )
    if not given:
        raise PrevizNotFoundError(f"no previz package was named. {how}")
    root = Path(given).expanduser().resolve()
    if not (root / module).is_file():
        raise PrevizNotFoundError(f"{root} has no {module}. {how}")
    return root


def _evaluate(page: Any, script: str, arg: Any, *, doing: str) -> Any:
    """``page.evaluate``, a failure in the page re-raised as the frame stage's own."""
    try:
        return page.evaluate(script, arg)
    except Exception as e:  # noqa: BLE001 - re-raised as a typed error
        raise FrameStageError(
            f"previz failed while {doing}: {type(e).__name__}: {e}"
        ) from e


@dataclass
class PrevizSession:
    """One loaded engine: the core evaluates ``timeline``, the page draws its states."""

    timeline: "Timeline"
    page: Any
    #: The size drawn, in pixels: the declared size times the supersample.
    size: tuple[int, int]
    facts: Mapping[str, Any] = field(default_factory=dict)

    def render(self, state: Mapping[Any, Any]) -> bytes:
        return self.render_states([state])[0]

    def render_states(self, states: Sequence[Mapping[Any, Any]]) -> list[bytes]:
        """PNG bytes per evaluated state, in one round trip."""
        from an.stage.canvas_capture import decode_data_url

        views = [previz_state(state) for state in states]
        urls = _evaluate(
            self.page,
            _DRAW_JS,
            [views, *self.size],
            doing=f"drawing {len(views)} state(s)",
        )
        return [decode_data_url(url, frame=i) for i, url in enumerate(urls)]

    def resolve(self, samples: Sequence[bytes], **kwargs: Any) -> bytes:
        """The canvas path's resolve: RGB, and a transparent pixel is refused."""
        from an.stage.canvas_capture import CanvasCaptureError, canvas_frame_png

        try:
            return canvas_frame_png(samples, **kwargs)
        except CanvasCaptureError as e:
            raise FrameStageError(str(e)) from e

    def provenance(self) -> dict[str, Any]:
        return dict(self.facts)


@dataclass
class PrevizEngine:
    """A previz ``sequence`` (its JSON document) as a state-driven engine.

    See the module docstring for ``previz_dir``, ``module`` and ``factory``.
    """

    sequence: Mapping[str, Any]
    previz_dir: str | os.PathLike[str] | None = None
    #: The engine module, a path under ``previz_dir``.
    module: str = field(default=DEMO_MODULE, kw_only=True)
    #: The module's export that makes the engine.
    factory: str = field(default=DEMO_FACTORY, kw_only=True)
    #: Further options for ``factory``, beside the size.
    engine_options: Mapping[str, Any] = field(default_factory=dict, kw_only=True)
    name: str = field(default="previz", kw_only=True)
    #: The sequence as the core evaluates it.
    timeline: "Timeline" = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.timeline = timeline_from_previz(self.sequence)

    @property
    def duration(self) -> float:
        """How long the sequence runs, in seconds: the shot's natural duration."""
        return self.timeline.duration

    def check(self, ctx: "RenderContext") -> None:
        """Refuse a missing previz or browser stack before anything launches."""
        find_previz(self.previz_dir, module=self.module)
        if importlib.util.find_spec("playwright") is None:
            raise PrevizNotFoundError(
                "a previz engine draws in a browser: "
                "pip install 'an[previz]' && playwright install chromium"
            )

    @contextmanager
    def open(self, job: "FrameJob") -> Iterator[PrevizSession]:
        self.check(job.ctx)
        from playwright.sync_api import sync_playwright

        from an.stage.render import DETERMINISTIC_CHROMIUM_ARGS, _serve_dir

        root = find_previz(self.previz_dir, module=self.module)
        width, height = (side * job.supersample for side in job.size)
        with _serve_dir(root) as base_url, sync_playwright() as p:
            browser = p.chromium.launch(
                args=list(DETERMINISTIC_CHROMIUM_ARGS), headless=True
            )
            try:
                page = browser.new_page(viewport={"width": width, "height": height})
                page.route(
                    base_url + _PAGE_PATH,
                    lambda route: route.fulfill(
                        content_type="text/html", body=_PAGE_HTML
                    ),
                )
                page.goto(base_url + _PAGE_PATH)
                _evaluate(
                    page,
                    _LOAD_JS,
                    {
                        "url": f"{base_url}/{quote(self.module)}",
                        "factory": self.factory,
                        "options": {
                            **self.engine_options,
                            "width": width,
                            "height": height,
                        },
                        "deadlineMs": DEFAULT_DEADLINE_MS,
                    },
                    doing=f"loading {self.factory!r} from {self.module}",
                )
                yield PrevizSession(
                    self.timeline,
                    page,
                    (width, height),
                    facts={
                        "previz_version": _package_version(root),
                        "previz_module": self.module,
                        "previz_factory": self.factory,
                        "previz_options": dict(self.engine_options),
                        "chromium_args": list(DETERMINISTIC_CHROMIUM_ARGS),
                    },
                )
            finally:
                browser.close()


def _package_version(root: Path) -> str | None:
    """The ``version`` of the ``package.json`` in ``root``, if there is one."""
    manifest = root / "package.json"
    if not manifest.is_file():
        return None
    return json.loads(manifest.read_text(encoding="utf-8")).get("version")
