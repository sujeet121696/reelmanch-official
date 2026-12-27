"""Generate a YouTube thumbnail image from a local video with ffmpeg.

Pulls a single frame and optionally burns bold title text onto it. Pair
with youtube/upload.py's thumbnail_path argument — this only produces the
image file, it never touches the YouTube API itself.
"""

from __future__ import annotations

import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from reelmanch.edit.clips import (
    _default_font,
    _escape_ffmpeg_path,
    _probe_duration,
    _run_ffmpeg,
    check_paths,
    check_time,
)
from reelmanch.edit.errors import EditError


@dataclass(frozen=True)
class Frame:
    at: str  # seconds, as extract_thumbnail() takes them
    jpeg: bytes  # small, only to look at


def sample_frames(input_path: Path, count: int = 12) -> list[Frame]:
    """Small pictures from evenly spread moments of a video, to choose a thumbnail from."""
    if not input_path.is_file():
        raise FileNotFoundError(f"File not found: {input_path}")
    length = _probe_duration(input_path)
    times = [f"{length * (i + 0.5) / count:.2f}" for i in range(count)]

    with tempfile.TemporaryDirectory() as folder:

        def _read(at: str) -> Frame | None:
            path = Path(folder) / f"{at}.jpg"
            scale = "scale=320:320:force_original_aspect_ratio=decrease"
            _run_ffmpeg(
                ["-ss", at, "-i", str(input_path), "-frames:v", "1", "-vf", scale, str(path)]
            )
            # Sound can go on after the last picture; ffmpeg then writes nothing.
            return Frame(at, path.read_bytes()) if path.is_file() else None

        with ThreadPoolExecutor(max_workers=4) as pool:
            frames = [frame for frame in pool.map(_read, dict.fromkeys(times)) if frame]
    if not frames:
        raise EditError(f"{input_path} has no picture to choose from.")
    return frames


def extract_thumbnail(
    input_path: Path,
    output_path: Path,
    timestamp: str = "00:00:02",
    overlay_text: str | None = None,
    font_path: str | None = None,
    font_size: int = 90,
) -> Path:
    """Grab one frame from input_path at timestamp and write it to output_path.

    timestamp uses ffmpeg's own time syntax (seconds or HH:MM:SS). When
    overlay_text is given, it's burned onto the frame in bold white text
    with a black outline, bottom-centered — pass plain text only, no emoji
    (ffmpeg's drawtext can't render color emoji glyphs).
    """
    check_paths([input_path], output_path)
    check_time(input_path, timestamp)

    args = ["-ss", timestamp, "-i", str(input_path), "-frames:v", "1"]
    text_file: Path | None = None
    if overlay_text:
        # textfile=, not text='...': ffmpeg's filtergraph-argument quoting
        # has no reliable way to escape a literal single quote inline when
        # the command is built programmatically (the shell's 'a'\''b' only
        # works in a shell) - reading the text from a file sidesteps that.
        text_file = Path(
            tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8").name
        )
        text_file.write_text(overlay_text, encoding="utf-8")
        escaped_font = _escape_ffmpeg_path(font_path or _default_font())
        escaped_text_path = _escape_ffmpeg_path(str(text_file))
        vf = (
            f"drawtext=fontfile='{escaped_font}':textfile='{escaped_text_path}':"
            f"fontcolor=white:fontsize={font_size}:borderw=6:bordercolor=black:"
            "x=(w-text_w)/2:y=h-text_h-80"
        )
        args += ["-vf", vf]
    args.append(str(output_path))

    try:
        _run_ffmpeg(args)
    finally:
        if text_file is not None:
            text_file.unlink(missing_ok=True)
    return output_path
