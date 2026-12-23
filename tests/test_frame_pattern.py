"""A project folder whose name holds a `%` (an#926): ffmpeg reads the whole path as the pattern."""

import shutil

import pytest

from an.media.frames import ffmpeg_frame_pattern, frame_path

FOLDERS = ["plain", "100%", "50% off", "a%d", "a%06d", "%%", "50%*off"]
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")


@pytest.fixture(params=FOLDERS)
def frames(request, tmp_path):
    from PIL import Image

    folder = tmp_path / request.param / "frames"
    try:
        folder.mkdir(parents=True)
    except OSError:
        pytest.skip("this system has no such folder name")
    for i in range(3):
        Image.new("RGB", (16, 16), (80 * i, 0, 0)).save(frame_path(folder, i))
    return folder


@needs_ffmpeg
def test_the_frames_are_encoded_and_read_back(frames):
    from an.media.gif import to_gif
    from an.media.mp4 import mux_frames
    from an.verify.media import extract_frames

    mux_frames(frames, 5, frames.parent / "a.mp4")
    assert to_gif(frames, frames.parent / "a.gif", source_fps=5).stat().st_size
    out = frames.parent / "out"
    assert len(extract_frames(frames.parent / "a.mp4", out, fps=5)) == 3


def test_a_name_without_a_percent_sign_is_as_it_was(tmp_path):
    assert ffmpeg_frame_pattern("a") == str(frame_path("a", 0)).replace(
        "000000", "%06d"
    )
