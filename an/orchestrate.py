"""Orchestrator: validate → audio → render → verify.

Phase 5 ships ``orchestrate(project_dir, ...)`` — the high-level flow that
ties together validation, audio synthesis, rendering, and verification.
The full iterative edit loop (free-text "make Maya's laugh longer" →
re-render only the affected shot) lives in the ``an`` skill, which calls
into these primitives.

>>> from an.orchestrate import OrchestratorReport
>>> r = OrchestratorReport()
>>> r.success
True
"""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

from an.ir.schema import SceneIR
from an.ir.validate import (
    ValidationReport,
    validate_schema,
    validate_semantic,
)
from an.ir.migrate import DocumentMigrationError
from an.ir.sync import (
    SceneMarkdownError,
    UnknownShotKeyWarning,
    unknown_shot_keys,
    DEFAULT_SCENE_FILE,
    SceneFile,
    SceneFileError,
    SceneValidationError,
    resolve_scene_file,
)
from an.project import Project, load
from an.render import render_project as _render_project
from an.verify._base import Verifier, VerificationReport
from an.verify.layout import LayoutLintVerifier
from an.verify.media_quality import MediaQualityVerifier


@dataclass(slots=True)
class OrchestratorReport:
    """Outcome of an end-to-end orchestrated run."""

    success: bool = True
    output_path: Path | None = None
    validation: ValidationReport | None = None
    verifications: list[VerificationReport] = field(default_factory=list)
    error: str | None = None
    #: The project root, when known: descriptions are compared with their
    #: paths made portable (the render report stores them so; an#309).
    root: Path | None = None

    def merge_verification(self, vr: VerificationReport) -> None:
        """Add ``vr`` — less any finding this report already holds: the render
        report repeats what the pre-render validation found (a synthesized
        line still past its shot), and one finding is reported once (an#309).
        The SAME finding: severity, path, location and description (its paths
        made portable) — so a render that escalates a warning to an error, or
        locates it elsewhere, is reported. ``vr``'s verdict is kept."""
        seen = {self._identity(f) for f in self._findings()}
        fresh = [f for f in vr.findings if self._identity(f) not in seen]
        if len(fresh) != len(vr.findings):
            vr = VerificationReport(passed=vr.passed, findings=fresh)
        self.verifications.append(vr)
        if not vr.passed:
            self.success = False

    def _identity(self, f) -> tuple:
        from an.render import portable_text

        description = f.description
        if self.root is not None:
            description = portable_text(description, root=self.root)
        return (f.severity, f.ir_path, getattr(f, "location", None), description)

    def _findings(self):
        if self.validation is not None:
            yield from self.validation.findings
        for v in self.verifications:
            yield from v.findings


def _shot_block_findings(md_path) -> list[tuple[str, str]]:
    """``(severity, message)`` for what the shot blocks of a scene file say that is
    not read: a key (:func:`an.ir.sync.unknown_shot_keys`), or a block that does not
    parse, which a load does not see once the JSON twin is in step (an#919)."""
    try:
        text = md_path.read_text(encoding="utf-8")
    except (OSError, ValueError):  # no such file, not UTF-8: the load reports these
        return []
    try:
        return [("warning", message) for message in unknown_shot_keys(text)]
    except SceneMarkdownError as e:
        return [("error", f"{md_path.name} does not parse: {e}")]


