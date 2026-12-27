"""Tests for edit/silence.py — run against the real ffmpeg + auto-editor
(skipped without ffmpeg; auto-editor is
a normal dependency, so its absence is a failure), building an actual clip with a silent
section rather than mocking, since correctness here is about whether
auto-editor's own CLI syntax we constructed actually works.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from reelmanch.edit.silence import remove_silence
from tests.media import probe_duration

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="ffmpeg not installed",
)


def _make_clip_with_silence(path: Path) -> None:
    """2s tone, 3s silence, 2s tone — 7s total."""
    audio = path.with_suffix(".wav")
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=1000:duration=2",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=duration=3",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=1000:duration=2",
            "-filter_complex",
            "[0:a][1:a][2:a]concat=n=3:v=0:a=1[a]",
            "-map",
            "[a]",
            str(audio),
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:size=64x64:rate=10:duration=7",
            "-i",
            str(audio),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


def test_remove_silence_raises_for_missing_input(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        remove_silence(tmp_path / "nope.mp4", tmp_path / "out.mp4")


def test_remove_silence_shortens_a_clip_with_a_silent_section(tmp_path: Path) -> None:
    src = tmp_path / "src.mp4"
    _make_clip_with_silence(src)
    out = tmp_path / "out.mp4"

    remove_silence(src, out)

    assert out.exists()
    # 7s original, ~3s of silence cut (minus default margin kept on each side).
    assert probe_duration(out) < 6.0


def test_remove_silence_with_custom_margin_cuts_more(tmp_path: Path) -> None:
    src = tmp_path / "src.mp4"
    _make_clip_with_silence(src)
    default_margin_out = tmp_path / "default.mp4"
    small_margin_out = tmp_path / "small.mp4"

    remove_silence(src, default_margin_out)
    remove_silence(src, small_margin_out, margin="0.05s")

    assert probe_duration(small_margin_out) < probe_duration(default_margin_out)
