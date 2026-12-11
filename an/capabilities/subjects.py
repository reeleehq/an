"""The core's two non-asset subjects: the engine (a renderer) and the environment.

Core study §2.13: a requirement can name what the **engine** draws (which shot
kinds it claims, which optional members it implements — previz's rule, "a flag
can never disagree with the code") and what the **environment** has (ffmpeg, a
browser, LaTeX, an API key). Each gets one minimal, real analyser here, owned by
the core and registered on import of :mod:`an.capabilities`:

- ``engine`` — derived from the renderer object's *implemented members*:
  ``engine.render`` (``keys``: the ``Shot.renderer`` values it claims) and one
  ``engine.<member>`` per optional member it implements. When the ``Engine``
  protocol (P3) lands, its optional members join :data:`ENGINE_OPTIONAL_MEMBERS`
  and nothing else changes. A stub whose ``render`` always raises still claims
  its renderer here — the protocol cannot tell yet, and saying so is better
  than a declared flag that could lie. ``space.<name>``: the view spaces it
  lowers (an#257), from a ``view_spaces`` member, else
  :data:`DFLT_ENGINE_VIEW_SPACES`.
- ``environment`` — cheap probes only (``PATH`` lookups, an import spec —
  ``env.manim`` is ``manim`` and ``manimkit`` both importable —, the
  Playwright browser cache, the *presence* of API-key variables — never their
  values). No subprocess, no import of the probed package.

Both analysers take their evidence as ``doc`` so a test can inject it:
``environment_affordances(probe={"which": {...}, "env": {...}})``.

>>> profile = environment_affordances(probe={"which": {"ffmpeg"}, "env": {}, "modules": set(), "browsers": False})
>>> sorted(profile)
['env.ffmpeg']
"""

from __future__ import annotations

import importlib.util
import os
import shutil
from collections.abc import Iterable, Mapping
from typing import Any

from an.capabilities import (
    KEYS_PARAM,
    Analyser,
    register_analyser,
    register_capability,
)

__all__ = [
    "ENGINE_ANALYSER_VERSION",
    "ENGINE_OPTIONAL_MEMBERS",
    "ENVIRONMENT_ANALYSER_VERSION",
    "ENV_TOOLS",
    "ENV_KEYS",
    "ENV_MODULES",
    "SVG_FILTER_PRIMITIVES",
    "engine_affordances",
    "environment_affordances",
]

#: "2": `engine.measure_duration` joined the derivation (an#279).
#: "3": `engine.paint_order` joined it (an#430).
#: "4": `engine.svg_filter` joined it (an#701).
ENGINE_ANALYSER_VERSION: str = "4"
#: "2": `env.manim` joined the derivation (an#279).
ENVIRONMENT_ANALYSER_VERSION: str = "2"

#: Optional engine members a renderer may implement, each afforded as
#: ``engine.<member>`` when it is a callable attribute of the renderer.
#: ``measure_duration`` is how a whole-shot renderer that OWNS ITS CLOCK (Manim:
#: only its own ``play``/``wait`` calls decide how long a shot runs) says so —
#: the core asks it for the length before laying out the film (an#279).
ENGINE_OPTIONAL_MEMBERS: tuple[str, ...] = (
    "compile",
    "preview",
    "render_frames",
    "seek",
    "measure_duration",
)

#: ``capability: (executables, remedy)`` — afforded when any executable is on PATH.
ENV_TOOLS: dict[str, tuple[tuple[str, ...], str]] = {
    "env.ffmpeg": (
        ("ffmpeg",),
        "install ffmpeg (`brew install ffmpeg` on macOS, `apt install ffmpeg` on Debian)",
    ),
    "env.node": (("node",), "install Node.js (`brew install node`)"),
    "env.latex": (
        ("latex", "pdflatex", "xelatex"),
        "install a TeX distribution (MacTeX / TeX Live) so `latex` is on PATH",
    ),
    "env.rhubarb": (
        ("rhubarb",),
        "install Rhubarb Lip Sync (`brew install rhubarb-lipsync`)",
    ),
}