def validate_project(
    project_dir: str | Path,
    *,
    fps: float | None = None,
    strict_assets: bool = False,
    scene_file: str | Path | SceneFile = DEFAULT_SCENE_FILE,
    fonts_inside: bool = False,
) -> ValidationReport:
    """Schema + semantic validation of the scene at ``project_dir`` (``scene.md``,
    or the project's other ``scene_file``, an#539).

    A ``scene.md`` that does not PARSE — a dialogue line in no accepted shape
    (an#96), a malformed YAML block — is a Finding, not a traceback: `an
    validate` exists to print findings, and it used to be the one tool that
    stack-dumped on the error it should report.

    ``fps`` is the frame rate the render will use when it is not the scene's
    (``an render --fps``): the checks that depend on it (``step_hz``, a line
    heard during a dissolve) use it, as the render will (an#435).

    What loading the scene WARNED about (a retired camera field dropped on
    read, a migration's notice) is a warning finding too (an#454): a Python
    warning is invisible to an agent reading `an validate`'s findings.

    ``strict_assets`` (an#456) judges the scene as ``an render
    --strict-assets`` will: each stage shot is compiled the way the render
    compiles it, refusing stand-ins, and what it refuses is an error on that
    shot; the library pins are checked strictly too.

    ``fonts_inside`` (an#921) is for a project someone else wrote: a font file
    outside the project folder is an error, whichever document or scene file
    names it. A font no shot uses is not read, and not judged.
    """
    from an.stage.text import fonts_kept_inside

    with fonts_kept_inside(project_dir) if fonts_inside else nullcontext():
        return _validated(
            project_dir, fps=fps, strict_assets=strict_assets, scene_file=scene_file
        )


def _validated(
    project_dir: str | Path,
    *,
    fps: float | None,
    strict_assets: bool,
    scene_file: str | Path | SceneFile,
) -> ValidationReport:
    """:func:`validate_project`, in the context that its options ask for."""
    import warnings

    try:
        resolved = resolve_scene_file(project_dir, scene_file)
    except SceneFileError as e:  # a bad name, a missing file: a finding, as below
        report = ValidationReport()
        report.add("error", str(scene_file), str(e))
        return report
    md_name, json_name = resolved.name, f"ir/{resolved.json_path.name}"
    try:
        # Kinds are REPORTED here, as findings, not refused at load.
        with warnings.catch_warnings(record=True) as load_warnings:
            warnings.simplefilter("always")
            project: Project = load(project_dir, check_kinds=False, scene_file=resolved)
    except (DocumentMigrationError, SceneValidationError) as e:
        # NOT "scene.md does not parse": the md may be perfect and the stored
        # JSON from another build. Routing an agent to edit the file that is
        # fine is the failure `Finding.ir_path` exists to prevent (an#105).
        report = ValidationReport()
        report.add("error", json_name, str(e))
        return report
    except ValueError as e:
        report = ValidationReport()
        report.add("error", md_name, f"{md_name} does not parse: {e}")
        return report
    schema_report = validate_schema(project.scene)
    for w in load_warnings:
        if issubclass(w.category, UnknownShotKeyWarning):
            continue  # asked of the text below, whichever side the load took
        if issubclass(w.category, (UserWarning, DeprecationWarning)):
            schema_report.add("warning", md_name, f"reading the scene: {w.message}")
    for severity, message in _shot_block_findings(resolved.md_path):
        schema_report.add(severity, md_name, message)
    _caption_font_findings(project, schema_report)
    # Clock-owned shots (Manim) are judged at their MEASURED length, from the
    # derived store only — validate never renders (an#279).
    from an.measurements import render_context_for, settle_durations

    try:
        scene, measured = settle_durations(
            project.scene, render_context_for(project), render=False
        )
    except Exception as e:  # noqa: BLE001 — a finding, never a traceback
        scene, measured = project.scene, []
        schema_report.add(
            "warning", "timeline", f"measured durations could not be read: {e}"
        )
    for f in measured:
        schema_report.add(f.severity, f.ir_path, f.description, location=f.location)
    semantic_report = validate_semantic(
        scene,
        available_voices=project.mall.get("voices"),
        available_characters=project.mall.get("characters"),
        available_props=project.mall.get("props"),
        available_environments=project.mall.get("environments"),
        available_styles=project.mall.get("styles"),
        available_sounds=project.mall.get("sounds"),
        available_scenes=project.mall.get("scenes"),
        available_library_lock=project.mall.get("library_lock"),
        available_recordings=project.mall.get("recordings"),
        fps=fps,
    )
    report = schema_report.merge(semantic_report)
    _rights_conflict_findings(project, scene, report, strict=strict_assets)
    _voice_casting_findings(scene, project.mall, report)
    if strict_assets:
        _strict_asset_findings(project, scene, report, fps=fps)
    return report


