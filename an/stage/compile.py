"""Compile a top-level `Shot` (renderer="cutout") into a `CutoutSceneJSON`.

This is the bridge between the renderer-agnostic `an.ir` types and the
cutout-specific JSON contract that the JS runtime will consume in Phase 2B.

Strategy:

1. **Resolve entities** from the project mall: each `AssetRef` in
   ``shot.entities`` becomes a sub-tree of the cutout scene (a character with
   placeholder rect parts when the character store has no sidecar art yet).
2. **Flatten authoring actions** via `an.ir.compose.flatten` — every
   `tween`/`set`/`play`/composition produces leaf `FlatAction`s with
   absolute times.
3. **Compile each FlatAction to PlacedClipJSON entries** on the appropriate
   track. Tween → a 2-keyframe AnimationClipJSON + a PlacedClipJSON (or, under
   ``step_hz``, a grid of step-eased keyframes — an#89). Set →
   a step channel that HOLDS until the next action on the same
   target/property. Play → a per-instance clip (``__play__{n}``) resolved
   from the target's descriptor animation (an#7).

The compiler is deterministic and side-effect-free (it doesn't write to the
mall). It reads only.

>>> from an.ir.schema import Meta, SceneIR, Shot
>>> from an.stage.compile import compile_shot
>>> shot = Shot(id="s1", renderer="cutout", duration=2.0)
>>> j = compile_shot(shot, mall={"characters": {}})
>>> j.timeline.duration
2.0
"""

from __future__ import annotations

import dataclasses
import hashlib
import math
import re
import warnings
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol

from an.base import (
    BESIDE_HOST_OVERRIDE,
    DEFAULT_FPS,
    DEFAULT_RESOLUTION,
    GROUND_OVERRIDE,
    PAINT_KEYS_OVERRIDE,
    RIDER_BEHIND,
    RIDER_IN_FRONT,
    paint_key_items,
    paint_key_rank,
    rider_host_key,
    PLANE_REST_VALUES,
    TRANSFORM_PROPERTIES,
    TRIM_PROPERTIES,
    Z_INDEX_PROPERTY,
    swap_set_name_problem,
)
from an.stage.easing import apply_easing
from an.stage.rig import (
    Attachment,
    Bone,
    Skin,
    art_src,
    attachment_box,
    drawn_attachment,
    build_rig_subtree,
    part_probe,
    primary_slot_per_bone,
    raster_digest,
    RigError,
)

# The rig builder lives in `an.stage.rig`, public since an#338. These are the
# compiler's historical spellings, re-exported so old imports keep working.
from an.stage.rig import (  # noqa: F401  (re-exported)
    CHARACTER_ART_PREFIX,
    CONTAIN_FIT,
    PROP_ART_PREFIX,
    SCENE_PX_PER_VIEW_BOX,
    _record_missing_parts,
    _register_texture,
    _swap_key_geometry,
    art_src as _svg_asset_src,
    bone_extent_centre as _rig_origin,
    bone_positions as _bone_positions,
    build_rig_subtree as _build_svg_character_subtree,
    part_probe as _part_probe,
    raster_digest as _raster_digest,
)
from an.genres import action_kind, action_kind_names, entity_kind, entity_space_resolver
from an.genres.registry import CompilePass
from an.ir.frames import lag_filter, lag_resample
from an.ir.compose import FlatAction, flatten
from an.ir.schema import (
    CameraKey,
    Action,
    AssetRef,
    Meta,
    SetAction,
    Shot,
    TweenAction,
    resolve_step_hz,
)

from an.stage.serialize import (
    AnimationClipJSON,
    AssetJSON,
    AssetResolutionJSON,
    AssetsJSON,
    ChannelJSON,
    CutoutSceneJSON,
    CutoutSceneMetaJSON,
    KeyframeJSON,
    NodeJSON,
    PlacedClipJSON,
    TimelineJSON,
    TrackJSON,
    TransformJSON,
    VisualJSON,
    PathJSON,
)
from an.stage.raster import art_size, is_raster, short_digest, versioned_src
from an.ir.camera import CAMERA_MOVES, PAN_FRACTION, CameraError  # noqa: F401  (re-exported)
from an.ir.camera import camera_keys as _camera_keys
from an.ir.camera import (
    camera_shake_offsets,
    dolly_frames,
    dolly_growth,
    follow_overlay,
)
from an.frame_clock import (  # the grid rules (an#626)
    camera_grid,
    frame_times,
    step_times,
)
from an.ir.migrate import DocumentKind, migrate
from an.stage.environments import PLANE_FILL_SPAN as _PLANE_FILL_SPAN
from an.stage.environments import (
    ENVIRONMENT_DOCUMENT_KIND,
    EnvironmentDescriptor,
    Plane,
    PlaneFactorError,
    environment_from_document,
    plane_transform,
)
from an.stage.props import PROP_DOCUMENT_KIND, PropDescriptor
from an.stage.paths import (
    PATH_DOCUMENT_KIND,
    PathDescriptor,
    drawn_polyline,
    resolve_path,
)
from an.stage import tree as stage_tree
from an.stage.text_layout import build_text_subtree, svg_data_uri, text_document  # noqa: F401  (re-exported)
from an.stage.text import font_base_dir, halo_engine_problem, text_entity_problem
from an.paint import Gradient
from an.styles import STYLE_DOCUMENT_KIND, StylePack, resolve_palette, surface_for
from an.stage.surface import (
    apply_surface,
    faded_treated_targets,
    grain_node,
)


def style_pack_for(scene_meta, styles_store: Mapping) -> "StylePack | None":
    """The `StylePack` a scene declares, or ``None`` (an#112).

    ``None`` for every document written before an#112 and for every scene that
    declares no pack — which is what makes this feature byte-identity-free: the
    no-pack path is a lookup with a default, not a rewrite.

    A declared pack that is missing, or is not a `StylePack`, RAISES. An art
    direction the author asked for and did not get is a different picture that
    renders happily, which is the an#33 failure this package refuses everywhere
    else.
    """
    key = getattr(scene_meta, "style_pack", None)
    if not key:
        return None
    raw = None
    if key in styles_store:
        try:
            raw = styles_store[key]
        except KeyError:
            raw = None
    if not isinstance(raw, dict) or raw.get("kind") != STYLE_DOCUMENT_KIND.name:
        raise CutoutCompileError(
            f"the scene declares style_pack={key!r}, which is "
            + ("not a StylePack" if raw is not None else "not in the styles store")
            + ". A pack the author asked for and did not get is a DIFFERENT "
            "picture that renders happily — the failure an#33 exists to stop. "
            "Create it, or remove `style_pack` from the scene's meta."
        )
    return StylePack.model_validate(migrate(dict(raw), kind=STYLE_DOCUMENT_KIND.name))


def compile_args(
    shot: Shot,
    *,
    mall: Mapping[str, Mapping] | None,
    fps: float,
    width: int,
    height: int,
    strict_assets: bool = False,
    scene_step_hz: float | None = None,
    style_pack: "StylePack | None" = None,
    default_easing: Any = None,
    frame_samples: Sequence[Sequence[float]] | None = None,
    light: Any = None,
    px_per_metre: float | None = None,
) -> dict[str, Any]:
    """:func:`compile_shot`'s keywords for ``shot`` from settled values: the
    ONE place they are spelled out (an#713). The render path calls it with its
    `RenderContext`'s values (``an.stage.render.context_compile_args``), every
    other caller through :func:`rendered_compile_args`.

    ``fps`` may be fractional (a camera's 29.97): the compiled document's frame
    grid is integral, so it is rounded here, and capture and mux keep the exact
    rate. The step grid is the shot's over the scene's
    (:func:`an.ir.schema.resolve_step_hz`). ``frame_samples`` are the
    instants the render samples (``RenderContext.frame_samples``), which a
    follow or a dolly is keyed at too (an#626); ``None``, a frame each.

    >>> args = compile_args(Shot(id="s"), mall={}, fps=29.97, width=8, height=6, scene_step_hz=12.0)
    >>> args["fps"], args["step_hz"], (args["width"], args["height"])
    (30, 12.0, (8, 6))
    """
    return dict(
        mall=mall,
        fps=int(round(fps)),
        width=width,
        height=height,
        strict_assets=strict_assets,
        step_hz=resolve_step_hz(shot, scene_step_hz),
        style_pack=style_pack,
        default_easing=default_easing,
        frame_samples=frame_samples,
        sample_fps=float(fps) if frame_samples is not None else None,
        light=light,
        px_per_metre=px_per_metre,
    )


#: How :func:`rendered_compile_args` finds a scene's pack: ``(meta, styles
#: store) -> StylePack | None``.
PackResolver = Callable[[Meta, Mapping], "StylePack | None"]


def rendered_compile_args(
    shot: Shot,
    meta: Meta,
    mall: Mapping[str, Mapping] | None,
    *,
    fps: float | None = None,
    width: int | None = None,
    height: int | None = None,
    strict_assets: bool = False,
    resolve_pack: PackResolver = style_pack_for,
) -> dict[str, Any]:
    """:func:`compile_shot`'s keywords for ``shot`` as ``an render`` compiles
    it under the scene's ``meta`` and no overrides (an#713): for every caller
    outside the render path (validate, the preview, the orchestrator's check,
    continuity, the bench's contract).

    The render's own defaults: ``fps`` (``None`` = the scene's, else
    ``DEFAULT_FPS``), ``width``/``height`` (``None`` = the scene's, else
    ``DEFAULT_RESOLUTION``), the scene's step grid, default easing and light. The pack
    is ``resolve_pack(meta, mall["styles"])``: by default
    :func:`style_pack_for`, which RAISES on a missing pack (an#33); a caller
    that already holds one passes ``lambda *_: pack``.

    >>> args = rendered_compile_args(Shot(id="s", step_hz=12.0), Meta(), {})
    >>> args["fps"] == Meta().fps, args["step_hz"], args["style_pack"]
    (True, 12.0, None)
    >>> rendered_compile_args(Shot(id="s"), Meta(), {}, fps=23.976)["fps"]
    24
    """

    def given_or(value, default):
        return default if value is None else value

    res = meta.resolution
    return compile_args(
        shot,
        mall=mall,
        fps=given_or(fps, meta.fps or DEFAULT_FPS),
        width=given_or(width, res.width or DEFAULT_RESOLUTION[0]),
        height=given_or(height, res.height or DEFAULT_RESOLUTION[1]),
        strict_assets=strict_assets,
        scene_step_hz=meta.step_hz,
        style_pack=resolve_pack(meta, (mall or {}).get("styles") or {}),
        default_easing=meta.default_easing,
        light=meta.light,
        px_per_metre=meta.px_per_metre,
    )


def compile_as_rendered(
    shot: Shot,
    scene: Any,
    mall: Mapping[str, Mapping] | None,
    *,
    fps: float,
) -> tuple["CutoutSceneJSON | None", Exception | None]:
    """``shot`` compiled as ``an render`` compiles it: ``(document, None)``,
    ``(None, the compile error)``, or ``(None, None)`` for a shot the stage
    does not render (an#636, moved from :mod:`an.verify.constraints`).

    ``scene`` gives the resolution, the step grid (the shot's, else the
    scene's), the default easing and the **style pack** the render uses
    (:func:`style_pack_for`; a pack that cannot be read compiles as none, the
    style check reports it): the ``solve`` pass reads the pack's gravity and
    damping, so a document compiled without it is a different solve (an#534).
    The compiler's warnings are the render's, not the caller's, and are
    silenced. What every compile-based validate check reads, once per shot
    (:func:`an.verify.constraints.compile_outcome` memoises it).
    """
    import warnings

    from an.stage import draws_on_stage

    if not draws_on_stage(shot):
        return None, None

    def pack_or_none(meta: Meta, styles: Mapping) -> "StylePack | None":
        try:
            return style_pack_for(meta, styles)
        except Exception:  # noqa: BLE001 - a broken pack is the style check's to report
            return None

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # the render's warnings, not validate's
            doc = compile_shot(
                shot,
                **rendered_compile_args(
                    shot, scene.meta, mall, fps=fps, resolve_pack=pack_or_none
                ),
            )
    except Exception as e:  # noqa: BLE001 - reported by the check that owns it
        return None, e
    return doc, None


def _warn_about_art_a_pack_cannot_reach(
    pack: "StylePack | None", reached: set[str], skipped: set[str]
) -> None:
    """Say, in ONE line, which rigs the pack could not recolour.

    A pack recolours what the COMPILER decides and SVG art whose descriptor
    tags its colour roles (`colour_roles`, written by the character factory).
    Untagged SVG art — hand-drawn, DiceBear — renders exactly as drawn, and the
    author has to hear that from the compiler rather than from the frames.

    The text depends only on the pack and the untagged rigs, never on the shot
    or on what WAS reached, so Python's warning registry shows it once per
    process per distinct set: one line for a scene whose cast does not change,
    not a paragraph per shot (the e2e style test counted ~5 wrapped lines per
    shot). A cast that changes between shots gets one line per distinct set.
    """
    if pack is None or not skipped or not (pack.roles or pack.entities):
        # A pack with no colour roles (surface treatments only, say) has
        # nothing it could have failed to recolour.
        return
    also = (
        " Its surface treatments (outline, shadow, glow) are copies, not "
        "recolours, and those do reach them (an#163)."
        if pack.surface is not None or pack.entity_surfaces
        else ""
    )
    warnings.warn(
        f"style pack {pack.name!r} could not reach {sorted(skipped)}: that SVG "
        "art carries no colour role for what the pack sets (hand-drawn or "
        "DiceBear art is untagged), so it renders as drawn; "
        "`an character new --offline` tags every part." + also,
        CutoutCompileWarning,
        stacklevel=3,
    )


def _has_raster_parts(desc_data: Mapping[str, Any]) -> bool:
    """Whether any attachment of any skin of a rig document is raster art."""
    for skin in (desc_data.get("skins") or {}).values():
        for attachments in ((skin or {}).get("slots") or {}).values():
            for att in (attachments or {}).values():
                if isinstance(att, Mapping) and is_raster(att.get("path") or ""):
                    return True
    return False


def note_raster_rig(
    entity: AssetRef,
    desc_data: Mapping[str, Any],
    pack: "StylePack | None",
    raster: set[str] | None,
) -> None:
    """Record a rig with raster parts that a colour-setting pack is applied to.

    Public (an#338) because a genre that builds a rig calls it before
    :func:`an.stage.rig.build_rig_subtree`, as the prop builder does.
    """
    if (
        raster is not None
        and pack is not None
        and (pack.roles or pack.entities)
        and _has_raster_parts(desc_data)
    ):
        raster.add(entity.id)


_note_raster_rig = note_raster_rig  # the historical spelling, re-exported


def _warn_raster_parts_not_recoloured(
    pack: "StylePack | None", raster: set[str]
) -> None:
    """Say ONCE that a pack's colours do not reach raster parts (an#211).

    A raster part's colours are pixels, not literals a descriptor can tag, so
    a StylePack leaves it exactly as drawn. Stable text (the pack and the rigs,
    nothing shot-specific), so Python's registry shows it once per process per
    distinct set, like the untagged-art warning beside it.
    """
    if pack is None or not raster:
        return
    warnings.warn(
        f"style pack {pack.name!r}: {sorted(raster)} carry raster (PNG/JPEG/WebP) "
        "parts, which a pack cannot recolour — their colours are pixels, not "
        "tagged literals — so those parts render as drawn. Surface treatments "
        "(outline, shadow, glow) still reach them.",
        CutoutCompileWarning,
        stacklevel=3,
    )


def _warn_surface(notes: list[str]) -> None:
    """Say what a surface treatment could not do (an#163) — never silently."""
    for note in notes:
        warnings.warn(f"surface treatment: {note}", CutoutCompileWarning, stacklevel=3)


PROCEDURAL_MOUTH_SETS: frozenset[str] = frozenset({"viseme"})


#: The authored spelling of a per-node colour multiply, and the three channels
#: the compiler expands it into (an#62).
#:
#: One authored property, three channels, and the split is deliberate. Colour
#: interpolation could have been a third mode in `channel.evaluate` — it lerps
#: numbers and SNAPS everything else (an#86) — but that evaluator has a twin in
#: `runtime.js` kept in step by `tests/test_cutout_channel_parity.py`, and the
#: parity test exists because the two have drifted before. Expanding here means
#: the per-channel lerp IS the existing numeric path and neither evaluator ever
#: learns what a colour is.
#: `#rrggbb` only — no shorthand, no alpha channel. A three-digit form would
#: be a second spelling of the same colour, and `#rrggbbaa` would silently
#: drop its alpha, since `tint` is a multiply and opacity is `alpha`.
_HEX_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")

TINT_PROPERTY: str = "tint"
TINT_COMPONENTS: tuple[str, str, str] = ("tint_r", "tint_g", "tint_b")


def _property_rest_values() -> dict[str, float]:
    """Rest ("identity") value per animatable property, derived from the schema.

    A tween that declares no ``from_value`` starts from the value its property
    has at that moment (an#212, :func:`_value_at`) — and with nothing placed or
    animated before it, that is this rest value. This is not cosmetic: offsets and rotations rest at 0.0, but the
    *multiplicative* properties rest at 1.0, and defaulting all of them to 0.0
    silently breaks the two most obvious uses of a tween — a fade-out (``alpha``
    starting at 0 is already invisible, so the fade never happens and the
    element simply is not there) and a scale move (the subject pops in from
    nothing). Nothing had noticed because the camera builds its own explicit
    keyframes and no example authors a scale or alpha tween.

    **Derived, not restated.** A node's rest pose *is* ``TransformJSON``'s field
    defaults, so reading them off the model keeps one source of truth; a
    hand-maintained copy would be a second place to forget.
    """
    rest = {
        name: float(field.default)
        for name, field in TransformJSON.model_fields.items()
        if isinstance(field.default, (int, float))
        and not isinstance(field.default, bool)
    }
    # `rotation_rad` is an accepted alias for `rotation` in the runtime's
    # property switch; it is not a schema field, so it has to be added here
    # rather than derived.
    rest["rotation_rad"] = rest["rotation"]
    # `tint_r/g/b` (an#62) are the same kind of exception, for a reason worth
    # stating: they are ANIMATION-channel properties the runtime applies, not
    # node rest state. Putting them on `TransformJSON` would add three defaulted
    # fields to every serialized node and move all ten corpus contract hashes —
    # for a feature almost no scene uses — and a node with no tint channel is
    # already untinted, because the runtime's own default is white. They rest at
    # 1.0 because tint is a MULTIPLY: 1.0 is the identity, and the 0.0 default
    # would render every untweened rig black.
    for component in TINT_COMPONENTS:
        rest[component] = 1.0
    # `trim_start`/`trim_end` (an#160) are the same kind of exception: channel
    # properties of a PATH node's visual, not node rest state. The rest is the
    # fully drawn path, so a draw-on names its `from_value` (0).
    rest["trim_start"] = 0.0
    rest["trim_end"] = 1.0
    rest["dash_offset"] = 0.0  # an#161: a path's dash phase, same exception
    # an#314: the plane properties are the same exception — channel properties
    # the runtime applies to a node it draws on a tilted plane, never node rest
    # state (a defaulted field would move every corpus hash). The rest is the
    # untilted plane, the eye one frame height away, no far fade.
    rest.update(PLANE_REST_VALUES)
    return rest


#: See :func:`_property_rest_values`.
_PROPERTY_REST_VALUES: dict[str, float] = _property_rest_values()


#: Every property name the JS runtime's ``applyProperty`` STATIC switch
#: implements — exactly the numeric transform vocabulary (the rest-value SSOT
#: above). This is the Python side of the two-evaluator drift gate:
#: ``tests/test_loud_discards.py`` extracts the runtime's actual switch cases
#: and asserts exact equality with this set, in both directions. It replaced
#: ``pose.py``'s allow-list when the Python applier was deleted (an#86).
#: Any OTHER property is a swap-set name, applied dynamically through the
#: node's ``asset_sets`` projection (an#87) — ``viseme`` left the static
#: switch when that landed, which is precisely what makes it a conventional
#: set name rather than control flow.
RUNTIME_APPLIED_PROPERTIES: frozenset[str] = frozenset(_PROPERTY_REST_VALUES)


class CutoutCompileError(ValueError):
    """A shot cannot be compiled to a cutout scene. Carries actionable detail.

    A ``ValueError`` rather than a ``RuntimeError`` — unlike the rest of this
    package's error tree — because every one of these is "this value is not in
    the known set", which is the existing idiom for argument-level rejection.
    The render-time errors stay ``RuntimeError``: they are failures of the
    machinery, not of the input.
    """


class CutoutCompileWarning(UserWarning):
    """A shot compiles, but something in it will not reach the screen.

    The line between this and :class:`CutoutCompileError` is whether the author
    could plausibly have meant it. An unknown ``camera.move`` is always a
    mistake, so it raises. A speaker with no mouth is usually an off-screen
    narrator and occasionally a typo — refusing it would break the documented
    idiom, and passing in silence is what this whole change is against.
    """


def _rest_value_for(prop: str, target: str) -> float:
    """The identity of ``prop`` — the implicit start of a tween on a node
    nothing has placed or moved (:func:`_built_value`) — or refuse to invent one.

    A property with no numeric identity — a viseme code, a colour — has no
    meaningful "start from rest". Substituting 0.0 does not mean "unchanged", it
    means *zero*, and the renderer will happily apply it: a colour-valued tween
    with an implicit 0.0 start renders its subject solid black for the whole
    shot, silently. So this raises rather than guessing.
    """
    if prop in _PROPERTY_REST_VALUES:
        return _PROPERTY_REST_VALUES[prop]
    raise CutoutCompileError(
        f"tween on {target!r}:{prop!r} has no from_value, and {prop!r} has no "
        f"rest value to start from (known: {sorted(_PROPERTY_REST_VALUES)}). "
        "Give the action an explicit from_value, or use a `set` action if you "
        "meant to change it discretely — a tween cannot interpolate from a "
        "value that does not exist, and defaulting it to 0 would render as "
        "'fully transparent' / 'black' / 'scaled to nothing' rather than as "
        "'unchanged'."
    )


#: Fallback for a property with no declared rest value.
#:
#: Reachable only by a property that is neither a transform field nor an alias —
#: i.e. a discrete one such as ``viseme``, for which no numeric identity is
#: meaningful. Multiplying such a property by an implicit 0.0 is how a
#: colour-valued tween would render its subject solid black, so the compiler
#: refuses instead: see :func:`_rest_value_for`.
_DFLT_PROPERTY_REST_VALUE: float | None = None

# The emotion → brow-tilt table that lived here is retired (an#98): `[emotion]`
# is sugar for an `expression` leaf, resolved by the face solver
# (`_add_face_clips`) from `cutan.expression.presets`.


def _runtime_node_paths(node: NodeJSON, prefix: str = "") -> set[str]:
    """Every path the JS runtime will index for ``node``'s subtree.

    The rule is :mod:`an.stage.tree`'s (``scope`` included, an#343), with the
    detail that the synthetic top-level ``root`` container is NOT indexed — the
    compiler emits target paths starting at the entity name.
    """
    if not prefix and node.name == stage_tree.SYNTHETIC_ROOT:
        return stage_tree.paths(node)
    return {path for path, _ in stage_tree.walk(node, prefix)}


#: How many "did you mean" paths an unknown-target message offers.
DFLT_TARGET_SUGGESTIONS: int = 3
#: `difflib` similarity a path must reach to be offered as a suggestion.
_TARGET_SUGGESTION_CUTOFF: float = 0.6
#: The runtime's camera node: indexed by the runtime, absent from the tree.
CAMERA_NODE: str = "root"


