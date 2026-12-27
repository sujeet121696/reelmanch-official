"""Make a video that fits Shorts and Facebook and Instagram Reels ("Prepare for Reels").

Footage of another shape is not cropped or stretched, which would cut off or distort the
characters. It is padded instead: a blurred, zoomed copy of the same footage fills the frame
behind the untouched original, centered on top.
Same subprocess-safety and encoding rules as clips.py.
"""

from __future__ import annotations

from pathlib import Path

from reelmanch.edit.clips import _run_ffmpeg, check_paths
from reelmanch.edit.errors import EditError
from reelmanch.edit.reels import is_upright, read_video

_DEFAULT_WIDTH = 1080
_DEFAULT_HEIGHT = 1920


def pad_to_vertical(
    input_path: Path,
    output_path: Path,
    width: int = _DEFAULT_WIDTH,
    height: int = _DEFAULT_HEIGHT,
) -> Path:
    """Write a width x height (default 1080x1920) version of input_path.

    Its format is one that Meta takes too (meta/limits.py): H.264 and 48 kHz AAC in an MP4 with
    its index first, 24 to 60 frames a second. The length stays the same.
    """
    check_paths([input_path], output_path)
    if output_path.suffix.lower() != ".mp4":
        raise EditError("The result has to be an .mp4 file.")
    info = read_video(input_path)
    assert info.width and info.height
    fps = info.fps if info.fps and 24 <= info.fps <= 60 else 30
    if is_upright(info.width, info.height):
        picture = f"[0:v:0]scale={width}:{height}"
    else:
        picture = (
            f"[0:v:0]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},gblur=sigma=20[bg];"
            f"[0:v:0]scale={width}:{height}:force_original_aspect_ratio=decrease:"
            f"force_divisible_by=2[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2"
        )
    _run_ffmpeg(
        [
            "-i",
            str(input_path),
            "-filter_complex",
            f"{picture},setsar=1,fps={fps:.5g},format=yuv420p[v]",
            "-map",
            "[v]",
            "-map",
            "0:a:0?",
            "-c:v",
            "libx264",
            "-crf",
            "20",
            "-maxrate",  # Instagram takes up to 25 Mbps
            "20M",
            "-bufsize",
            "40M",
            "-c:a",
            "aac",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    )
    return output_path