#: ``capability: (environment variables, remedy)`` — afforded when any is set.
ENV_KEYS: dict[str, tuple[tuple[str, ...], str]] = {
    "env.key.anthropic": (
        ("ANTHROPIC_API_KEY",),
        "set ANTHROPIC_API_KEY (needed by `an iterate` and the vision verifier)",
    ),
    "env.key.elevenlabs": (
        ("ELEVEN_API_KEY", "ELEVENLABS_API_KEY"),
        "set ELEVEN_API_KEY (needed by the ElevenLabs voices)",
    ),
}

#: ``capability: (python modules, remedy)`` — afforded when EVERY module is
#: importable (an import spec only: the module is never imported to find out).
ENV_MODULES: dict[str, tuple[tuple[str, ...], str]] = {
    "env.manim": (
        ("manim", "manimkit"),
        "pip install 'an[manim]' (Manim Community Edition and manimkit; on Linux "
        "first `apt install libcairo2-dev libpango1.0-dev`)",
    ),
}

ENV_BROWSER = register_capability(
    "env.browser",
    description="Playwright with a Chromium build, which the stage engine renders in",
    remedy="pip install 'an[cutout]' && playwright install chromium",
    subject="environment",
)
for _name, (_exes, _remedy) in ENV_TOOLS.items():
    register_capability(
        _name,
        description=f"`{_exes[0]}` is on PATH",
        remedy=_remedy,
        subject="environment",
    )
for _name, (_modules, _remedy) in ENV_MODULES.items():
    register_capability(
        _name,
        description=f"the {', '.join(_modules)} Python package(s) are importable",
        remedy=_remedy,
        subject="environment",
    )
for _name, (_vars, _remedy) in ENV_KEYS.items():
    register_capability(
        _name,
        description=f"the {_vars[0]} environment variable is set (its value is never read)",
        remedy=_remedy,
        subject="environment",
    )
ENGINE_RENDER = register_capability(
    "engine.render",
    description="the engine renders shots (keys: the Shot.renderer values it claims)",
    remedy="register a renderer that claims the shot's `renderer` (an.adapters.register_renderer)",
    subject="engine",
)
for _member in ENGINE_OPTIONAL_MEMBERS:
    register_capability(
        f"engine.{_member}",
        description=f"the engine implements the optional `{_member}` member",
        remedy=f"use an engine that implements `{_member}`",
        subject="engine",
    )

#: ADR 0002 decision 1's name for a rig whose parts nest in chains (an#340):
#: ``keys`` the chain roots, ``count`` the deepest chain's length in parts, so
#: ``rig.hierarchy>=3`` is "a limb with an elbow and a hand". Derived from the
#: rig model by ``an.stage.rig.rig_affordances``, for props by the stage's
#: ``prop`` analyser (``an.stage.props``) and for a genre's rigged kinds by the
#: genre's analyser.
RIG_HIERARCHY = register_capability(
    "rig.hierarchy",
    description=(
        "the rig nests its parts in chains (`nesting: bones`): keys = the chain "
        "roots, count = the deepest chain's length in parts"
    ),
    remedy=(
        "declare `nesting: bones` on the rig document and parent each part's "
        "bone to the bone it hangs from (an elbow's to the shoulder's)"
    ),
)

#: A rig's hinges (cutan#121): ``keys`` the parts that turn about a hinge on
#: the part they hang from, ``count`` how many hinges, so ``rig.joints:hand_l``
#: is "a hand that turns at the wrist". Every rig has them where a bone has a
#: parent, flat or nested (the ``solve`` pass's reading, ``an.stage.rig.rig_structure``);
#: ``rig.hierarchy`` says whether the parts are also drawn in chains.
RIG_JOINTS = register_capability(
    "rig.joints",
    description=(
        "the rig hinges its parts on their parents' (`Bone.parent`): keys = the "
        "parts that turn about a hinge, count = how many hinges"
    ),
    remedy=(
        "parent the part's bone to the bone it hangs from, and give that part a "
        "slot of its own"
    ),
)