def node_path_suggestions(
    target: str, paths: Iterable[str], *, n: int = DFLT_TARGET_SUGGESTIONS
) -> list[str]:
    """The built node paths a mistyped ``target`` most plausibly meant.

    The paths of the SAME entity that end in the same part name — the usual
    mistake is a missing level (``ned/left_brow`` for ``ned/head/left_brow``)
    — or, when there are none, the closest spellings.

    >>> built = ["ned", "ned/head", "ned/head/left_brow", "ned/head/mouth", "ned/arm_l"]
    >>> node_path_suggestions("ned/left_brow", built)
    ['ned/head/left_brow']
    >>> node_path_suggestions("ned/arm_x", built)
    ['ned/arm_l']
    >>> node_path_suggestions("zzz", built)
    []
    """
    import difflib

    paths = sorted(set(paths))
    entity, _, _ = target.partition("/")
    leaf = target.rsplit("/", 1)[-1]
    same_leaf = [
        p
        for p in paths
        if p != target and p.split("/", 1)[0] == entity and p.rsplit("/", 1)[-1] == leaf
    ]
    if same_leaf:  # a part found by name beats any spelling guess
        return same_leaf[:n]
    return difflib.get_close_matches(
        target, paths, n=n, cutoff=_TARGET_SUGGESTION_CUTOFF
    )


def unknown_target_message(target: str, paths: Iterable[str]) -> str:
    """One sentence saying ``target`` is not a built node, with suggestions.

    Shared by the compiler (which raises it) and ``an validate`` (which
    reports it), so the two say the same thing about the same path.

    >>> print(unknown_target_message("ned/mouth", ["ned", "ned/head", "ned/head/mouth"]))
    'ned/mouth' is not a node of the built scene; did you mean 'ned/head/mouth'? (nodes of 'ned': ['ned', 'ned/head', 'ned/head/mouth'])
    """
    paths = sorted(set(paths))
    entity = target.split("/", 1)[0]
    msg = f"{target!r} is not a node of the built scene"
    suggestions = node_path_suggestions(target, paths)
    if suggestions:
        msg += "; did you mean " + " or ".join(repr(s) for s in suggestions) + "?"
    own = [p for p in paths if p.split("/", 1)[0] == entity]
    if own:
        msg += f" (nodes of {entity!r}: {own})"
    else:
        entities = sorted({p.split("/", 1)[0] for p in paths})
        msg += f" (no entity {entity!r}; entities: {entities})"
    return msg


def _check_channel_targets(
    animations: Mapping[str, AnimationClipJSON], paths: frozenset[str], *, shot_id: str
) -> None:
    """Refuse a channel whose target the runtime will not find (an#193).

    The runtime throws on an unknown node from inside the frame loop, which
    reached the author as a JavaScript stack trace from Chromium. Every channel
    is swept here, after every emission pass, so authored, preset and
    generated targets are all held to the tree that was actually built.
    """
    known = paths | {CAMERA_NODE}
    for clip in animations.values():
        for channel in clip.channels:
            if channel.target not in known:
                raise CutoutCompileError(
                    f"shot {shot_id!r}: a {channel.property!r} animation targets "
                    f"an unknown node — {unknown_target_message(channel.target, paths)}."
                )


@dataclass(frozen=True)
class _SwapVocabulary:
    """What the built scene can swap, and what the descriptors declare.

    The compiler's one source of swap truth for a shot (an#87), built AFTER
    the scene tree so ``node_sets`` reflects what actually resolved:

    - ``node_sets`` — node path → set name → {KEY: texture alias}: the per-slot
      projections stamped on each visual (``VisualJSON.asset_sets``). The
      procedural drawn mouth is in here too — it declares its set on its
      visual like everything else, so nothing below names a set specially.
    - ``node_asset_ids`` — node path → the visual's default texture alias,
      which is what makes a set's REST key derivable (the key whose alias is
      the default attachment).
    - ``declared`` — entity id → set name → declared keys, from the MIGRATED
      descriptor. Declared-but-unresolved (art missing) is the escalation
      case; undeclared is an authoring error. Entities without a descriptor
      are absent, and their built nodes' sets ARE their declaration.
    - ``paths`` — every node path the runtime will index (targets check).
    """

    node_sets: dict[str, dict[str, dict[str, str]]]
    node_asset_ids: dict[str, str | None]
    declared: dict[str, dict[str, frozenset[str]]]
    paths: frozenset[str]
    #: entity id → set → {KEY: attachment name}, as DECLARED (an#7 needs the
    #: attachment names: descriptor animation tracks name attachments).
    declared_maps: dict[str, dict[str, dict[str, str]]] = field(default_factory=dict)
    #: entity id → its MIGRATED descriptor (an#7: `play` resolves against
    #: it through `cutan.characters.play`, the same code `an validate` runs).
    descriptors: dict[str, Any] = field(default_factory=dict)
    #: entity id → `rel_path -> art on disk`, or None when the store cannot
    #: say (then every declared attachment is assumed present — the part
    #: probe's own rule, so resolution and the rig builder agree).
    art_exists: dict[str, Callable[[str], bool] | None] = field(default_factory=dict)
    #: node path → its rest transform, so a descriptor animation's DEVIATIONS
    #: can be turned into the absolute values channels carry.
    node_transforms: dict[str, TransformJSON] = field(default_factory=dict)
    #: entity id → k, the view_box → scene-pixel factor its rig was built with.
    entity_scale: dict[str, float] = field(default_factory=dict)
    #: target → its property space (:func:`an.genres.entity_space_resolver`),
    #: the policy `an validate` checks values with too (review-244 S7).
    space_of: Callable[[str], Any] | None = None
    #: Node paths whose visual is a stroked path — the only nodes a
    #: `trim_start`/`trim_end` channel may target (an#160).
    path_nodes: frozenset[str] = frozenset()
    #: entity id → its kind (`AssetRef.kind`): which entities resolve their
    #: methods on the capability registry (characters, an#248).
    entity_kinds: dict[str, str] = field(default_factory=dict)
    #: path node → {trim property: the value its document starts at}. A trim
    #: tween with no `from_value` starts HERE, not at the global rest value:
    #: a document with `trim_end: 0` authored as "tween trim_end to 1" is a
    #: draw-on, and starting it at 1.0 drew the whole path from frame 0.
    path_trims: dict[str, dict[str, float]] = field(default_factory=dict)

    def swap_capable_paths(self, entity_id: str, set_name: str) -> list[str]:
        """Node paths under ``entity_id`` that can apply ``set_name``."""
        return sorted(
            p
            for p, sets in self.node_sets.items()
            if p.split("/", 1)[0] == entity_id and set_name in sets
        )

    def rest_key(self, path: str, set_name: str) -> str | None:
        """The key a node shows at rest for ``set_name``, or None.

        The key whose alias is the visual's default texture — for an SVG
        mouth the slot's default attachment, for the drawn mouth (whose keys
        map to themselves) the runtime's initial ``X``. Derived, so a viseme
        vocabulary other than Rhubarb's (MPEG-4 numbers, Azure names) still
        knows how to close the mouth.
        """
        key_map = self.node_sets.get(path, {}).get(set_name) or {}
        asset_id = self.node_asset_ids.get(path)
        for key, alias in key_map.items():
            if alias == asset_id:
                return key
        if asset_id is None and "X" in key_map:
            return "X"
        return None


def _swap_vocabulary(
    root: NodeJSON, shot: Shot, mall: Mapping[str, Mapping]
) -> _SwapVocabulary:
    node_sets: dict[str, dict[str, dict[str, str]]] = {}
    node_asset_ids: dict[str, str | None] = {}
    node_transforms: dict[str, TransformJSON] = {}
    path_nodes: set[str] = set()
    path_trims: dict[str, dict[str, float]] = {}

    # The synthetic root is skipped, as the runtime does (an.stage.tree).
    for path, node in stage_tree.walk_children(root):
        node_transforms[path] = node.transform
        v = node.visual
        if v is not None and v.kind == "path":
            path_nodes.add(path)
            if v.path is not None:
                # A fill with no border (an#161) has no stroke to trim.
                path_trims[path] = (
                    {"trim_start": v.path.trim_start, "trim_end": v.path.trim_end}
                    if v.path.stroke_width > 0
                    else {}
                )
                if v.path.dash > 0:  # only a dashed path has an offset
                    path_trims[path]["dash_offset"] = v.path.dash_offset
        if v is not None and v.asset_sets:
            node_sets[path] = v.asset_sets
            node_asset_ids[path] = v.asset_id

    declared: dict[str, dict[str, frozenset[str]]] = {}
    declared_maps: dict[str, dict[str, dict[str, str]]] = {}
    descriptors: dict[str, Any] = {}
    art_exists: dict[str, Callable[[str], bool] | None] = {}
    entity_scale: dict[str, float] = {}
    for entity in shot.entities:
        kind = entity_kind(entity.kind)
        declare = kind.swap_declaration if kind is not None else None
        decl = declare(entity, mall) if declare is not None else None
        if decl is None:
            continue
        for channel in decl.sets:
            problem = swap_set_name_problem(channel)
            if problem is not None:
                # The reservation check (an#87): a set named `alpha` would be
                # applied by the runtime's static switch, never as a swap —
                # the descriptor would declare a capability the pipeline
                # silently routes elsewhere.
                raise CutoutCompileError(
                    f"{entity.kind} {entity.ref!r} declares an asset set that "
                    f"cannot be a swap-set name: {problem}. Transform "
                    f"properties are: {sorted(TRANSFORM_PROPERTIES)}."
                )
        declared[entity.id] = {
            channel: frozenset(keys) for channel, keys in decl.sets.items()
        }
        declared_maps[entity.id] = {
            channel: dict(keys) for channel, keys in decl.sets.items()
        }
        # Only a declaration that carries a descriptor puts one here: it is
        # what a genre's lowering reads as a rig, and a text block's `text`
        # set (an#341) has none.
        if decl.descriptor is not None:
            descriptors[entity.id] = decl.descriptor
        art_exists[entity.id] = decl.art_exists
        entity_scale[entity.id] = decl.scale

    return _SwapVocabulary(
        node_sets=node_sets,
        node_asset_ids=node_asset_ids,
        declared=declared,
        paths=frozenset(_runtime_node_paths(root)),
        declared_maps=declared_maps,
        descriptors=descriptors,
        art_exists=art_exists,
        node_transforms=node_transforms,
        entity_scale=entity_scale,
        path_nodes=frozenset(path_nodes),
        path_trims=path_trims,
        space_of=entity_space_resolver(shot.entities),
        entity_kinds={e.id: e.kind for e in shot.entities},
    )


def _raise_or_warn_on_asset_fallbacks(
    shot_id: str,
    resolutions: list[AssetResolutionJSON],
    *,
    strict: bool,
) -> None:
    """Make a stand-in asset audible — and, under ``strict``, fatal (an#33).

    The fallback itself is legitimate: a project with no art must still render,
    and that is the only reason ``an`` works out of the box. What is not
    legitimate is that it was *indistinguishable* from the real thing. A
    corpus blessed on a machine where the assets exist and gated on one where
    they do not blesses one picture and gates another, and every tripwire
    reports a clean pass because both sides are internally consistent.

    So: a warning by default (the render is still what the author can get
    today), and an error for any caller that is measuring pixels.
    """
    fallbacks = [r for r in resolutions if r.fallback]
    if not fallbacks:
        return
    lines = [f"  - {r.kind} {r.id!r}: {r.detail}" for r in fallbacks]
    body = (
        f"shot {shot_id!r} rendered {len(fallbacks)} stand-in asset(s):\n"
        + "\n".join(lines)
    )
    if strict:
        raise CutoutCompileError(
            body + "\n\nstrict_assets=True refuses this because the render would be a "
            "DIFFERENT picture that looks like a successful one. Either commit / "
            "regenerate the missing asset, or drop strict_assets if a stand-in "
            "is what you meant."
        )
    warnings.warn(
        body + "\n\nThe render will succeed and look plausible, which is exactly why "
        "this is said out loud. Pass strict_assets=True to make it fatal.",
        CutoutCompileWarning,
        stacklevel=3,
    )


def compile_shot(
    shot: Shot,
    mall: Mapping[str, Mapping] | None = None,
    *,
    fps: int = 30,
    width: int = 1920,
    height: int = 1080,
    background: str = "#ffffff",
    strict_assets: bool = False,
    step_hz: float | None = None,
    expression_provider: Any = None,
    style_pack: "StylePack | None" = None,
    default_easing: Any = None,
    frame_samples: Sequence[Sequence[float]] | None = None,
    sample_fps: float | None = None,
    light: Any = None,
    px_per_metre: float | None = None,
) -> CutoutSceneJSON:
    """Compile a single cutout-style `Shot` to its JS-runtime JSON form.

    ``frame_samples`` (an#626) are the scene instants the render samples, per
    frame (``RenderContext.frame_samples``: a shutter's sub-frame ones). A
    camera the compiler keys itself — a follow, a dolly — is keyed at each of
    them too (:func:`an.frame_clock.camera_grid`), so a sample lands
    on an exact key instead of between two frames' keys. ``None`` (default)
    keys a frame each and leaves the document byte-identical to before the
    knob existed; so does any value for a shot with no such camera.
    ``sample_fps`` is the rate they were taken at, when ``fps`` (the compiled
    grid's, integral) rounds it: they are counted at it.

    ``default_easing`` (an#166) is the scene's ``meta.default_easing``: the
    curve of every authored tween that names none (tween > this > the built-in
    ``"ease_in_out"``, :meth:`~an.ir.schema.TweenAction.resolved_easing`).
    ``None`` leaves the document byte-identical to before the knob existed.

    ``light`` (an#519, catalogue D2) is the scene's ``meta.light``
    (:class:`an.ir.schema.SceneLight`): which way a contact shadow
    (``shadow: contact``, :mod:`an.stage.shadow`) is cast. It reaches nothing
    else, so the document of a shot with no shadow is byte-identical with it
    or without it.

    ``px_per_metre`` (an#805) is the scene's ``meta.px_per_metre``: the scale a
    ``release`` or a ``topple`` derives its gravity from when neither the shot
    nor the style pack names one. It reaches nothing else.

    ``expression_provider`` (an#98) is the seam that turns authored
    ``expression`` leaves and dialogue ``[emotion]`` sugar into per-axis
    curves for the face solver; ``None`` is the genre's default provider.

    ``step_hz`` (an#89) resamples every authored **tween** onto a SHOT-wide
    pose grid of that many updates per second (multiples of ``1/step_hz`` on
    this shot's clock, shared by every tween in the shot; the grid restarts at
    a cut), each keyframe step-eased, so the character holds each pose for the
    frames between grid points — "on twos" at half the frame rate, "on threes"
    at a third. It is sample-and-hold of the eased curve at the grid instants,
    not a retiming into holds and fast transitions. ``None`` (default) leaves
    tweens smooth and the compiled document byte-identical to before the knob
    existed; anything else must satisfy ``0 < step_hz <= fps`` — checked HERE
    as well as by ``an validate``, because a render never runs validate and a
    non-positive rate used to spin ``step_times`` forever (an#89 review).
    Exempt by construction, because they are separate
    emission sites rather than string-sniffed: the camera (`_add_camera_clips`
    — a stepped character under a translating camera slides in screen space,
    which is why the practice keeps cameras on ones; a FOLLOW is the
    exception, computed from the stepped poses and stepped with them, an#626),
    compiled blinks, `play`
    clips, and swap channels (already stepped by format). The value is
    stamped into ``meta.step_hz`` — only when set — so a serialized scene
    declares its timing policy without moving the contract hash of one that
    has none.

    ``strict_assets`` turns a stand-in asset — the placeholder rig drawn for a
    character whose descriptor is missing, or the default backdrop drawn for an
    unknown environment ref — from a warning into a :class:`CutoutCompileError`.
    Off by default so an asset-less project still renders; on for anything that
    measures pixels, where a stand-in is a wrong answer wearing a right one's
    clothes (an#33).
    """
    kwargs = dict(locals())  # the arguments, before any other local exists
    kwargs.pop("shot")
    from an.action_anchors import compile_with_anchors, has_action_anchors

    if has_action_anchors(shot):
        # Actions timed by an event (an#814): compiled without them, then with
        # the seconds the events happened at, then checked not to have moved.
        return compile_with_anchors(shot, lambda s: compile_shot(s, **kwargs), fps=fps)
    from an.stage import STAGE_RENDERER_NAMES, draws_on_stage

    if not draws_on_stage(shot):
        raise ValueError(
            f"compile_shot expects a stage renderer {STAGE_RENDERER_NAMES}; "
            f"got {shot.renderer!r}"
        )
    if step_hz is not None and not (math.isfinite(step_hz) and 0 < step_hz <= fps):
        raise CutoutCompileError(
            f"step_hz must satisfy 0 < step_hz <= fps ({fps}); got {step_hz!r}. "
            f"At {fps} fps, {fps / 2:g} is 'on twos' and {fps / 3:g} 'on threes'."
        )
    if default_easing is not None:
        _check_default_easing(default_easing)
    _refuse_unlowered_ground(shot)
    shot, retired = retire_front_spelling(shot)
    if retired:
        warnings.warn(
            f"shot {shot.id!r}: {sorted({old for old, _ in retired})} use the "
            "retired spelling `<environment>__front/<plane>`; a plane is "
            f"addressed `<environment>/<plane>` wherever the environment is cut "
            f"(an#343), so they were read as {sorted({new for _, new in retired})}. "
            "Rename them: the rewrite is removed in a later release.",
            CutoutCompileWarning,
            stacklevel=2,
        )
    state = CompileState(
        shot=shot,
        mall=mall or {},
        fps=fps,
        width=width,
        height=height,
        strict_assets=strict_assets,
        step_hz=step_hz,
        default_easing=default_easing,
        style_pack=style_pack,
        expression_provider=expression_provider,
        frame_samples=(
            None
            if frame_samples is None
            else tuple(tuple(float(t) for t in f) for f in frame_samples)
        ),
        sample_fps=sample_fps,
        light=light,
        px_per_metre=px_per_metre,
    )
    replaced = stage_replacements()
    if replaced:
        state.meta_extensions["replaced_compile_passes"] = replaced
    for compile_pass in compile_passes_for_stage():
        compile_pass.resolve()(state)
    return _assemble_document(state, background=background)


@dataclass
class CompileState:
    """What the stage compiler's passes read and write, for one shot (an#247).

    The stage's own passes (:data:`STAGE_COMPILE_PASSES`) and every pass a genre
    registers for the ``"stage"`` compiler (:class:`an.genres.CompilePass`) run
    over one of these, in order; :func:`_assemble_document` turns it into the
    wire document. The fields are the locals ``compile_shot`` used to thread by
    hand, unchanged, so the document is byte-identical.
    """

    shot: Shot
    mall: Mapping[str, Mapping]
    fps: int
    width: int
    height: int
    strict_assets: bool = False
    step_hz: float | None = None
    default_easing: Any = None
    style_pack: "StylePack | None" = None
    expression_provider: Any = None
    #: The render's sample instants per frame (an#626), ``None`` for a frame each.
    frame_samples: tuple[tuple[float, ...], ...] | None = None
    #: The rate ``frame_samples`` were taken at (a camera's 29.97), else ``fps``.
    sample_fps: float | None = None
    #: The scene's light (``meta.light``, an#519): where a contact shadow is cast.
    light: Any = None
    #: The scene's ``meta.px_per_metre`` (an#805): the falls' gravity scale.
    px_per_metre: float | None = None
    textures: dict[str, AssetJSON] = field(default_factory=dict)
    resolutions: list[AssetResolutionJSON] = field(default_factory=list)
    overlay_children: list[NodeJSON] = field(default_factory=list)
    fonts: dict[str, str] = field(default_factory=dict)
    scene_root: NodeJSON | None = None
    vocab: "_SwapVocabulary | None" = None
    animations: dict[str, AnimationClipJSON] = field(default_factory=dict)
    tracks: list[TrackJSON] = field(default_factory=list)
    entity_swaps: list["_EntitySwap"] = field(default_factory=list)
    #: Actions a pass contributes beside the authored ones, compiled with them
    #: by the `actions` pass (the cut-out `speech` pass's pulses, an#248).
    extra_actions: list = field(default_factory=list)
    #: Cut-out passes' products, read by later passes (an empty default is what
    #: a shot with no character produces anyway).
    no_lip_sync: Any = frozenset()
    poses: Any = None
    view_spans: Any = None
    blink_phases: dict[str, float] = field(default_factory=dict)
    gaze_seeds: dict[str, int] = field(default_factory=dict)
    #: The generic slots (an#247): what a genre's pass produces for a later
    #: pass (``products``, by key), and what it adds to the document's meta
    #: (``meta_extensions`` -> ``meta.extensions``, omitted when empty). A new
    #: genre needs no new field here.
    products: dict[str, Any] = field(default_factory=dict)
    meta_extensions: dict[str, Any] = field(default_factory=dict)


def _scene_pass(state: CompileState) -> None:
    """The scene tree, the overlay, the paper grain and the swap vocabulary."""
    shot, width, height = state.shot, state.width, state.height
    state.scene_root = _build_scene_root(
        shot,
        state.mall,
        textures=state.textures,
        resolutions=state.resolutions,
        style_pack=state.style_pack,
        overlay=state.overlay_children,
        fonts=state.fonts,
        width=width,
        height=height,
        bands=state.products.setdefault(AFTER_BANDS_PRODUCT, []),
    )
    style_pack, overlay_children = state.style_pack, state.overlay_children
    if style_pack is not None and style_pack.grain is not None:
        # an#163: the paper grain, FIRST on the overlay so any text draws over
        # it, and on the overlay at all so the camera cannot move or scale it.
        overlay_children.insert(
            0,
            grain_node(
                style_pack.grain, width=width, height=height, textures=state.textures
            ),
        )
    _rebuild_vocabulary(state)
    scene_root = state.scene_root
    _check_text_unit_targets(shot, state.fonts, state.vocab)
    clash = {n.name for n in overlay_children} & {n.name for n in scene_root.children}
    if clash:
        raise CutoutCompileError(
            f"overlay and scene both build a node named {sorted(clash)}; the "
            "runtime indexes both layers by path, so one would shadow the other"
        )
    # Over the finished tree, after the clearer overlay-vs-scene message above
    # (an#344: `scope=""` children are top-level paths that check never sees).
    _check_unique_paths(scene_root, overlay_children, shot_id=shot.id)


#: ``state.products`` key: the :class:`AfterBand` wrappers the scene pass built.
AFTER_BANDS_PRODUCT: str = "after_bands"


def duplicate_paths(root: NodeJSON, overlay: Iterable[NodeJSON] = ()) -> list[str]:
    """Paths the runtime would index twice (its ``nodeIndex`` is later-wins,
    so the first node would silently stop answering). Over the FINISHED tree,
    scoped containers included (an#344).

    >>> duplicate_paths(NodeJSON(name="root", children=[NodeJSON(name="a"), NodeJSON(name="a")]))
    ['a']
    """
    counts: dict[str, int] = {}
    for path, _ in stage_tree.walk_children(root):
        counts[path] = counts.get(path, 0) + 1
    for node in overlay:
        for path, _ in stage_tree.walk(node):
            counts[path] = counts.get(path, 0) + 1
    return sorted(p for p, n in counts.items() if n > 1)


def _check_unique_paths(
    root: NodeJSON, overlay: list[NodeJSON], *, shot_id: str
) -> None:
    dupes = duplicate_paths(root, overlay)
    if dupes:
        raise CutoutCompileError(
            f"shot {shot_id!r} builds {dupes} twice; the runtime indexes one node "
            "per path (later wins), so a channel would move the wrong one. An "
            "entity id must not repeat another's path, and `__` is reserved for "
            "the stage's own containers."
        )


def _rebuild_vocabulary(state: CompileState) -> None:
    """The swap vocabulary of the scene as built so far (a pass that rebuilds a
    node, the ``counters`` pass, asks again).

    It sees the overlay too: its nodes are indexed by the runtime under their
    own paths (`title/word_0`), exactly like the scene's, so an authored tween
    on one is checked like any other target.
    """
    scene_root, overlay_children = state.scene_root, state.overlay_children
    state.vocab = _swap_vocabulary(
        NodeJSON(name="root", children=scene_root.children + overlay_children)
        if overlay_children
        else scene_root,
        state.shot,
        state.mall,
    )


