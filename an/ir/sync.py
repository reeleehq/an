"""Bidirectional sync between ``scene.md`` (Narrative Layer) and ``ir/scene.json`` (Scene Graph Layer).

The Markdown form is what humans edit. The JSON form is what the agent and
verifiers operate on. They must round-trip cleanly.

Markdown convention (v0.1, kept simple — extended in P5):

    # <title>

    Optional prose intro (stays in the file; the IR does not hold it).

    ```yaml meta
    title: Park Bench
    duration: 45
    fps: 30
    ```

    ## Shot s1 (cutout)

    Optional prose direction for this shot.

    ```yaml shot
    duration: 15
    camera:
      move: push_in
    ```

    ```dialogue
    charlie: Did you ever wonder why we always meet here?
    maya: Because the pigeons trust us.
    ```

A shot heading is ``## Shot <id> (<renderer>)`` — the parenthesised word names
the RENDERER, and is captured positionally, so the heading is unchanged by the
an#106 rename. Fenced blocks attach to the
nearest enclosing scope. Unknown blocks are preserved as ``options`` so
agent extensions don't get clobbered on round-trip.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import warnings
from fnmatch import fnmatchcase
from dataclasses import dataclass
from pathlib import Path
from collections.abc import Mapping
from typing import Any, Literal

import yaml

from an.base import DEFAULT_DURATION
from pydantic import ValidationError

from an.ir.migrate import (
    SCENE_IR,
    DocumentMigrationError,
    migrate,
    readable_without_migration,
    version_tuple,
)
from an.genres.registry import (
    CORE_OWNER,
    DIALOGUE_BRACKETS,
    UnregisteredKindError,
    action_kind,
    action_kind_names,
    dialogue_sugar,
    dialogue_sugars,
    register_action_kind,
)
from an.ir.schema import AssetRef, Dialogue, Meta, SceneIR, Shot, World
from an.util import is_windows_reserved, _read_text, _write_json, _write_text


#: Two files whose mtimes are closer than this are "the same age" to `sync`,
#: which then rewrites neither (write order inside one store call must not
#: flip-flop the source of truth).
SYNC_MTIME_TOLERANCE_S: float = 0.5

_FENCE_RE = re.compile(
    r"^```(\w+)(?:\s+(\w+))?\s*\n(.*?)\n```", re.MULTILINE | re.DOTALL
)
_SHOT_HEADING_RE = re.compile(
    r"^##\s+Shot\s+(\S+)(?:\s+\(([^)]+)\))?\s*$", re.MULTILINE
)


class SceneMarkdownError(ValueError):
    """`scene.md` says something this build cannot read — a refusal, not a crash.

    Every parse refusal in this module raises it, so the CLI can tell "the
    human's file needs one edit" apart from "something broke". That
    distinction is the whole point of naming it: an#106's first pass widened
    the CLI's catch to bare ``ValueError`` to print these cleanly, which also
    swallowed ``json.JSONDecodeError`` and ``CutoutCompileError`` — both
    ``ValueError`` subclasses — and turned a failed render into exit 0.
    """


@dataclass(slots=True)
class SyncResult:
    """Outcome of a sync operation."""

    wrote_json: bool = False
    wrote_md: bool = False
    drift_warning: str | None = None


# -----------------------------------------------------------------------------
# Markdown → IR
# -----------------------------------------------------------------------------


#: ```yaml shot keys that go to the `Shot` field of the same name, as written.
_SHOT_COPIED_KEYS: tuple[str, ...] = (
    "options",
    "step_hz",
    "transition",
    "sounds",
    "policy",
    "viewpoint",
    "joints",
    "solve",
)
#: Every key the ```yaml shot block is read for (`continue` is `continue_from`).
SHOT_YAML_KEYS: tuple[str, ...] = (
    "duration",
    "camera",
    "continue",
    *_SHOT_COPIED_KEYS,
)


class UnknownShotKeyWarning(UserWarning):
    """A key of a ```yaml shot block that is not read."""


def _unknown_shot_key_messages(shot_yaml: Mapping, *, shot_id: str) -> list[str]:
    """One message per key that is not read, naming the nearest one that is."""
    messages = []
    for key in shot_yaml:
        if key in SHOT_YAML_KEYS:
            continue
        near = difflib.get_close_matches(str(key), SHOT_YAML_KEYS, n=1)
        hint = (
            f"did you mean `{near[0]}`?"
            if near
            else f"the keys are {', '.join(SHOT_YAML_KEYS)}"
        )
        messages.append(
            f"shot {shot_id!r}: `{key}` in its ```yaml shot block is not read "
            f"and has no effect ({hint})"
        )
    return messages


def unknown_shot_keys(md_text: str) -> list[str]:
    """What a ``scene.md`` writes in its shot blocks that nothing reads.

    Asked of the text itself: once the JSON twin is in step, a load takes the
    scene from it and never parses the block again.

    >>> unknown_shot_keys("## Shot s1\\n\\n```yaml shot\\ncamra: 1\\n```\\n")[0][:18]
    "shot 's1': `camra`"
    """
    return [
        message
        for shot_id, _, body in _split_by_shots(md_text)["__shots__"]
        for message in _unknown_shot_key_messages(
            _extract_yaml_block(body, "shot") or {}, shot_id=shot_id
        )
    ]


def markdown_to_ir(md_text: str) -> SceneIR:
    """Parse the structured Markdown form of a scene into a SceneIR.

    >>> md = '''# Demo
    ...
    ... ```yaml meta
    ... title: Demo
    ... duration: 5
    ... ```
    ...
    ... ## Shot s1 (cutout)
    ...
    ... ```yaml shot
    ... duration: 5
    ... ```
    ...
    ... ```dialogue
    ... charlie: hi
    ... ```
    ... '''
    >>> scene = markdown_to_ir(md)
    >>> scene.meta.title
    'Demo'
    >>> scene.timeline[0].id
    's1'
    >>> scene.timeline[0].dialogue[0].text
    'hi'
    """
    title = _extract_title(md_text)

    # Split into segments: a "global" segment (before any ## Shot heading) and
    # one segment per shot heading.
    parts = _split_by_shots(md_text)
    global_text = parts["__global__"]

    meta_data = _extract_yaml_block(global_text, "meta") or {}
    if "default_style" in meta_data:
        # A REFUSAL, not a silent rename. `scene.md` is the human SSOT and
        # carries no schema version, so nothing here can tell "written before
        # an#106" from "typed today" — and `Meta` is `extra="allow"`, so
        # dropping it would leave the author's declared renderer silently
        # replaced by the default. The stored JSON is migrated instead; a
        # hand-edited md is the author's to fix, once.
        raise SceneMarkdownError(
            "`default_style:` in the meta block was renamed to `default_renderer:` "
            "(an#106): it names the RENDERER that draws the shots, not art "
            "direction. Rename the key."
        )
    if title and "title" not in meta_data:
        meta_data["title"] = title
    meta = Meta(**meta_data)
    # The scene's world (ADR 0009): a ```yaml world``` block before the shots.
    world_data = _extract_yaml_block(global_text, "world")
    world = World(**world_data) if world_data is not None else None

    shots: list[Shot] = []
    for shot_id, renderer, body in parts["__shots__"]:
        if _extract_yaml_block(body, "world") is not None:
            raise SceneMarkdownError(
                f"shot {shot_id!r} holds a ```yaml world``` block: the world is the "
                "scene's, written once before the first shot heading (ADR 0009)."
            )
        shot_yaml = _extract_yaml_block(body, "shot") or {}
        for message in _unknown_shot_key_messages(shot_yaml, shot_id=shot_id):
            warnings.warn(message, UnknownShotKeyWarning, stacklevel=2)
        dialogue_block = _extract_dialogue_block(body, shot_id=shot_id)
        entities_block = _extract_entities_block(body)
        actions_block = _extract_actions_block(body)
        shot_kwargs: dict[str, Any] = {
            "id": shot_id,
            "renderer": renderer or meta.default_renderer,
            "duration": shot_yaml.get("duration", DEFAULT_DURATION),
            "dialogue": dialogue_block,
            "entities": entities_block,
            "actions": actions_block,
        }
        # Camera, options, etc., come straight from the YAML if present.
        if "camera" in shot_yaml:
            shot_kwargs["camera"] = _strip_retired_camera_fields(
                shot_yaml["camera"], shot_id=shot_id
            )
        # This reader enumerates shot keys, so a field added to `Shot` that is
        # not in SHOT_YAML_KEYS silently drops on read (an#89).
        for key in _SHOT_COPIED_KEYS:
            if key in shot_yaml:
                shot_kwargs[key] = shot_yaml[key]
        # an#542: `continue:` (a Python keyword, so `continue_from` in the IR).
        if "continue" in shot_yaml:
            shot_kwargs["continue_from"] = shot_yaml["continue"]
        shots.append(Shot(**shot_kwargs))

    # An unwritten `duration:` stays 0.0, "unset" (an#557): never filled with a
    # derived length, which the writer would then put in the file as if authored.
    # Whatever needs the film's length asks `an.assemble.film_duration`.
    return SceneIR(meta=meta, timeline=shots, world=world)


