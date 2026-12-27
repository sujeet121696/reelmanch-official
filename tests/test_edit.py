"""Tests for edit/clips.py — run against the real ffmpeg binary (skipped if
it isn't installed) rather than mocking it, since correctness here is about
ffmpeg argument construction, which a mock can't catch.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from reelmanch.edit.clips import (
    _default_font,
    _has_audio,
    _shown_size,
    _video_stream,
    add_music,
    burn_in_captions,
    concat,
    trim,
)
from reelmanch.edit.errors import EditError
from reelmanch.edit.thumbnail import extract_thumbnail, sample_frames
from reelmanch.edit.vertical import pad_to_vertical
from tests.media import probe_duration

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def _make_clip(path: Path, duration: float = 5.0, color: str = "red") -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:size=64x64:rate=10:duration={duration}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


def test_trim_raises_for_missing_input(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        trim(tmp_path / "nope.mp4", tmp_path / "out.mp4")


def test_trim_cuts_to_requested_duration(tmp_path: Path) -> None:
    src = tmp_path / "src.mp4"
    _make_clip(src, duration=5.0)
    out = tmp_path / "out.mp4"

    trim(src, out, start="1", duration="2")

    assert out.exists()
    assert probe_duration(out) == pytest.approx(2.0, abs=0.3)


def test_trim_fast_mode_also_produces_output(tmp_path: Path) -> None:
    src = tmp_path / "src.mp4"
    _make_clip(src, duration=5.0)
    out = tmp_path / "out.mp4"

    trim(src, out, start="0", duration="2", fast=True)

    assert out.exists()
    assert probe_duration(out) == pytest.approx(2.0, abs=0.5)


def test_concat_requires_at_least_two_inputs(tmp_path: Path) -> None:
    src = tmp_path / "src.mp4"
    _make_clip(src, duration=1.0)

    with pytest.raises(ValueError, match="at least 2"):
        concat([src], tmp_path / "out.mp4")


def test_concat_joins_clips(tmp_path: Path) -> None:
    a = tmp_path / "a.mp4"
    b = tmp_path / "b.mp4"
    _make_clip(a, duration=2.0, color="red")
    _make_clip(b, duration=3.0, color="blue")
    out = tmp_path / "joined.mp4"

    concat([a, b], out)

    assert out.exists()
    assert probe_duration(out) == pytest.approx(5.0, abs=0.3)


def test_trim_reports_clean_error_on_bad_input(tmp_path: Path) -> None:
    # A .mp4 that isn't actually a video ffmpeg can decode.
    fake = tmp_path / "fake.mp4"
    fake.write_bytes(b"not a real video file")

    with pytest.raises(EditError):
        trim(fake, tmp_path / "out.mp4")


def test_burn_in_captions_raises_for_missing_video(tmp_path: Path) -> None:
    srt = tmp_path / "captions.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n", encoding="utf-8")

    with pytest.raises(FileNotFoundError):
        burn_in_captions(tmp_path / "nope.mp4", srt, tmp_path / "out.mp4")


def test_burn_in_captions_raises_for_missing_srt(tmp_path: Path) -> None:
    video = tmp_path / "src.mp4"
    _make_clip(video, duration=1.0)

    with pytest.raises(FileNotFoundError):
        burn_in_captions(video, tmp_path / "nope.srt", tmp_path / "out.mp4")


def test_burn_in_captions_produces_output(tmp_path: Path) -> None:
    video = tmp_path / "src.mp4"
    _make_clip(video, duration=2.0)
    srt = tmp_path / "captions.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nHello world\n", encoding="utf-8")
    out = tmp_path / "out.mp4"

    burn_in_captions(video, srt, out)

    assert out.exists()
    assert probe_duration(out) == pytest.approx(2.0, abs=0.3)


def test_burn_in_captions_handles_an_apostrophe_in_the_path(tmp_path: Path) -> None:
    folder = tmp_path / "creator's clips"
    folder.mkdir()
    video = folder / "src.mp4"
    _make_clip(video, duration=2.0)
    srt = folder / "captions.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nHello world\n", encoding="utf-8")
    out = folder / "out.mp4"

    burn_in_captions(video, srt, out)

    assert out.exists()


def _make_tone(path: Path, duration: float) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}", str(path)],
        check=True,
        capture_output=True,
    )


def _has_audio_stream(path: Path) -> bool:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a",
            "-show_entries",
            "stream=index",
            "-of",
            "csv=p=0",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return bool(result.stdout.strip())


def test_add_music_raises_for_missing_music(tmp_path: Path) -> None:
    video = tmp_path / "video.mp4"
    _make_clip(video, duration=1)
    with pytest.raises(FileNotFoundError):
        add_music(video, tmp_path / "nope.mp3", tmp_path / "out.mp4")


def test_add_music_loops_short_track_to_silent_video_length(tmp_path: Path) -> None:
    video = tmp_path / "silent.mp4"
    _make_clip(video, duration=4)
    music = tmp_path / "tone.mp3"
    _make_tone(music, duration=1.5)  # shorter than the video: must loop
    out = tmp_path / "out.mp4"

    add_music(video, music, out)

    assert _has_audio_stream(out)
    assert abs(probe_duration(out) - 4) < 0.3


def test_add_music_mixes_under_existing_audio(tmp_path: Path) -> None:
    video = tmp_path / "voiced.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:size=64x64:rate=10:duration=3",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=220:duration=3",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(video),
        ],
        check=True,
        capture_output=True,
    )
    music = tmp_path / "tone.mp3"
    _make_tone(music, duration=5)  # longer than the video: must be cut
    out = tmp_path / "out.mp4"

    add_music(video, music, out)

    assert _has_audio_stream(out)
    assert abs(probe_duration(out) - 3) < 0.3


def test_add_music_handles_clip_shorter_than_fade_out(tmp_path: Path) -> None:
    video = tmp_path / "short.mp4"
    _make_clip(video, duration=0.8)
    music = tmp_path / "tone.mp3"
    _make_tone(music, duration=2.0)
    out = tmp_path / "out.mp4"

    add_music(video, music, out, fade_out=1.5)

    assert _has_audio_stream(out)
    assert abs(probe_duration(out) - 0.8) < 0.3


def test_default_font_finds_a_system_font() -> None:
    assert Path(_default_font()).is_file()


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-y", *args], check=True, capture_output=True)


def _size(path: Path) -> tuple[int, int]:
    return _shown_size(_video_stream(path))


def _portrait_phone_clip(path: Path) -> None:
    """Stored 64x36 with a rotation, the way phones save portrait video: shown as 36x64."""
    flat = path.with_name("flat.mp4")
    _ffmpeg("-f", "lavfi", "-i", "testsrc=s=64x36:r=25:d=2", "-pix_fmt", "yuv420p", str(flat))
    _ffmpeg("-display_rotation", "90", "-i", str(flat), "-c", "copy", str(path))


@pytest.mark.parametrize("fast", [False, True])
def test_trim_past_the_end_is_an_error(tmp_path: Path, fast: bool) -> None:
    src = tmp_path / "src.mp4"
    _make_clip(src, duration=2)
    with pytest.raises(EditError, match=r"2\.0 seconds long"):
        trim(src, tmp_path / "out.mp4", start="00:01:00", fast=fast)
    assert not (tmp_path / "out.mp4").exists()


def test_concat_converts_clips_that_differ(tmp_path: Path) -> None:
    wide, phone, sound = (tmp_path / f"{n}.mp4" for n in ("wide", "phone", "sound"))
    _make_clip(wide, duration=2)
    _portrait_phone_clip(phone)
    _ffmpeg(
        "-f", "lavfi", "-i", "testsrc=s=80x60:r=30:d=2", "-f", "lavfi", "-i", "sine=440:d=2",
        "-pix_fmt", "yuv420p", str(sound),
    )  # fmt: skip
    out = concat([wide, phone, sound], tmp_path / "out.mp4")
    assert _size(out) == (64, 64)
    assert probe_duration(out) == pytest.approx(6, abs=0.3)
    assert _has_audio(out)


def test_an_edit_never_overwrites_its_input(tmp_path: Path) -> None:
    a, b = tmp_path / "a.mp4", tmp_path / "b.mp4"
    _make_clip(a, duration=1)
    _make_clip(b, duration=1)
    before = a.read_bytes()
    with pytest.raises(EditError, match="same file"):
        concat([a, b], tmp_path / "." / "a.mp4")
    assert a.read_bytes() == before


def test_burn_in_captions_on_a_portrait_phone_video(tmp_path: Path) -> None:
    phone, srt = tmp_path / "phone.mp4", tmp_path / "c.srt"
    _portrait_phone_clip(phone)
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nHi\n", encoding="utf-8")
    assert _size(burn_in_captions(phone, srt, tmp_path / "out.mp4")) == (36, 64)


def test_vertical_fits_wide_and_very_tall_videos(tmp_path: Path) -> None:
    for name, size in (("wide", "64x36"), ("tall", "36x90")):
        src = tmp_path / f"{name}.mp4"
        _ffmpeg("-f", "lavfi", "-i", f"testsrc=s={size}:r=10:d=1", "-pix_fmt", "yuv420p", str(src))
        out = pad_to_vertical(src, tmp_path / f"{name}-v.mp4", width=90, height=160)
        assert _size(out) == (90, 160)


def test_thumbnail_with_text_and_past_the_end(tmp_path: Path) -> None:
    src = tmp_path / "src.mp4"
    _make_clip(src, duration=2)
    assert extract_thumbnail(src, tmp_path / "t.jpg", "1", "It's here").stat().st_size > 0
    with pytest.raises(EditError, match="past the end"):
        extract_thumbnail(src, tmp_path / "late.jpg", "60")


def test_sample_frames_gives_pictures_and_times_extract_thumbnail_takes(tmp_path: Path) -> None:
    src = tmp_path / "src.mp4"
    _make_clip(src, duration=6)
    frames = sample_frames(src, count=3)
    assert [f.at for f in frames] == ["1.00", "3.00", "5.00"]
    assert all(f.jpeg.startswith(b"\xff\xd8\xff") for f in frames)
    assert extract_thumbnail(src, tmp_path / "t.jpg", frames[-1].at).stat().st_size > 0
    with pytest.raises(FileNotFoundError):
        sample_frames(tmp_path / "nope.mp4")
