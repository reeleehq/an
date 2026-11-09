"""Core types, constants, and re-exports for an.

This module is the *type vocabulary* shared across the package: schema versions,
default render parameters, easing presets, type aliases for paths and time. Heavy
data classes (the Pydantic IR models, the Renderer/Verifier protocols) live in
their own subpackages and are re-exported from `an` itself.

Keep this module small and dependency-light. Everything here should import in a
fraction of a second so the CLI is snappy.
"""

from __future__ import annotations

from typing import Any, Literal, Mapping, TypeAlias, get_args

# -- Versioning ---------------------------------------------------------------

#: Current Scene IR schema version. Bump on additive changes; on breaking
#: changes, also bump COMPATIBLE_VERSION and add a migration in `ir.migrate`.
#: 0.2.0 renamed `Shot.style` -> `Shot.renderer` and `Meta.default_style` ->
#: `Meta.default_renderer`, and retired `AssetRef(kind="style")` (an#106).
#: 0.3.0 removed `Camera.position` / `.target` / `.focal_length`, which
#: described a 3D camera this package never had, and gave `Camera` a `keys`
#: list so it can translate (an#109).
SCHEMA_VERSION: str = "0.3.0"

#: Minimum Scene IR version this code can still read without migration.
COMPATIBLE_VERSION: str = "0.3.0"


# -- Render defaults ----------------------------------------------------------

DEFAULT_FPS: int = 30
DEFAULT_RESOLUTION: tuple[int, int] = (1920, 1080)
DEFAULT_DURATION: float = 5.0  # seconds, used when a shot omits one

#: Render at this many times the declared resolution, then resolve back with an
#: exact block mean. **1 is off, and off is free**: the un-supersampled path
#: keeps Chromium's own PNG bytes and pays nothing.
#:
#: Here rather than in `an.adapters.cutout.supersample`, where the rest of the
#: mechanism lives, because `an/adapters/_base.py` needs it for
#: `RenderContext`'s default and importing the cutout package from there is a
#: real cycle (`_base` -> `cutout` -> `render` -> `_base`), not a hypothetical
#: one. `an/base.py` imports nothing from `an`.
#:
#: The default stays 1 deliberately. Supersampling ships OPT-IN with its A/B
#: committed (an#58, discussion #52), per the standing rule that a default
#: chosen by taste ships opt-in and the flip is its own one-line change.
DEFAULT_SUPERSAMPLE: int = 1


# -- Delivery -----------------------------------------------------------------

#: Put the mp4's `moov` atom in front of `mdat`, so a player can start before
#: the file has finished downloading.
#:
#: Here, and not beside one of the ffmpeg calls, because **three separate
#: commands build the one file a user receives** -- the frame mux
#: (`_ffmpeg_mux`), the audio mux (`_ffmpeg_add_audio`) and the concat
#: (`_ffmpeg_concat`) -- and each of the last two re-lays the container with
#: `-c copy`, which writes `moov` LAST. The flag was on the first of those
#: alone, which reads as done and delivers nothing: it applied only to
#: `silent.mp4`, a per-shot intermediate that is never handed to anyone.
#: Measured on a local example render (these mp4s are gitignored build
#: products; `git ls-files` tracks exactly one, and it is moov-last too):
#: `.an/render_work/shot_s1/silent.mp4` is `ftyp moov free mdat`, while the
#: per-shot mp4, `artifacts/shots/*.mp4` and `output/main.mp4` are all
#: `ftyp free mdat moov`. Single-shot and multi-shot alike; an#57's
#: "single-shot ones keep it" is wrong, because the `shutil.copy` branch
#: copies a file that already lost it.
#:
#: Deliberately NOT part of `DETERMINISTIC_X264_ARGS`. That tuple is an
#: `ENCODE_ENV_PATHS` comparability key (an/bench/compare.py:98), and this flag
#: moves no number the panel reads: with `-c copy` it is a container rewrite,
#: not a re-encode. Verified on ffmpeg 8.1 -- elementary-stream sha256
#: identical, video/audio packet totals identical, file size identical,
#: decoded YUV sha256 identical, wall time unchanged.
MP4_FASTSTART_ARGS: tuple[str, ...] = ("-movflags", "+faststart")