def _counters_pass(state: CompileState) -> None:
    """Counter text blocks (an#342): their ``value`` channel, lowered to a
    replacement set of the strings the frames show (:mod:`an.stage.counters`)."""
    from an.stage.counters import lower_counters

    lower_counters(state)


def _actions_pass(state: CompileState) -> None:
    """The authored actions (sets, tweens, plays, swaps) -> clips and tracks."""
    state.animations, state.tracks = _compile_actions(
        [*state.shot.actions, *state.extra_actions],
        state.shot.duration,
        vocab=state.vocab,
        resolutions=state.resolutions,
        fps=state.fps,
        step_hz=state.step_hz,
        default_easing=state.default_easing,
        entity_swaps=state.entity_swaps,
        products=state.products,
    )


def _camera_pass(state: CompileState) -> None:
    """The camera (Phase 7): `camera.move`/keys onto the scene root, then its
    shakes (an#429) onto the root's screen position."""
    _add_camera_clips(
        state.shot,
        state.animations,
        state.tracks,
        width=state.width,
        height=state.height,
        keys=state.products.get(CAMERA_KEYS_PRODUCT),
    )
    _add_camera_shake_clips(
        state.shot,
        state.animations,
        state.tracks,
        width=state.width,
        height=state.height,
    )


#: The product key under which the follow pass (an#445) leaves the camera keys
#: it resolved from the compiled motion; the camera and parallax passes read
#: them there instead of `camera_keys(shot)`.
CAMERA_KEYS_PRODUCT: str = "camera_keys"


def _solve_pass(state: CompileState) -> None:
    """The constraint layer's solve (ADR 0008): after every pass that moves a
    body, before the camera follows one (:mod:`an.stage.solve`). A no-op for a
    shot that declares no joint and no verb."""
    from an.stage.solve import solve_pass

    solve_pass(state)


def _topple_pass(state: CompileState) -> None:
    """The ``topple`` pass (after ``solve``): see :mod:`an.stage.topple`."""
    from an.stage.topple import topple_pass

    topple_pass(state)


def _mirror_states_pass(state: CompileState) -> None:
    """The ``mirror_states`` pass (after ``topple``): see :mod:`an.stage.mirror_states`."""
    from an.stage.mirror_states import mirror_states_pass

    mirror_states_pass(state)


def _stand_ins_pass(state: CompileState) -> None:
    """``stage.stands_in_for`` (an#810): a prop takes the size of a part of another
    entity, read from the document the scene pass just built. A no-op, and no
    assembly, for a shot where none asks (so every other document is byte-identical)."""
    from an.stage.stand_in import StandInError, apply_stand_ins

    if not any(
        e.stage is not None and e.stage.stands_in_for for e in state.shot.entities
    ):
        return
    try:
        apply_stand_ins(_assemble_document(state, background="#000000"), state.shot)
    except StandInError as exc:
        raise CutoutCompileError(f"shot {state.shot.id!r}: {exc}") from exc


def _contact_shadows_pass(state: CompileState) -> None:
    """Contact shadows (an#519, catalogue D2): an ellipse under each supported
    member that asks for one (``shadow: contact``), after every pass that moves
    a body (the solve), from where its contacts ARE (:mod:`an.stage.shadow`).
    A no-op for a shot where none asks."""
    from an.stage.shadow import contact_shadow_pass

    contact_shadow_pass(state)


def _camera_follow_pass(state: CompileState) -> None:
    """A following camera (an#445): its keys, from where the target IS.

    After every pass that moves an entity (the actions, a genre's poses and
    faces), before the camera: the document so far is evaluated at every
    frame by the runtime's executable spec (`evaluate_timeline`), and the
    target's position composed up its chain (`screen_position`, with no camera
    yet, so it is the scene position). The camera keeps the target where it
    stood at the shot's start: one key per instant of
    :func:`an.frame_clock.camera_grid` — every frame (linear), every
    step too on a stepped shot (step-eased), and every instant the render
    samples (an#626) — so it is exact wherever the render looks."""
    camera = state.shot.camera
    if camera is None or camera.follow is None:
        return
    # The one resolver refuses a follow beside a move or keys, here as in validate.
    camera_keys(state.shot, width=state.width, height=state.height)
    state.products[CAMERA_KEYS_PRODUCT] = camera_follow_keys(state)


def _camera_dolly_pass(state: CompileState) -> None:
    """A dollying camera (an#478): its keys, one per instant of
    :func:`an.frame_clock.camera_grid` (:func:`dolly_frames`), so the
    root's zoom is the character plane's pinhole growth wherever the render
    samples and the parallax pass grows each plane by its own. A camera with
    no ``dolly`` is left exactly as it was."""
    keys = state.products.get(CAMERA_KEYS_PRODUCT)
    if keys is None:
        keys = camera_keys(state.shot, width=state.width, height=state.height)
    framed = dolly_frames(
        keys,
        duration=max(0.001, float(state.shot.duration)),
        fps=state.fps,
        step_hz=_camera_step_hz(state),
        frame_samples=state.frame_samples,
        sample_fps=state.sample_fps,
    )
    if framed is not keys:
        state.products[CAMERA_KEYS_PRODUCT] = framed


def _camera_step_hz(state: CompileState) -> float | None:
    """The step grid the shot's compiled camera is sampled under (an#626).

    A FOLLOW steps with a stepped shot: it is computed from the target's
    stepped poses, and keyed on ones it would ramp across a frame while the
    target holds. An AUTHORED camera (a move, keys, a dolly of them) stays on
    ones, as `compile_shot` keeps every authored camera off the step grid (the
    practice keeps cameras on ones: a stepped pan slides a stepped character
    in screen space). A dolly over a follow's keys samples them on the
    follow's own grid, so it re-reads them exactly.
    """
    camera = state.shot.camera
    follows = camera is not None and camera.follow is not None
    return state.step_hz if follows else None


def camera_follow_keys(state: CompileState) -> list[CameraKey]:
    """The keys of ``state.shot``'s follow camera (an#445), one per instant
    of :func:`an.frame_clock.camera_grid` under the shot's step grid
    and the render's sample instants (an#626).

    A ``lag`` (an#504) is filtered over the camera's own grid (every frame,
    and every step on a stepped shot), and a sample instant between two of
    its points takes the filter's own trajectory there
    (:func:`an.ir.frames.lag_resample`): nothing changes at the grid, and a
    shutter sample sees where the lagging camera really is.
    """
    from an.stage.timeline import (
        evaluate_timeline,
        screen_position,
        timeline_from_scene,
    )

    follow = state.shot.camera.follow
    doc = _assemble_document(state, background="#000000")
    timeline = timeline_from_scene(doc)
    duration = max(0.001, float(state.shot.duration))
    # One sampler with the dolly pass's (`dolly_frames`): the keys stay exact.
    grid = camera_grid(
        duration,
        fps=state.fps,
        step_hz=_camera_step_hz(state),
        frame_samples=state.frame_samples,
        sample_fps=state.sample_fps,
    )
    times = list(grid.times)
    centre = (state.width / 2.0, state.height / 2.0)

    def target_at(instants):
        try:
            return [
                screen_position(doc, follow.target, pose=evaluate_timeline(timeline, t))
                for t in instants
            ]
        except (KeyError, ValueError) as e:
            raise CutoutCompileError(
                f"shot {state.shot.id!r}: the camera follows {follow.target!r}, "
                f"which is not a node of this shot ({e}). Follow an entity id or "
                "one of its nodes."
            ) from e

    if not follow.lag:
        positions = target_at(times)
    else:
        base = list(grid.base)
        raw = target_at(base)
        # One dt rule: whenever the base grid IS the frame grid (on ones, or
        # steps that fall on frames, as on twos), the uniform frame step the
        # follow always used, to the bit; else the grid's own steps (frames and
        # steps interleave), which `b - a` would only match up to float noise.
        on_frames = base == frame_times(duration, fps=state.fps)
        dt = 1.0 / state.fps if on_frames else [b - a for a, b in zip(base, base[1:])]
        tracks = []
        for axis in (0, 1):
            values = [p[axis] for p in raw]
            lagged = lag_filter(values, lag=follow.lag, dt=dt)
            tracks.append(
                lagged
                if times == base
                else lag_resample(base, values, lagged, times, lag=follow.lag)
            )
        positions = list(zip(*tracks))
    # The target relative to the root's origin (the canvas centre), where the
    # zoom is about: on screen it is `centre + g · (d − cam)`, so holding it
    # where it stood as the shot opened (`g0 · d0`) while the root zooms by `g`
    # (an overlay's zoom times the dolly's growth, an#625) needs
    # `cam = d − d0 · g0 / g`; with no overlay, `g = 1` and `cam = d − d0`.
    if not state.shot.camera.keys:  # the follow as it always was, to the bit
        x0, y0 = positions[0]
        return [
            CameraKey(
                at=t,
                x=(x - x0) if "x" in follow.axes else 0.0,
                y=(y - y0) if "y" in follow.axes else 0.0,
                easing=grid.easing,
            )
            for t, (x, y) in zip(times, positions)
        ]
    overlay = follow_overlay(state.shot.camera.keys, times)
    gains = [zoom * dolly_growth(1.0, dolly) for zoom, dolly in overlay]
    d = [(x - centre[0], y - centre[1]) for x, y in positions]
    held = (d[0][0] * gains[0], d[0][1] * gains[0])
    # An axis the follow does not track zooms about where the target started
    # on it (`d0 · (1 − g0/g)`, still 0 while g is 1), not about the centre,
    # so the target does not slide off it as the camera closes in.
    still = (d[0][0], d[0][1])
    return [
        CameraKey(
            at=t,
            x=(dx - held[0] / g) if "x" in follow.axes else still[0] - held[0] / g,
            y=(dy - held[1] / g) if "y" in follow.axes else still[1] - held[1] / g,
            zoom=zoom,
            dolly=dolly,
            easing=grid.easing,
        )
        for t, (dx, dy), g, (zoom, dolly) in zip(times, d, gains, overlay)
    ]


#: The swap set a boiling path's drawings are keyed in (an#443): the runtime's
#: path registers it as a draw set, ``"0"`` the static wobble's drawing.
BOIL_SET: str = "boil"


#: A step this close to the shot's end is not a step of the shot (``0.25 s ×
#: 12 Hz`` is 3 steps, not 4, whatever the float product rounds to).
_BOIL_STEP_EPS: float = 1e-9


def boil_keys(hz: float, drawings: int, duration: float) -> list[tuple[float, str]]:
    """``(time, drawing)`` of a boil: drawing ``k mod drawings`` from ``k / hz``,
    every step of the shot (an#443). The steps are on the shot's own clock, so
    the line changes exactly on them, every render.

    >>> boil_keys(12.0, 3, 0.3)
    [(0.0, '0'), (0.08333333333333333, '1'), (0.16666666666666666, '2'), (0.25, '0')]
    """
    steps = max(1, math.ceil(duration * hz - _BOIL_STEP_EPS))
    return [(k / hz, str(k % drawings)) for k in range(steps)]


def _boiling_paths(state: CompileState) -> dict[str, float]:
    """``{entity id: boil_hz}`` of the shot's boiling paths, read from their
    descriptors as the builder read them (:func:`resolve_path`)."""
    props = state.mall.get("props") or {}
    out: dict[str, float] = {}
    for entity in state.shot.entities:
        doc = props.get(entity.ref) if entity.kind == "prop" else None
        if not isinstance(doc, Mapping) or doc.get("kind") != PATH_DOCUMENT_KIND.name:
            continue
        desc = resolve_path(doc, entity.overrides)
        if desc.boils:
            out[entity.id] = float(desc.boil_hz)
    return out


def _in_step(a: float, b: float) -> bool:
    """Whether rates ``a`` and ``b`` step together: one a whole multiple of the other.

    >>> _in_step(12, 6), _in_step(12, 8), _in_step(4, 12)
    (True, False, True)
    """
    hi, lo = max(a, b), min(a, b)
    ratio = hi / lo
    return abs(ratio - round(ratio)) <= _BOIL_STEP_EPS * ratio


def _is_path_entity(entity_id: str, vocab: Any) -> bool:
    """Whether ``entity_id``'s node draws a stroked path (its refusals name paths)."""
    return entity_id in (getattr(vocab, "path_nodes", None) or ())


def _boil_pass(state: CompileState) -> None:
    """A boiling path's drawing, stepped (an#443): one ``boil`` channel per
    path node that carries drawings, stepping through them at its rate, which
    is at most the frame rate (a faster boil would draw steps no frame shows,
    and a typo'd rate would write a key per step)."""
    duration = max(0.001, float(state.shot.duration))
    rates = _boiling_paths(state)
    for path, node in stage_tree.walk_children(state.scene_root):
        v = node.visual
        hz = rates.get(node.name)
        if hz is None or v is None or v.path is None or not v.path.drawings:
            continue
        if hz > state.fps:
            raise CutoutCompileError(
                f"shot {state.shot.id!r}: path {node.name!r} boils at {hz:g} Hz, faster "
                f"than the shot's {state.fps} fps: a step no frame shows. Use at most "
                f"`boil_hz: {state.fps}` (on ones); `{state.fps / 2:g}` is on twos."
            )
        keys = boil_keys(hz, len(v.path.drawings) + 1, duration)
        if state.step_hz and not _in_step(hz, float(state.step_hz)):
            warnings.warn(
                f"shot {state.shot.id!r}: path {node.name!r} boils at {hz:g} Hz and the "
                f"shot's poses step at {state.step_hz:g} Hz, on no common grid: the two "
                "beat against each other and read as a stutter. Boil at a multiple or a "
                f"divisor of {state.step_hz:g} (`boil_hz: {state.step_hz:g}`).",
                CutoutCompileWarning,
                stacklevel=2,
            )
        if len(keys) < 2:
            warnings.warn(
                f"shot {state.shot.id!r}: path {node.name!r} boils at {hz:g} Hz, once "
                f"every {1 / hz:g} s, and the shot is {duration:g} s long: it never "
                "steps to its next drawing.",
                CutoutCompileWarning,
                stacklevel=2,
            )
        anim_id = _fresh_clip_id(
            f"__boil__{state.shot.id}_{path.replace('/', '_')}", state.animations
        )
        state.animations[anim_id] = AnimationClipJSON(
            name=anim_id,
            duration=duration,
            channels=[
                ChannelJSON(
                    target=path,
                    property=BOIL_SET,
                    keyframes=[
                        KeyframeJSON(time=t, value=key, easing="step")
                        for t, key in keys
                    ],
                )
            ],
        )
        state.tracks.append(
            TrackJSON(
                target_root="__boil__",
                clips=[
                    PlacedClipJSON(
                        animation_id=anim_id, start_time=0.0, duration=duration
                    )
                ],
            )
        )


def _parallax_pass(state: CompileState) -> None:
    """Planes' parallax. After the camera, which reads in the order it happens --
    though not load-bearing: the two write disjoint targets. What IS load-bearing
    is that both resolve the same `camera_keys`."""
    _add_parallax_clips(
        state.shot,
        state.mall,
        state.animations,
        state.tracks,
        width=state.width,
        height=state.height,
        bands=state.products.get(AFTER_BANDS_PRODUCT) or (),
        keys=state.products.get(CAMERA_KEYS_PRODUCT),
    )


def paint_orders(
    keys: Mapping[str, Sequence[tuple[float, Any]]],
) -> list[tuple[float, list[str]]]:
    """The order (back to front) of the entities in ``keys`` (``{id: [(time,
    key)]}``, each key in force from its time on, a smaller key painted
    first) at each time any key changes.

    >>> paint_orders({"near": [(0.0, 2)], "slot": [(0.0, 3), (1.5, 1)]})
    [(0.0, ['near', 'slot']), (1.5, ['slot', 'near'])]
    """
    changes: dict[float, list[tuple[str, Any]]] = {}
    for n, ks in keys.items():
        for t, k in ks:
            changes.setdefault(float(t), []).append((n, paint_key_rank(k)))
    now: dict[str, Any] = {}
    out = []
    for t in sorted(changes):  # each key read once: linear in the keys (an#648)
        now.update(changes[t])
        out.append((t, sorted(now, key=now.__getitem__)))
    return out


def _keyed_runs(names: Sequence[str], opening: Mapping[str, Any]) -> list[list[int]]:
    """The runs of consecutive places in ``names`` whose names have a key in
    ``opening`` (their keys as the shot opens), each ending where the built
    order and the opening keys disagree: a world entity is reordered only
    among keyed neighbours built in its own order, never across a plane, a
    band, an entity the author placed after a plane among them, or one the
    world does not key (an#634).

    >>> _keyed_runs(["sky", "a", "b", "rail", "c", "d"], {"a": 0, "b": 1, "c": 5, "d": 2})
    [[1, 2], [4], [5]]
    """
    runs: list[list[int]] = []
    for i, name in enumerate(names):
        if name not in opening:
            continue
        prev = runs[-1][-1] if runs else None
        if prev == i - 1 and paint_key_rank(opening[names[prev]]) <= paint_key_rank(
            opening[name]
        ):
            runs[-1].append(i)
        else:
            runs.append([i])
    return runs


def z_index_keys(
    names: Sequence[str], keys: Mapping[str, Sequence[tuple[float, Any]]]
) -> dict[str, list[tuple[float, int]]]:
    """Each keyed child's ``z_index`` from each time it changes (an#634), in
    one container whose children are ``names``: within each run of keyed
    children (:func:`_keyed_runs`), at every time a key changes, they take the
    run's places in key order (:func:`paint_orders`); every other child keeps
    its own place. Only a child whose place changes gets keys.

    >>> z_index_keys(["sky", "a", "b"], {"a": [(0, 0), (2, 3)], "b": [(0, 1)]})
    {'a': [(0.0, 1), (2.0, 2)], 'b': [(0.0, 2), (2.0, 1)]}
    """
    out: dict[str, list[tuple[float, int]]] = {}
    for places in _keyed_runs(names, {n: ks[0][1] for n, ks in keys.items()}):
        run = [names[i] for i in places]
        moves: dict[str, list[tuple[float, int]]] = {n: [] for n in run}
        for t, order in paint_orders({n: keys[n] for n in run}):
            for place, name in zip(places, order):
                if not moves[name] or moves[name][-1][1] != place:
                    moves[name].append((t, place))
        out.update({n: ks for n, ks in moves.items() if len(ks) > 1})
    return out


def _beside_their_hosts(
    names: Sequence[str], keys: Mapping[str, Sequence[tuple[float, Any]]]
) -> dict[str, Sequence[tuple[float, Any]]]:
    """The keys of the children ``names`` of one container, without those of
    an entity riding a host (its keys are the host's plus a two-item suffix,
    an#648) that is not among them: built apart (the host in a plane's
    wrapper), it would ride a key no sibling has, so it keeps its place.

    >>> keys = {"pole": [(0, [1, 5])], "lamp": [(0, [1, 5, 1, 0])], "far": [(0, [1, 9, 1, 0])],
    ...         "hat": [(0, [1, 9, 1, 0, 1, 0])]}
    >>> sorted(_beside_their_hosts(["pole", "lamp", "far", "hat"], keys))
    ['lamp', 'pole']
    """
    mine = {n: keys[n] for n in names if n in keys}
    while True:  # a rider of a dropped rider has no host here either
        opening = {paint_key_items(ks[0][1]) for ks in mine.values()}
        kept = {
            n: ks
            for n, ks in mine.items()
            if (host := rider_host_key(ks[0][1])) is None or host in opening
        }
        if len(kept) == len(mine):
            return kept
        mine = kept


def _paint_keys_pass(state: CompileState) -> None:
    """A world's changing paint order (an#634): in each container of entities
    (:func:`an.stage.tree.entity_containers`) whose keyed children
    (``overrides[PAINT_KEYS_OVERRIDE]``) change places, every child gets its
    place as a static ``z_index`` (so the stage sorts that container) and each
    one that moves a stepped ``z_index`` channel. A member's contact shadow
    rides its keys just behind it (:func:`an.stage.shadow.shadow_paint_keys`),
    so it never ends a run nor is left behind."""
    keys = {
        e.id: e.overrides[PAINT_KEYS_OVERRIDE]
        for e in state.shot.entities
        if PAINT_KEYS_OVERRIDE in (e.overrides or {})
    }
    if not keys:
        return
    from an.stage.shadow import shadow_paint_keys

    channels: list[ChannelJSON] = []
    for container in stage_tree.entity_containers(state.scene_root):
        kids = container.children or []
        names = [k.name for k in kids]
        here = {**keys, **shadow_paint_keys(names, keys)}
        moves = z_index_keys(names, _beside_their_hosts(names, here))
        if not moves:
            continue
        for i, kid in enumerate(kids):
            if kid.z_index is not None:
                raise CutoutCompileError(
                    f"shot {state.shot.id!r}: {kid.name!r} already has a paint "
                    "order (`z_index`) beside entities the world orders by depth"
                )
            kid.z_index = float(i)
        channels += [
            ChannelJSON(
                target=name,
                property=Z_INDEX_PROPERTY,
                keyframes=[
                    KeyframeJSON(time=t, value=float(z), easing="step") for t, z in ks
                ],
            )
            for name, ks in moves.items()
        ]
    if not channels:
        return
    duration = max(0.001, float(state.shot.duration))
    anim_id = _fresh_clip_id(f"__paint__{state.shot.id}", state.animations)
    state.animations[anim_id] = AnimationClipJSON(
        name=anim_id, duration=duration, channels=channels
    )
    state.tracks.append(
        TrackJSON(
            target_root="__paint__",
            clips=[
                PlacedClipJSON(animation_id=anim_id, start_time=0.0, duration=duration)
            ],
        )
    )


def _paint_orders_needed(root: NodeJSON) -> set[str]:
    """The paint orders a compiled tree asks of its engine (an#430):
    ``container`` for a ``z_index``, ``global`` for a ``paint_order``."""
    need: set[str] = set()
    for _, node in stage_tree.walk(root):
        if node.paint_order:
            need.add("global")
        if node.z_index is not None or (
            node.visual is not None and node.visual.z_index is not None
        ):
            need.add("container")
    return need


def _check_paint_orders(state: "CompileState") -> None:
    """Refuse a paint order the shot's engine cannot honour, by its capability
    name (an#430, G16): the stage honours both, an engine that declares no
    ``paint_orders`` would draw the parts in tree order, silently wrong."""
    from an.capabilities.subjects import ENGINE_PAINT_ORDER, missing_engine_terms

    need = _paint_orders_needed(state.scene_root)
    lacking = missing_engine_terms(
        state.shot.renderer, [f"{ENGINE_PAINT_ORDER.name}:{n}" for n in sorted(need)]
    )
    if lacking:
        raise CutoutCompileError(
            f"shot {state.shot.id!r}: its rig asks the engine for {lacking}, which "
            f"renderer {state.shot.renderer!r} does not afford: "
            f"{ENGINE_PAINT_ORDER.remedy}"
        )


def _checks_pass(state: CompileState) -> None:
    """After EVERY emission pass: targets, easings, stand-in assets, faded treatments."""
    # No channel may reach the runtime's frame loop naming a node it will not
    # find (an#193).
    _check_channel_targets(state.animations, state.vocab.paths, shot_id=state.shot.id)
    _check_keyframe_easings(state.animations, shot_id=state.shot.id)
    _check_planes(state)
    _check_paint_orders(state)
    # AFTER action + viseme compilation, deliberately: a swap key the timeline
    # actually USES whose art is missing is recorded as a fallback during
    # those passes (usage-aware escalation, an#87), and this is the one place
    # that decides warn-vs-raise for every fallback.
    _raise_or_warn_on_asset_fallbacks(
        state.shot.id, state.resolutions, strict=state.strict_assets
    )
    if state.style_pack is not None:
        faded = faded_treated_targets(state.scene_root, state.animations)
        if faded:
            warnings.warn(
                f"an alpha channel fades {faded}, which carry surface treatments "
                "(an#163): their outline/shadow copies are drawn separately, so a "
                "fade shows the outline colour through the part rather than the "
                "background. Fade with the treatment switched off for that entity "
                "(`entity_surfaces: {<id>: {outline: false, shadow: false}}`), or "
                "accept it for a short fade.",
                CutoutCompileWarning,
                stacklevel=3,
            )