def unset_unwritten_duration(scene: SceneIR, md_text: str) -> SceneIR:
    r"""``scene`` (read from the JSON) with ``meta.duration`` back to ``0.0``,
    "unset", when ``md_text`` (its ``scene.md``) writes no ``duration`` (an#557).

    Before an#557 reading the markdown filled an unwritten duration with a
    derived length (the shots' layout, or their plain sum) and stored it in the
    JSON. A JSON value the markdown does not carry can only be that: a value set
    through the store writes the line. Left as it is, the next store write
    would merge it into the author's file as if authored. Modified in place;
    returned for chaining.

    >>> from an.ir.schema import Shot
    >>> s = SceneIR(meta=Meta(duration=4.0), timeline=[Shot(id="a", duration=4.0)])
    >>> unset_unwritten_duration(s, "# T\n\n```yaml meta\nfps: 24\n```\n").meta.duration
    0.0
    >>> s.meta.duration = 4.0
    >>> unset_unwritten_duration(s, "```yaml meta\nduration: 4\n```\n").meta.duration
    4.0
    """
    if scene.meta.duration:
        meta_block = _extract_yaml_block(_split_by_shots(md_text)["__global__"], "meta")
        if not (meta_block or {}).get("duration"):
            scene.meta.duration = 0.0
    return scene


#: Meta fields the writer left out of ``scene.md`` until 2026-12-23: a pair it
#: saved before holds them in the JSON only.
_ONCE_UNWRITTEN_META: tuple[str, ...] = ("notes", "voice_loudness")


def _without_unwritten_meta(scene: SceneIR, md_text: str) -> SceneIR:
    """``scene`` as an older writer spelled it: with each
    :data:`_ONCE_UNWRITTEN_META` field unset that ``md_text``, its ``scene.md``,
    does not write. A copy; ``scene`` is not touched."""
    written = _extract_yaml_block(_split_by_shots(md_text)["__global__"], "meta") or {}
    unset = {
        name: Meta.model_fields[name].default
        for name in _ONCE_UNWRITTEN_META
        if name not in written
    }
    return scene.model_copy(update={"meta": scene.meta.model_copy(update=unset)})


def _extract_title(md_text: str) -> str:
    for line in md_text.splitlines():
        line = line.strip()
        if line.startswith("# ") and not line.startswith("## "):
            return line[2:].strip()
    return ""


#: What a camera block's dead fields defaulted to, so a value someone actually
#: TYPED can be told apart from one the writer emitted.
_RETIRED_CAMERA_DEFAULTS: dict[str, Any] = {
    "position": [0.0, 0.0, 0.0],
    "target": [0.0, 0.0, 0.0],
    "focal_length": 50.0,
}


def _strip_retired_camera_fields(camera: Any, *, shot_id: str) -> Any:
    """Drop an#109's removed camera fields from a `scene.md` camera block.

    The stored-JSON side is a registered migration; this is the same rule on
    the surface that carries no schema version. Dropped SILENTLY when the value
    is the default the writer emitted — every `scene.md` this package generated
    since 0.1.0 carries `position`, `target` and `focal_length`, and warning on
    all of them would be noise on exactly the documents that had nothing to do
    with it. A non-default value warns, because that one someone typed.

    Not a refusal, unlike an#106's `default_style:`. That rename would have
    silently replaced the author's declared RENDERER with the default; these
    fields selected nothing at all — they described a 3D camera this package has
    never had, and were read by nothing.
    """
    if not isinstance(camera, dict):
        return camera
    camera = dict(camera)
    authored = {}
    for field, default in _RETIRED_CAMERA_DEFAULTS.items():
        if field not in camera:
            continue
        value = camera.pop(field)
        if isinstance(default, list):
            if not (isinstance(value, (list, tuple)) and list(value) == default):
                authored[field] = value
        elif value != default:
            authored[field] = value
    if authored:
        warnings.warn(
            f"shot {shot_id!r}: camera {sorted(authored)} dropped — an#109 "
            "removed them because they described a 3D camera this package "
            "never had (the cutout camera is `root.pivot` plus `root.scale`). "
            "A non-default value was set, so this is said out loud."
            + (
                " To keep an entity in frame, use `camera.follow: {target: <id>}` "
                "(an#445)."
                if "target" in authored
                else ""
            ),
            stacklevel=3,
        )
    return camera


def _split_by_shots(md_text: str) -> dict[str, Any]:
    """Slice text into a global pre-section and per-shot sections."""
    matches = list(_SHOT_HEADING_RE.finditer(md_text))
    if not matches:
        return {"__global__": md_text, "__shots__": []}
    global_text = md_text[: matches[0].start()]
    shots: list[tuple[str, str | None, str]] = []
    for i, m in enumerate(matches):
        shot_id = m.group(1)
        renderer = m.group(2)
        body_start = m.end()
        body_end = matches[i + 1].start() if i + 1 < len(matches) else len(md_text)
        shots.append((shot_id, renderer, md_text[body_start:body_end]))
    return {"__global__": global_text, "__shots__": shots}


def _yaml_of(body: str, label: str) -> Any:
    """What a ```yaml ``label`` block holds; a refusal when it is not valid YAML.

    >>> _yaml_of("duration: [2", "shot")  # doctest: +IGNORE_EXCEPTION_DETAIL
    Traceback (most recent call last):
    an.ir.sync.SceneMarkdownError: YAML block 'shot' is not valid YAML: ...
    """
    try:
        return yaml.safe_load(body)
    except (yaml.YAMLError, ValueError) as e:  # (a date that is none is a ValueError)
        raise SceneMarkdownError(
            f"YAML block {label!r} is not valid YAML: {' '.join(str(e).split())}"
        ) from e


def _extract_yaml_block(text: str, label: str) -> dict[str, Any] | None:
    for m in _FENCE_RE.finditer(text):
        lang, lbl, body = m.group(1), m.group(2), m.group(3)
        if lang == "yaml" and lbl == label:
            data = _yaml_of(body, label) or {}
            if not isinstance(data, dict):
                raise SceneMarkdownError(f"YAML block {label!r} must be a mapping")
            return data
    return None


_DIALOGUE_LINE_RE = re.compile(
    r"^\s*(?P<speaker>[\w-]+)"
    r"(?P<mods>(?:\s*(?:\[[^\]]*\]|\([^)]*\)|\{[^}]*\}))*)"
    r"\s*:\s*(?P<text>.*?)\s*$"
)
_DIALOGUE_MOD_RE = re.compile(
    r"\[(?P<bracket>[^\]]*)\]|\((?P<paren>[^)]*)\)|\{(?P<brace>[^}]*)\}"
)
#: ``Dialogue`` fields that ``scene.md`` spells ONLY through registered sugar
#: (``maya [happy]: …``). The field is core in v1 (ADR 0001 "stays awkward");
#: its spelling is the genre's.
_SUGAR_ONLY_FIELDS: tuple[str, ...] = ("emotion", "emotion_intensity")


def _sugar_fills(sugar, field_name: str) -> bool:
    """Whether ``sugar`` spells ``field_name`` (its own field, or one it declares)."""
    return field_name == sugar.field or field_name in sugar.fields


def _sugar_providers(field_name: str) -> tuple[str, ...]:
    """The installed genres whose dialogue sugar fills ``field_name``."""
    from an.genres import genres_declaring

    return genres_declaring(
        lambda g: any(_sugar_fills(sugar, field_name) for sugar in g.dialogue_sugar)
    )


def _unregistered_sugar_message(opener: str, content: str) -> str:
    from an.genres import genres_declaring

    providers = genres_declaring(
        lambda g: any(sugar.opener == opener for sugar in g.dialogue_sugar)
    )
    who = (
        f"the genre(s) {list(providers)} define it but are not loaded — call "
        "`an.genres.load()` (the CLI and `an.load(project)` do)"
        if providers
        else "no installed genre defines it"
    )
    return (
        f"has {opener}{content.strip()}{DIALOGUE_BRACKETS[opener]}, which is "
        f"genre sugar no loaded genre registered: {who}"
    )


#: ``(pause 1.5)``, ``(pause 1.5s)``, ``(at 3)``, ``(at 3.0s)`` — the timing a
#: dialogue line may carry in ``scene.md`` (an#187). Parentheses hold timing,
#: square brackets hold the emotion.
_DIALOGUE_TIMING_RE = re.compile(
    r"^\s*(?P<key>pause|at)\s+(?P<value>\d+(?:\.\d*)?|\.\d+)\s*s?\s*$",
    re.IGNORECASE,
)
#: ``(voice carl_recorded)``: the line's own entry in the ``voices`` store
#: (an#492), for a speaker no character entity binds to a voice (a narrator, an
#: off-screen voice); written only when set, so no existing scene changes.
_DIALOGUE_VOICE_RE = re.compile(
    r"^\s*voice\s+(?P<ref>[^\s()][^()]*?)\s*$", re.IGNORECASE
)
_DIALOGUE_GRAMMAR = (
    "`speaker [emotion] {direction} (pause 1.5) (voice carl): text` — the emotion "
    "in square brackets, the delivery direction in braces (comma-separated cues "
    "such as `{sighs, annoyed}`) and the timing and voice in parentheses are each "
    "optional: `(pause <s>)` is silence after the previous line, `(at <s>)` a "
    "start in shot seconds, `(voice <key>)` the line's own voice (a key of the "
    "`voices` store); speaker ids are `[\\w-]+`"
)