#: The RGB->YUV conversion `an` performs, stated EXPLICITLY rather than left to
#: the encoder flags to imply.
#:
#: an#34 pinned `-colorspace bt709` and measured that it does not merely *tag*
#: the file: it sets the matrix of the auto-inserted conversion, so the encoded
#: planes themselves change. That measurement was made on ffmpeg 8/9 and **is
#: not a universal ffmpeg fact** (an#148). Measured on the product's own
#: `_ffmpeg_mux` with flat known-colour frames, decoded as raw `yuv420p` (planes
#: verbatim, no conversion on read), against the analytic limited-range values:
#:
#: | build | pure red decodes to Y | BT.601 says | BT.709 says |
#: |---|---|---|---|
#: | ffmpeg 9.0.1 | 63 | 81.5 | 62.6 |
#: | ffmpeg 6.1.6 | 81 | 81.5 | 62.6 |
#:
#: Over five colours and all three planes, the worst disagreement is 0.44 from
#: BT.709 and 28.45 from BT.601 on ffmpeg 9 -- and 0.48 from BT.601 against
#: 27.63 from BT.709 on ffmpeg 6.1.6, which is the CI runner's apt build. Both
#: files are *tagged* `color_space=bt709 color_primaries=bt709
#: color_transfer=bt709 color_range=tv`. So on 6.1 an#34's re-baseline was
#: metadata only: `an` shipped BT.601 planes wearing a BT.709 label, and a
#: conforming player undoes a conversion that was never applied.
#:
#: This filter removes the build-dependence by naming the conversion instead of
#: inferring it. It is BYTE-IDENTICAL to today's output on ffmpeg 9.0.1
#: (measured: same mp4 sha256 on real corpus frames), so it re-baselines nothing
#: where the flags already worked, and it moves ffmpeg 6.1.6's output onto the
#: same conversion (its residual against an analytic BT.709 reference drops from
#: luma mean 0.788 to 0.205 -- ffmpeg 9's own number to three decimals).
#:
#: **The committed ledger rows were captured on ffmpeg 8.1, which is not on this
#: machine, so the byte-identity above was not re-measured there.** That those
#: rows are equally unaffected rests on an#34's own measurement — that on 8.x
#: `-colorspace bt709` already set the auto-inserted conversion, so this filter
#: names what that build was doing anyway. It is a sound inference from a
#: recorded measurement, not a second observation; treat it as such if an 8.x
#: build ever contradicts a row.
#:
#: Here, and not beside one of the ffmpeg calls, for the same reason
#: `MP4_FASTSTART_ARGS` is: **three commands must agree on it**, and they are in
#: two packages. The delivered mux (`_ffmpeg_mux`), the bench's lossless
#: reference leg and the bench's PNG decode leg all perform this conversion, and
#: the lossless leg's entire contract is "these ARE the planes libx264
#: received". Pin one and not the others and every encode-side metric silently
#: measures a colour-space disagreement instead of encoder damage -- the failure
#: `an/bench/imageio.py`'s module docstring records CI catching once already.
BT709_SCALE_FILTER: str = "scale=out_range=tv:out_color_matrix=bt709"


# -- Easing -------------------------------------------------------------------

#: Named easing presets. Renderers should accept these and the cubic-Bézier
#: 4-tuple form `[cx1, cy1, cx2, cy2]`. They are `an`'s LEGACY family
#: (:mod:`an.timing.easing`): ``ease`` and ``ease_in_out`` are the quadratic
#: ease-in-out, not CSS ``ease``; the CSS curves are the hyphenated names
#: (``ease-in-out``, ``cubic-bezier(...)``) of the ``css`` family.
EASING_PRESETS: tuple[str, ...] = (
    "linear",
    "ease",
    "ease_in",
    "ease_out",
    "ease_in_out",
    "step",
)


# -- Animatable transform vocabulary -----------------------------------------