#: The hinges with a range (cutan#121): ``keys`` the parts whose turn is
#: limited (``Bone.limits``), ``count`` how many, ``ranges`` each one's
#: ``[min, max]`` in degrees about the rest pose. ``rig.limits:forearm_l`` is
#: "an elbow that cannot bend backwards".
RIG_LIMITS = register_capability(
    "rig.limits",
    description=(
        "the rig's hinges carry ranges (`Bone.limits`): keys = the parts whose "
        "turn is limited, count = how many"
    ),
    remedy="give the part's bone `limits: [min, max]` in degrees about its rest pose",
)

#: The paint orders an engine can honour (an#430; G16 of the studio-set genre
#: review), the keys of ``engine.paint_order``: ``container`` -- it reorders
#: the items of one container (a far arm behind the torso it nests under,
#: an#403's ``z_index``); ``global`` -- it paints parts in one list across
#: containers (a chain interleaved with an unrelated part, ``paint_order``).
#: An engine declares the ones it honours as ``paint_orders``, the way it
#: declares ``view_spaces``; the stage compiler refuses a rig that needs one it
#: lacks, naming it, instead of assuming the stage.
PAINT_ORDERS: tuple[str, ...] = ("container", "global")
ENGINE_PAINT_ORDER = register_capability(
    "engine.paint_order",
    description=(
        "the engine paints parts in an order that is not their tree's (keys: "
        "`container`, reorder one container's items; `global`, one paint list "
        "across containers)"
    ),
    remedy=(
        "render the shot with an engine that declares that paint order (the "
        "stage does), or give the rig a draw order its tree already paints "
        "(`nesting: flat`, or each chain's parts together in draw order)"
    ),
    subject="engine",
)

#: The SVG filter primitives an engine rasterises in an SVG texture (an#701),
#: the keys of ``engine.svg_filter``: a text halo is ``feMorphology`` +
#: ``feGaussianBlur`` + ``feComponentTransfer`` + ``feFlood`` +
#: ``feComposite`` in each unit's texture. An engine declares the ones it draws
#: as ``svg_filters``, the way it declares ``paint_orders``; an engine that
#: rasterised SVG without them would draw the glyphs and drop the glow, so the
#: stage compiler refuses a halo it lacks, naming it. This is the Filter
#: Effects Module's whole list, which a browser-backed engine draws.
SVG_FILTER_PRIMITIVES: tuple[str, ...] = (
    "feBlend",
    "feColorMatrix",
    "feComponentTransfer",
    "feComposite",
    "feConvolveMatrix",
    "feDiffuseLighting",
    "feDisplacementMap",
    "feDropShadow",
    "feFlood",
    "feGaussianBlur",
    "feImage",
    "feMerge",
    "feMorphology",
    "feOffset",
    "feSpecularLighting",
    "feTile",
    "feTurbulence",
)
ENGINE_SVG_FILTER = register_capability(
    "engine.svg_filter",
    description=(
        "the engine rasterises SVG filter primitives inside an SVG texture "
        "(keys: the primitives, e.g. `feGaussianBlur`)"
    ),
    remedy=(
        "render the shot with an engine that declares those filter primitives "
        "(the stage does: Chromium rasterises its SVG textures), or drop the "
        "text block's `halo` (a `stroke_width` outline needs no filter)"
    ),
    subject="engine",
)


def missing_engine_terms(renderer_name: str, terms: Iterable[str]) -> list[str]:
    """The requirement ``terms`` the renderer registered as ``renderer_name``
    does not afford (an#430), ``[]`` when it affords them all or is not
    registered (an unknown renderer is reported by its own check).

    >>> missing_engine_terms("cutout", ["engine.paint_order:global"])
    []
    """
    from an.adapters._base import RendererLoadError, get_renderer
    from an.capabilities import Subjects, analyse, missing

    terms = list(terms)
    if not terms:
        return []
    try:
        renderer = get_renderer(renderer_name)
    except (KeyError, RendererLoadError):
        return []
    profile, _ = analyse("engine", renderer)
    return missing(Subjects(engine=profile), terms)


def _real_probe() -> dict[str, Any]:
    from an.check_requirements import playwright_browser_dirs

    exes = {e for exes, _ in ENV_TOOLS.values() for e in exes}
    browsers = any(
        name.startswith("chromium")
        for directory in playwright_browser_dirs()
        if os.path.isdir(directory)
        for name in os.listdir(directory)
    )
    return {
        "which": {e for e in exes if shutil.which(e)},
        "env": {v for vs, _ in ENV_KEYS.values() for v in vs if os.environ.get(v)},
        "modules": {
            m
            for m in ("playwright", *(m for ms, _ in ENV_MODULES.values() for m in ms))
            if importlib.util.find_spec(m) is not None
        },
        "browsers": browsers,
    }