def _parse_dialogue_line(line: str, *, where: str) -> Dialogue:
    """One ``speaker [emotion] {direction} (timing): text`` line → a `Dialogue`."""

    def refuse(why: str) -> SceneMarkdownError:
        return SceneMarkdownError(
            f"{where}dialogue line {line!r} {why}. The grammar is "
            f"{_DIALOGUE_GRAMMAR}. A line that does not parse is refused rather "
            "than dropped, so a typo cannot silence a character."
        )

    match = _DIALOGUE_LINE_RE.match(line)
    if not match:
        raise refuse("is not `speaker: text`")
    kwargs: dict[str, Any] = {
        "speaker": match.group("speaker").strip(),
        "text": match.group("text").strip(),
    }
    for mod in _DIALOGUE_MOD_RE.finditer(match.group("mods")):
        if mod.group("brace") is not None:
            if "direction" in kwargs:
                raise refuse("carries two directions; list every cue in one `{...}`")
            cues = [c.strip() for c in mod.group("brace").split(",")]
            if not all(cues):
                raise refuse(
                    f"has {{{mod.group('brace')}}}, an empty direction cue; cues "
                    "are comma-separated, e.g. `{sighs, annoyed}`"
                )
            kwargs["direction"] = cues
            continue
        if mod.group("bracket") is not None:
            # `[…]` is genre SUGAR (the cut-out genre's `[emotion]`), looked up
            # in the registry rather than known here (ADR 0001 decision 4).
            content = mod.group("bracket")
            sugar = dialogue_sugar("[")
            if sugar is None:
                raise refuse(_unregistered_sugar_message("[", content))
            try:
                values = sugar.values(content)
            except ValueError as e:
                raise refuse(str(e)) from None
            if sugar.field in kwargs:
                raise refuse(f"names two {sugar.name}s")
            kwargs.update(values)
            continue
        voice = _DIALOGUE_VOICE_RE.match(mod.group("paren"))
        if voice:
            if "voice_ref" in kwargs:
                raise refuse("carries two voices; a line takes one `(voice <key>)`")
            kwargs["voice_ref"] = voice.group("ref")
            continue
        timing = _DIALOGUE_TIMING_RE.match(mod.group("paren"))
        if not timing:
            raise refuse(
                f"has ({mod.group('paren').strip()}), which is not a timing or a "
                "voice — an emotion goes in square brackets"
            )
        if "pause" in kwargs or "at" in kwargs:
            raise refuse("carries two timings; a line takes one `pause` or one `at`")
        kwargs[timing.group("key").lower()] = float(timing.group("value"))
    try:
        return Dialogue(**kwargs)
    except ValueError as e:  # pydantic's ValidationError is one
        errors = getattr(e, "errors", None)
        why = "; ".join(err["msg"] for err in errors()) if errors else str(e)
        raise refuse(f"does not validate ({why})") from None


def _format_dialogue_line(line: Dialogue) -> str:
    """The `scene.md` spelling of ``line`` — `_parse_dialogue_line`'s inverse."""
    head = line.speaker
    for sugar in dialogue_sugars():
        content = sugar.format(line)
        if content:
            head += f" {sugar.opener}{content}{sugar.closer}"
    for field_name in _SUGAR_ONLY_FIELDS:
        # `is not None` but not empty: an intensity of 0 is a value to keep
        if getattr(line, field_name, None) not in (None, "") and not any(
            _sugar_fills(s, field_name) for s in dialogue_sugars()
        ):
            # Writing the line without it would drop it from scene.md, and
            # the next md edit would drop it from the JSON: refuse instead.
            raise UnregisteredKindError(
                "dialogue sugar for",
                field_name,
                known=[s.name for s in dialogue_sugars()],
                providers=_sugar_providers(field_name),
                where=f"dialogue line {line.text!r} has {field_name}={getattr(line, field_name)!r}",
            )
    if line.direction:
        head += " {" + ", ".join(line.direction) + "}"
    for key in ("pause", "at"):
        value = getattr(line, key, None)
        if value is not None:
            head += f" ({key} {_format_seconds(value)})"
    if line.voice_ref:
        ref = line.voice_ref
        if (
            not _DIALOGUE_VOICE_RE.match(f"voice {ref}")
            or ref != _one_line(ref)
            or ref != ref.strip()
        ):
            # Writing it would make scene.md unreadable (the first hand edit
            # would then fail to load): refuse here, where nothing is written.
            raise SceneMarkdownError(
                f"dialogue line {line.text!r} has voice_ref={ref!r}, which "
                "`(voice <key>)` cannot spell (no parentheses, no line breaks, "
                "no leading or trailing space)"
            )
        head += f" (voice {ref})"
    # One line of dialogue is one line of the file, so a line break in the text
    # (every kind the reader splits on) is written as a space. The JSON keeps
    # the text as it was given.
    return f"{head}: {_one_line(line.text)}"


def _one_line(text: str) -> str:
    """``text`` with each line break, of every kind the reader splits on, a space.

    >>> _one_line("Hello.\\n\\n  And you?"), _one_line(" as it is ")
    ('Hello. And you?', ' as it is ')
    """
    lines = text.splitlines()
    return text if lines == [text] else " ".join(filter(None, map(str.strip, lines)))


def _format_seconds(value: float) -> str:
    """The shortest exact spelling `_DIALOGUE_TIMING_RE` reads back — no exponent.

    >>> [_format_seconds(v) for v in (1.5, 3.0, 1e-05, 1e16, 0.1 + 0.2)]
    ['1.5', '3', '0.00001', '10000000000000000', '0.30000000000000004']
    """
    from decimal import Decimal

    text = format(Decimal(repr(float(value))), "f")
    return text[:-2] if text.endswith(".0") else text


def _extract_dialogue_block(text: str, *, shot_id: str | None = None) -> list[Dialogue]:
    """Parse a ```dialogue block.

    Each non-empty, non-comment line follows
    ``speaker [emotion] {direction} (timing): text`` where the bracketed
    emotion, the braced delivery direction (an#209) and the parenthesised
    timing are optional, in any order. Examples:

        charlie: Hello.
        charlie [happy]: Hello!
        maya [skeptical] (pause 1.5): Sure.
        maya (at 4): Goodbye.
        bob [happy] {excited}: Hi!
        ned {sighs, annoyed}: Fine.
        narrator (voice carl_recorded): Once upon a time.

    ``(pause <s>)`` is silence after the previous line ends; ``(at <s>)`` starts
    the line at that shot time (an#187); ``(voice <key>)`` is the line's own
    voice, a key of the ``voices`` store (an#492). A line that matches none of those
    shapes is a **parse error**, not a skip: this parser used to drop it
    silently, and ``examples/promote_demo`` was mute for months because its one
    line read ``maya (warm): …`` (an#96).
    """
    out: list[Dialogue] = []
    where = f"shot {shot_id!r}: " if shot_id else ""
    for m in _FENCE_RE.finditer(text):
        lang, _lbl, body = m.group(1), m.group(2), m.group(3)
        if lang != "dialogue":
            continue
        for raw in body.splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            out.append(_parse_dialogue_line(line, where=where))
    return out


def _extract_entities_block(text: str) -> list[AssetRef]:
    """Parse a ```yaml entities block: a list of AssetRef-shaped dicts."""
    raw = _extract_yaml_list_block(text, "entities")
    if not raw:
        return []
    out: list[AssetRef] = []
    for item in raw:
        if not isinstance(item, dict):
            raise SceneMarkdownError(
                f"each entry under `yaml entities` must be a mapping; got {item!r}"
            )
        out.append(AssetRef(**item))
    return out


def _extract_actions_block(text: str) -> list:
    """Parse a ```yaml actions block: a list of leaf-action dicts.

    Each item's ``kind`` is looked up in the action-kind registry and read by
    that kind's ``read_md`` hook (ADR 0001 decision 4), so a genre's kinds
    parse without an edit here. The core's two:

      - ``{kind: tween, target, property, to, duration, [from_], [easing], [start]}``
      - ``{kind: set,   target, property, value, [at]}`` — `at`, never
        `start`: a `set` is instantaneous, and `start` on one RAISES rather
        than being silently dropped as it was before an#108.

    and, with the cut-out genre loaded, ``play`` (an#7, an#166) and
    ``expression`` (an#98) — see :mod:`cutan.characters.registration` and
    :mod:`cutan.expression.registration`.

    A leaf action with a ``start`` key (any kind registered with
    ``md_start=True``) is wrapped in ``sequence(delay(start), action)`` so
    flatten yields the correct absolute time. ``set`` uses ``at`` instead
    (built into the schema). Returns the list of authoring Actions.
    """
    raw = _extract_yaml_list_block(text, "actions")
    if not raw:
        return []
    # Lazy import to avoid a cycle (compose imports schema, schema imports nothing).
    from an.ir import compose as _compose

    out = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            raise SceneMarkdownError(
                f"each entry under `yaml actions` must be a mapping; got {item!r}"
            )
        kind = item.get("kind")
        registered = action_kind(kind) if isinstance(kind, str) else None
        if registered is None:
            raise SceneMarkdownError(_unknown_md_kind_message(i, kind))
        start = item.pop("start", None) if registered.md_start else None
        # `at:` / `start:` as a mapping times the action by an event (an#814).
        at_anchor = item.get("at") if isinstance(item.get("at"), Mapping) else None
        if at_anchor is not None:
            item = {**item, "at": 0.0}
        start_anchor = start if isinstance(start, Mapping) else None
        if registered.read_md is not None:
            action = registered.read_md(item, index=i)
        else:
            # A kind with no short form (a composite, a genre leaf without md
            # hooks) is written verbatim; it reads back through the schema.
            action = _validate_action(item, index=i)
        if at_anchor is not None:
            action = _with_anchor(action, at_anchor, index=i, key="at")
        if start_anchor is not None:
            from an.ir.schema import DelayAction, TweenAction

            if not isinstance(action, TweenAction):
                raise SceneMarkdownError(
                    f"actions[{i}] is a `{kind}` with an event `start:`; only a `tween`'s start "
                    "can be timed by an event (a `set` or `release` says `at:`) (an#814)"
                )

            action = _compose.sequence(
                DelayAction(
                    duration=0.0,
                    anchor=_read_anchor(start_anchor, index=i, key="start"),
                ),
                action,
            )
        elif start is not None and float(start) > 0:
            action = _compose.sequence(_compose.delay(float(start)), action)
        out.append(action)
    return out