#: The STAGE's own compile passes, in order. A genre adds passes between them by
#: registering :class:`an.genres.CompilePass` objects for the ``"stage"``
#: compiler; the in-repo cut-out genre registers ``swap_pose`` (300),
#: ``view_spans`` (310), ``visemes`` (400) and ``face`` (500), and the ``rig``
#: entity builder (:data:`cutan.genre.CUTOUT_COMPILE_PASSES`). Held HERE, not in the genre tables, so
#: no ``without_genres()`` can take the stage's own passes away.
STAGE_COMPILE_PASSES: tuple[CompilePass, ...] = (
    CompilePass(
        "scene",
        _scene_pass,
        order=100,
        description="the scene tree, overlay, grain, vocabulary",
    ),
    CompilePass(
        "stand_ins",
        _stand_ins_pass,
        order=105,
        description="a prop that stands in for a part of another entity takes its size (an#810)",
    ),
    CompilePass(
        "counters",
        _counters_pass,
        order=195,
        description="counter text blocks: `value` -> a set of strings (an#342)",
    ),
    CompilePass(
        "actions", _actions_pass, order=200, description="authored actions -> clips"
    ),
    CompilePass(
        "solve",
        _solve_pass,
        order=525,
        description="joints kept at every frame: the bodies the joints move (ADR 0008, an#512)",
    ),
    CompilePass(
        "topple",
        _topple_pass,
        order=535,
        description="rigid bodies falling over about their foot, one knocking the next (an.ir.topple)",
    ),
    CompilePass(
        "mirror_states",
        _mirror_states_pass,
        order=540,
        description="art drawn mirrored shows its declared mirror drawing (lettering reads, an#819)",
    ),
    CompilePass(
        "contact_shadows",
        _contact_shadows_pass,
        order=545,
        description="one ellipse per support of a member that asks (an#519, D2)",
    ),
    CompilePass(
        "camera_follow",
        _camera_follow_pass,
        order=550,
        description="a following camera's keys, from the compiled motion (an#445)",
    ),
    CompilePass(
        "camera_dolly",
        _camera_dolly_pass,
        order=575,
        description="a dollying camera's keys, one per frame (an#478)",
    ),
    CompilePass(
        "camera", _camera_pass, order=600, description="the camera onto the scene root"
    ),
    CompilePass("parallax", _parallax_pass, order=700, description="planes' parallax"),
    CompilePass(
        "boil", _boil_pass, order=750, description="a boiling path's drawings (an#443)"
    ),
    CompilePass(
        "paint_keys",
        _paint_keys_pass,
        order=800,
        description="a world's changing paint order, as z_index keys (an#634)",
    ),
    CompilePass(
        "checks", _checks_pass, order=900, description="targets, easings, stand-ins"
    ),
)


class CompilePassCollision(CutoutCompileError):
    """A genre registered a pass (or a builder) the stage already has, without ``replace=True``."""


def _merge_over_stage(
    own: Mapping[str, CompilePass], registered: Iterable[CompilePass], key
) -> dict[str, CompilePass]:
    """The stage's own entries, with registered ones added; a registered entry
    that names one of the stage's REPLACES it only when it says ``replace=True``."""
    from an.genres.registry import compile_pass_owner

    merged = dict(own)
    for p in registered:
        k = key(p)
        if k in own and not p.replace:
            raise CompilePassCollision(
                f"genre {compile_pass_owner(p.name)!r} registers compile pass "
                f"{p.name!r}, which would collide with the stage's own "
                f"{'builder for ' + repr(k) if p.builds else 'pass ' + repr(k)}. "
                "Pass `replace=True` on the CompilePass to replace it on purpose "
                "(the compiled document then records it), or rename it."
            )
        merged[k] = p
    return merged


def compile_passes_for_stage() -> tuple[CompilePass, ...]:
    """The stage's passes and every registered one, in run order (stable by name)."""
    from an.genres.registry import compile_passes

    merged = _merge_over_stage(
        {p.name: p for p in STAGE_COMPILE_PASSES},
        compile_passes("stage"),
        key=lambda p: p.name,
    )
    return tuple(sorted(merged.values(), key=lambda p: (p.order, p.name)))


def stage_replacements() -> dict[str, str]:
    """``{stage pass or builder: the genre replacing it}`` -- recorded in the
    compiled document's ``meta.extensions`` when non-empty."""
    from an.genres.registry import compile_pass_owner, compile_passes, entity_builders

    own = {p.name for p in STAGE_COMPILE_PASSES}
    out = {
        p.name: compile_pass_owner(p.name)
        for p in compile_passes("stage")
        if p.replace and p.name in own
    }
    out.update(
        {
            f"builder:{kind}": compile_pass_owner(p.name)
            for kind, p in entity_builders("stage").items()
            if p.replace and kind in STAGE_SCENE_BUILDERS
        }
    )
    return out


def _assemble_document(state: CompileState, *, background: str) -> CutoutSceneJSON:
    """The wire document from what the passes produced."""
    shot, style_pack, overlay_children = (
        state.shot,
        state.style_pack,
        state.overlay_children,
    )
    timeline = TimelineJSON(duration=shot.duration, tracks=state.tracks)

    return CutoutSceneJSON(
        meta=CutoutSceneMetaJSON(
            fps=state.fps,
            width=state.width,
            height=state.height,
            duration=shot.duration,
            background=background,
            blink_phases=state.blink_phases,
            step_hz=state.step_hz,
            gaze_seeds=state.gaze_seeds,
            style_pack=style_pack.name if style_pack is not None else None,
            fonts=state.fonts,
            entity_spaces=(entity_spaces := entity_spaces_of(shot)),
            spaces=space_definitions(entity_spaces),
            extensions=state.meta_extensions,
        ),
        scene=state.scene_root,
        overlay=(
            NodeJSON(name="overlay", children=overlay_children)
            if overlay_children
            else None
        ),
        animations=state.animations,
        timeline=timeline,
        assets=AssetsJSON(textures=state.textures),
        asset_resolution=state.resolutions,
    )


# -----------------------------------------------------------------------------
# Scene tree construction
# -----------------------------------------------------------------------------


def entity_spaces_of(shot: Shot) -> dict[str, str]:
    """``{entity id: space}`` for each entity whose kind declares a space other
    than the kernel default -- what the compiled document records so the
    default evaluator agrees with validate and compile (an#245).

    >>> from an.ir.schema import AssetRef, Shot
    >>> entity_spaces_of(Shot(id="s", entities=[AssetRef(kind="prop", id="p", store="props", ref="p")]))
    {}
    """
    from an.genres import entity_kind
    from an.timing import spaces

    out: dict[str, str] = {}
    for entity in shot.entities:
        kind = entity_kind(entity.kind)
        if kind is not None and kind.space and kind.space != spaces.DFLT_TIMELINE_SPACE:
            out[entity.id] = kind.space
    return out


#: The field kinds ``runtime.js`` implements (its ``FIELD_KINDS`` table; a test
#: pins the two). A declared space using any other kind cannot be drawn by the
#: stage, so the compiler refuses it instead of the browser failing mid-render.
RUNTIME_FIELD_KINDS: frozenset[str] = frozenset(
    {"number", "angle", "vector", "quaternion", "color", "orbit", "discrete"}
)


def space_definitions(entity_spaces: Mapping[str, str]) -> dict[str, dict[str, Any]]:
    """``{space name: definition}`` for every space ``entity_spaces`` names --
    what the compiled document embeds as ``meta.spaces`` so ``runtime.js``
    evaluates each declared entity in its space (an#287).

    The definition is :meth:`~an.timing.spaces.PropertySpace.to_json` without
    its prose (a reworded description must not move a contract hash; a
    space's ``version`` does). A space using a field kind the runtime does not
    implement is refused here (:class:`CutoutCompileError`).

    >>> space_definitions({})
    {}
    >>> space_definitions({"cam": "stage.camera"})["stage.camera"]["fields"][0]
    {'pattern': 'x', 'spec': {'kind': 'number'}, 'unit': 'px'}
    """
    from an.timing import spaces

    out: dict[str, dict[str, Any]] = {}
    for name in sorted(set(entity_spaces.values())):
        space = spaces.get_space(name)
        used = {d.kind.name for d in space.fields} | {space.undeclared.name}
        missing = sorted(used - RUNTIME_FIELD_KINDS)
        if missing:
            users = sorted(e for e, s in entity_spaces.items() if s == name)
            raise CutoutCompileError(
                f"entities {users} declare the property space {name!r}, which uses "
                f"field kind(s) {missing} that the stage runtime cannot evaluate "
                f"(it implements {sorted(RUNTIME_FIELD_KINDS)}). Render these "
                "entities with an engine that implements the kind, or declare a "
                "space of core kinds for the stage (an#287)."
            )
        doc = space.to_json()
        doc.pop("description", None)
        doc["fields"] = [
            {k: v for k, v in f.items() if k != "description"} for f in doc["fields"]
        ]
        out[name] = doc
    return out


def _build_scene_root(
    shot: Shot,
    mall: Mapping[str, Mapping],
    *,
    textures: dict[str, AssetJSON] | None = None,
    resolutions: list[AssetResolutionJSON] | None = None,
    style_pack: "StylePack | None" = None,
    overlay: list[NodeJSON] | None = None,
    fonts: dict[str, str] | None = None,
    width: int = 1920,
    height: int = 1080,
    bands: list["AfterBand"] | None = None,
) -> NodeJSON:
    """Construct the cutout scene tree under a single root from shot.entities.

    Multiple characters get spread along the x-axis so they don't overlap.
    For N characters, positions are evenly distributed across a fixed band;
    a single character lives at the center.

    ``resolutions`` is an out-parameter, filled the same way ``textures`` is:
    one :class:`AssetResolutionJSON` per drawable entity, in scene order,
    recording what each declared ref actually became.

    ``overlay`` and ``fonts`` are out-parameters too (an#155): an overlay-layer
    text block is built into ``overlay`` — the camera-immune container, not
    this root — and every text block records the face that set it in
    ``fonts`` (entity id -> identity label). ``width``/``height`` are the frame
    a text block is typeset for. ``bands`` (an#344) receives one
    :class:`AfterBand` per wrapper that carries a plane's parallax for the
    entities placed after it.
    """
    if textures is None:
        textures = {}
    if resolutions is None:
        resolutions = []
    if overlay is None:
        overlay = []
    if fonts is None:
        fonts = {}
    build = SceneBuild(
        shot=shot,
        mall=mall,
        textures=textures,
        resolutions=resolutions,
        style_pack=style_pack,
        overlay=overlay,
        fonts=fonts,
        width=width,
        height=height,
    )
    _refuse_unregistered_entity_kinds(shot)
    # Builders by phase (an#247): the backdrop (environments, phase 0) first so
    # it sits BEHIND the cast, then the cast (phase 1) in entity order — except
    # for the planes an environment declares as foreground, kept in `in_front`.
    # Before an#110 two fixed loops made a plane in FRONT of the characters
    # structurally unreachable.
    builders = scene_builders()
    for phase in sorted({b.order for b in builders.values()}):
        for entity in shot.entities:
            builder = builders.get(entity.kind)
            if builder is not None and builder.order == phase:
                builder.resolve()(entity, build)
        # `voice` entities are legitimately not drawable: they configure the
        # render rather than appearing in it, and no builder claims them.
    children, in_front = build.children, build.in_front
    reached, skipped, raster = build.reached, build.skipped, build.raster
    if any(e.stage is not None and e.stage.after is not None for e in shot.entities):
        # An entity drawn right after an anchor (an#344): the draw order is
        # laid out again as bands. Without one, nothing below runs.
        children = _place_after(shot, build, mall=mall, bands=bands)
    else:
        # …and last, the foreground planes, over everything.
        children.extend(in_front)
    _warn_about_art_a_pack_cannot_reach(style_pack, reached, skipped)
    _warn_raster_parts_not_recoloured(style_pack, raster)
    return NodeJSON(name="root", children=children)


#: The infix of a container holding a later band of an environment's planes
#: (an#344): ``<env>__band_<k>``, ``scope=<env>``.
BAND_INFIX: str = "__band_"

#: The infix of a wrapper carrying a plane's parallax for the entities placed
#: right after it (an#344): ``<env>__after_<k>``, ``scope=""``.
AFTER_INFIX: str = "__after_"

#: What a synthetic node's name may contain and an entity id may not (an#344).
SYNTHETIC_MARK: str = "__"


@dataclass(frozen=True)
class AfterBand:
    """A wrapper the parallax pass gives ``plane``'s compensation (an#344)."""

    wrapper: str
    environment: str
    plane: str


def _after_anchors(shot: Shot, mall: Mapping[str, Mapping]) -> dict[str, str]:
    """``{anchor: what it is}`` an entity's ``stage.after`` may name: every
    declared plane of the shot's environments (``<env>/<plane>``) and every
    other entity of the shot."""
    env_store = mall.get("environments") or {}
    anchors: dict[str, str] = {}
    for entity in shot.entities:
        if entity.kind == "environment":
            env = _environment_descriptor(entity, env_store)
            for plane in env.planes if env is not None else ():
                anchors[f"{entity.id}/{plane.name}"] = "plane"
        else:
            anchors[entity.id] = "entity"
    return anchors


def after_problems(
    shot: Shot, mall: Mapping[str, Mapping], *, planes_known: bool = True
) -> list[tuple[int, str]]:
    """``[(entity index, why)]`` for every ``stage.after`` the compiler would
    refuse (an#344): an anchor the shot does not have, the entity itself, a
    cycle. The one statement both ``compile_shot`` and ``an validate`` read.

    >>> from an.ir.schema import AssetRef, StagePlacement
    >>> shot = Shot(id="s", renderer="stage", duration=1.0, entities=[
    ...     AssetRef(kind="prop", id="a", store="props", ref="a", stage=StagePlacement(after="b")),
    ...     AssetRef(kind="prop", id="b", store="props", ref="b", stage=StagePlacement(after="a"))])
    >>> [why.split(":")[0] for _, why in after_problems(shot, {})]
    ["entity 'a' is placed after 'b'", "entity 'b' is placed after 'a'"]
    """
    anchors = _after_anchors(shot, mall)
    afters = {
        e.id: e.stage.after
        for e in shot.entities
        if e.stage is not None and e.stage.after is not None
    }
    out: list[tuple[int, str]] = []
    for j, entity in enumerate(shot.entities):
        anchor = afters.get(entity.id)
        if anchor is None:
            continue
        if anchor == entity.id:
            out.append((j, f"entity {entity.id!r} is placed after itself"))
        elif anchor not in anchors and (planes_known or "/" not in anchor):
            out.append(
                (
                    j,
                    f"entity {entity.id!r} is placed after {anchor!r}, which is "
                    "neither a plane of the shot's environments nor another "
                    f"entity of the shot (anchors: {sorted(anchors)})",
                )
            )
        else:
            seen, at = {entity.id}, anchor
            while at in afters and at not in seen:
                seen.add(at)
                at = afters[at]
            if at in seen:
                out.append(
                    (
                        j,
                        f"entity {entity.id!r} is placed after {anchor!r}: the "
                        f"`after` chain through {sorted(seen)} is a cycle, so no "
                        "draw order satisfies it",
                    )
                )
    return out


def _place_after(
    shot: Shot,
    build: "SceneBuild",
    *,
    mall: Mapping[str, Mapping],
    bands: list[AfterBand] | None,
) -> list[NodeJSON]:
    """The scene root's children with every ``stage.after`` honoured (an#344).

    The draw order is laid out as ATOMS: each environment plane and each
    placed entity root, in today's order (backdrop planes, the cast in entity
    order, the foreground planes). An entity placed after an anchor is taken
    out and drawn right after it, followed by whatever is placed after IT;
    several after one anchor keep ``shot.entities`` order. An attached member
    the world marks (:data:`an.base.BESIDE_HOST_OVERRIDE`, an#692) is drawn
    right beside its host wherever the host is drawn, behind it or in front
    of it (after what is placed after the host), several on one side in
    ``shot.entities`` order (:func:`_beside_their_hosts_atoms`). Then runs of one
    environment's planes are packed into containers, the first named for the
    environment, the next ``<env>__band_<k>`` with ``scope=<env>`` so every
    plane stays ``<env>/<plane>``; and entities placed right after a plane
    whose depth is not 1.0 ride a wrapper ``<env>__after_<k>`` (``scope=""``,
    their paths unchanged) that the parallax pass gives that plane's
    compensation.
    """
    problems = after_problems(shot, mall)
    if problems:
        raise CutoutCompileError(f"shot {shot.id!r}: {problems[0][1]}")
    env_ids = [e.id for e in shot.entities if e.kind == "environment"]
    afters = {
        e.id: e.stage.after
        for e in shot.entities
        if e.stage is not None and e.stage.after is not None
    }
    overlay_ids = {n.name for n in build.overlay}
    for eid in afters:
        if eid in overlay_ids:
            raise CutoutCompileError(
                f"shot {shot.id!r}: overlay text {eid!r} declares `stage.after`; "
                "the overlay is drawn over the scene, outside the camera, so it "
                "has no place among the planes. Use `layer: world`, or drop `after`."
            )
    # Atoms: ("plane", env, node) | ("entity", id, node).
    atoms: list[tuple[str, str, NodeJSON]] = []
    for node in build.children:
        if node.name in env_ids:
            atoms.extend(("plane", node.name, plane) for plane in node.children)
        else:
            atoms.append(("entity", node.name, node))
    for node in build.in_front:
        atoms.extend(
            ("plane", node.scope or node.name, plane) for plane in node.children
        )
    placed = {name for kind, name, _ in atoms if kind == "entity"}
    for eid in afters:
        if eid not in placed:
            raise CutoutCompileError(
                f"shot {shot.id!r}: {eid!r} declares `stage.after` but draws "
                "nothing in the scene to place"
            )
    followers: dict[str, list[tuple[str, str, NodeJSON]]] = {}
    for kind, name, node in atoms:
        if kind == "entity" and name in afters:
            followers.setdefault(afters[name], []).append((kind, name, node))
    riders = _beside_their_hosts_atoms(shot, afters, placed=placed)
    behind: dict[str, list[tuple[str, str, NodeJSON]]] = {}
    in_front: dict[str, list[tuple[str, str, NodeJSON]]] = {}
    for kind, name, node in atoms:
        if kind == "entity" and name in riders:
            host, side = riders[name]
            sides = behind if side == RIDER_BEHIND else in_front
            sides.setdefault(host, []).append((kind, name, node))
    base = [
        a
        for a in atoms
        if not (a[0] == "entity" and (a[1] in afters or a[1] in riders))
    ]

    # (atom, the plane it rides: "env/plane" | None)
    ordered: list[tuple[tuple[str, str, NodeJSON], str | None]] = []

    def emit(atom, rides):
        kind, name, node = atom
        mine = kind == "entity"  # only an entity has riders (an#692)
        for rider in behind.get(name, ()) if mine else ():
            emit(rider, rides)  # in its host's wrapper, if it has one
        ordered.append((atom, rides))
        # A plane's anchor is its path, `<env>/<plane>`, in every band.
        key = stage_tree.join(name, node.name) if kind == "plane" else name
        for follower in followers.get(key, ()):
            emit(follower, key if kind == "plane" else None)
        for rider in in_front.get(name, ()) if mine else ():
            emit(rider, rides)

    for atom in base:
        emit(atom, None)

    compensated = _compensated_planes(shot, mall)
    out: list[NodeJSON] = []
    containers: dict[str, int] = {}
    wrappers: dict[str, int] = {}
    open_plane_run: str | None = None  # env whose container out[-1] is
    open_wrapper: str | None = None  # the plane out[-1]'s wrapper rides
    for (kind, name, node), rides in ordered:
        if kind == "plane":
            open_wrapper = None
            if open_plane_run == name:
                out[-1].children.append(node)
                continue
            k = containers.get(name, 0)
            containers[name] = k + 1
            out.append(
                NodeJSON(name=name, transform=TransformJSON(), children=[node])
                if k == 0
                else NodeJSON(
                    name=f"{name}{BAND_INFIX}{k}",
                    transform=TransformJSON(),
                    children=[node],
                    scope=name,
                )
            )
            open_plane_run = name
            continue
        open_plane_run = None
        if rides is None or rides not in compensated:
            open_wrapper = None
            out.append(node)
            continue
        if open_wrapper == rides:
            out[-1].children.append(node)
            continue
        env, plane = rides.split("/", 1)
        k = wrappers.get(env, 0)
        wrappers[env] = k + 1
        out.append(
            NodeJSON(
                name=f"{env}{AFTER_INFIX}{k}",
                transform=TransformJSON(),
                children=[node],
                scope="",
            )
        )
        open_wrapper = rides
        if bands is not None:
            bands.append(AfterBand(wrapper=out[-1].name, environment=env, plane=plane))
    return out


def _beside_their_hosts_atoms(
    shot: Shot, afters: Mapping[str, str], *, placed: Collection[str]
) -> dict[str, tuple[str, int]]:
    """``{entity: (host, side)}`` for each entity of ``shot`` the world marked
    to be drawn beside its host (:data:`an.base.BESIDE_HOST_OVERRIDE`, an#692),
    both drawn in the scene (``placed``). Not one that names its own ``after``
    (``afters``), nor one whose host is drawn, through ``after`` or its own
    host, relative to that entity itself (the author's ``right.after: hat``,
    ``hat`` on ``right``): that one keeps its own place, as the author's
    ``after`` already draws it beside its host.

    >>> from an.ir.schema import AssetRef, Shot
    >>> def prop(id, host=None):
    ...     mark = {BESIDE_HOST_OVERRIDE: {"host": host, "side": -1}} if host else None
    ...     return AssetRef(kind="prop", id=id, store="props", ref="r", overrides=mark)
    >>> shot = Shot(id="s", duration=1.0, entities=[
    ...     prop("hat", "right"), prop("cap", "x"), prop("right"), prop("x")])
    >>> _beside_their_hosts_atoms(shot, {"x": "cap"}, placed={"hat", "cap", "right", "x"})
    {'hat': ('right', -1)}
    """
    out: dict[str, tuple[str, int]] = {}
    for e in shot.entities:
        mark = (e.overrides or {}).get(BESIDE_HOST_OVERRIDE)
        if mark is None or e.id in afters or e.id not in placed:
            continue
        host, side = _beside_host_mark(shot.id, e.id, mark)
        if host in placed:
            out[e.id] = (host, side)
    for eid in list(out):  # an `after` chain is acyclic: a cycle passes a rider
        seen, at = set(), out[eid][0]
        while at is not None and at != eid and at not in seen:
            seen.add(at)
            at = afters.get(at) or (out[at][0] if at in out else None)
        if at == eid:
            del out[eid]
    return out


def _refuse_unlowered_ground(shot: Shot) -> None:
    """Refuse a :data:`an.base.GROUND_OVERRIDE` mark on a shot no world lowered
    (one with no ``viewpoint``): it is the world's lowering's own record of
    the floor under a member (an#519), never an authoring field, and nothing
    reads it there (:func:`an.ir.world.world_ground_mark`).

    >>> from an.ir.schema import AssetRef, Shot
    >>> e = AssetRef(kind="prop", id="p", store="props", ref="r", overrides={"ground": 100})
    >>> _refuse_unlowered_ground(Shot(id="s", duration=1.0, viewpoint="v", entities=[e]))
    >>> _refuse_unlowered_ground(Shot(id="s", duration=1.0, entities=[e]))
    Traceback (most recent call last):
    ...
    an.stage.compile.CutoutCompileError: shot 's': ['p'] carry `overrides.ground`, ...
    """
    if shot.viewpoint is not None:
        return
    marked = [e.id for e in shot.entities if GROUND_OVERRIDE in (e.overrides or {})]
    if marked:
        raise CutoutCompileError(
            f"shot {shot.id!r}: {marked} carry `overrides.{GROUND_OVERRIDE}`, "
            "the world's lowering's record of the floor under a member, not an "
            "authoring field. Declare the shot's floor as `solve: {ground: y}`, "
            "or the world's as `world: {ground: y}` and frame the shot with a "
            "`viewpoint`."
        )