def _caption_font_findings(project: Project, report: ValidationReport) -> None:
    """What the render would refuse of the captions' font before it is opened."""
    from an.captions import CaptionError, _caption_font

    captions = project.scene.meta.captions
    if captions is None:
        return
    try:
        _caption_font(captions, project.root)
    except CaptionError as e:
        report.add("error", "meta/captions", str(e))


#: What `an validate` adds to an uncast voice's message: the refusal is the
#: render's, not validate's.
CASTING_RENDER_NOTE: str = (
    "`an render --strict-assets` refuses it until it is cast; a plain render "
    "speaks it and reports it"
)


def _voice_casting_findings(scene, mall, report: ValidationReport) -> None:
    """An INFO line per voice the scene speaks with that is written in words
    (``notes``) and that nobody chose (an#486), whatever ``strict_assets`` —
    and one per provisional voice (a timing draft's stand-in).

    Info, not a warning or a strict error, on purpose: casting is a step that
    happens AFTER a scene is checked and BEFORE it is rendered. A production
    pack is checked (``an validate --strict-assets``, run by the pack checker,
    whose example pack must check clean) exactly when its voices are still
    words — that is the pack's correct state, not a defect of it. The refusal
    belongs to the render, which is where a wrong voice would be paid for;
    validate says so in the message.
    """
    from an.audio.voice_design import voice_casting
    from an.audio.voices import line_voice_id

    spoken = [
        line_voice_id(line, shot, mall)
        for shot in scene.timeline
        for line in getattr(shot, "dialogue", None) or ()
    ]
    uncast, provisional = voice_casting(spoken, mall.get("voices"))
    for message in uncast:
        report.add("info", "voices", f"{message} ({CASTING_RENDER_NOTE})")
    for message in provisional:
        report.add("info", "voices", message)


def _rights_conflict_findings(
    project: Project, scene, report: ValidationReport, *, strict: bool = False
) -> None:
    """A finding per rights conflict on an asset the scene uses (an#357).

    Inform, don't block: a library version that holds a statement freer than
    the one binding the same bytes is stated beside the stricter, which is
    what `an credits` counts. A warning; an error under ``strict``
    (``--strict-assets``, the user's opt-in), as `an render --strict-assets`
    refuses it (:func:`an.render.render_project`).
    """
    import warnings

    from an.credits import conflict_line, credits_for_scene
    from an.stage.world import lowered_or_same

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # the credits walk's own warnings
            conflicts = credits_for_scene(
                project.mall, lowered_or_same(scene, project.mall)
            ).conflicts
    except Exception as e:  # noqa: BLE001 — a finding, never a traceback
        report.add("warning", "library", f"rights conflicts could not be read: {e}")
        return
    for asset, conflict in conflicts:
        report.add(
            "error" if strict else "warning",
            f"library/{asset}",
            f"rights conflict: {conflict_line(conflict)} (`an credits` counts the "
            "stricter; a relicence in the library resolves it)",
        )