def _read_anchor(spec: Mapping[str, Any], *, index: int, key: str) -> Any:
    """``at:`` / ``start:`` written as ``{when, event, [nth], [offset]}`` (an#814)."""
    from an.ir.schema import CueAnchor

    try:
        anchor = CueAnchor.model_validate(dict(spec))
    except ValidationError as e:
        raise SceneMarkdownError(
            f"actions[{index}].{key} is not an event anchor: {e}"
        ) from e
    if anchor.shot is not None:
        raise SceneMarkdownError(
            f"actions[{index}].{key}: `shot:` places a sound cue in `meta.sounds`; an "
            "action waits for an event of its own shot"
        )
    if anchor.event is None:
        raise SceneMarkdownError(
            f"actions[{index}].{key}: an action is timed by a hold or topple "
            "event, `{when: <item>, event: <name>}`; `reaches` and `changes` "
            "anchors time a sound cue"
        )
    return anchor


def _with_anchor(action: Any, spec: Mapping[str, Any], *, index: int, key: str) -> Any:
    """``action`` timed by the event ``spec`` names; a kind with no ``anchor`` refuses."""
    if "anchor" not in type(action).model_fields:
        raise SceneMarkdownError(
            f"actions[{index}] is a `{getattr(action, 'kind', '?')}`, which is not timed "
            "by an event: only `set`, `release` and a `start` can be (an#814)"
        )
    return action.model_copy(
        update={"anchor": _read_anchor(spec, index=index, key=key)}
    )


def anchor_md(anchor: Any) -> dict[str, Any]:
    """An event anchor as ``scene.md`` spells it: ``{when, event, [nth], [offset]}``.

    >>> from an.ir.schema import CueAnchor
    >>> anchor_md(CueAnchor(when="nap", event="pin", offset=0.1))
    {'when': 'nap', 'event': 'pin', 'offset': 0.1}
    """
    data = anchor.model_dump()
    return {
        k: v
        for k, v in data.items()
        if v is not None and not (k == "offset" and v == 0.0)
    }


def _validate_action(item: dict[str, Any], *, index: int) -> Any:
    """A verbatim ``yaml actions`` entry, validated by the schema's union."""
    from pydantic import TypeAdapter

    from an.ir.schema import Action

    try:
        return TypeAdapter(Action).validate_python(item)
    except ValidationError as e:
        raise SceneMarkdownError(f"actions[{index}] is not a valid action: {e}") from e


def _md_kinds() -> list[str]:
    """The action kinds ``scene.md`` can spell, in registration order."""
    return list(action_kind_names())


def _unknown_md_kind_message(index: int, kind: Any) -> str:
    message = (
        f"actions[{index}].kind must be one of {'/'.join(_md_kinds())}; got {kind!r}"
    )
    if isinstance(kind, str):
        from an.genres import providers_of

        providers = providers_of(kind)
        if providers:
            message += (
                f" — `{kind}` is defined by the genre(s) {list(providers)}, which "
                "are installed but not loaded: call `an.genres.load()` (the CLI "
                "and `an.load(project)` do)"
            )
    return message


def _read_tween_md(item: dict[str, Any], *, index: int) -> Any:
    """``{kind: tween, target, property, to, duration, [from_], [easing]}``."""
    from an.ir import compose as _compose

    target = item["target"]
    property_ = item["property"]
    to = item["to"]
    duration = float(item["duration"])
    from_ = item.get("from_") if "from_" in item else item.get("from")
    # An `easing:` key the author did not write stays UNSET, so the
    # scene's `default_easing` reaches it (an#166); `easing: null` is
    # an explicit linear ramp, so presence — not truthiness — decides.
    return _compose.tween(
        target,
        property_,
        to=to,
        duration=duration,
        from_=from_,
        easing=item["easing"] if "easing" in item else _compose.INHERIT,
    )


def _read_set_md(item: dict[str, Any], *, index: int) -> Any:
    """``{kind: set, target, property, value, [at]}``."""
    from an.ir import compose as _compose

    if "start" in item:
        # A REFUSAL, not an alias. `start` is the wrapper key for
        # actions that HAVE a duration — the parser turns it into
        # `sequence(delay(start), action)`. A `set` is instantaneous,
        # so its time IS `at`, and giving one number two names is how
        # a scene ends up with both.
        #
        # It was silently dropped before an#108: `start` is popped only
        # for kinds registered with `md_start`, and this reader reads `at`
        # alone, so `{kind: set, start: 1.0}` compiled to a swap at t=0. The
        # author sees a lamp that is lit from the first frame and no
        # message anywhere.
        raise SceneMarkdownError(
            f"actions[{index}] is a `set` with `start: {item['start']!r}`, "
            "which does nothing: a `set` is instantaneous and its time "
            f"is `at:`. Write `at: {item['start']!r}`."
        )
    return _compose.set_(
        item["target"],
        item["property"],
        item["value"],
        at=float(item.get("at", 0.0)),
    )


def _write_tween_md(leaf: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "kind": "tween",
        "target": leaf.target,
        "property": leaf.property,
        "to": leaf.to_value,
        "duration": leaf.duration,
    }
    if leaf.from_value is not None:
        entry["from"] = leaf.from_value
    # Written exactly when the author set it — `ease_in_out` included,
    # because under a scene `default_easing` an explicit ease_in_out
    # and an unset easing draw different curves (an#166).
    if "easing" in leaf.model_fields_set:
        entry["easing"] = (
            list(leaf.easing) if isinstance(leaf.easing, tuple) else leaf.easing
        )
    return entry


def _write_set_md(leaf: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "kind": "set",
        "target": leaf.target,
        "property": leaf.property,
        "value": leaf.value,
    }
    if leaf.anchor is not None:
        entry["at"] = anchor_md(leaf.anchor)
    elif leaf.at:
        entry["at"] = leaf.at
    return entry


def _attach_core_md_hooks() -> None:
    """Give the core's ``set`` and ``tween`` (registered by :mod:`an.ir.compose`)
    their ``scene.md`` hooks: this module owns the markdown form."""
    from dataclasses import replace

    from an.ir import compose as _compose  # noqa: F401 — registers the core kinds

    for name, read, write in (
        ("set", _read_set_md, _write_set_md),
        ("tween", _read_tween_md, _write_tween_md),
    ):
        current = action_kind(name)
        if current is not None and current.read_md is None:
            register_action_kind(
                replace(current, read_md=read, write_md=write),
                owner=CORE_OWNER,
                replace=True,
            )


def _extract_yaml_list_block(text: str, label: str) -> list[Any] | None:
    """Parse a ```yaml <label> block whose body is a YAML list."""
    for m in _FENCE_RE.finditer(text):
        lang, lbl, body = m.group(1), m.group(2), m.group(3)
        if lang == "yaml" and lbl == label:
            data = _yaml_of(body, label)
            if data is None:
                return []
            if not isinstance(data, list):
                raise SceneMarkdownError(f"YAML block {label!r} must be a list")
            return data
    return None


# -----------------------------------------------------------------------------
# IR → Markdown
# -----------------------------------------------------------------------------


def ir_to_markdown(scene: SceneIR) -> str:
    """Render a SceneIR back into the structured Markdown form.

    >>> from an.ir.schema import SceneIR, Meta, Shot
    >>> scene = SceneIR(meta=Meta(title="Demo", duration=5.0),
    ...                 timeline=[Shot(id="s1", renderer="cutout", duration=5.0)])
    >>> md = ir_to_markdown(scene)
    >>> "# Demo" in md
    True
    >>> "## Shot s1 (cutout)" in md
    True

    This writes the WHOLE document in the writer's own formatting, and keeps no
    prose (``meta.notes`` is a key of the meta block). Updating an existing
    ``scene.md`` goes through :func:`merge_markdown`, which keeps the author's
    text wherever the content did not change.
    """
    parts: list[str] = [_md_title_line(scene) + "\n"]
    parts.append(_md_fence(_META_FENCE, _md_meta_body(scene)) + "\n")
    world_body = _md_world_body(scene)
    if world_body is not None:
        parts.append(_md_fence(_WORLD_FENCE, world_body) + "\n")

    for shot in scene.timeline:
        parts.append(_md_shot_text(shot))

    return "\n".join(parts).rstrip() + "\n"


#: A fenced block's identity in ``scene.md``: ``(language, label)``.
FenceKey = tuple[str, "str | None"]

_META_FENCE: FenceKey = ("yaml", "meta")
#: The scene's world (ADR 0009), written after the meta block when set.
_WORLD_FENCE: FenceKey = ("yaml", "world")
#: The blocks before the first shot, in the order the writer emits them.
_HEAD_FENCES: tuple[FenceKey, ...] = (_META_FENCE, _WORLD_FENCE)

#: The blocks the writer emits per shot, in the order it emits them.
_SHOT_FENCES: tuple[FenceKey, ...] = (
    ("yaml", "shot"),
    ("yaml", "entities"),
    ("yaml", "actions"),
    ("dialogue", None),
)


def _md_fence(key: FenceKey, body: str) -> str:
    lang, label = key
    opener = f"```{lang} {label}" if label else f"```{lang}"
    return f"{opener}\n{body}\n```"


def _md_title_line(scene: SceneIR) -> str:
    return f"# {_one_line(scene.meta.title) or 'Untitled'}"


def _md_shot_heading(shot: Shot) -> str:
    return f"## Shot {shot.id} ({shot.renderer})"