#: The property names the cutout runtime animates NUMERICALLY. Any other
#: property on a set/tween names a swap SET declared by the target entity's
#: descriptor (an#87). This is the SSOT the three consumers share so the IR
#: validator, the character validator and the compiler cannot drift: the
#: compiler derives its rest-value table from ``TransformJSON`` and a test
#: asserts that derivation equals this set. Lives here because ``an.base`` is
#: the one module all three layers may import.
#: The colour multiply as an AUTHOR spells it. Not in
#: :data:`TRANSFORM_PROPERTIES` because nothing downstream of the compiler ever
#: sees it — `_expand_tint_actions` rewrites each leaf into the three numeric
#: components before the swap-set dispatch, which would otherwise read it as an
#: asset-set name (an#62).
COLOUR_PROPERTY: str = "tint"

TRANSFORM_PROPERTIES: frozenset[str] = frozenset(
    {
        "x",
        "y",
        "rotation",
        "rotation_rad",
        "scale_x",
        "scale_y",
        "skew_x",
        "skew_y",
        "pivot_x",
        "pivot_y",
        # an#62. Three numeric channels rather than one colour value, because
        # `channel.evaluate` lerps numbers and SNAPS everything else, and it has
        # a `runtime.js` twin held in step by a parity test. Authors write
        # `tint: "#rrggbb"` and the compiler expands it into these.
        "tint_r",
        "tint_g",
        "tint_b",
        "alpha",
        # an#160. A stroked path's visible span, as fractions of arc length —
        # numeric node properties like `alpha`, applied only to a node whose
        # visual is a path (the compiler refuses them anywhere else).
        "trim_start",
        "trim_end",
        # an#161: the dash pattern's phase — path-only like the trims.
        "dash_offset",
        # an#314: the node's PLANE, tilted away from the camera. A node any
        # channel targets with one of these is drawn on a projected plane by
        # the runtime; `pivot_y` then slides its content along that plane.
        "rotation_x",
        "perspective",
        "plane_fade_start",
        "plane_fade_end",
    }
)

#: The plane properties inside :data:`TRANSFORM_PROPERTIES` (an#314): a node
#: targeted with any of them is drawn on a plane tilted away from the camera
#: (``rotation_x``, radians, positive = the top recedes; ``perspective``, the
#: eye's distance in frame heights; ``plane_fade_start``/``plane_fade_end``,
#: the far fade, scene px up the plane from the hinge, off while the end is
#: ``<= 0``). See `runtime.js` "Planes" and `an.stage.timeline.Transform2D`.
#: Their rest values — the untilted plane, the eye one frame height away, no
#: far fade — the one table the compiler's rest table, the Python projection
#: (`an.stage.timeline`) and `runtime.js`'s ``PLANE_PROPERTIES`` (pinned by a
#: test) agree on.
PLANE_REST_VALUES: dict[str, float] = {
    "rotation_x": 0.0,
    "perspective": 1.0,
    "plane_fade_start": 0.0,
    "plane_fade_end": 0.0,
}
PLANE_PROPERTIES: frozenset[str] = frozenset(PLANE_REST_VALUES)

#: The path-only properties inside :data:`TRANSFORM_PROPERTIES` (an#160; the
#: name predates `dash_offset`, an#161): trim and the dash phase. A node that
#: draws no path refuses all of them.
TRIM_PROPERTIES: frozenset[str] = frozenset({"trim_start", "trim_end", "dash_offset"})