def _beside_host_mark(shot_id: str, entity_id: str, mark: Any) -> tuple[str, int]:
    """``(host, side)`` of a :data:`an.base.BESIDE_HOST_OVERRIDE` mark, or a
    :class:`CutoutCompileError` naming what is wrong with a malformed one (the
    world writes it; a hand-written one is read the same way)."""
    host = mark.get("host") if isinstance(mark, Mapping) else None
    side = mark.get("side") if isinstance(mark, Mapping) else None
    if not isinstance(host, str) or side not in (RIDER_BEHIND, RIDER_IN_FRONT):
        raise CutoutCompileError(
            f"shot {shot_id!r}: {entity_id!r} has a malformed "
            f"`{BESIDE_HOST_OVERRIDE}` override {mark!r}: it is "
            f"{{host: <entity id>, side: {RIDER_BEHIND} (behind) or "
            f"{RIDER_IN_FRONT} (in front)}}"
        )
    return host, int(side)


def _compensated_planes(shot: Shot, mall: Mapping[str, Mapping]) -> set[str]:
    """``<env>/<plane>`` of every plane whose parallax factor is not 1.0 on
    some axis: what an entity placed after it must ride."""
    env_store = mall.get("environments") or {}
    out: set[str] = set()
    for entity in shot.entities:
        if entity.kind != "environment":
            continue
        env = _environment_descriptor(entity, env_store)
        for plane in env.planes if env is not None else ():
            if plane.factors() != (1.0, 1.0):
                out.add(f"{entity.id}/{plane.name}")
    return out


@dataclass
class SceneBuild:
    """The scene being built, as an entity builder sees it (an#247).

    A builder (:class:`an.genres.CompilePass` with ``builds`` set) appends its
    entity's subtree to ``children`` (or ``overlay``, or ``in_front``) and
    records its textures and resolutions here, exactly as the scene pass did
    by hand.
    """

    shot: Shot
    mall: Mapping[str, Mapping]
    textures: dict[str, AssetJSON]
    resolutions: list[AssetResolutionJSON]
    style_pack: "StylePack | None"
    overlay: list[NodeJSON]
    fonts: dict[str, str]
    width: int
    height: int
    children: list[NodeJSON] = field(default_factory=list)
    in_front: list[NodeJSON] = field(default_factory=list)
    reached: set[str] = field(default_factory=set)
    skipped: set[str] = field(default_factory=set)
    raster: set[str] = field(default_factory=set)

    def store(self, name: str) -> Mapping:
        return self.mall.get(name) or {}


def _build_environment_entity(entity: AssetRef, build: SceneBuild) -> None:
    """The stage's backdrop builder: an environment's planes."""
    node, front = _build_environment_subtree(
        entity,
        build.store("environments"),
        textures=build.textures,
        resolutions=build.resolutions,
        style_pack=build.style_pack,
        reached=build.reached,
        canvas=(build.width, build.height),
    )
    build.children.append(node)
    build.in_front.extend(front)


def _build_prop_entity(entity: AssetRef, build: SceneBuild) -> None:
    """The stage's prop builder: a text block, a stroked path or a prop with art."""
    props_store = build.store("props")
    text_doc = text_document(entity, props_store)
    if text_doc is not None:
        sub, layer = _build_text_block(
            entity,
            text_doc,
            props_store,
            textures=build.textures,
            resolutions=build.resolutions,
            fonts=build.fonts,
            width=build.width,
            height=build.height,
            renderer=build.shot.renderer,
        )
        (build.overlay if layer == "overlay" else build.children).append(sub)
        return
    sub = _build_prop_subtree(
        entity,
        props_store,
        textures=build.textures,
        resolutions=build.resolutions,
        style_pack=build.style_pack,
        reached=build.reached,
        raster=build.raster,
    )
    _apply_stage_placement(sub, entity)
    _warn_surface(
        apply_surface(
            sub, surface_for(build.style_pack, entity.id), textures=build.textures
        )
    )
    build.children.append(sub)


#: The stage's own entity builders: phase 0 the backdrop, phase 1 the cast.
STAGE_SCENE_BUILDERS: dict[str, CompilePass] = {
    "environment": CompilePass(
        "environment",
        _build_environment_entity,
        order=0,
        builds="environment",
        description="an environment's planes (the backdrop)",
    ),
    "prop": CompilePass(
        "prop",
        _build_prop_entity,
        order=1,
        builds="prop",
        description="a prop, a stroked path or a text block",
    ),
}


def scene_builders() -> dict[str, CompilePass]:
    """``{entity kind: builder}``: the stage's, and every registered one."""
    from an.genres.registry import entity_builders

    return _merge_over_stage(
        STAGE_SCENE_BUILDERS, entity_builders("stage").values(), key=lambda p: p.builds
    )


# Environment presets — built-in named backdrops. A user-supplied environment
# in the store can override fields by name (sky_color, ground_color, ground_y).
_ENV_PRESETS: dict[str, dict[str, Any]] = {
    "default": {"sky_color": "#cfe9ff", "ground_color": "#7cba6f", "ground_y": 100.0},
    "park": {"sky_color": "#a5d8ff", "ground_color": "#7cba6f", "ground_y": 110.0},
    "indoor": {"sky_color": "#f4e8c8", "ground_color": "#a07a4a", "ground_y": 120.0},
    "night": {"sky_color": "#1a2540", "ground_color": "#2c3e50", "ground_y": 110.0},
    "sunset": {"sky_color": "#f4a261", "ground_color": "#5b4b32", "ground_y": 110.0},
}


def _build_environment_subtree(
    entity: AssetRef,
    env_store: Mapping,
    *,
    textures: dict[str, AssetJSON] | None = None,
    resolutions: list[AssetResolutionJSON] | None = None,
    style_pack: "StylePack | None" = None,
    reached: set[str] | None = None,
    canvas: tuple[int, int] = DEFAULT_RESOLUTION,
) -> tuple[NodeJSON, list[NodeJSON]]:
    """``(the environment node, the planes that go IN FRONT of the characters)``.

    Two paths, and the second is reached only by a document that asks for it.
    A store entry whose `kind` is `EnvironmentDescriptor` **and** which declares
    planes builds them, in list order; anything else — a free-form `meta.json`,
    a preset name, a ref that is neither — takes the path below unchanged,
    which is what keeps every legacy environment byte-identical (an#110).
    Re-expressing the presets as planes would move two ledger hashes for no
    picture change; a richer default look ships as a NEW preset.

    Backdrop path: a sky band + a ground band, full canvas width.

    Picks a preset by ``entity.ref`` (e.g. "park", "night"); the store
    can override any of (sky_color, ground_color, ground_y) by ref.

    A ref that names neither a store entry nor a preset draws the *default*
    backdrop, which is a different picture from the one the author asked for
    — so it is recorded as a fallback (an#33).
    """
    env = _environment_descriptor(entity, env_store)
    if env is not None:
        if resolutions is not None:
            resolutions.append(
                AssetResolutionJSON(
                    id=entity.id,
                    kind="environment",
                    store=entity.store,
                    ref=entity.ref,
                    resolved="planes",
                )
            )
        return _build_plane_subtree(
            entity,
            env,
            textures=textures if textures is not None else {},
            env_store=env_store,
            resolutions=resolutions,
            style_pack=style_pack,
            canvas=canvas,
        )
    preset_key = (entity.ref or "default").lower()
    known_preset = preset_key in _ENV_PRESETS
    preset = dict(_ENV_PRESETS.get(preset_key, _ENV_PRESETS["default"]))
    in_store = entity.ref in env_store
    if resolutions is not None:
        if in_store:
            resolved, fallback, detail = "store", False, ""
        elif known_preset:
            resolved, fallback, detail = "preset", False, ""
        else:
            resolved, fallback, detail = (
                "default",
                True,
                f"environment ref {entity.ref!r} names neither an entry in the "
                f"{entity.store!r} store nor a built-in preset "
                f"({sorted(_ENV_PRESETS)}), so the DEFAULT backdrop was drawn",
            )
        resolutions.append(
            AssetResolutionJSON(
                id=entity.id,
                kind="environment",
                store=entity.store,
                ref=entity.ref,
                resolved=resolved,
                fallback=fallback,
                detail=detail,
            )
        )
    if in_store:
        try:
            override = env_store[entity.ref]
            if isinstance(override, dict):
                unknown = sorted(set(override) - set(preset))
                if unknown:
                    # A warning, not an error. EnvironmentsStore is a
                    # JsonSidecarStore over a free-form meta.json, so `name` /
                    # `description` / `tags` are its natural shape — raising here
                    # would hard-fail ordinary data. The keys still do nothing,
                    # which is the part worth saying.
                    warnings.warn(
                        f"environment {entity.ref!r} declares {unknown}, which the "
                        f"cutout renderer does not read on this path (it uses "
                        f"{sorted(preset)}), so they have no effect on the render. "
                        "For layered plates and parallax, write an "
                        "`EnvironmentDescriptor` with `planes` instead — this is "
                        "the free-form preset-override path, which reads exactly "
                        "those three keys and drops the rest (an#110).",
                        CutoutCompileWarning,
                        stacklevel=2,
                    )
                preset.update({k: v for k, v in override.items() if k in preset})
        except KeyError:
            pass
    # Sky and ground are HUGE rects so they fill the canvas regardless of size.
    # The runtime centers root at canvas/2 and applies camera scale, so 4000px
    # wide rects will always cover.
    huge = 4000.0
    ground_y = float(preset["ground_y"])
    # A lookup with a default, as everywhere else a pack reaches.
    sky_color = (
        style_pack.colour_for("sky", entity=entity.id) if style_pack else None
    ) or str(preset["sky_color"])
    ground_color = (
        style_pack.colour_for("ground", entity=entity.id) if style_pack else None
    ) or str(preset["ground_color"])
    if style_pack is not None and reached is not None:
        reached.add(entity.id)
    # The node is built exactly as before an#110; only the RETURN grew a second
    # element, and it is always empty here — a preset declares no planes, so it
    # has nothing to put in front of the characters.
    node = NodeJSON(
        name=entity.id,
        transform=TransformJSON(),
        children=[
            NodeJSON(
                name="sky",
                transform=TransformJSON(x=0.0, y=-huge / 2 + ground_y),
                visual=VisualJSON(
                    kind="rect", width=huge, height=huge, color=sky_color
                ),
            ),
            NodeJSON(
                name="ground",
                transform=TransformJSON(x=0.0, y=huge / 2 + ground_y),
                visual=VisualJSON(
                    kind="rect", width=huge, height=huge, color=ground_color
                ),
            ),
        ],
    )
    return node, []


def _build_plane_subtree(
    entity: AssetRef,
    env: EnvironmentDescriptor,
    *,
    textures: dict[str, AssetJSON],
    env_store: Mapping,
    resolutions: list[AssetResolutionJSON] | None = None,
    style_pack: "StylePack | None" = None,
    canvas: tuple[int, int] = DEFAULT_RESOLUTION,
) -> tuple[NodeJSON, list[NodeJSON]]:
    """A declared multiplane stage: planes in list order, split by depth-in-front.

    Planes whose art cannot be drawn are DROPPED and recorded as a fallback —
    not replaced with a stand-in, because a plate that is not there has no
    substitute that is not a lie about the picture (an#33). `strict_assets`
    then decides whether that is fatal, at the one place that decides it for
    every fallback.
    """
    probe = part_probe(env_store, art_prefix=ENVIRONMENT_ART_PREFIX)
    digest = raster_digest(env_store, art_prefix=ENVIRONMENT_ART_PREFIX)
    ref = entity.ref or entity.id
    nodes: list[NodeJSON] = []
    for plane in env.planes:
        node = _plane_node(
            plane,
            ref=ref,
            textures=textures,
            probe=probe,
            digest=digest,
            style_pack=style_pack,
            canvas=canvas,
        )
        if node is None:
            if resolutions is not None:
                resolutions.append(
                    AssetResolutionJSON(
                        id=entity.id,
                        kind="environment",
                        store=entity.store,
                        ref=entity.ref,
                        resolved="missing-plane",
                        fallback=True,
                        detail=(
                            f"plane {plane.name!r} declares art "
                            f"{plane.art.src!r} which is not in the "
                            f"{entity.store!r} store, so the plane was dropped"
                        ),
                    )
                )
            continue
        nodes.append(node)
    behind, in_front = _split_planes_around_characters(env, nodes)
    front_nodes = (
        [
            NodeJSON(
                name=foreground_node_name(entity.id),
                transform=TransformJSON(),
                children=in_front,
                # Its planes are indexed as the environment's own (an#343):
                # `set/<plane>` wherever the environment was cut.
                scope=entity.id,
            )
        ]
        if in_front
        else []
    )
    return (
        NodeJSON(name=entity.id, transform=TransformJSON(), children=behind),
        front_nodes,
    )


#: The `assets.textures` `src` prefix an environment plate is addressed under.
ENVIRONMENT_ART_PREFIX: str = "environments/"

#: A `fill` plane with no declared size covers the canvas at any camera scale
#: — defined beside the schema (`an.stage.environments.PLANE_FILL_SPAN`) so the IR
#: layer's framing check reads the same number, re-exported here.
PLANE_FILL_SPAN: float = _PLANE_FILL_SPAN


#: Suffix for the container holding an environment's FOREGROUND planes.
#:
#: The split has to produce two sibling containers, and before an#110's review
#: both were named `entity.id`. The runtime's `nodeIndex` is a flat
#: `path -> container` dict, so the second silently overwrote the first — an
#: authored `set street:x` then moved the foreground half and left the
#: background where it was, with no warning from either side: the compiler's
#: collision check compares `(entity/plane, prop)` and never sees `(entity, x)`,
#: and the runtime's unknown-target throw does not fire because the name IS
#: known, just bound to the wrong one of two. The determinism report's
#: `node_count` under-counted by one per split environment too.
FOREGROUND_SUFFIX: str = "__front"


def foreground_node_name(entity_id: str) -> str:
    """The node name an environment's foreground planes live under.

    >>> foreground_node_name("street")
    'street__front'
    """
    return f"{entity_id}{FOREGROUND_SUFFIX}"


def plane_parents(env: "EnvironmentDescriptor", entity_id: str) -> dict[str, str]:
    """``{plane name: the node path its channels must target}``.

    One rule, computed the same way by the builder and by the parallax pass —
    the alternative is two places deciding which container a plane ended up in,
    which is the class of drift this wave keeps closing.

    >>> from an.stage.environments import EnvironmentDescriptor, Plane
    >>> env = EnvironmentDescriptor(name="e", planes=[Plane(name="a"), Plane(name="b")],
    ...                             characters_after="a")

    Since an#343 every container an environment is split into indexes its
    planes under the environment's id (``scope``), so the answer no longer
    depends on where the environment was cut:

    >>> plane_parents(env, "street")
    {'a': 'street', 'b': 'street'}
    """
    return {plane.name: entity_id for plane in env.planes}


def retire_front_spelling(shot: Shot) -> tuple[Shot, list[tuple[str, str]]]:
    """``shot`` with every ``<env>__front/<plane>`` target spelled ``<env>/<plane>``,
    and the ``(old, new)`` pairs rewritten.

    The foreground container indexes its planes under the environment's id
    since an#343, so the old spelling names nothing; indexing the plane twice
    would be the an#110 collision. For one cycle the compiler (and ``an
    validate``) rewrites it with a warning naming the new spelling; a later
    issue retires the rewrite.

    >>> from an.ir.schema import AssetRef, SetAction
    >>> shot = Shot(id="s", renderer="stage", duration=1.0,
    ...             entities=[AssetRef(kind="environment", id="set", store="environments", ref="r")],
    ...             actions=[SetAction(target="set__front/wall", property="alpha", value=0.5)])
    >>> new, pairs = retire_front_spelling(shot)
    >>> new.actions[0].target, pairs
    ('set/wall', [('set__front/wall', 'set/wall')])
    """
    from an.ir.compose import map_leaves

    envs = {e.id for e in shot.entities if e.kind == "environment"}
    ids = {e.id for e in shot.entities}
    # An entity that really is called `<env>__front` keeps its own paths.
    old_roots = {
        foreground_node_name(e): e for e in envs if foreground_node_name(e) not in ids
    }
    pairs: list[tuple[str, str]] = []

    def rewrite(action):
        target = getattr(action, "target", None)
        if isinstance(target, str):
            root, sep, rest = target.partition("/")
            if sep and root in old_roots:
                new = f"{old_roots[root]}/{rest}"
                pairs.append((target, new))
                return action.model_copy(update={"target": new})
        return action

    # Every leaf, through every composite (a `loop`'s `child` included).
    actions = [map_leaves(a, rewrite) for a in shot.actions]
    if not pairs:
        return shot, pairs
    return shot.model_copy(update={"actions": actions}), pairs


def _environment_descriptor(
    entity: AssetRef, env_store: Mapping
) -> "EnvironmentDescriptor | None":
    """The store's `EnvironmentDescriptor` for ``entity``, or ``None``.

    ``None`` means "take the preset path", which is every environment written
    before an#110 — a free-form `meta.json` with colour scalars, or nothing at
    all. That is what keeps the legacy output byte-identical: the plane code
    is not reached unless a document says `kind: EnvironmentDescriptor` AND
    declares planes.
    """
    if entity.ref not in env_store:
        return None
    try:
        raw = env_store[entity.ref]
    except KeyError:
        return None
    if not isinstance(raw, dict) or raw.get("kind") != ENVIRONMENT_DOCUMENT_KIND.name:
        return None
    try:
        env = environment_from_document(raw, entity)
    except PlaneFactorError as e:  # the factors the world derived, refused
        raise CutoutCompileError(str(e)) from None
    return env if env.planes else None


def _plane_node(
    plane: Plane,
    *,
    ref: str,
    textures: dict[str, AssetJSON],
    probe=None,
    digest: Callable[[str], str | None] | None = None,
    style_pack: "StylePack | None" = None,
    canvas: tuple[int, int] = DEFAULT_RESOLUTION,
) -> NodeJSON | None:
    """One plane as a scene node, or ``None`` when its art cannot be drawn.

    ``None`` rather than a placeholder: an environment plate that is not on
    disk has no stand-in that is not a lie about the picture (an#33), and the
    caller records it as a fallback so `strict_assets` can decide.

    **A declared `size` is the box; the art's own extent is only the default**
    (an#211). It was the other way round, so a plate's on-screen size came
    from its SVG's `width`/`height` and `Plane.size` was read only for art
    that could not be measured — the author had to rewrite the file to resize
    the plane. The art is fitted into the box by `fit`.
    """
    art = plane.art
    ox, oy = plane.offset
    transform = TransformJSON(x=float(ox), y=float(oy))
    gradient = (
        style_pack.gradient_for(art.role) if style_pack else None
    ) or art.gradient
    if gradient is not None and art.kind in ("fill", "gradient"):
        return _gradient_plane_node(
            plane,
            gradient,
            ref=ref,
            textures=textures,
            transform=transform,
            canvas=canvas,
        )
    if art.kind == "fill":
        w, h = plane.size or (PLANE_FILL_SPAN, PLANE_FILL_SPAN)
        return NodeJSON(
            name=plane.name,
            transform=transform,
            visual=VisualJSON(
                kind="rect", width=float(w), height=float(h), color=art.color
            ),
        )
    if not art.src:
        return None
    src = art_src(ref, art.src, art_prefix=ENVIRONMENT_ART_PREFIX)
    if probe is not None and not probe(src)[0]:
        return None
    alias = f"{ref}.{plane.name}"
    extent = plane.size or (probe(src)[1] if probe else None)
    sha = digest(src) if digest is not None else None
    if sha:
        alias += "." + sha
        src = versioned_src(src, sha)
    alias = _register_texture(textures, alias, src)
    ax, ay = plane.anchor
    return NodeJSON(
        name=plane.name,
        transform=transform,
        visual=VisualJSON(
            kind="svg_sprite",
            asset_id=alias,
            anchor_x=float(ax),
            anchor_y=float(ay),
            fit=plane.fit,
            **(
                {"width": float(extent[0]), "height": float(extent[1])}
                if extent
                else {}
            ),
        ),
    )


def _gradient_plane_node(
    plane: Plane,
    gradient: "Gradient",
    *,
    ref: str,
    textures: dict[str, AssetJSON],
    transform: TransformJSON,
    canvas: tuple[int, int],
) -> NodeJSON:
    """A gradient plane (an#275): an inline SVG texture on an `svg_sprite`.

    Sized like a `fill` -- the declared `size`, else the span that covers the
    canvas at any camera -- and SHAPED over the declared `size`, else over the
    canvas, so an unsized gradient runs across what the camera frames and its
    end colours hold beyond (:mod:`an.stage.gradients`). A declared size honours
    the plane's `anchor`, as an image does; an unsized one is centred, as a
    fill is (`plane_rect` states the same geometry for `an validate`).
    """
    from an.stage.gradients import gradient_alias, gradient_src, gradient_svg

    box = plane.size or (PLANE_FILL_SPAN, PLANE_FILL_SPAN)
    frame = plane.size or canvas
    src = gradient_src(
        gradient_svg(
            gradient,
            box=(float(box[0]), float(box[1])),
            frame=(float(frame[0]), float(frame[1])),
        )
    )
    alias = _register_texture(textures, gradient_alias(f"{ref}.{plane.name}", src), src)
    anchored = plane.art.kind == "gradient" and plane.size is not None
    ax, ay = plane.anchor if anchored else (0.5, 0.5)
    return NodeJSON(
        name=plane.name,
        transform=transform,
        visual=VisualJSON(
            kind="svg_sprite",
            asset_id=alias,
            fit="stretch",
            width=float(box[0]),
            height=float(box[1]),
            anchor_x=float(ax),
            anchor_y=float(ay),
        ),
    )


def _split_planes_around_characters(
    env: EnvironmentDescriptor, nodes: list[NodeJSON]
) -> tuple[list[NodeJSON], list[NodeJSON]]:
    """``(behind, in_front)`` for the characters, by ``characters_after``.

    `None` puts everything behind — which is what the old two-loop builder did,
    and is why an environment that declares no `characters_after` compiles to
    the same picture. A name that matches no plane puts everything behind too,
    but says so: silently drawing a foreground plane at the back is a wrong
    picture that renders happily.

    >>> from an.stage.environments import EnvironmentDescriptor, Plane
    >>> env = EnvironmentDescriptor(name="e", planes=[Plane(name="a"), Plane(name="b")])
    >>> behind, front = _split_planes_around_characters(env, [NodeJSON(name="a"), NodeJSON(name="b")])
    >>> [n.name for n in behind], [n.name for n in front]
    (['a', 'b'], [])
    >>> env = env.model_copy(update={"characters_after": "a"})
    >>> behind, front = _split_planes_around_characters(env, [NodeJSON(name="a"), NodeJSON(name="b")])
    >>> [n.name for n in behind], [n.name for n in front]
    (['a'], ['b'])
    """
    after = env.characters_after
    if after is None:
        return nodes, []
    names = [n.name for n in nodes]
    if after not in names:
        warnings.warn(
            f"environment {env.name!r} declares characters_after={after!r}, which "
            f"is not one of its planes ({names}). Every plane is drawn BEHIND the "
            "characters, which is the default — a foreground plane silently drawn "
            "at the back is a wrong picture that renders happily.",
            CutoutCompileWarning,
            stacklevel=3,
        )
        return nodes, []
    cut = names.index(after) + 1
    return nodes[:cut], nodes[cut:]


