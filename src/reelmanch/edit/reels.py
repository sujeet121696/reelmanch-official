"""What a video file is like, for the limits of Facebook and Instagram Reels.

Same subprocess-safety and encoding rules as clips.py.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from reelmanch.edit.clips import (
    _probe_duration,
    _probe_streams,
    _run_ffmpeg,
    _shown_size,
    check_paths,
)
from reelmanch.edit.errors import EditError


@dataclass(frozen=True)
class VideoInfo:
    """What is known about a video. None: not known, so nothing can be said about it."""

    seconds: float | None = None
    width: int | None = None
    height: int | None = None
    size: int | None = None  # bytes
    fps: float | None = None
    codec: str | None = None
    audio_codec: str | None = None
    audio_rate: int | None = None  # Hz


def read_video(path: Path) -> VideoInfo:
    if not path.is_file():
        raise FileNotFoundError(f"File not found: {path}")
    streams = _probe_streams(path)
    video = next((s for s in streams if s["codec_type"] == "video"), None)
    if video is None:
        raise EditError(f"{path} has no video in it.")
    audio = next((s for s in streams if s["codec_type"] == "audio"), None)
    width, height = _shown_size(video)
    top, _, bottom = str(video.get("avg_frame_rate") or "0/0").partition("/")
    return VideoInfo(
        seconds=_probe_duration(path),
        width=width,
        height=height,
        size=path.stat().st_size,
        fps=float(top) / float(bottom) if float(bottom or 0) else None,
        codec=video.get("codec_name"),
        audio_codec=audio.get("codec_name") if audio else None,
        audio_rate=int(audio["sample_rate"]) if audio and audio.get("sample_rate") else None,
    )


def is_upright(width: int, height: int) -> bool:
    """9:16, give or take a rounding to even numbers."""
    return abs(width / height - 9 / 16) < 0.01


def starts_fast(path: Path) -> bool:
    """Whether an MP4 or MOV has its index (moov) before the picture data (mdat), as Instagram
    asks. True for a file whose parts can't be read: then there is nothing to say about it."""
    with path.open("rb") as f:
        while len(head := f.read(8)) == 8:
            size, kind = int.from_bytes(head[:4], "big"), head[4:]
            if kind in (b"moov", b"mdat"):
                return kind == b"moov"
            skip = size - 8
            if size == 1:  # the real size follows in 8 bytes
                skip = int.from_bytes(f.read(8), "big") - 16
            if size == 0 or skip < 0:
                break
            f.seek(skip, 1)
    return True


def make_fast_start(input_path: Path, output_path: Path) -> Path:
    """The same video with its index moved to the front. Nothing is re-encoded."""
    check_paths([input_path], output_path)
    _run_ffmpeg(
        ["-i", str(input_path), "-map", "0:v:0", "-map", "0:a?", "-c", "copy",
         "-movflags", "+faststart", str(output_path)]
    )
    return output_path
