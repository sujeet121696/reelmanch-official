"""Tests for edit/captions.py — run against the real faster-whisper (skipped
if it isn't installed) and the "tiny" model for speed, since correctness
here is about our SRT formatting and error handling, not transcription
quality.
"""

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

from reelmanch.edit.captions import _format_timestamp, transcribe_to_srt
from reelmanch.edit.errors import EditError

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or importlib.util.find_spec("faster_whisper") is None,
    reason="ffmpeg and/or faster-whisper not installed",
)


def _make_silent_clip(path: Path, duration: float = 2.0) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"anullsrc=duration={duration}",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


def test_format_timestamp() -> None:
    assert _format_timestamp(0) == "00:00:00,000"
    assert _format_timestamp(1.5) == "00:00:01,500"
    assert _format_timestamp(3661.234) == "01:01:01,234"


def test_transcribe_to_srt_raises_for_missing_input(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        transcribe_to_srt(tmp_path / "nope.wav", tmp_path / "out.srt")


def test_transcribe_to_srt_says_when_there_is_no_speech(tmp_path: Path) -> None:
    # Getting as far as "no speech" also proves that the whole pipeline runs with
    # the installed package versions.
    audio = tmp_path / "silent.wav"
    _make_silent_clip(audio)
    out = tmp_path / "out.srt"

    with pytest.raises(EditError, match="No speech"):
        transcribe_to_srt(audio, out, model_size="tiny")
    assert not out.exists()


def test_transcribe_to_srt_reports_clean_error_on_bad_input(tmp_path: Path) -> None:
    fake = tmp_path / "fake.wav"
    fake.write_bytes(b"not a real audio file")

    with pytest.raises(EditError):
        transcribe_to_srt(fake, tmp_path / "out.srt", model_size="tiny")