def _add_parallax_clips(
    shot: Shot,
    mall: Mapping[str, Mapping],
    animations: dict[str, AnimationClipJSON],
    tracks: list[TrackJSON],
    *,
    width: int,
    height: int,
    bands: Iterable[AfterBand] = (),
    keys: list[CameraKey] | None = None,
) -> None:
    """Compensate each plane for the camera, one factor per plane.

    ``bands`` (an#344): each wrapper carrying the entities placed right after
    a plane gets that plane's compensation, around ``0`` (its own rest),
    under its own clip id.

    ``plane.x = x0 + (1 − f) · cam_x`` — so a plane at `f = 1` emits **nothing**
    and rides the camera exactly as every node did before an#110, and a plane
    at `f = 0` is pinned in frame. Screen position works out to
    ``(W/2, H/2) + S · (x0 − f · cam)``, which is the affine expression every
    surveyed engine uses under a different name.

    The camera's own channels are emitted separately, on `root`; these are on
    the plane nodes, so a plane is free to be tweened by the author as long as
    it does not fight this — which is exactly what the collision check below
    refuses.

    **A zoom is not compensated; a dolly is.** `root.scale` and `root.rotation`
    multiply the whole composed expression, so a `depth = 0` plate still grows
    under a push-in. A dolly (an#478) scales each plane by its depth on top of
    the root (:func:`_plane_compensations`).

    Ordering note, since the call site's comment used to overstate it: running
    this after the camera is TIDY, not load-bearing. The two passes write
    disjoint targets (`root:*` versus `entity/plane:*`) and each inspects only
    the other's, so swapping them is picture-equivalent and merely reorders the
    serialized track list (an#110 review, L1).
    """
    if keys is None:
        keys = camera_keys(shot, width=width, height=height)
    if len(keys) < 2:
        return
    duration = max(0.001, float(shot.duration))
    authored = {
        (channel.target, channel.property)
        for animation in animations.values()
        for channel in animation.channels
    }
    env_store = mall.get("environments") or {}
    for entity in shot.entities:
        if entity.kind != "environment":
            continue
        env = _environment_descriptor(entity, env_store)
        if env is None:
            continue
        _emit_plane_compensation(
            shot.id,
            entity.id,
            env,
            keys,
            duration,
            animations,
            tracks,
            authored=authored,
        )
        for band in bands:
            if band.environment != entity.id:
                continue
            (plane,) = [p for p in env.planes if p.name == band.plane]
            for prop, values in _plane_compensations(
                plane, keys, rest=(0.0, 0.0), where=f"shot {shot.id!r}"
            ):
                if (band.wrapper, prop) in authored:
                    raise CutoutCompileError(
                        f"shot {shot.id!r}: {band.wrapper!r} carries plane "
                        f"{band.plane!r}'s parallax and an action also targets "
                        f"its `{prop}`; animate the entity inside it instead."
                    )
                _add_compensation_clip(
                    _fresh_clip_id(
                        f"__parallax__{shot.id}_{band.wrapper}_{prop}", animations
                    ),
                    band.wrapper,
                    prop,
                    keys,
                    values,
                    duration,
                    animations,
                    tracks,
                )


def _emit_plane_compensation(
    shot_id: str,
    entity_id: str,
    env: EnvironmentDescriptor,
    keys: list[CameraKey],
    duration: float,
    animations: dict[str, AnimationClipJSON],
    tracks: list[TrackJSON],
    *,
    authored: set[tuple[str, str]],
) -> None:
    """The per-plane half of :func:`_add_parallax_clips`."""
    parents = plane_parents(env, entity_id)
    for plane in env.planes:
        target = f"{parents[plane.name]}/{plane.name}"
        for prop, values in _plane_compensations(
            plane, keys, rest=plane.offset, where=f"shot {shot_id!r}"
        ):
            if (target, prop) in authored:
                raise CutoutCompileError(
                    f"shot {shot_id!r}: plane {target!r} has depth {plane.depth} so "
                    f"the stage drives `{prop}` on it, and an action also targets "
                    "it. Compensation clips are appended last and the evaluators "
                    "are later-wins, so the authored channel would be discarded "
                    "silently. Give the plane depth 1.0 to animate it by hand, or "
                    "move the action to a child node."
                )
            _add_compensation_clip(
                _fresh_clip_id(
                    f"__parallax__{shot_id}_{entity_id}_{plane.name}_{prop}", animations
                ),
                target,
                prop,
                keys,
                values,
                duration,
                animations,
                tracks,
            )


def _plane_compensations(
    plane: Plane,
    keys: list[CameraKey],
    *,
    rest: tuple[float, float],
    where: str,
) -> list[tuple[str, list[float]]]:
    """``(property, value per key)`` the stage drives on a node that carries
    ``plane``'s parallax, at ``rest`` when the camera is: only the channels
    that move, from :func:`an.stage.environments.plane_transform` at each key.

    Without a dolly that is ``x0 + (1 − f)·cam`` per axis and no scale, the
    translation-only parallax of an#110; a plane at depth 1 rides the camera
    and emits nothing. Under a dolly (an#478) the plane also scales by its
    depth, uniformly; one the dolly would reach is refused.

    >>> keys = [CameraKey(at=0.0), CameraKey(at=1.0, x=100.0, dolly=0.2)]
    >>> [(p, [round(v, 3) for v in vs]) for p, vs in
    ...  _plane_compensations(Plane(name="fg", depth=1.4), keys, rest=(0, 0), where="s")]
    [('x', [0.0, -55.556]), ('scale_x', [1.0, 1.111]), ('scale_y', [1.0, 1.111])]
    """
    try:
        poses = [
            plane_transform(plane, rest=rest, camera=(k.x, k.y), dolly=k.dolly)
            for k in keys
        ]
    except CameraError as e:
        raise CutoutCompileError(f"{where}: {e}") from e
    out: list[tuple[str, list[float]]] = []
    for i, axis in enumerate(("x", "y")):
        moves = [pose[i] for pose in poses]
        if any(v != float(rest[i]) for v in moves):
            out.append((axis, moves))
    scales = [pose[2] for pose in poses]
    if any(s != 1.0 for s in scales):
        out += [("scale_x", scales), ("scale_y", scales)]
    return out


def _fresh_clip_id(base: str, animations: Mapping[str, Any]) -> str:
    """``base``, or ``base~2``, ``base~3``... when a synthetic clip already took
    it (an#609): two parallax clips whose names read alike once joined by
    underscores (environment ``a`` plane ``b_c``, environment ``a_b`` plane
    ``c``) are two clips, not a refused scene. The first keeps the bare id, so
    every id that compiled before is unchanged. (A boil clip is named by its
    unique entity id and cannot collide; it asks too, as a backstop.)

    >>> _fresh_clip_id("p", {}), _fresh_clip_id("p", {"p": 0, "p~2": 0})
    ('p', 'p~3')
    """
    if base not in animations:
        return base
    n = 2
    while f"{base}~{n}" in animations:
        n += 1
    return f"{base}~{n}"


def _add_compensation_clip(
    anim_id: str,
    target: str,
    prop: str,
    keys: list,
    values: list[float],
    duration: float,
    animations: dict[str, AnimationClipJSON],
    tracks: list[TrackJSON],
) -> None:
    """One camera-keyed compensation channel, on its own track. A synthetic
    clip id is asserted NEW: ``animations[id] = …`` would otherwise silently
    replace another plane's clip (an#344 review S1)."""
    if anim_id in animations:
        raise CutoutCompileError(
            f"compensation clip id {anim_id!r} is already taken; two parallax "
            "clips would share it and one would silently replace the other"
        )
    animations[anim_id] = AnimationClipJSON(
        name=anim_id,
        duration=duration,
        channels=[
            ChannelJSON(
                target=target,
                property=prop,
                keyframes=[
                    KeyframeJSON(time=float(k.at), value=v, easing=k.easing)
                    for k, v in zip(keys, values)
                ],
            )
        ],
    )
    tracks.append(
        TrackJSON(
            target_root="__parallax__",
            clips=[
                PlacedClipJSON(animation_id=anim_id, start_time=0.0, duration=duration)
            ],
        )
    )


def _apply_stage_placement(node: NodeJSON, entity: AssetRef) -> None:
    """Apply ``entity.stage`` to a built subtree, in place.

    A no-op when the entity declares none, which is every document written
    before an#108 — and the reason this is hash-free: an unplaced entity's
    node is the node the old code produced, byte for byte, because neither
    branch runs.

    `at` REPLACES the computed layout rather than offsetting it. Offsetting
    would make a placed character's x depend on how many other characters are
    in the shot, so adding a third character would move the two that were
    explicitly placed — placement that moves is not placement.
    """
    stage = entity.stage
    if stage is None:
        return
    if stage.at is not None:
        node.transform.x, node.transform.y = float(stage.at[0]), float(stage.at[1])
    if stage.scale != 1.0:
        node.transform.scale_x *= float(stage.scale)
        node.transform.scale_y *= float(stage.scale)


def _build_prop_subtree(
    entity: AssetRef,
    props_store: Mapping,
    *,
    textures: dict[str, AssetJSON] | None = None,
    resolutions: list[AssetResolutionJSON] | None = None,
    style_pack: "StylePack | None" = None,
    reached: set[str] | None = None,
    raster: set[str] | None = None,
) -> NodeJSON:
    """Build the subtree for one prop, through the SAME rig builder.

    The only differences from a character are the store, the `props/` art
    prefix, and the descriptor model — which is why an#108 made the first two
    arguments rather than writing a second builder.

    There is deliberately **no placeholder fallback**. A character whose art
    cannot be resolved draws the built-in humanoid, because a scene that still
    renders is more useful than one that raises. That reasoning inverts here:
    the placeholder IS a humanoid, so an unresolvable lamp would render as a
    *person* (the an#33 failure mode, arriving through the fallback meant to
    prevent it). A prop that cannot be resolved raises instead, naming the
    store and the ref.
    """
    if resolutions is None:
        resolutions = []
    meta: dict[str, Any] = {}
    if entity.ref in props_store:
        try:
            value = props_store[entity.ref]
            if isinstance(value, dict):
                meta = value
        except KeyError:
            meta = {}
    if meta.get("kind") == PATH_DOCUMENT_KIND.name:
        return _build_path_subtree(
            entity,
            meta,
            resolutions=resolutions,
            style_pack=style_pack,
            reached=reached,
        )
    if meta.get("kind") != PROP_DOCUMENT_KIND.name:
        raise CutoutCompileError(
            f"prop {entity.id!r} refers to {entity.ref!r} in the "
            f"{entity.store!r} store, which is not a PropDescriptor or a "
            "PathDescriptor"
            + (
                " (the store has no such entry)"
                if not meta
                else f" (kind={meta.get('kind')!r})"
            )
            + ". A prop has no placeholder rig on purpose: the built-in "
            "placeholder is a HUMANOID, so falling back would draw a person "
            "where the prop should be. Create it with a `prop.json` whose "
            f"`kind` is {PROP_DOCUMENT_KIND.name!r}, or remove the entity."
        )
    resolutions.append(
        AssetResolutionJSON(
            id=entity.id,
            kind="prop",
            store=entity.store,
            ref=entity.ref,
            resolved="descriptor",
        )
    )
    note_raster_rig(entity, meta, style_pack, raster)
    already = len(resolutions)
    try:
        node = build_rig_subtree(
            entity,
            meta,
            textures=textures if textures is not None else {},
            probe=part_probe(props_store, art_prefix=PROP_ART_PREFIX),
            resolutions=resolutions,
            art_prefix=PROP_ART_PREFIX,
            descriptor_model=PropDescriptor,
            document_kind=PROP_DOCUMENT_KIND,
            digest=raster_digest(props_store, art_prefix=PROP_ART_PREFIX),
            skip_slots=(),  # a prop has no face to suppress
        )
    except RigError as e:
        raise CutoutCompileError(f"prop {entity.id!r}: {e}") from e
    if not _draws_anything(node) and not any(r.fallback for r in resolutions[already:]):
        # Nothing on disk is MISSING — the document simply names no art (no
        # skin, or slots with no attachment) — so `_record_missing_parts` has
        # nothing to say, and the prop used to vanish with `strict_assets`
        # silent (an#211). It is a hole in the picture like any other.
        slots = sorted(s.get("name", "?") for s in meta.get("slots") or []) or ["body"]
        resolutions.append(
            AssetResolutionJSON(
                id=entity.id,
                kind="prop",
                store=entity.store,
                ref=entity.ref,
                resolved="empty",
                fallback=True,
                detail=(
                    f"prop {entity.ref!r} draws NOTHING: none of its slot(s) "
                    f"{slots} resolves to an attachment in its `skins` (no skin, "
                    "or a slot whose `attachment` names none the skin has). "
                    'Add a skin, e.g. {"default": {"slots": '
                    '{"body": {"body": {"path": "parts/body.png"}}}}}'
                ),
            )
        )
    return node


def _draws_anything(node: NodeJSON) -> bool:
    """Whether any node in the subtree carries a visual."""
    return node.visual is not None or any(_draws_anything(c) for c in node.children)


def _build_path_subtree(
    entity: AssetRef,
    document: Mapping[str, Any],
    *,
    resolutions: list[AssetResolutionJSON],
    style_pack: "StylePack | None" = None,
    reached: set[str] | None = None,
) -> NodeJSON:
    """One node whose visual is a stroked path (an#160).

    The entity's ``overrides`` are merged over the stored document and the
    result validated strictly (:func:`an.stage.paths.resolve_path` — the same call
    `an validate` makes). Cubic Béziers are flattened HERE, so the runtime
    draws one geometry kind; what it draws from the result is specified by
    :func:`an.stage.path_geometry.path_geometry`.

    The node is the entity itself, so ``route:trim_end`` and ``route:x``
    address the same thing an author thinks of as "the arrow".

    Colour (an#161): a pack's per-entity ``stroke`` override always wins; its
    ``stroke`` ROLE replaces only the document's DEFAULT colour — a document
    that names its own ``color`` is art, and the compiler warns that the pack
    left it alone rather than recolouring it or staying quiet.
    """
    try:
        desc = resolve_path(document, entity.overrides)
    except ValueError as err:  # pydantic.ValidationError is a ValueError
        raise CutoutCompileError(
            f"path {entity.id!r} ({entity.store!r}/{entity.ref!r}, with its "
            f"overrides) is not a valid PathDescriptor: {err}"
        ) from err
    resolutions.append(
        AssetResolutionJSON(
            id=entity.id,
            kind="prop",
            store=entity.store,
            ref=entity.ref,
            resolved="path",
        )
    )
    points, _ = drawn_polyline(desc, entity.id)
    drawings = (
        [
            drawn_polyline(desc, entity.id, variant=k)[0]
            for k in range(1, desc.boil_drawings)
        ]
        if desc.boils
        else None
    )
    colour = _path_colour(desc, entity, style_pack, reached)
    return NodeJSON(
        name=entity.id,
        visual=VisualJSON(
            kind="path",
            color=colour,
            path=PathJSON(
                points=points,
                stroke_width=desc.width,
                color=colour,
                cap=desc.cap,
                join=desc.join,
                trim_start=desc.trim_start,
                trim_end=desc.trim_end,
                head_length=desc.head_length_px if desc.arrowhead else 0.0,
                head_width=desc.head_width_px if desc.arrowhead else 0.0,
                dash=desc.dash or 0.0,
                gap=desc.gap_px,
                dash_offset=desc.dash_offset,
                tail_head_length=desc.head_length_px if desc.tail_arrowhead else 0.0,
                tail_head_width=desc.head_width_px if desc.tail_arrowhead else 0.0,
                closed=desc.closed,
                fill=desc.fill,
                fill_alpha=desc.fill_alpha,
                width_profile=desc.width_profile,
                drawings=drawings,
            ),
        ),
    )


def _build_text_block(
    entity: AssetRef,
    document: Mapping[str, Any],
    props_store: Mapping,
    *,
    textures: dict[str, AssetJSON],
    resolutions: list[AssetResolutionJSON],
    fonts: dict[str, str],
    width: int,
    height: int,
    renderer: str,
) -> tuple[NodeJSON, str]:
    """A text block (an#155): its node, and the layer it belongs to.

    Every refusal of the typesetting path — a font that is not a file, a
    glyph the face lacks, an override the schema does not know, a ``halo``
    the shot's ``renderer`` cannot draw (an#701) — becomes a
    :class:`CutoutCompileError` naming the entity; nothing falls back.
    """
    try:
        node, desc, lay = build_text_subtree(
            entity,
            document,
            width=width,
            height=height,
            base_dir=font_base_dir(props_store, entity.ref),
            textures=textures,
            resolutions=resolutions,
        )
    except ValueError as err:  # TextFontError, TextLayoutError, ValidationError
        raise CutoutCompileError(
            f"text {entity.id!r} ({entity.store!r}/{entity.ref!r}, with its "
            f"overrides) cannot be set: {err}"
        ) from err
    problem = text_entity_problem(entity, desc)
    if problem is not None:
        raise CutoutCompileError(problem)
    problem = halo_engine_problem(lay.units, renderer)
    if problem is not None:
        raise CutoutCompileError(f"text {entity.id!r}: {problem}")
    if entity.id in fonts:
        raise CutoutCompileError(
            f"two text blocks in shot share the id {entity.id!r}; a unit path "
            f"({entity.id}/word_0) must name one node"
        )
    _apply_stage_placement(node, entity)
    fonts[entity.id] = lay.font.label()
    return node, desc.layer


def _check_text_unit_targets(
    shot: Shot, fonts: Mapping[str, str], vocab: "_SwapVocabulary"
) -> None:
    """An authored target inside a text block must name a unit it built.

    Transform targets are otherwise runtime-checked; a text block's units are
    DERIVED (``word_3`` exists only if the block has four words, and a block
    of ``unit="glyph"`` has no ``word_*`` at all), so the mistake is easy and
    is refused here, before a browser launches, naming what does exist.
    """
    if not fonts:
        return
    for action in shot.actions:
        for flat in flatten(action):
            target = getattr(flat.action, "target", None)
            if not target or "/" not in target:
                continue
            root = target.split("/", 1)[0]
            if root in fonts and target not in vocab.paths:
                built = sorted(p for p in vocab.paths if p.startswith(root + "/"))
                raise CutoutCompileError(
                    f"action targets {target!r}, which text block {root!r} does "
                    f"not build. Its units are: {built}"
                )


def _path_colour(
    desc: PathDescriptor,
    entity: AssetRef,
    style_pack: "StylePack | None",
    reached: set[str] | None,
) -> str:
    """The colour a path is drawn in under ``style_pack`` (an#161).

    A lookup with a default, like every other role: no pack, or a pack that
    does not mention ``stroke``, returns the document's own colour untouched.
    """
    if style_pack is None:
        return desc.color
    per_entity = style_pack.entities.get(entity.id, {}).get("stroke")
    role = style_pack.roles.get("stroke")
    if per_entity is not None:
        chosen = per_entity
    elif role is not None and "color" not in desc.model_fields_set:
        chosen = role
    else:
        if role is not None:
            warnings.warn(
                f"style pack {style_pack.name!r} sets a `stroke` role but path "
                f"{entity.id!r} names its own `color` ({desc.color}), which is "
                "art rather than a default and is left alone. Drop the "
                "document's `color` to let the pack decide, or set "
                f"`entities.{entity.id}.stroke` in the pack to override it.",
                CutoutCompileWarning,
                stacklevel=3,
            )
        return desc.color
    if reached is not None:
        reached.add(entity.id)
    return chosen


# -----------------------------------------------------------------------------
# Action → animations + timeline tracks
# -----------------------------------------------------------------------------


class ActionLowering(Protocol):
    """How a genre's action kind becomes clips in the stage compiler (an#225).

    Registered as :attr:`an.genres.ActionKind.lowering`. The stage knows no
    kind by name beyond its own (``tween``, ``set``); a genre's kind supplies:

    - ``extent_resolver(vocab, *, products)``: ``action -> seconds`` for a leaf
      that names no duration (or ``None``);
    - ``expand(flat_list, *, vocab, fps, step_hz, default_easing, resolutions,
      products)``: the flat list with this kind's leaves replaced by what they
      stand for.

    ``products`` is the shot's :attr:`CompileState.products` (an#348): what a
    genre's earlier compile pass left for later work, by key (a style's
    policy, which decides a walk's gait and so its length). Read it; the
    lowering has no other view of the compile state.

    And, per kind:
    - ``view_of(entity_swaps, vocab, *, duration)``: ``flat -> view name | None``
      (or ``None``), for kinds whose clips depend on the view in force;
    - ``clip(action, *, anim_id, vocab, fps, view)``: the animation clip of one
      leaf that survived ``expand``.
    """

    def extent_resolver(
        self, vocab: Any, *, products: Mapping[str, Any]
    ) -> Callable[[Any], float] | None: ...

    def expand(self, flat_list: list, **kw: Any) -> list: ...

    def view_of(
        self, entity_swaps: Any, vocab: Any, *, duration: float
    ) -> Callable[[Any], str | None] | None: ...

    def clip(self, action: Any, **kw: Any) -> AnimationClipJSON: ...


def _lowerings() -> tuple[ActionLowering, ...]:
    """The lowerings genres registered, in action-kind name order."""
    found = (action_kind(n) for n in sorted(action_kind_names()))
    return tuple(k.lowering for k in found if k is not None and k.lowering is not None)


def _play_extent(
    vocab: Any, products: Mapping[str, Any]
) -> Callable[[Any], float] | None:
    """What a duration-less ``play`` advances a ``sequence`` by (its natural
    length, read through the entity's descriptor): the first registered
    lowering's resolver. The one rule the actions pass, the solve pass and the
    checks reading a compiled document share (an#794)."""
    return next(
        (
            r
            for r in (
                low.extent_resolver(vocab, products=products) for low in _lowerings()
            )
            if r
        ),
        None,
    )


def play_extent_of(
    doc: Any,
    shot: Shot,
    mall: Mapping[str, Any] | None = None,
    *,
    products: Mapping[str, Any] | None = None,
) -> Callable[[Any], float] | None:
    """The play-extent resolver ``doc`` (``shot`` compiled) was compiled with,
    rebuilt from its node tree: what a check reading ``doc`` passes to
    :func:`an.ir.compose.flatten` (or :func:`an.stage.solve.declarations`) so a
    ``join``/``unjoin`` after a natural-length ``play`` in a ``sequence`` is
    timed where the compile timed it (an#794). ``None`` when no genre resolves
    one (every ``play`` then advances a sequence by zero, as in the compile).

    ``products`` are the compile passes' products the lowering reads (a style's
    policy, which can change a walk's gait and so its length); a check that
    does not have them gets the lowering's default, as a compile without them.

    >>> from types import SimpleNamespace as NS
    >>> extent = play_extent_of(NS(scene=NodeJSON(name="root")), Shot(id="s"))
    >>> extent is None or callable(extent)  # None unless a genre resolves plays
    True
    """
    vocab = _swap_vocabulary(doc.scene, shot, mall or {})
    return _play_extent(vocab, products if products is not None else {})


def _lowering_of(action: Any) -> ActionLowering | None:
    """The lowering of ``action``'s kind that produces a clip for it, or ``None``."""
    kind = action_kind(getattr(action, "kind", ""))
    return (
        kind.lowering
        if kind is not None and getattr(kind.lowering, "clip", None)
        else None
    )