def _md_meta_body(scene: SceneIR) -> str:
    """The ```yaml meta`` block's body, as the writer spells it."""
    meta_dict: dict[str, Any] = {
        "title": scene.meta.title,
        "author": scene.meta.author,
    }
    # `duration` only when authored (an#557): 0.0 is "unset", and the film's
    # length is what its shots lay out (`an.assemble.film_duration`). Where the
    # writer always put it, so a set value is written byte for byte as before.
    if scene.meta.duration:
        meta_dict["duration"] = scene.meta.duration
    meta_dict |= {
        "fps": scene.meta.fps,
        "resolution": {
            "width": scene.meta.resolution.width,
            "height": scene.meta.resolution.height,
        },
        "default_renderer": scene.meta.default_renderer,
    }
    # Every other field, by `Meta`'s own list and only when set: a field added to
    # `Meta` is written without being named here (an#89 and an#112 are the fields
    # an enumeration forgot).
    rest = [
        name
        for name in type(scene.meta).model_fields
        if name not in meta_dict and name != "duration"
    ]
    meta_dict |= scene.meta.model_dump(
        mode="json", include=set(rest), exclude_defaults=True
    )
    return yaml.safe_dump(meta_dict, sort_keys=False).rstrip()


def _md_world_body(scene: SceneIR) -> str | None:
    """The ```yaml world`` block's body, or ``None`` when the scene has no
    world: written only when set, like every field added after the first
    documents were stored."""
    if scene.world is None:
        return None
    return yaml.safe_dump(
        scene.world.model_dump(exclude_none=True), sort_keys=False
    ).rstrip()


def _md_head_blocks(scene: SceneIR) -> dict[FenceKey, str]:
    """The blocks the writer emits before the first shot."""
    blocks = {_META_FENCE: _md_meta_body(scene)}
    world_body = _md_world_body(scene)
    if world_body is not None:
        blocks[_WORLD_FENCE] = world_body
    return blocks


def _md_shot_blocks(shot: Shot) -> dict[FenceKey, str]:
    """The fenced blocks the writer emits for ``shot``: ``{fence: body}``, in order."""
    blocks: dict[FenceKey, str] = {}
    shot_yaml: dict[str, Any] = {"duration": shot.duration}
    if shot.step_hz is not None:
        shot_yaml["step_hz"] = shot.step_hz
    if shot.camera is not None:
        shot_yaml["camera"] = shot.camera.model_dump(exclude_none=True)
    if shot.options:
        shot_yaml["options"] = shot.options
    if shot.transition is not None:
        shot_yaml["transition"] = shot.transition.model_dump(exclude_defaults=True)
    if shot.sounds:
        shot_yaml["sounds"] = [c.model_dump(exclude_defaults=True) for c in shot.sounds]
    if shot.policy is not None:
        shot_yaml["policy"] = shot.policy
    if shot.viewpoint is not None:  # ADR 0009, same rule
        shot_yaml["viewpoint"] = (
            shot.viewpoint
            if isinstance(shot.viewpoint, str)
            else shot.viewpoint.model_dump(exclude_none=True)
        )
    if shot.joints:  # ADR 0008, same rule
        shot_yaml["joints"] = [j.model_dump(mode="json") for j in shot.joints]
    if shot.solve is not None:
        shot_yaml["solve"] = shot.solve.model_dump(mode="json")
    if shot.continue_from is not None:  # an#542
        shot_yaml["continue"] = shot.continue_from
    blocks[("yaml", "shot")] = yaml.safe_dump(shot_yaml, sort_keys=False).rstrip()
    if shot.entities:
        entities_dump = [
            e.model_dump(exclude_none=True, exclude_defaults=False)
            for e in shot.entities
        ]
        blocks[("yaml", "entities")] = yaml.safe_dump(
            entities_dump, sort_keys=False
        ).rstrip()
    if shot.actions:
        actions_dump = _actions_to_yaml_list(shot.actions)
        if actions_dump:
            blocks[("yaml", "actions")] = yaml.safe_dump(
                actions_dump, sort_keys=False
            ).rstrip()
    if shot.dialogue:
        blocks[("dialogue", None)] = "\n".join(
            _format_dialogue_line(line) for line in shot.dialogue
        )
    return blocks


def _md_shot_text(shot: Shot) -> str:
    """One shot as the writer spells it: heading, then its blocks."""
    parts = [_md_shot_heading(shot) + "\n"]
    parts += [
        _md_fence(key, body) + "\n" for key, body in _md_shot_blocks(shot).items()
    ]
    return "\n".join(parts)


# -----------------------------------------------------------------------------
# Updating an existing scene.md (an#275)
# -----------------------------------------------------------------------------


class MarkdownMergeWarning(UserWarning):
    """``scene.md`` was regenerated whole, losing the author's prose and formatting."""


def _md_canonical(md_text: str) -> str:
    """What ``md_text`` SAYS, in the writer's spelling: the round trip through the IR.

    Two documents with the same canonical form compile to the same scene;
    formatting, comments and prose do not reach it.
    """
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # the author was told when it was read
        return ir_to_markdown(markdown_to_ir(md_text))


def merge_markdown(existing: str, scene: SceneIR) -> str:
    r"""``existing`` updated to say what ``scene`` says, rewriting only what changed.

    The writer (:func:`ir_to_markdown`) re-spells everything — an inline
    mapping becomes block style, ``at: 0.0`` is dropped as a default — and
    keeps no prose, so a store write after a render used to rewrite a file the
    author was still editing (an#275). This keeps the author's text instead:

    - if ``existing`` already says what ``scene`` says (same canonical form,
      :func:`_md_canonical`), it is returned UNCHANGED — the common case, a
      pipeline write that only added JSON-side state (audio, visemes);
    - otherwise only the parts whose content differs are rewritten: the title
      line, the ```yaml meta`` block, a shot's heading, and each of a shot's
      fenced blocks (``shot``, ``entities``, ``actions``, ``dialogue``) one by
      one. A new shot is appended in the writer's form, a removed one is
      dropped with its section. Prose, comments and unknown blocks outside a
      rewritten block are never touched.

    The result is checked: it must read back as ``scene`` does. If the patch
    cannot be made to (an unreadable ``existing``, a duplicated shot id), the
    whole document is regenerated and a :class:`MarkdownMergeWarning` says so.

    >>> from an.ir.schema import SceneIR, Meta, Shot
    >>> md = ("# Demo\n\nPrologue the IR does not hold.\n\n"
    ...       "```yaml meta\ntitle: Demo\nduration: 5\n```\n\n"
    ...       "## Shot s1 (cutout)\n\nShe walks in.\n\n```yaml shot\n{duration: 5}\n```\n")
    >>> scene = markdown_to_ir(md)
    >>> merge_markdown(md, scene) == md  # same content: untouched
    True
    >>> scene.timeline[0].duration = 4.0
    >>> out = merge_markdown(md, scene)
    >>> "Prologue the IR does not hold." in out and "She walks in." in out
    True
    >>> markdown_to_ir(out).timeline[0].duration
    4.0
    """
    target = ir_to_markdown(scene)
    try:
        want = _md_canonical(target)
        if _md_canonical(existing) == want:
            return existing
        old = markdown_to_ir(existing)
    except Exception as e:  # the existing file cannot be read: nothing to keep
        warnings.warn(
            f"scene.md was regenerated from the IR: the existing file could not be "
            f"read ({type(e).__name__}: {e}), so its formatting and prose were not kept.",
            MarkdownMergeWarning,
            stacklevel=2,
        )
        return target
    reason = "a shot id appears twice"
    ids = [s.id for s in old.timeline]
    if len(set(ids)) == len(ids):
        merged = _patch_markdown(existing, old, scene)
        try:
            if _md_canonical(merged) == want:
                return merged
            reason = "the patched file did not read back as the scene"
        except Exception as e:  # noqa: BLE001 - a patch that does not parse
            reason = f"the patched file did not parse ({type(e).__name__}: {e})"
    warnings.warn(
        f"scene.md was regenerated from the IR ({reason}); the author's prose and "
        "formatting were not kept. Please report the scene.md that caused it.",
        MarkdownMergeWarning,
        stacklevel=2,
    )
    return target


_H1_RE = re.compile(r"^# (?!#).*$", re.MULTILINE)


def _fences_in(text: str) -> list[tuple[FenceKey, "re.Match[str]"]]:
    return [((m.group(1), m.group(2)), m) for m in _FENCE_RE.finditer(text)]


def _replace_block(text: str, key: FenceKey, body: str | None) -> str:
    """``text`` with its first ``key`` block's body set to ``body``; removed when
    ``body`` is ``None``. The caller has checked the block exists."""
    m = next(m for k, m in _fences_in(text) if k == key)
    if body is not None:
        return text[: m.start(3)] + body + text[m.end(3) :]
    left, right = text[: m.start()].rstrip("\n"), text[m.end() :].lstrip("\n")
    return left + ("\n\n" + right if right else "\n")


def _insert_block(
    text: str, key: FenceKey, body: str, *, order: tuple[FenceKey, ...]
) -> str:
    """``text`` with a new ``key`` block placed where the writer would put it:
    after the nearest block that precedes it in ``order``, else before the
    nearest that follows it, else at the end of ``text``."""
    fences = _fences_in(text)
    block = _md_fence(key, body)
    rank = order.index(key)
    before = [m for k, m in fences if k in order and order.index(k) < rank]
    if before:
        at = before[-1].end()
        return text[:at] + "\n\n" + block + text[at:]
    after = [m for k, m in fences if k in order and order.index(k) > rank]
    if after:
        at = after[0].start()
        return text[:at] + block + "\n\n" + text[at:]
    stripped = text.rstrip("\n")
    return stripped + ("\n\n" if stripped else "") + block + "\n"