def _strict_asset_findings(
    project: Project, scene, report: ValidationReport, *, fps
) -> None:
    """What ``an render --strict-assets`` refuses, as errors (an#456).

    The SAME compile the stage renderer runs, minus the browser: a stand-in
    (the placeholder rig, the default backdrop) or a recorded substitution
    raises there under ``strict_assets``, so it raises here, and the verdicts
    agree by construction. A shot that already has an error is skipped (its
    error says why it cannot render), and so is a shot no stage renders.
    """
    import warnings

    from an.library.checkout import check_pins_before_render
    from an.stage import STAGE_RENDERER_NAMES
    from an.stage.compile import CutoutCompileError, compile_shot, rendered_compile_args

    try:
        with warnings.catch_warnings():
            warnings.simplefilter(
                "ignore"
            )  # the non-strict pin findings are validate's own
            check_pins_before_render(
                scene, project.mall.get("library_lock"), strict=True
            )
    except Exception as e:  # noqa: BLE001 — a finding, never a traceback
        report.add(
            "error",
            "library",
            f"`an render --strict-assets` refuses the library pins: {e}",
        )
    failing = {
        f.ir_path.split("/")[1]
        for f in report.findings
        if f.severity == "error" and f.ir_path.startswith("timeline/")
    }
    from an.stage.world import lower_scene

    from an.continuity import ContinuityError

    try:
        shots = lower_scene(scene, project.mall, fps=fps).scene.timeline
    except ContinuityError:  # validate reported it; the world still lowers
        try:
            shots = lower_scene(
                scene, project.mall, fps=fps, continues=False
            ).scene.timeline
        except Exception:  # noqa: BLE001 — validate reported it
            shots = scene.timeline
    except Exception:  # noqa: BLE001 — validate reported it; check what it can
        shots = scene.timeline
    for i, shot in enumerate(shots):
        if shot.renderer not in STAGE_RENDERER_NAMES or str(i) in failing:
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter(
                    "ignore"
                )  # non-strict findings are validate's own
                compile_shot(
                    shot,
                    **rendered_compile_args(
                        shot, scene.meta, project.mall, fps=fps, strict_assets=True
                    ),
                )
        except CutoutCompileError as e:
            report.add(
                "error",
                f"timeline/{i}",
                f"`an render --strict-assets` refuses shot {shot.id!r}: {e}",
            )


def render_project(project_dir: str | Path, **kwargs: Any) -> Path:
    """Render the project's scene to a single mp4 under ``output/`` — the
    orchestrator's name for :func:`an.render.render_project`, every keyword
    forwarded.

    It used to re-declare the leaf's parameters, and the two drifted: the CLI
    (`an render`) passed `supersample`, `pix_fmt`, `step_hz` and `language`
    here from the day each flag landed, and this wrapper refused all four with
    a ``TypeError`` — invisible because the CLI test stubbed THIS function
    rather than the leaf (an#98 review). A pass-through cannot drift.
    """
    return _render_project(project_dir, **kwargs)