def _derive_environment(
    doc: Mapping[str, Any] | None, art: Mapping[str, Any]
) -> dict[str, dict[str, Any]]:
    probe = dict(doc) if doc else _real_probe()
    out: dict[str, dict[str, Any]] = {}
    for name, (exes, _) in ENV_TOOLS.items():
        found = [e for e in exes if e in probe.get("which", ())]
        if found:
            out[name] = {KEYS_PARAM: found}
    for name, (variables, _) in ENV_KEYS.items():
        if any(v in probe.get("env", ()) for v in variables):
            out[name] = {}
    for name, (modules, _) in ENV_MODULES.items():
        if all(m in probe.get("modules", ()) for m in modules):
            out[name] = {}
    if "playwright" in probe.get("modules", ()) and probe.get("browsers"):
        out[ENV_BROWSER.name] = {}
    return out


#: The view spaces an engine lowers (an#257), for a renderer that does not
#: declare them itself in a ``view_spaces`` member. A stopgap with one entry:
#: the stage engine re-renders a framing2d view (its ``stage.camera`` property
#: space). When P3's ``Engine`` protocol gives engines a ``view_spaces`` member,
#: the stage engine declares it and this table empties.
DFLT_ENGINE_VIEW_SPACES: dict[str, tuple[str, ...]] = {
    "cutout": ("framing2d", "multiplane")
}
#: The capability prefix of a view space an engine lowers (``space.framing2d``).
VIEW_SPACE_PREFIX: str = "space."


def _derive_engine(renderer: Any, art: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    claims = tuple(getattr(renderer, "supported_renderers", ()) or ())
    if callable(getattr(renderer, "render", None)) and claims:
        out[ENGINE_RENDER.name] = {KEYS_PARAM: list(claims)}
    for member in ENGINE_OPTIONAL_MEMBERS:
        if callable(getattr(renderer, member, None)):
            out[f"engine.{member}"] = {}
    orders = tuple(getattr(renderer, "paint_orders", ()) or ())
    if orders:
        out[ENGINE_PAINT_ORDER.name] = {KEYS_PARAM: list(orders)}
    filters = tuple(getattr(renderer, "svg_filters", ()) or ())
    if filters:
        out[ENGINE_SVG_FILTER.name] = {KEYS_PARAM: list(filters)}
    spaces = getattr(renderer, "view_spaces", None)
    if spaces is None:
        spaces = DFLT_ENGINE_VIEW_SPACES.get(getattr(renderer, "name", ""), ())
    for space in spaces:
        out[VIEW_SPACE_PREFIX + space] = {}
    return out


register_analyser(
    Analyser(
        "environment",
        ENVIRONMENT_ANALYSER_VERSION,
        _derive_environment,
        subject="environment",
    )
)
register_analyser(
    Analyser("engine", ENGINE_ANALYSER_VERSION, _derive_engine, subject="engine")
)


def environment_affordances(
    *, probe: Mapping[str, Any] | None = None
) -> dict[str, dict[str, Any]]:
    """What this machine affords: tools on PATH, a browser, API keys set.

    ``probe`` injects the evidence (``which``, ``env``, ``modules``,
    ``browsers``); ``None`` probes the real machine (cheap: no subprocess).
    """
    return _derive_environment(probe, {})


def engine_affordances(renderer: Any) -> dict[str, dict[str, Any]]:
    """What a renderer (or a registered renderer's name) affords, from its members.

    >>> class Fake:
    ...     supported_renderers = ("toy",)
    ...     def render(self, shot, ctx): ...
    ...     def preview(self, shot): ...
    >>> engine_affordances(Fake())
    {'engine.render': {'keys': ['toy']}, 'engine.preview': {}}
    """
    if isinstance(renderer, str):
        from an.adapters import get_renderer

        renderer = get_renderer(renderer)
    return _derive_engine(renderer, {})