def _patch_blocks(
    text: str,
    old: dict[FenceKey, str],
    new: dict[FenceKey, str],
    *,
    order: tuple[FenceKey, ...],
) -> str:
    """Rewrite, insert or remove each block of ``order`` whose content changed."""
    for key in order:
        if old.get(key) == new.get(key):
            continue
        present = any(k == key for k, _ in _fences_in(text))
        if present:
            text = _replace_block(text, key, new.get(key))
        elif key in new:
            text = _insert_block(text, key, new[key], order=order)
    return text


def _patch_markdown(existing: str, old: SceneIR, new: SceneIR) -> str:
    """The block-level patch :func:`merge_markdown` describes (unchecked)."""
    headings = list(_SHOT_HEADING_RE.finditer(existing))
    cut = headings[0].start() if headings else len(existing)
    head = existing[:cut]

    # The title line and the meta block live before the first shot.
    if _md_title_line(old) != _md_title_line(new) or not _H1_RE.search(head):
        line = _md_title_line(new)
        head = (
            _H1_RE.sub(lambda _: line, head, count=1)  # a title is not a template
            if _H1_RE.search(head)
            else line + "\n\n" + head
        )
    head = _patch_blocks(
        head, _md_head_blocks(old), _md_head_blocks(new), order=_HEAD_FENCES
    )
    if _META_FENCE not in {k for k, _ in _fences_in(head)}:
        title = _H1_RE.search(head)
        at = title.end() if title else 0
        head = (
            head[:at] + "\n\n" + _md_fence(_META_FENCE, _md_meta_body(new)) + head[at:]
        )

    sections: dict[str, tuple[str, str]] = {}
    for i, m in enumerate(headings):
        end = headings[i + 1].start() if i + 1 < len(headings) else len(existing)
        sections[m.group(1)] = (m.group(0), existing[m.end() : end])
    old_shots = {s.id: s for s in old.timeline}

    out = [head]
    for shot in new.timeline:
        if shot.id not in sections:
            if not out[-1].endswith("\n\n"):
                out[-1] = out[-1].rstrip("\n") + "\n\n"
            out.append(_md_shot_text(shot))
            continue
        heading, body = sections[shot.id]
        before = old_shots[shot.id]
        if before.renderer != shot.renderer:  # keep what the match took after it
            heading = _md_shot_heading(shot) + heading[len(heading.rstrip()) :]
        body = _patch_blocks(
            body, _md_shot_blocks(before), _md_shot_blocks(shot), order=_SHOT_FENCES
        )
        out.append(heading + body)
    return "".join(out).rstrip("\n") + "\n"


def _actions_to_yaml_list(actions: list) -> list[dict]:
    """Convert authoring Action objects back to the markdown-friendly dicts.

    A leaf whose registered kind has a ``write_md`` hook (the core's set and
    tween, a genre's leaves such as ``play``) is written in its short form,
    and so is the ``sequence(delay(start), <leaf>)`` wrapper the parser
    produces for a ``start:`` key. Anything else — a ``parallel`` (``stagger``
    builds one), a ``loop``, a nested ``sequence``, a genre leaf with no md
    form — is written VERBATIM, as the action's own JSON form, which the reader
    validates back through the schema. Nothing is ever dropped: scene.md is
    what the JSON is regenerated from on the next md edit (review-244 S4/S5).

    An action whose kind no loaded genre registered — a bare
    ``ExtensionAction``, or a typed genre action built in Python while its
    genre is not registered — is REFUSED, naming the genre that provides it.
    """
    from an.ir.compose import iter_actions
    from an.ir.schema import (
        DelayAction,
        ExtensionAction,
        SequenceAction,
        unregistered_action_kind,
    )

    out: list[dict] = []
    for action in actions:
        for node in iter_actions(action):
            if action_kind(getattr(node, "kind", None) or "") is None:
                raise unregistered_action_kind(str(getattr(node, "kind", None)))
        # Unwrap sequence(delay(start), leaf) → leaf with start.
        start = None
        leaf = action
        if (
            isinstance(action, SequenceAction)
            and len(action.children) == 2
            and isinstance(action.children[0], DelayAction)
        ):
            first = action.children[0]
            start = (
                anchor_md(first.anchor) if first.anchor is not None else first.duration
            )
            leaf = action.children[1]
        if type(leaf) is ExtensionAction:
            leaf = leaf.resolved()
        registered = action_kind(leaf.kind)
        entry = None
        if registered.write_md is not None and (start is None or registered.md_start):
            entry = registered.write_md(leaf)
        if entry is None:
            out.append(_verbatim_action(action))
            continue
        if start is not None:
            entry["start"] = start
        out.append(entry)
    return out


def _verbatim_action(action: Any) -> dict:
    """``action``'s own JSON form, minus the ``name: null`` noise on every node."""

    def strip(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                k: strip(v) for k, v in value.items() if not (k == "name" and v is None)
            }
        if isinstance(value, list):
            return [strip(v) for v in value]
        return value

    if type(action) is not dict:
        action = action.model_dump(mode="json")
    return strip(action)


# -----------------------------------------------------------------------------
# Disk-level sync
# -----------------------------------------------------------------------------


class SceneValidationError(ValueError):
    """A stored scene document is not a valid scene — named, with its source.

    The underlying :class:`pydantic.ValidationError` is kept as ``__cause__``
    (and as ``.validation_error``) so a caller that reports **per field** —
    ``an.validate_schema`` builds one Finding per error, each with its own
    ``loc`` — does not have to choose between naming the document and naming
    the field.
    """

    def __init__(self, message: str, validation_error=None) -> None:
        super().__init__(message)
        self.validation_error = validation_error


def scene_from_json_doc(doc: dict, *, source: str | Path | None = None) -> SceneIR:
    """Validate a stored scene document, **migrating it first** (an#105).

    Every path from stored bytes to a :class:`~an.ir.schema.SceneIR` goes
    through here — the store (read **and** write), ``sync()``'s two json-wins
    branches, and ``an.validate_schema``, which is a read path too because a
    dict or a JSON string handed to it *is* a stored document. A test walks the
    package's AST and fails on any other one. Before it existed, `migrate()` was called with
    `kind="CharacterDescriptor"` at every call site in the tree and with a
    scene at none of them — so a registered scene migration never ran, and
    because `SceneIR` is ``extra="allow"``, a renamed field would have landed
    as a **silent default** on every document already on disk. Registering a
    migration and never running it is worse than not registering one, because
    the registry reads as a promise.

    Three outcomes, three different repairs, so they get three messages:

    - a version this build reads (at or above ``COMPATIBLE_VERSION``, at or
      below ``SCHEMA_VERSION``) is taken **as-is** when no migration is
      registered for it — that is exactly what ``an/base.py`` promises, and a
      loader that demanded an exact match would refuse every stored project the
      day the version is bumped;
    - a version from the future is refused as *written by a newer build*,
      because nobody will ever register a downgrade;
    - anything else — an old version with no path, or a malformed field — is
      refused naming the document.

    Migration happens **on read, with no write-back**: the document on disk
    keeps its old version until something saves the scene, so a migration must
    stay registered for as long as any project might hold that version. That is
    deliberate — a loader that rewrote every file it opened would turn `an
    validate` into a mutation — but it means the registry only ever grows.

    >>> scene_from_json_doc({"version": "0.1.0", "meta": {"title": "t"}}).meta.title
    't'
    >>> scene_from_json_doc({"version": "0.0.1"}, source="ir/scene.json")
    ... # doctest: +IGNORE_EXCEPTION_DETAIL
    Traceback (most recent call last):
    ...
    DocumentMigrationError
    """
    where = str(source) if source is not None else "scene document"
    version = doc.get(SCENE_IR.version_field, SCENE_IR.current_version)
    try:
        migrated = migrate(doc, kind=SCENE_IR.name)
    except DocumentMigrationError as e:
        if readable_without_migration(version, SCENE_IR):
            migrated = dict(doc)  # the declared compat window; read it as it is
        elif (v := version_tuple(version)) is not None and v > version_tuple(
            SCENE_IR.current_version
        ):
            raise DocumentMigrationError(
                f"{where}: written by a newer build (schema {version!r}; this build "
                f"is {SCENE_IR.current_version!r}). Upgrade `an` rather than editing "
                "the document — a downgrade migration is never registered."
            ) from e
        elif v is None:
            raise DocumentMigrationError(
                f"{where}: {SCENE_IR.version_field!r} is {version!r}, which is not a "
                "schema version. Repair the field; the document itself may be fine."
            ) from e
        else:
            raise DocumentMigrationError(f"{where}: {e}") from e
    try:
        return SceneIR.model_validate(migrated)
    except ValidationError as e:
        # Named, like the migration refusal above: the common failure is a
        # corrupt FIELD, and a nameless pydantic traceback is exactly what this
        # boundary exists to replace (an#105 review).
        raise SceneValidationError(f"{where}: {e}", e) from e


#: The scene file a project's commands read when none is named: ``scene.md``,
#: paired with ``ir/scene.json``.
DEFAULT_SCENE_FILE: str = "scene.md"

#: What ``output/<name>.mp4`` (and its render report and shot-cache root) the
#: default scene file renders to. Reserved for it: another scene may not take it.
DEFAULT_OUTPUT_NAME: str = "main"

#: The subfolder under which a scene other than the default keeps its own copy
#: of a per-scene work folder (probes, the live preview), so two scenes that
#: share shot ids never overwrite each other's files (an#554). The default
#: scene keeps the folder itself, as it always did.
PER_SCENE_SUBDIR: str = "scenes"