def _compile_actions(
    actions: list[Action],
    shot_duration: float,
    *,
    vocab: _SwapVocabulary | None = None,
    resolutions: list[AssetResolutionJSON] | None = None,
    fps: int = 30,
    step_hz: float | None = None,
    default_easing: Any = None,
    entity_swaps: list["_EntitySwap"] | None = None,
    products: Mapping[str, Any] | None = None,
) -> tuple[dict[str, AnimationClipJSON], list[TrackJSON]]:
    """Flatten authoring actions and convert to animation clips.

    A ``set`` of a swap set on the ENTITY ITSELF fans out to every slot the
    set projects onto (:func:`_fan_out_entity_swaps`, an#197); each such swap
    is appended to ``entity_swaps`` when given, for the pose layer.
    ``products`` (the compile passes' products, an#348) reach every genre
    lowering's ``extent_resolver`` and ``expand``.

    A ``play`` of a MOTION PRESET is replaced by the tweens and settling sets
    it stands for before anything else looks (the ``play`` lowering's ``expand``,
    an#166), so from here on it is ordinary authored motion — stepped under
    ``step_hz`` like any tween, which is what the ``an.motion`` macro spelling
    of the same preset has always been.

    Tweens and plays compile per action. **Set actions compile per
    (target, property) group into step channels that HOLD from each set until
    the next action on that target/property** — the next set joins the same
    channel as a keyframe; a tween ends the hold at its start; with nothing
    following, the hold runs to the shot end (an#87) — the viseme-clip shape.

    Precedence at an instant where both apply is fixed by TRACK ORDER, which
    the evaluators read later-wins: every hold clip is placed BEFORE the
    track's per-action clips, so **an active tween governs** — at the shared
    handoff instant the tween's first frame shows (an end-inclusive hold
    listed after the tween used to mask it, measured), and a set authored
    inside a running tween's window takes effect when that window ends, not
    mid-tween. The previous
    per-set 0.001s placement window had two defects: a set at a
    non-frame-aligned time (``at=3.02`` @30fps, window [3.02, 3.021] between
    samples) silently never fired, and when one did fire its persistence was
    an accident of stateful forward rendering, false under backward scrubbing.

    ``vocab`` (when compiling a real shot) enables the swap checks: an
    authored action on a non-transform property must name a declared asset
    set and key of its target — see :func:`_check_swap_action`.
    """
    animations: dict[str, AnimationClipJSON] = {}
    placed_by_track: dict[str, list[PlacedClipJSON]] = {}

    flat_list: list[FlatAction] = []
    # A duration-less play advances a `sequence` by its NATURAL length, read
    # through the entity's descriptor: the resolver `an validate` uses too.
    lowerings = _lowerings()
    products = products if products is not None else {}
    extent = _play_extent(vocab, products)
    for action in actions:
        flat_list.extend(flatten(action, play_extent=extent))
    # BEFORE the swap dispatch: `tint` is not in the transform vocabulary, so a
    # leaf still spelling it would be read as an asset-set name (an#62). And
    # before the timeline pass below, so a from-less tint tween starts from
    # the tint in force per channel (an#212).
    flat_list = _expand_tint_actions(flat_list)
    # What a genre's own kinds stand for (a `play` of a motion preset becomes
    # tweens; an `expression` leaf, the face solver's input, becomes nothing).
    for low in lowerings:
        flat_list = low.expand(
            flat_list,
            vocab=vocab,
            fps=fps,
            step_hz=step_hz,
            default_easing=default_easing,
            resolutions=resolutions,
            products=products,
        )
    # The core's own timeline rule (an#365): a tween with no `from` starts from
    # the value its node shows at its start. A genre's lowering above may have
    # resolved its own already; what is left is resolved here, so the stage
    # alone (no genre registered) compiles the same document.
    flat_list = _resolve_from_less_tweens(
        flat_list,
        vocab=vocab,
        fps=fps,
        step_hz=step_hz,
        default_easing=default_easing,
    )
    # AFTER the tint expansion, like the swap dispatch: a `tint` set on a
    # character root is a colour, not a whole-character swap (an#197 review).
    flat_list = _fan_out_entity_swaps(
        flat_list, vocab=vocab, resolutions=resolutions, record=entity_swaps
    )
    swap_props = _swap_property_names(flat_list)
    # The view each entity is in over the shot, for a character with per-view
    # face sets (an#220): a descriptor `play` (a blink) in a profile swaps the
    # profile's eyelids. Read off the fan-out's record, so it sees every turn.
    view_of = None
    if vocab is not None and entity_swaps is not None:
        for low in lowerings:
            view_of = (
                low.view_of(entity_swaps, vocab, duration=shot_duration) or view_of
            )

    if vocab is not None:
        for flat in flat_list:
            _check_trim_target(flat, vocab=vocab)
    if vocab is not None:
        flat_list = [
            flat
            for flat in flat_list
            if _check_swap_action(flat, vocab=vocab, resolutions=resolutions)
        ]

    set_groups: dict[tuple[str, str], list[FlatAction]] = {}
    tween_starts: dict[tuple[str, str], list[float]] = {}
    hold_by_track: dict[str, list[PlacedClipJSON]] = {}
    ordinal = 0
    for flat in flat_list:
        if isinstance(flat.action, SetAction):
            key = (flat.action.target, flat.action.property)
            set_groups.setdefault(key, []).append(flat)
            continue
        if isinstance(flat.action, TweenAction):
            key = (flat.action.target, flat.action.property)
            tween_starts.setdefault(key, []).append(flat.start)
        anim_id, track_root, placed = _compile_one(flat, ordinal=ordinal)
        ordinal += 1
        if anim_id is not None and anim_id not in animations:
            animations[anim_id] = _build_anim_for(
                flat,
                anim_id,
                swap_properties=swap_props,
                vocab=vocab,
                fps=fps,
                step_hz=step_hz,
                default_easing=default_easing,
                view_of=view_of,
            )
        if (
            flat.action.kind == "play"
            and flat.action.duration is None
            and anim_id is not None
            and animations[anim_id].loop_mode == "loop"
        ):
            # A LOOP with no window to fill is a loop that never loops: the
            # placement defaulted to the animation's natural duration, so
            # `play("gale", "idle_breath")` stopped after one cycle — issue
            # #7's title, one layer up (an#7 review). "Keep going" means to
            # the shot end; both evaluators divide the window by `speed`, so
            # the window is stretched by it to land there.
            placed = placed.model_copy(
                update={
                    "duration": max(0.001, (shot_duration - flat.start) * placed.speed)
                }
            )
        placed_by_track.setdefault(track_root, []).append(placed)

    for (target, prop), group in set_groups.items():
        group.sort(key=lambda f: f.start)
        boundaries = sorted(tween_starts.get((target, prop), []))
        # A set holds until the NEXT ACTION on the same (target, property):
        # the next set joins the same channel as a keyframe, but a tween ends
        # the hold at its start so the tween governs from there and its end
        # value persists after it (the runtime's stateful hold, unchanged).
        # Holding to the shot end regardless would let a `set` placed AFTER
        # the tween clips in the track mask the tween for the whole shot —
        # measured, and the most common authoring shape ("set the start
        # pose, then animate") was a no-op tween (an#87 review).
        for run in _set_runs(group, boundaries):
            first = run[0].start
            end = next((b for b in boundaries if b >= first), shot_duration)
            anim_id = f"__set__{ordinal}"
            ordinal += 1
            kfs = []
            for flat in run:
                value = flat.action.value
                _check_keyframe_value(
                    value,
                    target=target,
                    prop=prop,
                    space_of=vocab.space_of if vocab is not None else None,
                )
                if flat.start > shot_duration:
                    warnings.warn(
                        f"set on {target!r}:{prop!r} at t={flat.start} is past "
                        f"the shot's end ({shot_duration}s) and can never show.",
                        CutoutCompileWarning,
                        stacklevel=3,
                    )
                kfs.append(
                    KeyframeJSON(time=flat.start - first, value=value, easing="step")
                )
            duration = max(0.001, end - first)
            animations[anim_id] = AnimationClipJSON(
                name=anim_id,
                duration=duration,
                channels=[ChannelJSON(target=target, property=prop, keyframes=kfs)],
            )
            hold_by_track.setdefault(_track_root_of(target), []).append(
                PlacedClipJSON(
                    animation_id=anim_id, start_time=first, duration=duration
                )
            )
    # Holds FIRST in every track — see the docstring: later-wins evaluation
    # must let an active tween override a hold at the shared instant.
    for root, holds in hold_by_track.items():
        placed_by_track[root] = holds + placed_by_track.get(root, [])

    # Re-pass: every referenced animation must actually exist. Since an#7
    # every `play` mints its own resolved clip, so this can only fire on a
    # placement built by hand; it once fabricated an empty clip instead,
    # which is how `play` came to look wired up while animating nothing.
    for placed_list in placed_by_track.values():
        for p in placed_list:
            if p.animation_id not in animations:
                raise CutoutCompileError(
                    f"placement references animation {p.animation_id!r}, which "
                    "no clip defines."
                )

    tracks = [
        TrackJSON(target_root=root, clips=clips)
        for root, clips in placed_by_track.items()
    ]
    return animations, tracks


def _set_runs(
    sets: list[FlatAction], tween_starts: list[float]
) -> list[list[FlatAction]]:
    """``sets`` (sorted by start) cut into runs that each compile to ONE hold
    clip: a set joins the run before it unless a tween on the same (target,
    property) starts in between — see :func:`_compile_actions`. Shared with
    :func:`_value_at`, so a from-less tween reads the holds the runtime plays."""
    runs: list[list[FlatAction]] = []
    for flat in sets:
        if runs and not any(runs[-1][0].start <= b <= flat.start for b in tween_starts):
            runs[-1].append(flat)
        else:
            runs.append([flat])
    return runs


@dataclass(frozen=True)
class _EntitySwap:
    """A swap set applied to a whole character at one instant (an#197)."""

    entity_id: str
    set_name: str
    time: float
    key: str


def _fan_out_entity_swaps(
    flat_list: list[FlatAction],
    *,
    vocab: _SwapVocabulary | None,
    resolutions: list[AssetResolutionJSON] | None = None,
    record: list[_EntitySwap] | None = None,
) -> list[FlatAction]:
    """A ``set`` of a swap set on the ENTITY ITSELF becomes the same ``set`` on
    every slot the set projects onto — one key turns a whole character (an#197).

    ``{kind: set, target: maya, property: view, value: side}`` swaps the head
    AND the torso to their ``side`` art; each fanned-out swap is then checked
    like any authored one (:func:`_check_swap_action`). The swap is recorded in
    ``record`` so :func:`_swap_pose_layer` can pose the slots the key lists in
    the descriptor's ``swap_poses``. Set-name-agnostic: ``view`` is a
    convention, and a ``hands`` set fans out to both hands the same way.

    Only an entity whose kind declares the set (a character's descriptor, a
    text block's ``texts``), and only when the entity node does not carry the
    set itself; a tween of a swap on the entity is left to the
    ordinary check, which names the nodes that carry the set.
    """
    if vocab is None:
        return flat_list
    out: list[FlatAction] = []
    for flat in flat_list:
        action = flat.action
        prop = getattr(action, "property", None)
        if (
            not isinstance(action, SetAction)
            or "/" in action.target
            or prop in _PROPERTY_REST_VALUES
            or prop in TRANSFORM_PROPERTIES
            or prop == TINT_PROPERTY
            or action.target not in vocab.declared
            or prop in vocab.node_sets.get(action.target, {})
        ):
            out.append(flat)
            continue
        entity_id = action.target
        declared = vocab.declared.get(entity_id, {})
        if prop not in declared:
            raise CutoutCompileError(
                f"action sets {entity_id!r}:{prop!r}, but {entity_id!r}'s "
                f"descriptor declares no asset set named {prop!r} (it has: "
                f"{sorted(declared)}). A property that is not a transform must "
                "name a declared swap set"
                + (
                    " — a character made before an#197 has no views: "
                    "`an character add-views` draws them."
                    if prop == "view"
                    else "."
                )
            )
        if not isinstance(action.value, str) or action.value not in declared[prop]:
            raise CutoutCompileError(
                f"action sets {entity_id!r}:{prop!r} to {action.value!r}, which is "
                f"not a declared key of that set (it has: {sorted(declared[prop])})."
            )
        capable = vocab.swap_capable_paths(entity_id, prop)
        if not capable:
            _record_used_swap_fallback(
                resolutions,
                entity_id,
                entity_id,
                prop,
                detail=(
                    f"the {prop!r} set is declared but none of its art resolved "
                    f"on any node of {entity_id!r}, so the swap to "
                    f"{action.value!r} shows no art (only its pose, if any)"
                ),
            )
        for path in capable:
            out.append(
                FlatAction(
                    start=flat.start,
                    end=flat.end,
                    action=action.model_copy(update={"target": path}),
                )
            )
        # The pose layer reads the descriptor's `swap_poses`; an entity that
        # declares sets without one (a text block, an#341) poses nothing.
        if record is not None and entity_id in vocab.descriptors:
            record.append(_EntitySwap(entity_id, prop, float(flat.start), action.value))
    return out


#: ``(node path, property) -> [(time, value)]``: a step function, first key at 0.
_StepCurve = list[tuple[float, float]]


def _compile_one(
    flat: FlatAction, *, ordinal: int
) -> tuple[str | None, str, PlacedClipJSON]:
    """Convert one non-set FlatAction into (animation_id, track_root, placed).

    Set actions never reach here — they compile per (target, property) group
    in :func:`_compile_actions` (an#87).
    """
    action = flat.action
    if isinstance(action, TweenAction):
        anim_id = f"__tween__{ordinal}"
        placed = PlacedClipJSON(
            animation_id=anim_id,
            start_time=flat.start,
            duration=action.duration,
        )
        return anim_id, _track_root_of(action.target), placed
    if action.kind == "play":
        # Per-INSTANCE clip (an#7): two plays of one descriptor animation
        # must not share a clip, or the second's loop/speed silently wins
        # for both. `duration=None` keeps the animation's natural duration
        # (the runtime reads a null placement duration as the clip's own).
        anim_id = f"__play__{ordinal}"
        placed = PlacedClipJSON(
            animation_id=anim_id,
            start_time=flat.start,
            duration=action.duration,
            speed=action.speed,
        )
        return anim_id, _track_root_of(action.target), placed
    # A kind some genre registered that this renderer has no clip for: said
    # by name rather than as a bare TypeError (the IR is open, ADR 0001
    # decision 2, so "a kind the cutout compiler does not draw" is a real,
    # reachable case, not a programming error).
    raise CutoutCompileError(
        f"the cutout renderer cannot draw a {getattr(action, 'kind', None)!r} "
        f"action ({type(action).__name__}) on {getattr(action, 'target', '?')!r}: "
        "it compiles set, tween and the cut-out genre's play and expression"
    )


def _check_keyframe_value(
    value: Any,
    *,
    target: str,
    prop: str,
    space_of: Callable[[str], Any] | None = None,
) -> Any:
    """Refuse keyframe values the two evaluators would disagree on.

    ``bool`` is the trap: Python's ``isinstance(True, int)`` would lerp it while
    JS's ``typeof true === 'boolean'`` snaps it — a channel whose value
    interpolates in the spec and snaps in the browser. ``None`` is the other:
    the Python spec would carry it into the pose while the runtime drops null
    values (``runtime.js`` ``evaluateTimeline``), so the two sides render
    different pictures. Neither has a meaning worth keeping: a discrete state
    is a string key, a numeric one is an ``int``/``float``.
    """
    if value is None or isinstance(value, bool):
        raise CutoutCompileError(
            f"keyframe on {target!r}:{prop!r} has value {value!r}; keyframe "
            "values must be numbers (int/float) or string keys — bool and None "
            "evaluate differently in the Python spec and the JS runtime, so "
            "the compiler refuses them rather than pick a side silently."
        )
    # The value must fit the field kind the stage node DECLARES for `prop`
    # (an#239 item 2, the precondition of the declared-kinds default): a
    # string on `x` used to compile, the runtime snapped it, and the declared
    # evaluator now refuses it — so the compiler says so first, by name.
    # The space comes from the target's entity kind (`space_of`, the policy
    # `an validate` uses); without a shot's vocabulary, the stage node's.
    from an.timing.spaces import get_space

    space = space_of(target) if space_of is not None else get_space(STAGE_NODE_SPACE)
    kind = space.kind_of(prop)
    problem = kind.check(value)
    if problem:
        raise CutoutCompileError(
            f"keyframe on {target!r}:{prop!r}: {problem}. `{prop}` is a "
            f"{kind.name} field of a stage node (the {space.name!r} property "
            "space), so a value of another kind cannot be keyed on it."
        )
    return value


def _refuse_unregistered_entity_kinds(shot: Shot) -> None:
    """An entity whose ``kind`` nothing registered is REFUSED, naming the genre
    that provides it — never skipped (review-244 S2). ``AssetRef.kind`` is a
    ``str`` since ADR 0001 decision 2, so the entity dispatch below would
    otherwise draw a typo'd ``kind: enviroment`` as nothing, and the render
    would succeed without its backdrop."""
    from an.genres import providers_of
    from an.genres.registry import (
        UnregisteredKindError,
        entity_kind,
        entity_kind_names,
    )

    for entity in shot.entities:
        if entity_kind(entity.kind) is None:
            error = UnregisteredKindError(
                "entity kind",
                entity.kind,
                known=entity_kind_names(),
                providers=providers_of(entity.kind, registry="entity kinds"),
                where=f"shot {shot.id!r}: entity {entity.id!r}",
            )
            raise CutoutCompileError(str(error)) from error


#: The property space every compiled node lives in (:mod:`an.timing.spaces`).
STAGE_NODE_SPACE: str = "stage.node"


