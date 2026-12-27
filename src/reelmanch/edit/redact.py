"""Burn solid redaction boxes over on-screen PII in a local video with ffmpeg.

For screen recordings that show real personal data mid-demo (an inbox, an
OTP email, an account settings page). The policy this exists to support:
always scan raw footage for visible email addresses, phone numbers,
OTP/verification codes, etc. before publishing, and cover them here before
any other editing.

A solid opaque box, not a blur: blur strength needed to make small text
truly unreadable is inconsistent and can sometimes be reversed/guessed: a
solid box is unambiguous. Uses ffmpeg's drawbox filter, one filter per
region, chained, each with its own enable='between(t,start,end)', since a
region's on-screen position can change
partway through a video (e.g. a chat panel that auto-scrolls) and each
occurrence needs its own time window rather than one box spanning the
whole clip.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from reelmanch.edit.clips import _run_ffmpeg, check_paths


@dataclass(frozen=True)
class RedactRegion:
    """One rectangular box (top-left x, y and size, in source pixels),
    active only during its own [start, end) window in seconds."""

    x: int
    y: int
    width: int
    height: int
    start: float
    end: float
    color: str = "black"


def redact_regions(video_path: Path, regions: list[RedactRegion], output_path: Path) -> Path:
    """Burn each region's solid box onto video_path during its own time
    window, writing output_path. Audio is copied through unchanged."""
    check_paths([video_path], output_path)
    if not regions:
        raise ValueError("redact_regions needs at least one region.")

    filters = [
        f"drawbox=x={r.x}:y={r.y}:w={r.width}:h={r.height}:"
        f"color={r.color}@1.0:t=fill:enable='between(t,{r.start},{r.end})'"
        for r in regions
    ]
    vf = ",".join(filters)
    _run_ffmpeg(["-i", str(video_path), "-vf", vf, "-c:a", "copy", str(output_path)])
    return output_path