#: What an output name may be: a file stem that cannot climb out of, or alias,
#: the folder it names (``..``, ``.``, ``a/b``; an#554 review). It starts with a
#: letter, digit or ``_`` (a leading ``-`` reads as a command-line flag) and does
#: not end with ``.`` (Windows drops the dot, so ``a.`` and ``a`` collide).
_OUTPUT_NAME_RE = re.compile(r"\w[\w.-]*(?<!\.)")

#: Files that may be a scene before they have been read (no ``ir/<stem>.json``
#: yet): a render of one would write its output name, so that name is taken.
#: Only these claim a name unread; any other ``.md`` claims its own once a
#: command has read it.
SCENE_FILE_GLOB: str = "scene*.md"


def _output_stem_problem(stem: str) -> str | None:
    """Why ``stem`` cannot be an output name on every platform, or ``None``:
    a Windows device name, a trailing dot (Windows drops it, so ``a.`` is ``a``)
    or a leading dash (read as a command-line flag)."""
    if is_windows_reserved(stem):
        return "is a reserved device name on Windows"
    if stem.endswith("."):
        return "ends with '.', which Windows drops"
    if stem.startswith("-"):
        return "starts with '-', which reads as a command-line flag"
    return None


class SceneFileError(ValueError):
    """A scene file a command was given cannot be used: a bad name, a file
    that is not there, or a name that would overwrite the default scene's
    output. The message says what to do."""


@dataclass(frozen=True)
class SceneFile:
    """One scene of a project, resolved (an#539): its name inside the project,
    its markdown, its JSON twin, and the output name a render of it defaults to.
    Built by :func:`resolve_scene_file`, never by hand."""

    name: str
    md_path: Path
    json_path: Path
    output_name: str

    @property
    def is_default(self) -> bool:
        return self.name == DEFAULT_SCENE_FILE

    @property
    def project_dir(self) -> Path:
        """The project this scene belongs to (the folder holding its ``.md``)."""
        return self.md_path.parent

    def per_scene_dir(self, base: str | Path) -> Path:
        """This scene's copy of the per-scene work folder ``base``: ``base``
        itself for the default scene, ``base/scenes/<stem>`` for another, so
        two scenes sharing shot ids never write the same file (an#554).

        >>> resolve_scene_file("/p", must_exist=False).per_scene_dir("/p/x").as_posix()
        '/p/x'
        >>> sf = resolve_scene_file("/p", "scene.studio.md", must_exist=False)
        >>> sf.per_scene_dir("/p/x").as_posix()
        '/p/x/scenes/scene.studio'
        """
        base = Path(base)
        return base if self.is_default else base / PER_SCENE_SUBDIR / self.md_path.stem

    def output_for(self, output_name: str | None = None) -> str:
        """The output name a render of this scene writes: ``output_name`` when
        given, else :attr:`output_name`. No scene may write another scene's
        default output: not the default scene's ``main``, and not that of another
        scene of the project (:func:`project_scene_files`: ``scene.b.md``'s
        ``scene.b``, an#554). A name must be a plain stem (no ``..``).

        >>> sf = resolve_scene_file("/p", "scene.studio.md", must_exist=False)
        >>> sf.output_for(), sf.output_for("final")
        ('scene.studio', 'final')
        >>> sf.output_for("main")
        Traceback (most recent call last):
        ...
        an.ir.sync.SceneFileError: output name 'main' is the default scene's (scene.md) output; a render of scene.studio.md would overwrite it: pick another --output-name
        >>> sf.output_for("..")  # doctest: +ELLIPSIS
        Traceback (most recent call last):
        ...
        an.ir.sync.SceneFileError: output name '..' must be a file stem ...
        """
        if not output_name:
            return self.output_name
        if not _OUTPUT_NAME_RE.fullmatch(output_name):
            # Not a path, and not `.`/`..`/`.hidden`: a name like those resolves
            # to another output's folder (`render_work/outputs/..` is main's).
            raise SceneFileError(
                f"output name {output_name!r} must be a file stem (letters, digits, "
                "'_', '-' and '.'; not starting with '.' or '-', not ending with "
                "'.'), not a path"
            )
        if problem := _output_stem_problem(output_name):
            raise SceneFileError(
                f"output name {output_name!r} {problem}: pick another --output-name"
            )
        if not self.is_default and output_name.lower() == DEFAULT_OUTPUT_NAME:
            raise SceneFileError(
                f"output name {output_name!r} is the default scene's "
                f"({DEFAULT_SCENE_FILE}) output; a render of {self.name} would "
                "overwrite it: pick another --output-name"
            )
        for other in project_scene_files(self.project_dir, unsynced=True):
            if other.name != self.name and (
                other.output_name.lower() == output_name.lower()
            ):
                raise SceneFileError(
                    f"output name {output_name!r} is the output of the project's "
                    f"other scene file {other.name}; a render of {self.name} would "
                    "overwrite it: pick another --output-name"
                )
        return output_name


def _scene_file_name(project_dir: Path, scene_file: str | Path) -> str:
    """The name of ``scene_file`` inside ``project_dir``; raises
    :class:`SceneFileError` for anything that is not a ``.md`` file directly in it."""
    shape = (
        f"scene file {str(scene_file)!r} must be a .md file directly inside the "
        f"project directory {project_dir} (for example scene.studio.md)"
    )
    spelled = str(scene_file)
    # A backslash is a path separator on Windows (Path sorts it out below); on
    # POSIX it is a legal name character that would be a folder there.
    if ("\\" in spelled and os.sep != "\\") or not spelled.strip():
        raise SceneFileError(shape)
    given = Path(spelled).expanduser()
    if len(given.parts) > 1:  # a path, not a bare name: where does it point?
        if given.parent.resolve() != project_dir.resolve():
            raise SceneFileError(shape)
    name = given.name
    if not name.lower().endswith(".md") or name.startswith("."):
        raise SceneFileError(shape)
    if name != DEFAULT_SCENE_FILE and name.lower() == DEFAULT_SCENE_FILE:
        # On a case-insensitive disk `Scene.md` IS scene.md (two outputs for one
        # scene), on a case-sensitive one it is another file: say which you mean.
        raise SceneFileError(f"{shape}; did you mean {DEFAULT_SCENE_FILE}?")
    return name


def resolve_scene_file(
    project_dir: str | Path,
    scene_file: "str | Path | SceneFile" = DEFAULT_SCENE_FILE,
    *,
    must_exist: bool = True,
) -> SceneFile:
    """Resolve the scene file a command was given (an#539: a project may keep
    several scenes, ``scene.studio.md`` beside ``scene.md``).

    ``scene_file`` is a name inside the project, or a path whose parent is
    the project directory (``proj/scene.studio.md``, an absolute path, a path
    spelled with ``..``). Its JSON twin is ``ir/<stem>.json``; a render of it
    defaults to ``output/<stem>.mp4``, and to ``output/main.mp4`` for the
    default ``scene.md``. Raises :class:`SceneFileError` for a name that is
    not a ``.md`` file directly in the project, for another scene whose stem
    is ``main`` (it would overwrite the default scene's output), and, under
    ``must_exist``, for a named scene that is not there. A missing DEFAULT
    scene is never an error here: a new project has none yet.

    >>> sf = resolve_scene_file("/p", must_exist=False)
    >>> sf.name, sf.md_path.as_posix(), sf.json_path.as_posix(), sf.output_name
    ('scene.md', '/p/scene.md', '/p/ir/scene.json', 'main')
    >>> sf = resolve_scene_file("/p", "/p/../p/scene.studio.md", must_exist=False)
    >>> sf.name, sf.json_path.as_posix(), sf.output_name
    ('scene.studio.md', '/p/ir/scene.studio.json', 'scene.studio')
    >>> resolve_scene_file("/p", "Scene.md", must_exist=False)  # doctest: +ELLIPSIS
    Traceback (most recent call last):
    ...
    an.ir.sync.SceneFileError: scene file 'Scene.md' must be ...; did you mean scene.md?
    >>> resolve_scene_file("/p", "sub/scene.md", must_exist=False)
    Traceback (most recent call last):
    ...
    an.ir.sync.SceneFileError: scene file 'sub/scene.md' must be a .md file directly inside the project directory /p (for example scene.studio.md)
    >>> resolve_scene_file("/p", "main.md", must_exist=False)
    Traceback (most recent call last):
    ...
    an.ir.sync.SceneFileError: scene file 'main.md' would render to output/main.mp4, the default scene's (scene.md) output: rename the file (for example scene.main.md)
    """
    pdir = Path(project_dir).expanduser()
    if isinstance(scene_file, SceneFile):
        # Already resolved (a callee handed the caller's SceneFile, an#554):
        # kept as is when it belongs to this project, re-resolved otherwise.
        if scene_file.project_dir.resolve() == pdir.resolve():
            if must_exist and not scene_file.is_default:
                if not scene_file.md_path.exists():
                    raise SceneFileError(f"no scene file {scene_file.name!r} in {pdir}")
            return scene_file
        scene_file = scene_file.name
    name = _scene_file_name(pdir, scene_file)
    stem = Path(name).stem
    is_default = name == DEFAULT_SCENE_FILE
    if not is_default and stem.lower() == DEFAULT_OUTPUT_NAME:
        raise SceneFileError(
            f"scene file {name!r} would render to output/{DEFAULT_OUTPUT_NAME}.mp4, "
            f"the default scene's ({DEFAULT_SCENE_FILE}) output: rename the file "
            f"(for example scene.{stem}.md)"
        )
    if not is_default and (problem := _output_stem_problem(stem)):
        raise SceneFileError(
            f"scene file {name!r} would render to output/{stem}.mp4, a name that "
            f"{problem}: rename the file"
        )
    md_path = pdir / name
    if must_exist and not is_default and not md_path.exists():
        raise SceneFileError(f"no scene file {name!r} in {pdir}")
    return SceneFile(
        name=name,
        md_path=md_path,
        json_path=pdir / "ir" / f"{stem}.json",
        output_name=DEFAULT_OUTPUT_NAME if is_default else stem,
    )