def parse_tint(value: object, *, where: str) -> tuple[float, float, float]:
    """A `#rrggbb` string to three multipliers in 0..1.

    Per-channel in **sRGB** — on the 8-bit values as written — not linear-light.
    `tint` is a multiply the GPU applies in the space the author read the hex
    out of, and a fade between two hex values that did not pass through the
    values between them would surprise whoever wrote them (an#62).
    """
    if not isinstance(value, str) or not _HEX_COLOUR.fullmatch(value):
        raise CutoutCompileError(
            f"{where}: `tint` takes a `#rrggbb` colour string, got {value!r}. "
            f"Hex strings are the house colour representation — the same reason "
            f"`an.styles.StylePack` gives — so there is one spelling of a colour "
            f"in a compiled document rather than two that can disagree."
        )
    raw = value.lstrip("#")
    return tuple(int(raw[i : i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]


def _expand_tint_actions(flat_list: list[FlatAction]) -> list[FlatAction]:
    """Rewrite each authored `tint` leaf into three numeric component leaves.

    Done HERE, on the flat list, so everything downstream — the swap-set
    dispatch, the step resampler, the channel builder — sees only numbers and
    needs to know nothing about colour. A `tint` leaf that reached
    `_swap_property_names` would be classified as an asset-set name, because
    that is what "not in the transform vocabulary" means.
    """
    out: list[FlatAction] = []
    for flat in flat_list:
        action = flat.action
        if getattr(action, "property", None) != TINT_PROPERTY:
            out.append(flat)
            continue
        where = f"{type(action).__name__.lower()} on {action.target!r}"
        if isinstance(action, SetAction):
            triples = {"value": parse_tint(action.value, where=where)}
        else:
            triples = {
                field: parse_tint(getattr(action, field), where=where)
                for field in ("from_value", "to_value")
                if getattr(action, field, None) is not None
            }
        for index, component in enumerate(TINT_COMPONENTS):
            replacement = action.model_copy(
                update={
                    "property": component,
                    **{field: v[index] for field, v in triples.items()},
                }
            )
            out.append(dataclasses.replace(flat, action=replacement))
    return out


def _swap_property_names(flat_list: list[FlatAction]) -> frozenset[str]:
    """Property names in ``flat_list`` that are swap sets, not transforms.

    A property outside the transform vocabulary names an asset set (an#87).
    Derived from the actions rather than the descriptors so the STEP-EASING
    rule below applies even when compiling without a mall.
    """
    out = set()
    for flat in flat_list:
        prop = getattr(flat.action, "property", None)
        if prop and prop not in _PROPERTY_REST_VALUES:
            out.add(prop)
    return frozenset(out)


def _build_anim_for(
    flat: FlatAction,
    anim_id: str,
    *,
    swap_properties: frozenset[str] = frozenset(),
    vocab: _SwapVocabulary | None = None,
    fps: int = 30,
    step_hz: float | None = None,
    default_easing: Any = None,
    view_of: Callable[[FlatAction], str | None] | None = None,
) -> AnimationClipJSON:
    action = flat.action
    lowering = _lowering_of(action)
    if lowering is not None:
        return lowering.clip(
            action,
            anim_id=anim_id,
            vocab=vocab,
            fps=fps,
            view=view_of(flat) if view_of is not None else None,
        )
    if isinstance(action, TweenAction):
        from_value = action.from_value
        if from_value is None and vocab is not None:
            from_value = vocab.path_trims.get(action.target, {}).get(action.property)
        if from_value is None:
            from_value = _rest_value_for(action.property, action.target)
        space_of = vocab.space_of if vocab is not None else None
        _check_keyframe_value(
            from_value, target=action.target, prop=action.property, space_of=space_of
        )
        _check_keyframe_value(
            action.to_value,
            target=action.target,
            prop=action.property,
            space_of=space_of,
        )
        easing = _easing_to_json(action.resolved_easing(default_easing))
        # Only an easing the author actually WROTE earns a warning:
        # TweenAction's default is 'ease_in_out', so a swap tween with no
        # easing given would otherwise be told it "asked for" one.
        authored_non_step = (
            action.property in swap_properties
            and "easing" in action.model_fields_set
            and easing != "step"
        )
        if action.property in swap_properties:
            easing = "step"
        if authored_non_step:
            # Swap channels are stepped by FORMAT, not by taste — Spine's
            # attachment keyframes carry {time, name} and no curve field at
            # all. The evaluator already refuses to ease a non-numeric value
            # (the snap is time-based, an#86), so forcing step here changes
            # no pixel; what it changes is honesty — the serialized scene
            # says what will happen. Warn so the author learns the rule
            # rather than wondering where their easing went.
            warnings.warn(
                f"tween on {action.target!r}:{action.property!r} asked for "
                f"easing {action.easing!r}, but {action.property!r} is a swap "
                "set and swap channels are always step-interpolated (a "
                "discrete key cannot be eased). Compiling with easing='step'.",
                CutoutCompileWarning,
                stacklevel=2,
            )
        keyframes = [
            KeyframeJSON(time=0.0, value=from_value, easing=easing),
            KeyframeJSON(time=action.duration, value=action.to_value),
        ]
        # The CONTRACT is this guard: swap properties are never stepped here
        # (they are stepped by format). `_stepped_keyframes`' own non-numeric
        # early return is the defence behind it, so the two are redundant by
        # design — drop this one and the swap test still passes (an#89 review).
        if step_hz is not None and action.property not in swap_properties:
            keyframes = _stepped_keyframes(
                keyframes, start=flat.start, duration=action.duration, step_hz=step_hz
            )
        return AnimationClipJSON(
            name=anim_id,
            duration=action.duration,
            channels=[
                ChannelJSON(
                    target=action.target,
                    property=action.property,
                    keyframes=keyframes,
                )
            ],
        )
    raise TypeError(f"unsupported anim build for {type(action).__name__}")


def _stepped_keyframes(
    keyframes: list[KeyframeJSON], *, start: float, duration: float, step_hz: float
) -> list[KeyframeJSON]:
    """Resample a numeric tween's curve onto the step grid, step-eased.

    The curve is evaluated through the Python spec (`channel.evaluate`) — the
    same evaluator the parity tests hold against the runtime — so a stepped
    tween shows exactly the values the smooth one would at each grid time,
    then holds. Non-numeric (swap) values are left alone: they are stepped by
    format already, and easing never applied to them.
    """
    from an.timing.channel import Channel, Keyframe, evaluate

    if not all(isinstance(k.value, (int, float)) for k in keyframes):
        return keyframes
    channel = Channel(
        "_",
        "_",
        [
            Keyframe(
                k.time,
                k.value,
                tuple(k.easing) if isinstance(k.easing, list) else k.easing,
            )
            for k in keyframes
        ],
    )
    return [
        KeyframeJSON(time=t, value=float(evaluate(channel, t)), easing="step")
        for t in step_times(start, duration, step_hz)
    ]


def _check_default_easing(spec: Any) -> None:
    """Refuse a scene default easing the evaluators would refuse — at compile,
    because a render never runs ``an validate``, and a typo here would
    otherwise surface as a runtime throw on the first tween of every shot."""
    try:
        apply_easing(spec, 0.5)
    except (ValueError, TypeError) as e:
        raise CutoutCompileError(f"meta.default_easing {spec!r}: {e}") from e


#: How close to edge-on a plane may be authored (radians short of ±π/2): at
#: ±π/2 the runtime draws nothing, and a value past it is almost always
#: DEGREES typed where radians were meant (an#314 review).
PLANE_EDGE_ON_MARGIN: float = 1e-3


def _check_planes(state: "CompileState") -> None:
    """Plane properties (an#314): refuse a value that would draw nothing, and
    warn about native blends a tilted node cannot composite.

    ``rotation_x`` outside ``(-π/2, π/2)`` (edge-on or facing away) and a
    ``perspective`` at or below 0 make the runtime draw the node as NOTHING,
    with no error — so they are refused here, naming the value. A visual with
    a native blend (``add``/``multiply``: a StylePack glow) under a tilted node
    is drawn into the plane's own texture, where there is no scene to blend
    with, so the runtime does not draw it on a plane.
    """
    limit = math.pi / 2 - PLANE_EDGE_ON_MARGIN
    planes: set[str] = set()
    for clip in state.animations.values():
        for ch in clip.channels:
            if ch.property not in PLANE_REST_VALUES:
                continue
            planes.add(ch.target)
            for kf in ch.keyframes:
                v = kf.value
                if not isinstance(v, (int, float)):
                    continue
                if ch.property == "rotation_x" and not -limit <= v <= limit:
                    raise CutoutCompileError(
                        f"shot {state.shot.id!r}: {ch.target}:rotation_x = {v!r} tilts "
                        "the plane edge-on or past it, so it would draw nothing. "
                        "rotation_x is in RADIANS, within (-π/2, π/2) "
                        f"(55° is {math.radians(55):.3f})."
                    )
                if ch.property == "perspective" and not v > 0:
                    raise CutoutCompileError(
                        f"shot {state.shot.id!r}: {ch.target}:perspective = {v!r}; the "
                        "eye's distance from the plane, in frame heights, must be "
                        "positive (1.0 is the rest)."
                    )
    if not planes:
        return
    blended: list[str] = []
    for child in [*(state.scene_root.children if state.scene_root else ()),
                  *state.overlay_children]:  # fmt: skip
        for here, n, ancestors in stage_tree.lineage(child):
            inside = here in planes or any(a in planes for a in ancestors)
            if inside and n.visual is not None and n.visual.blend:
                blended.append(here)
    if blended:
        warnings.warn(
            f"shot {state.shot.id!r}: {sorted(blended)} draw with a blend mode "
            "(add/multiply: a glow) on a tilted node; a plane is drawn into its "
            "own texture, where there is nothing to blend with, so these are not "
            "drawn (an#314). Switch the treatment off for that entity "
            "(`entity_surfaces: {<id>: {glow: false}}`) to silence this.",
            CutoutCompileWarning,
            stacklevel=4,
        )


def _check_keyframe_easings(
    animations: dict[str, AnimationClipJSON], *, shot_id: str
) -> None:
    """Refuse any keyframe easing the stage runtime cannot draw (an#233 review,
    S1): what compiles is what ``runtime.js`` can evaluate, instead of a throw
    in the browser."""
    for anim_id, anim in animations.items():
        for ch in anim.channels:
            for k in ch.keyframes:
                try:
                    apply_easing(k.easing, 0.5)
                except (ValueError, TypeError) as e:
                    raise CutoutCompileError(
                        f"shot {shot_id!r}: {ch.target}:{ch.property} keyframe at "
                        f"t={k.time} in {anim_id!r}: {e}"
                    ) from e


def _resolve_from_less_tweens(
    flat_list: list[FlatAction],
    *,
    vocab: _SwapVocabulary | None,
    fps: int,
    step_hz: float | None,
    default_easing: Any,
) -> list[FlatAction]:
    """Give every tween with no ``from`` on a runtime-applied property the
    value its (target, property) shows at the tween's start (an#212, an#365):
    the BUILT value (a ``stage`` placement, a bone's rest, a laid-out ``x``, a
    path's own trim; :func:`_built_value`), overridden by the ``set``s and
    tweens before it as the runtime evaluates them (:func:`_value_at`).

    Leaves are resolved in time order (authoring order at one instant), each
    seeing the ones before it resolved; the output keeps authoring order,
    which is what the tracks' later-wins reads. A tween a genre's lowering
    already resolved has a ``from`` and is left alone, so with the cut-out
    genre registered the document does not change; without it, it no longer
    snaps to the property's identity at the tween's first frame.

    Without a vocabulary (no built scene) nothing is resolved: the identity
    rule of :func:`_rest_value_for` applies, as before.
    """
    if vocab is None or not any(
        isinstance(f.action, TweenAction)
        and f.action.from_value is None
        and f.action.property in _PROPERTY_REST_VALUES
        for f in flat_list
    ):
        return flat_list
    from an.stage.timeline import write_group

    history: dict[tuple[str, str], list[tuple[tuple[int, int], FlatAction]]] = {}
    resolved: dict[int, FlatAction] = {}
    for i in sorted(range(len(flat_list)), key=lambda k: (flat_list[k].start, k)):
        flat = flat_list[i]
        action = flat.action
        if (
            isinstance(action, TweenAction)
            and action.from_value is None
            and action.property in _PROPERTY_REST_VALUES
        ):
            key = (action.target, write_group(action.property))
            base = _built_value(action.target, action.property, vocab=vocab)
            start_value = _value_at(
                history.get(key, []),
                action.property,
                flat.start,
                base,
                vocab=vocab,
                fps=fps,
                step_hz=step_hz,
                default_easing=default_easing,
            )
            flat = dataclasses.replace(
                flat, action=action.model_copy(update={"from_value": start_value})
            )
        resolved[i] = flat
        if isinstance(flat.action, (SetAction, TweenAction)):
            key = (flat.action.target, write_group(flat.action.property))
            history.setdefault(key, []).append(((i, 0), flat))
    return [resolved[i] for i in range(len(flat_list))]


def _built_value(target: str, prop: str, *, vocab: _SwapVocabulary | None) -> float:
    """What ``target``'s ``prop`` shows before anything animates it: its BUILT
    transform (a ``stage`` placement, a laid-out ``x``), a path's own trim, or
    the property's identity (:data:`_PROPERTY_REST_VALUES`)."""
    if vocab is not None:
        trim = vocab.path_trims.get(target, {}).get(prop)
        if trim is not None:
            return float(trim)
        transform = vocab.node_transforms.get(target)
        field_name = "rotation" if prop == "rotation_rad" else prop
        if transform is not None and field_name in TransformJSON.model_fields:
            return float(getattr(transform, field_name))
    return _rest_value_for(prop, target)


def _value_at(
    entries: list[tuple[tuple[int, int], FlatAction]],
    prop: str,
    t: float,
    base: float,
    *,
    vocab: _SwapVocabulary | None,
    fps: int,
    step_hz: float | None,
    default_easing: Any,
) -> float:
    """The value one (target, property) shows at ``t``, from the ``set``s and
    tweens in ``entries`` that start at or before it — compiled the way
    :func:`_compile_actions` compiles them (sets as step holds cut by
    :func:`_set_runs`, placed first; tweens after, in authoring order) and
    evaluated by the executable spec of the runtime,
    :func:`~an.stage.timeline.evaluate_timeline`, so the answer is
    the runtime's by construction: an active tween governs, otherwise the
    latest write holds. ``base`` when nothing has written it yet (an#212).

    ``entries`` are one node's writes of ``prop``'s write group (``rotation``
    and ``rotation_rad`` are one). Only the writes that can still show at ``t``
    are compiled — the latest set and whatever did not end before it or before
    the latest-ending finished tween — so a long chain on one property costs
    one short evaluation per tween, not the whole history each time.
    """
    from an.stage.timeline import (
        PlacedClip,
        Timeline,
        Track,
        clip_from_json,
        evaluate_timeline,
        write_group,
    )

    earlier = [(k, f) for k, f in entries if f.start <= t + 1e-12]
    if not earlier:
        return base
    # Prune what cannot show at t: before the latest set (it holds from there,
    # or is cut by a tween that is itself kept), and any tween that ended
    # before the latest-ending one that has ended (a held end loses to a later
    # end). Ties are kept, so later-wins still decides between them.
    last_set = max(
        (f.start for _, f in earlier if isinstance(f.action, SetAction)),
        default=-math.inf,
    )
    ended = max(
        (f.end for _, f in earlier if isinstance(f.action, TweenAction) and f.end < t),
        default=-math.inf,
    )
    cutoff = max(last_set, ended)
    earlier = [
        (k, f)
        for k, f in earlier
        if (f.start >= last_set if isinstance(f.action, SetAction) else f.end >= cutoff)
    ]
    tweens = [
        f
        for _, f in sorted(earlier, key=lambda e: e[0])
        if isinstance(f.action, TweenAction)
    ]
    sets = sorted(
        (f for _, f in earlier if isinstance(f.action, SetAction)),
        key=lambda f: f.start,
    )
    boundaries = sorted(f.start for f in tweens)
    placed: list[PlacedClip] = []
    target = prop = ""
    for run in _set_runs(sets, boundaries):
        first = run[0].start
        end = next((b for b in boundaries if b >= first), t + 1.0)
        target, prop = run[0].action.target, run[0].action.property
        anim = AnimationClipJSON(
            name="_hold",
            duration=max(0.001, end - first),
            channels=[
                ChannelJSON(
                    target=target,
                    property=prop,
                    keyframes=[
                        KeyframeJSON(
                            time=f.start - first, value=f.action.value, easing="step"
                        )
                        for f in run
                    ],
                )
            ],
        )
        placed.append(PlacedClip(clip_from_json(anim), start_time=first))
    for f in tweens:
        target, prop = f.action.target, f.action.property
        anim = _build_anim_for(
            f,
            "_tween",
            vocab=vocab,
            fps=fps,
            step_hz=step_hz,
            default_easing=default_easing,
        )
        placed.append(PlacedClip(clip_from_json(anim), start_time=f.start))
    pose = evaluate_timeline(Timeline(t + 1.0, [Track("", placed)]), t)
    group = write_group(prop)
    # One key of the group survives the evaluation — the most recently written.
    shown = [v for (n, p), v in pose.items() if n == target and write_group(p) == group]
    value = pose.get((target, prop), shown[-1] if shown else None)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return base  # a value the compiler refuses later, where it says why
    return float(value)


def _value_hint(prop: str) -> str:
    """For a refused ``value``: the only place the core lowers one (an#342)."""
    if prop != "value":
        return ""
    return (
        " `value` is a counter text block's number: give the text document a "
        "`counter` (with `unit: block`) and target the block."
    )


def _check_swap_action(
    flat: FlatAction,
    *,
    vocab: _SwapVocabulary,
    resolutions: list[AssetResolutionJSON] | None,
) -> bool:
    """Validate one authored action's swap references; decide if it compiles.

    Returns True to keep the action, False to drop it (with a fallback record
    — the usage-aware escalation of an#87: a key the author USES whose art is
    missing is a wrong picture wearing a right one's clothes, so it joins the
    an#33/#76 machinery and turns fatal under ``strict_assets``; an inventory
    gap nobody references stays a non-fatal 'incomplete').

    Raises for the mistakes that are never a stand-in: an undeclared set, an
    undeclared key, a target that cannot carry the set. Transform properties
    pass through untouched — their targets stay runtime-checked, as before.
    """
    action = flat.action
    prop = getattr(action, "property", None)
    if prop is None or prop in _PROPERTY_REST_VALUES:
        return True
    if not isinstance(action, (SetAction, TweenAction)):
        return True
    target = action.target
    entity_id = _track_root_of(target)
    values = (
        [action.value]
        if isinstance(action, SetAction)
        else [v for v in (action.from_value, action.to_value) if v is not None]
    )

    declared_sets = vocab.declared.get(entity_id)
    if declared_sets is None:
        # No descriptor: what the BUILT nodes declare is the vocabulary — the
        # procedural rig's drawn mouth carries its `viseme` set on its visual,
        # exactly as an SVG rig's projections do. Exact key match, like every
        # other set: a lowercase code used to be silently drawn as rest.
        declared_sets = {}
        for path, sets in vocab.node_sets.items():
            if path.split("/", 1)[0] == entity_id:
                for set_name, key_map in sets.items():
                    declared_sets.setdefault(set_name, frozenset())
                    declared_sets[set_name] = declared_sets[set_name] | frozenset(
                        key_map
                    )
        if not declared_sets and prop == BOIL_SET and _is_path_entity(entity_id, vocab):
            raise CutoutCompileError(
                f"action targets {target!r}:{prop!r}: `{BOIL_SET}` is a boiling path's "
                "own channel, compiled from its `boil_hz` (an#443), not one an action "
                "sets. Set `boil_hz` on the path (`overrides: {boil_hz: 0}` keeps one "
                "shot's line still)."
            )
        if not declared_sets:
            raise CutoutCompileError(
                f"action targets {target!r}:{prop!r}, which is not a transform "
                f"property, and {entity_id!r} declares no asset sets (no "
                "descriptor, and no built node carries a set). Transform "
                f"properties are: {sorted(TRANSFORM_PROPERTIES)}." + _value_hint(prop)
            )

    if prop not in declared_sets:
        raise CutoutCompileError(
            f"action targets {target!r}:{prop!r}, but {entity_id!r}'s "
            f"descriptor declares no asset set named {prop!r} (it has: "
            f"{sorted(declared_sets)}). A property that is not a transform "
            "must name a declared swap set." + _value_hint(prop)
        )
    for v in values:
        if not isinstance(v, str) or v not in declared_sets[prop]:
            raise CutoutCompileError(
                f"action sets {target!r}:{prop!r} to {v!r}, which is not a "
                f"declared key of that set (it has: "
                f"{sorted(declared_sets[prop])})."
            )
    if target not in vocab.paths:
        raise CutoutCompileError(
            f"action targets {target!r}, which is not a node in the built "
            f"scene. Known paths: {sorted(vocab.paths)}"
        )

    node_map = vocab.node_sets.get(target, {}).get(prop)
    if node_map is None:
        capable = vocab.swap_capable_paths(entity_id, prop)
        if capable:
            raise CutoutCompileError(
                f"action targets {target!r}:{prop!r}, but the {prop!r} set "
                f"resolves on {capable}, not on that node. Target one of "
                "those paths."
            )
        _record_used_swap_fallback(
            resolutions,
            entity_id,
            target,
            prop,
            detail=(
                f"the {prop!r} set is declared but none of its art resolved, "
                f"so the authored swap on {target!r} cannot be shown; the "
                "channel was dropped"
            ),
        )
        return False
    missing = [str(v) for v in values if str(v) not in node_map]
    if missing:
        _record_used_swap_fallback(
            resolutions,
            entity_id,
            target,
            prop,
            detail=(
                f"the authored swap uses key(s) {missing} of the {prop!r} "
                f"set, whose art did not resolve on {target!r} (resolved "
                f"keys: {sorted(node_map)}); the channel was dropped"
            ),
        )
        return False
    return True


def _check_trim_target(flat: FlatAction, *, vocab: _SwapVocabulary) -> None:
    """``trim_start``/``trim_end`` only on a path node (an#160).

    They are in the numeric vocabulary so that they tween like ``alpha`` —
    which also means the swap checks wave them through, so without this a
    ``trim_end`` on a character would compile and then throw in the browser.
    """
    action = flat.action
    prop = getattr(action, "property", None)
    if prop not in TRIM_PROPERTIES:
        return
    target = action.target
    if target in vocab.path_nodes and prop not in vocab.path_trims.get(target, {}):
        if not vocab.path_trims.get(target):
            raise CutoutCompileError(
                f"action targets {target!r}:{prop!r}, but the path {target!r} has "
                "no stroke (`width: 0`, a fill with no border), and trim and "
                "dashes draw only on a stroke; fade a region with `alpha`."
            )
        raise CutoutCompileError(
            f"action targets {target!r}:'dash_offset', but the path {target!r} "
            "has no dash pattern, so an offset would draw nothing. Give the "
            "path document a `dash` length (and optionally a `gap`)."
        )
    if target not in vocab.path_nodes:
        raise CutoutCompileError(
            f"action targets {target!r}:{prop!r}, but {prop!r} is a stroked "
            f"path's trim and {target!r} is not a path node. Path nodes in "
            f"this shot: {sorted(vocab.path_nodes) or 'none'} — a path is a "
            "prop whose document kind is 'PathDescriptor'."
        )


def _record_used_swap_fallback(
    resolutions: list[AssetResolutionJSON] | None,
    entity_id: str,
    target: str,
    prop: str,
    *,
    detail: str,
) -> None:
    """A USED swap key with missing art joins the fallback bucket (an#87).

    fallback=True is the load-bearing bit: `_raise_or_warn_on_asset_fallbacks`
    only surfaces fallback entries, so this is what makes the drop audible by
    default and fatal under ``strict_assets`` — where an unreferenced
    inventory gap stays a mute 'incomplete' record, deliberately.
    """
    if resolutions is None:
        return
    resolutions.append(
        AssetResolutionJSON(
            id=entity_id,
            kind="swap",
            store="characters",
            ref=f"{target}:{prop}",
            resolved="dropped",
            fallback=True,
            detail=detail,
        )
    )


def _easing_to_json(spec: Any) -> Any:
    if spec is None:
        return None
    if isinstance(spec, str):
        return spec
    if isinstance(spec, (list, tuple)):
        return list(spec)
    return None


def _track_root_of(target: str) -> str:
    """The first segment of a target path is the track root (the entity name)."""
    return target.split("/", 1)[0] if target else ""


# -----------------------------------------------------------------------------
# Phase 4: dialogue → viseme channels on the speaker's mouth node
# -----------------------------------------------------------------------------


# -----------------------------------------------------------------------------
# Blinks: compiled per eye (an#88) — emitted by the face solver below
# -----------------------------------------------------------------------------


# -----------------------------------------------------------------------------
# The face solver (an#98): one channel per (node, property), summed at compile time
# -----------------------------------------------------------------------------


# -----------------------------------------------------------------------------
# Phase 7: camera moves wired to root-container scale animation
# -----------------------------------------------------------------------------


# How much each named camera move zooms (final scale relative to start).
#: Which `root` property each `CameraKey` field drives, and the value the key
#: carries when the camera is doing nothing. A channel is emitted ONLY for a
#: property whose keys are not all at rest, which is what keeps `push_in`
#: byte-identical to the document it produced before an#109 — and what makes
#: `pan_left` emit pivots and no scales.
_CAMERA_CHANNELS: tuple[tuple[str, str, float], ...] = (
    ("x", "pivot_x", 0.0),
    ("y", "pivot_y", 0.0),
    ("zoom", "scale_x", 1.0),
    ("zoom", "scale_y", 1.0),
    ("rotation", "rotation", 0.0),
)


def camera_keys(shot: Shot, *, width: int, height: int) -> list[CameraKey]:
    """:func:`an.ir.camera.camera_keys`, with its refusal typed for this adapter.

    The resolver itself lives in the IR layer so `an.ir.validate` can call the
    SAME function — one table, not two reconciled by a test. This wrapper only
    re-raises `CameraError` as a `CutoutCompileError`, which is the compiler's
    own boundary contract: every failure out of `compile_shot` is one type.
    """
    try:
        return _camera_keys(shot, width=width, height=height)
    except CameraError as e:
        raise CutoutCompileError(str(e)) from e


def _add_camera_shake_clips(
    shot: Shot,
    animations: dict[str, AnimationClipJSON],
    tracks: list[TrackJSON],
    *,
    width: int,
    height: int,
) -> None:
    """Emit the shot's camera shakes (an#429) as `root:x`/`root:y` channels.

    The root sits at the canvas centre and the camera is its pivot and scale,
    so its POSITION is free: a shake written there moves the composed frame in
    screen pixels and adds to any pan or zoom without sampling it. The values
    are the centre plus each offset of :func:`camera_shake_offsets` (the one
    resolver validate also calls), held at the centre outside the shakes, so
    the frame is exactly at rest before and after. No shake, no channel: a
    shot without one compiles byte-identically.
    """
    offsets = camera_shake_offsets(shot, width=width, height=height)
    if not offsets:
        return
    duration = max(0.001, float(shot.duration))
    authored = {
        (channel.target, channel.property)
        for animation in animations.values()
        for channel in animation.channels
    }
    for axis, centre, index in (("x", width / 2, 1), ("y", height / 2, 2)):
        if ("root", axis) in authored:
            raise CutoutCompileError(
                f"shot {shot.id!r}: the camera shake drives `root:{axis}` and an "
                "action also targets it. The shake is appended last and the "
                "evaluators are later-wins, so the authored channel would be "
                "discarded silently. Move the action to a child node."
            )
        points = [(0.0, 0.0), *[(o[0], o[index]) for o in offsets], (duration, 0.0)]
        keyframes: list[KeyframeJSON] = []
        for t, v in points:
            if keyframes and float(t) <= keyframes[-1].time:
                continue  # a shake at 0 or ending at the shot's end
            keyframes.append(
                KeyframeJSON(time=float(t), value=centre + v, easing="linear")
            )
        anim_id = f"__camera__{shot.id}_shake_{axis}"
        animations[anim_id] = AnimationClipJSON(
            name=anim_id,
            duration=duration,
            channels=[ChannelJSON(target="root", property=axis, keyframes=keyframes)],
        )
        tracks.append(
            TrackJSON(
                target_root="__camera__",
                clips=[
                    PlacedClipJSON(
                        animation_id=anim_id, start_time=0.0, duration=duration
                    )
                ],
            )
        )


def _add_camera_clips(
    shot: Shot,
    animations: dict[str, AnimationClipJSON],
    tracks: list[TrackJSON],
    *,
    width: int,
    height: int,
    keys: list[CameraKey] | None = None,
) -> None:
    """Emit the shot's camera as channels on the synthetic scene root.

    ``keys``: the camera resolved by an earlier pass (a follow, an#445);
    default, :func:`camera_keys` of the shot.

    The root container sits at canvas centre; PixiJS composes
    ``world = position + M·(local − pivot)``, so `root.pivot` IS a 2D camera
    and `root.scale` is its zoom. Both were already applied by the runtime and
    already in ``RUNTIME_APPLIED_PROPERTIES`` before an#109 — which is why a
    translating camera is a COMPILER change with zero runtime change, and is
    therefore checked on every PR rather than only on a labelled one.

    Only properties that actually vary get a channel. That is what keeps the
    five zoom moves byte-identical to the documents they produced before this
    existed, and it is asserted rather than assumed.
    """
    if keys is None:
        keys = camera_keys(shot, width=width, height=height)
    if len(keys) < 2:
        return  # `hold`, an empty list, or a single pose: nothing to animate
    duration = max(0.001, float(shot.duration))
    # What the author already targeted on `root`. Camera clips are appended
    # LAST and the evaluators are later-wins, so a collision does not error —
    # it silently discards the author's channel. Measured before an#109:
    # `set root scale_x 3.0` together with `camera.move: push_in` evaluated to
    # 1.25 at the shot's end, the authored 3.0 gone, no warning anywhere.
    authored = {
        (channel.target, channel.property)
        for animation in animations.values()
        for channel in animation.channels
    }
    for field, prop, rest in _CAMERA_CHANNELS:
        values = [float(getattr(k, field)) for k in keys]
        if all(v == rest for v in values):
            continue
        if ("root", prop) in authored:
            raise CutoutCompileError(
                f"shot {shot.id!r}: the camera drives `root:{prop}` and an "
                f"action also targets it. Camera clips are appended last and "
                "the evaluators are later-wins, so the authored channel would "
                "be discarded silently — which is why this raises instead. "
                "Move the action to a child node, or express the camera with "
                "`camera.keys` so both live in one place.\n\n"
                "A deliberate divergence from the face solver, which resolves "
                "the same class of collision by warning and letting the author "
                "win: a camera is not a face, and a silently-ignored pan is "
                "worse than a refused compile. Additive folding is the "
                "eventual answer and is not this wave."
            )
        anim_id = f"__camera__{shot.id}_{prop}"
        animations[anim_id] = AnimationClipJSON(
            name=anim_id,
            duration=duration,
            channels=[
                ChannelJSON(
                    target="root",
                    property=prop,
                    keyframes=[
                        KeyframeJSON(time=float(k.at), value=v, easing=k.easing)
                        for k, v in zip(keys, values)
                    ],
                )
            ],
        )
        tracks.append(
            TrackJSON(
                target_root="__camera__",
                clips=[
                    PlacedClipJSON(
                        animation_id=anim_id, start_time=0.0, duration=duration
                    )
                ],
            )
        )