#: The key the world's lowering records the parallax factors derived from an
#: environment member's ``depths`` under, in the entity's ``overrides``
#: (``{plane name: factor}``, an#503): the compiler reads them where it reads a
#: plane's own ``depth``, so a plane at a world depth compiles exactly as one
#: with that factor written by hand.
PLANE_FACTORS_OVERRIDE: str = "plane_factors"
#: The core's marker on a slot entity a travel's lowering made (an#516): the
#: id of the stream it draws (``an.ir.world``).
STREAM_OVERRIDE: str = "stream"
#: The core's record, on each entity a world paints by depth, of its paint key
#: from each time on (``[[time, key]]``, a key sorting farther first, an#634):
#: set when a stream slot is reused, so a slot drawing a farther instance can
#: drop behind nearer ones; the stage compiler orders each run of keyed
#: siblings by them with ``z_index`` keys.
PAINT_KEYS_OVERRIDE: str = "paint_keys"
#: The side of its host a rider's paint key puts it on: a rider's key is its
#: host's plus ``[side, n]`` (an#648), in front with ``1``, just behind with
#: ``-1`` (an#678: an attachment the built order put behind its host).
#: :func:`paint_key_rank` relies on the side being ``±1`` and FIRST in the
#: suffix: it compares against the ``0`` it appends to every key.
RIDER_IN_FRONT: int = 1
RIDER_BEHIND: int = -1
#: The core's mark on an attached world member the compiler draws right
#: beside its host, wherever the host is drawn (an#692): ``{"host": id,
#: "side": RIDER_BEHIND | RIDER_IN_FRONT}``, the side the built order gave
#: it. The host may be drawn away from its built place (placed ``after`` an
#: entity or a plane); several riders on one side keep their built order. An
#: entity that names its own ``stage.after`` keeps it instead.
BESIDE_HOST_OVERRIDE: str = "beside_host"
#: Items in a world entity's own paint key (layer, depth, tiebreak), and in
#: the suffix a rider adds to its host's (side, n).
BASE_PAINT_KEY_LEN: int = 3
RIDER_SUFFIX_LEN: int = 2
#: The core's mark on an entity the world leans with its frame's acceleration
#: (an#504): its ``rotation`` channel is that lean, which the hold layer takes
#: out of the angle an item it carries comes to rest at (an#659).
SWAY_OVERRIDE: str = "leans"
#: The core's record, on each positioned member of a world that declares a
#: ``ground`` (an#519), of the floor under it as the camera projects it:
#: ``{"at": [x, y], "along": [dx, dy], "scale": s}`` (the floor point under
#: its placement point, the floor line's unit direction, and the stage px per
#: world unit there), or ``{"keys": [[t, x, y, dx, dy, s, lateral], ...]}``
#: for a member the camera sees move (``lateral``: where that floor point is
#: along the floor, in world units in the frame the member stands in, from
#: where it stood as the shot opens: what skate is measured from). Read by
#: :func:`an.ir.world.world_ground_at`; the ``support`` and ``skate`` checks
#: and the hold layer's floor read it, only on a shot lowered from a world
#: (:func:`an.ir.world.world_ground_mark`). Never an authoring field: the
#: lowering replaces or drops one an author wrote on a framed shot (a
#: ``ground`` warning), and the compiler refuses it on any other.
GROUND_OVERRIDE: str = "ground"
#: At or under this alpha an entity is not seen (a stream slot between its
#: passes, a fade's end): it cannot jump or swap sides at a cut (an#516), nor
#: overlap or be drawn through anything at an instant (an#632), nor be held
#: to its supports or skate at one (an#519).
UNSEEN_ALPHA: float = 1e-3
#: An entity's ask for a shadow under it (an#519, catalogue D2): ``contact``
#: (an ellipse where it meets its support) or ``none``; read by the stage's
#: ``contact_shadows`` pass (:data:`an.stage.shadow.SHADOW_KEY`). Bookkeeping for
#: the stage, not a field of the entity's asset, so a path or a text block may say it.
SHADOW_OVERRIDE: str = "shadow"

#: Keys the CORE records in an entity's ``overrides``: what attaches it, the
#: stream slot it is, what holds it and at what angle, the world's plane
#: factors, the shadow the stage draws under it. Bookkeeping about the entity, not fields of its asset document, so
#: a resolver that validates overrides against its document (a stroked path,
#: a text block) leaves them out (an#516). With them, the keys a core check or
#: the solve reads off the entity itself (an#801): ``rigid`` and
#: ``preserve_volume`` (the rigidity check), ``shaded_side`` (the light check),
#: ``free`` and ``fixed`` (the solve), so declaring one on a path or a text
#: entity no longer fails its compile. ``tests/test_world.py`` holds the
#: owners' constants to this set.
CORE_OVERRIDE_KEYS: frozenset[str] = frozenset(
    {
        "rigid",
        "preserve_volume",
        "shaded_side",
        "free",
        "fixed",
        "attached",
        STREAM_OVERRIDE,
        "held_by",
        "held_rotation",
        PLANE_FACTORS_OVERRIDE,
        PAINT_KEYS_OVERRIDE,
        BESIDE_HOST_OVERRIDE,
        SWAY_OVERRIDE,
        GROUND_OVERRIDE,
        SHADOW_OVERRIDE,
    }
)