def project_scene_files(
    project_dir: str | Path, *, unsynced: bool = False
) -> list[SceneFile]:
    """Every scene of the project at ``project_dir`` (an#554): the default
    ``scene.md`` first, when it or its JSON twin is there, then each other
    ``.md`` file directly in the project whose JSON twin ``ir/<stem>.json``
    exists (a scene a command has read: notes and READMEs have none), by name.
    What a project-wide command (``an cache gc``) must account for.

    ``unsynced=True`` also lists the ``scene*.md`` files not read yet (no JSON
    twin): a render of one would claim its output name, so the output-name
    refusal counts them (an#574).

    >>> import tempfile
    >>> with tempfile.TemporaryDirectory() as d:
    ...     p = Path(d)
    ...     (p / "ir").mkdir()
    ...     for name in ("scene.md", "scene.b.md", "README.md", "ir/scene.json", "ir/scene.b.json"):
    ...         _ = (p / name).write_text("")
    ...     _ = (p / "scene.c.md").write_text("")
    ...     [sf.name for sf in project_scene_files(p)]
    ...     [sf.name for sf in project_scene_files(p, unsynced=True)]
    ['scene.md', 'scene.b.md']
    ['scene.md', 'scene.b.md', 'scene.c.md']
    """
    pdir = Path(project_dir).expanduser()
    default = resolve_scene_file(pdir, must_exist=False)
    out = [default] if default.md_path.exists() or default.json_path.exists() else []
    for p in sorted(pdir.glob("*.md")) if pdir.is_dir() else ():
        if p.name == DEFAULT_SCENE_FILE or not p.is_file():
            continue
        try:
            sf = resolve_scene_file(pdir, p.name)
        except SceneFileError:
            continue  # `Scene.md`, `main.md`, `.hidden.md`: not a scene a command reads
        if sf.json_path.exists() or (unsynced and fnmatchcase(p.name, SCENE_FILE_GLOB)):
            out.append(sf)
    return out


#: Which side of a scene's pair holds the scene (``_Side.winner``): nothing
#: there; only one side there; one side newer (by more than
#: :data:`SYNC_MTIME_TOLERANCE_S`); the same age and saying the same thing (the
#: JSON's scene, which carries the pipeline's state); the same age and
#: disagreeing (the Markdown's: the human source of truth, an#411); the same
#: age and a side unreadable.
_Winner = Literal[
    "none",
    "md_only",
    "json_only",
    "md_newer",
    "json_newer",
    "tie_agrees",
    "tie_md",
    "tie_unreadable",
]


@dataclass(frozen=True)
class _Side:
    """Which side of a scene's pair holds the scene, and the scene it holds
    (:func:`_scene_side`). ``scene`` is ``None`` only when neither file is
    there, or on a tie with an unreadable side. ``md_text`` is the Markdown
    as read; the mtimes are set only when both files are there."""

    winner: _Winner
    scene: SceneIR | None = None
    md_text: str | None = None
    md_mtime: float | None = None
    json_mtime: float | None = None


def _json_scene(json_path: Path, md_text: str | None) -> SceneIR:
    """The scene in ``json_path``, its duration unset where the Markdown
    (``md_text``, when there is one) leaves it unwritten."""
    scene = scene_from_json_doc(json.loads(_read_text(json_path)), source=json_path)
    return unset_unwritten_duration(scene, md_text) if md_text is not None else scene


def _scene_side(md_path: Path, json_path: Path) -> _Side:
    """The one decision :func:`sync` and :func:`read_scene` share (an#584):
    the newer of ``md_path`` / ``json_path`` wins, the Markdown on a tie that
    disagrees, and nothing is decided on a tie with an unreadable side. Reads,
    never writes."""
    md_exists, json_exists = md_path.exists(), json_path.exists()
    if not md_exists:
        return (
            _Side("json_only", _json_scene(json_path, None))
            if json_exists
            else _Side("none")
        )
    if not json_exists:
        md_text = _read_text(md_path)
        return _Side("md_only", markdown_to_ir(md_text), md_text)
    md_mtime, json_mtime = md_path.stat().st_mtime, json_path.stat().st_mtime
    skew = json_mtime - md_mtime
    if skew > SYNC_MTIME_TOLERANCE_S:
        scene = _json_scene(json_path, None)  # the JSON first: its error wins
        md_text = _read_text(md_path)
        scene = unset_unwritten_duration(scene, md_text)
        return _Side("json_newer", scene, md_text, md_mtime, json_mtime)
    md_text = _read_text(md_path)
    if skew < -SYNC_MTIME_TOLERANCE_S:
        return _Side("md_newer", markdown_to_ir(md_text), md_text, md_mtime, json_mtime)
    # The same age: the pair the store writes always says the same thing (its
    # merge is checked), so a disagreement here is an edit made OUTSIDE the
    # store within the tolerance -- a `cp -r` then a `sed` in the same second
    # (an#412). The JSON used to win silently, and the next store write then
    # reverted the author's edit in scene.md (an#411).
    try:
        json_scene = _json_scene(json_path, md_text)
        said = _without_unwritten_meta(json_scene, md_text)
        if _md_canonical(md_text) == _md_canonical(ir_to_markdown(said)):
            return _Side("tie_agrees", json_scene, md_text, md_mtime, json_mtime)
        return _Side("tie_md", markdown_to_ir(md_text), md_text, md_mtime, json_mtime)
    except Exception:  # noqa: BLE001 - an unreadable side: the JSON read says why
        return _Side("tie_unreadable", None, md_text, md_mtime, json_mtime)


def sync(
    project_dir: str | Path, scene_file: "str | Path | SceneFile" = DEFAULT_SCENE_FILE
) -> SyncResult:
    """Reconcile a scene's markdown and JSON inside a project directory
    (``scene.md`` and ``ir/scene.json``, or the pair of the ``scene_file`` named;
    a named scene that is not there raises :class:`SceneFileError`).

    The side :func:`_scene_side` picks is written over the other: Markdown is
    the human SSOT, but pipeline stages (audio, lip-sync) write rich state into
    the JSON that the Markdown cannot represent, so a newer JSON is merged into
    the Markdown (an#275: the author's text kept) rather than overwritten, and
    a tie that disagrees is warned about (:class:`SyncTieWarning`). After a
    write over an existing file the two mtimes are equalised, so the next sync
    does not flip.
    """
    resolved = resolve_scene_file(project_dir, scene_file)
    md_path, json_path = resolved.md_path, resolved.json_path
    result = SyncResult()
    side = _scene_side(md_path, json_path)
    if side.winner == "tie_md":
        warnings.warn(
            f"{md_path} and {json_path} have the same modification time but say "
            "different things (an edit made outside `an` within half a second of "
            f"the other file's write); {md_path.name}, the source of truth, was "
            f"taken and ir/{json_path.name} regenerated from it.",
            SyncTieWarning,
            stacklevel=2,
        )
    if side.winner in ("md_only", "md_newer", "tie_md"):
        _write_json(json_path, json.loads(side.scene.model_dump_json()))
        if side.md_mtime is not None:
            os.utime(json_path, (side.md_mtime, side.md_mtime))
        result.wrote_json = True
    elif side.winner == "json_only":
        _write_text(md_path, ir_to_markdown(side.scene))
        result.wrote_md = True
    elif side.winner == "json_newer":
        markdown = merge_markdown(side.md_text, side.scene)  # an#275: the author's text
        if markdown != side.md_text:
            _write_text(md_path, markdown)
        os.utime(md_path, (side.json_mtime, side.json_mtime))
        result.wrote_md = True
    return result


def read_scene(
    project_dir: str | Path, scene_file: "str | Path | SceneFile" = DEFAULT_SCENE_FILE
) -> SceneIR:
    """The scene :func:`sync` followed by a read of the JSON would give, with
    nothing written (an#573): the side :func:`_scene_side` picks. For the
    read-only commands (``an cache info``, ``an cache gc --dry-run``), which
    must leave every file's bytes and mtime as they were; :func:`sync` repairs
    the pair, this reads past a stale one.

    Raises like :func:`sync` for a scene that is not there
    (:class:`SceneFileError`) and for a document that cannot be read.

    >>> import tempfile
    >>> with tempfile.TemporaryDirectory() as d:
    ...     _ = (Path(d) / "scene.md").write_text("# Title\\n")
    ...     read_scene(d).meta.title, (Path(d) / "ir").exists()
    ('Title', False)
    """
    resolved = resolve_scene_file(project_dir, scene_file)
    side = _scene_side(resolved.md_path, resolved.json_path)
    if side.winner == "none":
        raise SceneFileError(
            f"no scene file {resolved.name!r} in {resolved.project_dir}"
        )
    if side.scene is None:  # a tie with an unreadable side: the JSON read says why
        return _json_scene(resolved.json_path, side.md_text)
    return side.scene


class SyncTieWarning(UserWarning):
    """A scene's markdown (``scene.md``) and its JSON twin (``ir/scene.json``)
    had the same age and disagreed."""


_attach_core_md_hooks()