def orchestrate(
    project_dir: str | Path,
    *,
    output_name: str | None = None,
    scene_file: str | Path | SceneFile = DEFAULT_SCENE_FILE,
    verifiers: Sequence[Verifier] | None = None,
    skip_render: bool = False,
    tts: str | object | None = None,
    lipsync: str | object = "offline",
    parallel: int | str | None = None,
    language: str = "en",
) -> OrchestratorReport:
    """Run the full pipeline. Returns a structured outcome.

    Phases:
      1. Validate (schema + semantic). Hard fail if the schema is broken.
      2. Pre-render verifiers (any that accept ``render=None``).
      3. Render (audio is auto-run inside `render` when needed).
      4. Post-render verifiers.

    ``verifiers`` defaults to ``[LayoutLintVerifier(), MediaQualityVerifier()]``
    — the second one is why `an.verify.media.ssim`'s threshold is load-bearing
    and must not be retuned casually. Pass an empty list
    to skip verification, or include ``HumanInTheLoopVerifier()`` to prompt.
    ``skip_render=True`` runs validation + lint only.

    ``tts`` and ``lipsync`` accept either a provider name string or a
    provider instance — useful for callers (e.g. ``muvid``) that want
    to inject a :class:`cutan.audio.WordTimingsLipSync` driven by their
    own alignment store, instead of letting ``an`` re-transcribe. ``tts``
    defaults to each voice's own provider (an#305), as ``an render`` does.

    ``scene_file`` runs the pipeline on another scene of the project
    (``scene.studio.md``, an#554), and ``output_name`` then defaults to its
    stem, as :func:`an.render.render_project` does (``main`` for ``scene.md``).
    A bad or missing scene file, or an output name another scene owns, fails
    the report at validation, before any work.
    """
    report = OrchestratorReport(root=Path(project_dir))
    if verifiers is None:
        verifiers = [LayoutLintVerifier(), MediaQualityVerifier()]

    # --- 1. validation ------------------------------------------------------
    try:
        resolved = resolve_scene_file(project_dir, scene_file)
        output_name = resolved.output_for(output_name)
    except SceneFileError as e:
        report.success = False
        report.error = f"scene file: {e}"
        return report
    try:
        report.validation = validate_project(project_dir, scene_file=resolved)
    except Exception as e:
        report.success = False
        report.error = f"validation crashed: {e!r}"
        return report
    if not report.validation.passed:
        report.success = False
        report.error = "schema/semantic validation failed"
        return report

    # --- 2. pre-render verifiers (run on IR alone) --------------------------
    project = load(project_dir, scene_file=resolved)
    for v in verifiers:
        try:
            vr = v.verify(project.scene, None)
            report.merge_verification(vr)
        except Exception as e:
            partial = VerificationReport()
            partial.add("warning", f"<{v.name}>", f"verifier crashed pre-render: {e!r}")
            report.merge_verification(partial)

    if skip_render or report.success is False:
        return report

    # --- 3. render ----------------------------------------------------------
    try:
        report.output_path = _render_project(
            project_dir,
            output_name=output_name,
            scene_file=resolved,
            tts=tts,
            lipsync=lipsync,
            language=language,
            parallel=parallel,
        )
    except Exception as e:
        report.success = False
        report.error = f"render failed: {e!r}"
        return report

    # --- 4. post-render verifiers (with the actual mp4) ---------------------
    project = load(project_dir, scene_file=resolved)
    from an.adapters._base import RenderResult

    from an.assemble import film_duration
    from an.measurements import render_context_for, settle_durations

    # The scene AS RENDERED: clock-owned shots at their measured length, from
    # the derived store the render just filled (an#279).
    scene, _ = settle_durations(
        project.scene, render_context_for(project), render=False
    )
    # The DELIVERED length: a dissolve overlaps its shots (an#163), so the
    # film can be shorter than meta.duration's sum of shots.
    rr = RenderResult(mp4_path=report.output_path, duration=film_duration(scene))
    # What the render itself found (a Manim shot's layout warnings, located by
    # file:line; a held last frame) — `render_reports/<output>.json` (an#279).
    report.merge_verification(_render_report(project.mall, output_name))
    for v in verifiers:
        try:
            vr = v.verify(scene, rr)
            report.merge_verification(vr)
        except Exception as e:
            partial = VerificationReport()
            partial.add(
                "warning", f"<{v.name}>", f"verifier crashed post-render: {e!r}"
            )
            report.merge_verification(partial)

    return report


def _render_report(mall, output_name: str) -> VerificationReport:
    """The findings ``an render`` recorded for ``output_name``, as a report."""
    import json

    report = VerificationReport()
    store = mall.get("render_reports")
    if store is None or output_name not in store:
        return report
    for f in json.loads(store[output_name]).get("findings", []):
        report.add(
            f["severity"],
            f["ir_path"],
            f["description"],
            f.get("suggested_fix"),
            location=f.get("location"),
        )
    return report


def iterate(project_dir: str | Path, instruction: str, **kwargs):
    """Apply a free-text edit instruction. Returns an IterateResult.

    Thin re-export for consistency with the rest of the orchestrator surface;
    the real implementation lives in ``an.iterate``.
    """
    from an.iterate import iterate as _iterate

    return _iterate(project_dir, instruction, **kwargs)