def paint_key_items(key: Any) -> tuple:
    """A paint key as a tuple (a JSON list read back is a tuple; a plain
    number is a one-item key).

    >>> paint_key_items([1.0, -2.0, 3]), paint_key_items(2)
    ((1.0, -2.0, 3), (2,))
    """
    return tuple(key) if isinstance(key, (list, tuple)) else (key,)


def paint_key_rank(key: Any) -> tuple:
    """A paint key (``PAINT_KEYS_OVERRIDE``) as it sorts, a smaller one painted
    first: a rider's key (its host's plus ``[side, n]``) sorts just behind
    its host for :data:`RIDER_BEHIND`, just in front for :data:`RIDER_IN_FRONT`,
    so every rider stays next to its host however the host moves (an#678).
    A JSON list read back is a tuple; a plain number is a one-item key.

    >>> host, other = [1.0, -2.0, 3], [1.0, -2.0, 2]
    >>> ranked = sorted([[*host, RIDER_IN_FRONT, 0], host, [*host, RIDER_BEHIND, 0], other],
    ...                 key=paint_key_rank)
    >>> [k[3:] for k in ranked]
    [[], [-1, 0], [], [1, 0]]
    """
    return (*paint_key_items(key), 0)  # a host's end sorts between its riders' sides


def rider_key(host_key: Any, *, side: int, n: int) -> list:
    """The paint key of a rider of ``host_key`` (an#648, an#678): the host's
    plus ``[side, n]``, ``n`` ordering riders on one side.

    >>> rider_key([1.0, -2.0, 3], side=RIDER_BEHIND, n=0)
    [1.0, -2.0, 3, -1, 0]
    """
    return [*host_key, side, n]


def rider_host_key(key: Any) -> tuple | None:
    """The key of the host a rider's ``key`` rides (:func:`rider_key`), as it
    sorts; ``None`` for an entity's own key.

    >>> rider_host_key([1.0, -2.0, 3, 1, 0]), rider_host_key([1.0, -2.0, 3])
    ((1.0, -2.0, 3), None)
    """
    items = paint_key_items(key)
    return items[:-RIDER_SUFFIX_LEN] if len(items) > BASE_PAINT_KEY_LEN else None


def asset_overrides(overrides: Mapping[str, Any] | None) -> dict[str, Any]:
    """``overrides`` without the core's own keys (:data:`CORE_OVERRIDE_KEYS`):
    what an entity asks of its asset document.

    >>> asset_overrides({"points": [[0, 0]], "stream": "dash", "held_by": "ground"})
    {'points': [[0, 0]]}
    """
    return {k: v for k, v in (overrides or {}).items() if k not in CORE_OVERRIDE_KEYS}


#: The draw-order property (an#537): where a node is PAINTED, as the path of the
#: node it paints just after (``""``: where the stage tree puts it). A string,
#: switched at its own key like a swap key, and written to its own group. The
#: node keeps its place in the transform tree, so it moves, turns and fades
#: exactly as before; only its paint moves. Not authorable: the hold layer emits
#: it (a held item draws just above the part that holds it, an#537).
PAINT_AFTER_PROPERTY: str = "paint_after"

#: A node's place among its container's children, switched at its own key (an#634):
#: the stage paints a sorted container's children by it, the static
#: ``z_index`` of a node made a channel. Not authorable: the compiler emits it
#: (a stream slot reused for a farther instance drops behind the nearer ones).
Z_INDEX_PROPERTY: str = "z_index"

#: The properties the runtime applies itself, outside
#: :data:`TRANSFORM_PROPERTIES` (which it animates): a node's place in the paint
#: order, each switched at its own key. `runtime.js`'s ``ORDER_PROPERTIES``
#: mirrors it (pinned by a test).
ORDER_PROPERTIES: frozenset[str] = frozenset({PAINT_AFTER_PROPERTY, Z_INDEX_PROPERTY})

#: Characters within which a swap-set name is not addressable: ``/`` would read
#: as a path segment and ``::`` is the runtime's pose-key separator.
SWAP_SET_NAME_FORBIDDEN_SUBSTRINGS: tuple[str, ...] = ("/", "::")


#: What a set/tween may name: a compiled transform channel, or the authored
#: colour spelling the compiler expands. Validate checks against this, and the
#: compiler's rest table against `TRANSFORM_PROPERTIES` — the difference between
#: the two sets is exactly `tint`, and a test pins that rather than trusting it.
AUTHORABLE_PROPERTIES: frozenset[str] = TRANSFORM_PROPERTIES | {COLOUR_PROPERTY}


def swap_set_name_problem(name: str) -> str | None:
    """Why ``name`` cannot be a swap-set name, or ``None`` if it can.

    >>> swap_set_name_problem("hands") is None
    True
    >>> swap_set_name_problem("alpha")
    "'alpha' is a transform property; the runtime's static switch would shadow the set"
    >>> swap_set_name_problem("a::b")
    "'a::b' contains '::', which is reserved"
    """
    if name in TRANSFORM_PROPERTIES:
        return (
            f"{name!r} is a transform property; the runtime's static switch "
            "would shadow the set"
        )
    if name in ORDER_PROPERTIES:
        return f"{name!r} is the paint-order property; the runtime would shadow the set"
    for bad in SWAP_SET_NAME_FORBIDDEN_SUBSTRINGS:
        if bad in name:
            return f"{name!r} contains {bad!r}, which is reserved"
    if not name:
        return "a swap-set name may not be empty"
    return None


# -- Type aliases -------------------------------------------------------------

#: Slash-delimited node path, e.g. ``"charlie/head/mouth"``.
#:
#: The example matters: an unknown target now RAISES rather than being skipped,
#: and the long-standing ``"charlie/torso/left_arm"`` illustration names a node
#: no rig actually builds — the cutout rigs are flat, so arms are siblings of
#: the torso, not children of it.
PathStr: TypeAlias = str

#: Time in seconds. Floats at the IR boundary; rational time is used internally
#: only inside the audio pipeline where drift matters.
Seconds: TypeAlias = float

#: Either an easing preset name or a 4-tuple cubic-Bézier control [cx1,cy1,cx2,cy2].
EasingSpec: TypeAlias = str | tuple[float, float, float, float] | list[float]


# -- Renderer enum ---------------------------------------------------------------

#: Which renderer draws a shot. The orchestrator uses this to pick an adapter.
RendererName: TypeAlias = Literal[
    "cutout",
    # The 2D stage engine's own name (an#247). `cutout` is the persisted name
    # of the same renderer and keeps working: the stage claims both.
    "stage",
    "manim",
    "motion_graphics",
    "whiteboard",
]

#: The same vocabulary as :data:`RendererName`, as a runtime tuple — DERIVED
#: from it, because a hand-typed second copy is a second SSOT that drifts on
#: the day a renderer is added and nothing fails.
SUPPORTED_RENDERERS: tuple[str, ...] = get_args(RendererName)


# -- Shot transitions and the sound layer ---------------------------------------

#: The transition kinds a shot may be entered by. ``cut`` is the default and
#: what every document written before transitions existed means.
TRANSITION_KINDS: tuple[str, ...] = ("cut", "fade", "dissolve", "wipe")

#: The ways a ``wipe``'s edge can travel across the frame (an#390).
WIPE_DIRECTIONS: tuple[str, ...] = ("left", "right", "up", "down")

#: Seconds, when a ``fade`` or ``dissolve`` names no duration: half a second
#: is a conventional editor's default, short enough not to eat a line of
#: dialogue and long enough to read as deliberate.
DEFAULT_TRANSITION_DURATION: float = 0.5

#: The colour a ``fade`` passes through when it names none.
DEFAULT_TRANSITION_COLOR: str = "#000000"

#: The film mix's sample rate and channel count. The SAME values the per-shot
#: audio mux (`an.stage.render._ffmpeg_add_audio`) writes, so a film
#: assembled from sources and one concatenated from shot mp4s carry the same
#: audio format.
FILM_AUDIO_SAMPLE_RATE: int = 44100
FILM_AUDIO_CHANNELS: int = 1
FILM_AUDIO_BITRATE: str = "128k"

#: Ducking defaults: how far a ducked cue drops under dialogue, and how fast
#: it gets there and comes back. The ramps are linear in gain.
DEFAULT_DUCK_DB: float = -12.0
DEFAULT_DUCK_ATTACK_S: float = 0.08
DEFAULT_DUCK_RELEASE_S: float = 0.3
