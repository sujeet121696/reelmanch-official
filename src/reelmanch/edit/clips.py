"""Trim and concatenate local video files with ffmpeg.

Platform-agnostic — operates entirely on local files, no YouTube channel or
credentials involved. Runs before reelmanch upload, never after.

Every ffmpeg invocation uses a list of arguments with shell=False (the
subprocess default) — never a string built by concatenating filenames or
other input, per the subprocess-safety rule in SECURITY.md.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from reelmanch.edit.errors import EditError

_DEFAULT_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\seguisb.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
)


def _default_font() -> str:
    """Return a usable system sans-serif font path for ffmpeg's drawtext filter."""
    for candidate in _DEFAULT_FONT_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    raise EditError(
        "No default system font found for ffmpeg drawtext. Pass font_path explicitly."
    )


def _require_ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe is None:
        raise EditError(
            "ffmpeg not found on PATH. Install it (e.g. `winget install Gyan.FFmpeg` on "
            "Windows), then open a new terminal so PATH picks it up."
        )
    return exe


def _require_ffprobe() -> Path:
    ffmpeg_path = Path(_require_ffmpeg())
    ffprobe_name = ffmpeg_path.stem.replace("ffmpeg", "ffprobe") + ffmpeg_path.suffix
    ffprobe = ffmpeg_path.with_name(ffprobe_name)
    if not ffprobe.exists():
        raise EditError("ffprobe not found next to ffmpeg on PATH - reinstall ffmpeg (full build).")
    return ffprobe


def _run_ffprobe(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(_require_ffprobe()), "-v", "error", *args],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )


def _probe_duration(path: Path) -> float:
    # format=duration, not stream=duration - the stream-level value is
    # unreliable on files with an attached-picture stream.
    result = _run_ffprobe(
        ["-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)]
    )
    try:
        return float(result.stdout.strip())
    except ValueError:
        raise EditError(
            f"ffprobe failed to read {path}'s duration: {result.stderr.strip()}"
        ) from None


def _has_audio(path: Path) -> bool:
    result = _run_ffprobe(
        ["-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", str(path)]
    )
    return bool(result.stdout.strip())


def require_audio(path: Path) -> None:
    if not _has_audio(path):
        raise EditError(f"{path} has no sound.")


def _probe_streams(path: Path) -> list[dict[str, Any]]:
    """What ffprobe knows about each stream; extradata_hash identifies its encoder settings."""
    result = _run_ffprobe(
        ["-show_streams", "-show_data_hash", "md5", "-of", "json", str(path)]
    )
    if result.returncode != 0:
        raise EditError(f"ffprobe failed to read {path}: {result.stderr.strip()}")
    streams: list[dict[str, Any]] = json.loads(result.stdout).get("streams", [])
    return streams


def _video_stream(path: Path) -> dict[str, Any]:
    for stream in _probe_streams(path):
        if stream["codec_type"] == "video":
            return stream
    raise EditError(f"{path} has no video in it.")


def _shown_size(stream: dict[str, Any]) -> tuple[int, int]:
    """Width and height as shown: phones store portrait video sideways plus a rotation."""
    rotation = next(
        (d["rotation"] for d in stream.get("side_data_list", []) if "rotation" in d), 0
    )
    width, height = int(stream["width"]), int(stream["height"])
    return (height, width) if round(float(rotation)) % 180 else (width, height)


def check_paths(inputs: Sequence[Path], output_path: Path) -> None:
    """Refuse missing inputs, a missing output folder, and writing onto an input."""
    for path in inputs:
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")
        if output_path.exists() and output_path.samefile(path):
            raise EditError(f"The output is the same file as an input: {path}. Choose a new name.")
    if not output_path.parent.is_dir():
        raise EditError(f"Output folder not found: {output_path.parent}")


def _run_ffmpeg(args: list[str]) -> None:
    ffmpeg = _require_ffmpeg()
    # encoding/errors explicit, not text=True: Windows' default text-mode
    # encoding is the console's ANSI codepage (cp1252 here), which can't
    # decode ffmpeg's UTF-8 output (filenames, codec names) and would crash
    # a background reader thread instead of raising a catchable error.
    result = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", *args],
        capture_output=True, 
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise EditError(f"ffmpeg failed: {result.stderr.strip()[-2000:]}")


def _escape_ffmpeg_path(path: str) -> str:
    # A filter-graph argument's own syntax treats ':' and '\' specially, so a
    # normal Windows path (drive letter, backslashes) can't be embedded as-is
    # in a -vf/-filter_complex value — forward-slash it and escape the colon.
    # For use inside '...': an apostrophe ends the quote, then \\\' gets a
    # literal ' through both the graph and the option parser, then it reopens.
    # Same technique burn_in_captions() below uses for its srt_path.
    return path.replace("\\", "/").replace(":", "\\:").replace("'", "'\\\\\\''")


def _seconds(time: str) -> float | None:
    """Seconds in "90", "01:30" or "00:01:30.5"; None for ffmpeg's rarer time formats."""
    if not re.fullmatch(r"(\d+:){0,2}\d+(\.\d+)?", time):
        return None
    return sum(float(part) * 60**i for i, part in enumerate(reversed(time.split(":"))))


def check_time(path: Path, time: str) -> None:
    """Refuse a time past the end: ffmpeg may write an empty file and call it a success."""
    seconds = _seconds(time)
    if seconds is not None and seconds >= (length := _probe_duration(path)):
        raise EditError(f"{time} is past the end: the video is {length:.1f} seconds long.")


def trim(
    input_path: Path,
    output_path: Path,
    start: str | None = None,
    duration: str | None = None,
    fast: bool = False,
) -> Path:
    """Cut a clip from input_path into output_path.

    start/duration use ffmpeg's own time syntax directly (seconds, or
    HH:MM:SS[.ms]), e.g. start="90", duration="00:00:45". Omit start to
    begin at 0; omit duration to go to the end of the file.

    Re-encodes by default for a frame-accurate cut (start lands exactly
    where asked, at the cost of a slower encode). Pass fast=True to stream
    copy instead (-c copy) — much faster, but the cut can only land on the
    nearest keyframe, so the actual start may be off by up to a couple of
    seconds depending on the source's keyframe interval.
    """
    check_paths([input_path], output_path)
    if start is not None:
        check_time(input_path, start)

    args: list[str] = []
    if fast and start is not None:
        args += ["-ss", start]  # input-side seek: fast, snapped to a keyframe
    args += ["-i", str(input_path)]
    if not fast and start is not None:
        args += ["-ss", start]  # output-side seek: exact, decodes up to this point
    if duration is not None:
        args += ["-t", duration]
    args += ["-c", "copy"] if fast else ["-c:v", "libx264", "-c:a", "aac"]
    args += [str(output_path)]

    _run_ffmpeg(args)
    return output_path


def concat(input_paths: list[Path], output_path: Path) -> Path:
    """Join clips end-to-end into output_path.

    Clips with identical encoding (e.g. trimmed from the same source) are
    joined without re-encoding, which is fast and lossless. Anything else is
    re-encoded to the first clip's size and frame rate, with black bars where
    the shape differs and silence where a clip has no audio: stream-copying
    mismatched clips "succeeds" but gives a broken video.
    """
    if len(input_paths) < 2:
        raise ValueError("concat needs at least 2 input files.")
    check_paths(input_paths, output_path)

    encodings = [_encoding(path) for path in input_paths]
    if any(e != encodings[0] for e in encodings):
        _concat_reencoded(input_paths, output_path)
        return output_path

    with tempfile.NamedTemporaryFile(
        "w", suffix=".txt", delete=False, encoding="utf-8"
    ) as list_file:
        for path in input_paths:
            escaped = str(path.resolve()).replace("'", "'\\''")
            list_file.write(f"file '{escaped}'\n")
        list_path = Path(list_file.name)

    try:
        _run_ffmpeg(
            ["-f", "concat", "-safe", "0", "-i", str(list_path), "-c", "copy", str(output_path)]
        )
    finally:
        list_path.unlink(missing_ok=True)

    return output_path


def _encoding(path: Path) -> list[tuple[Any, ...]]:
    """What must be equal for clips to be joined without re-encoding."""
    keys = (
        "codec_type",
        "codec_name",
        "width",
        "height",
        "r_frame_rate",
        "time_base",
        "sample_rate",
        "channels",
        "extradata_hash",
        "side_data_list",
    )
    return [tuple(str(s.get(k)) for k in keys) for s in _probe_streams(path)]


def _concat_reencoded(input_paths: Sequence[Path], output_path: Path) -> None:
    first = _video_stream(input_paths[0])
    width, height = (n - n % 2 for n in _shown_size(first))  # libx264 needs even sizes
    numerator, denominator = (int(n) for n in first["avg_frame_rate"].split("/"))
    fps = min(numerator / denominator, 60) if numerator and denominator else 30

    args: list[str] = []
    graph: list[str] = []
    for i, path in enumerate(input_paths):
        _video_stream(path)  # a clear error if there is no picture to join
        args += ["-i", str(path)]
        graph.append(
            f"[{i}:v:0]scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:-1:-1,setsar=1,fps={fps:.3f},format=yuv420p[v{i}]"
        )
        sound = (
            f"[{i}:a:0]aresample=48000,aformat=channel_layouts=stereo"
            if _has_audio(path)
            else f"anullsrc=r=48000:cl=stereo,atrim=0:{_probe_duration(path):.3f}"
        )
        graph.append(f"{sound}[a{i}]")
    pairs = "".join(f"[v{i}][a{i}]" for i in range(len(input_paths)))
    graph.append(f"{pairs}concat=n={len(input_paths)}:v=1:a=1[v][a]")
    _run_ffmpeg(
        [
            *args,
            "-filter_complex",
            ";".join(graph),
            "-map",
            "[v]",
            "-map",
            "[a]",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(output_path),
        ]
    )


def burn_in_captions(
    video_path: Path,
    srt_path: Path,
    output_path: Path,
    font_size: int | None = None,
    margin_v: int = 10,
) -> Path:
    """Hard-burn subtitles from srt_path onto video_path, writing output_path.

    After this, captions are part of the video image itself — not a
    separate, toggleable track. Pair with edit/captions.py's
    transcribe_to_srt() to generate the SRT first.

    video_path's real resolution is probed via ffprobe and passed to the
    subtitles filter as original_size - without it, libass falls back to
    some small internal default script resolution instead of the real
    frame size, so force_style's pixel values (margin_v, font_size) end up
    scaled by a large, unpredictable factor rather than mapping 1:1 to real
    pixels (confirmed by testing: margin_v=110 with no original_size
    rendered roughly 500px off the bottom on a 1920px-tall frame, not
    110px). margin_v is the real-pixel gap between the bottom of the frame
    and the bottom of the caption text (Alignment is always forced to 2 -
    bottom-center) - defaults to 10, i.e. right at the bottom edge with
    just enough clearance not to look clipped.
    """
    check_paths([video_path, srt_path], output_path)

    width, height = _shown_size(_video_stream(video_path))
    escaped = _escape_ffmpeg_path(str(srt_path.resolve()))
    style_parts = [f"Alignment=2,MarginV={margin_v}"]
    if font_size is not None:
        style_parts.append(f"Fontsize={font_size}")
    force_style = ",".join(style_parts)
    vf = f"subtitles='{escaped}':original_size={width}x{height}:force_style='{force_style}'"
    _run_ffmpeg(["-i", str(video_path), "-vf", vf, str(output_path)])
    return output_path


def add_music(
    video_path: Path,
    music_path: Path,
    output_path: Path,
    volume: float = 0.25,
    fade_out: float = 1.5,
) -> Path:
    """Lay music_path under video_path's own audio (or as its only audio, if
    the video is silent), writing output_path.

    The music is looped if it's shorter than the video and cut to the
    video's exact length, with a short fade-in and a fade_out-second fade
    at the end. volume scales the music only (0.25 sits under speech; use
    ~0.6 for a video with no other sound). The picture is stream-copied,
    not re-encoded, so this is fast and lossless for the video track.
    The YouTube Data API can't add music to an uploaded video, so for API
    uploads the music has to be in the file.
    """
    check_paths([video_path, music_path], output_path)

    length = _probe_duration(video_path)
    fade_in = min(0.5, length / 2)
    actual_fade_out = min(fade_out, max(length - fade_in, 0))
    fade_start = max(length - actual_fade_out, 0)
    music = (
        f"[1:a]volume={volume},atrim=0:{length:.3f},asetpts=PTS-STARTPTS,"
        f"afade=t=in:d={fade_in:.3f},afade=t=out:st={fade_start:.3f}:d={actual_fade_out:.3f}"
    )
    if _has_audio(video_path):
        graph = f"{music}[m];[0:a][m]amix=inputs=2:duration=first:normalize=0[a]"
    else:
        graph = f"{music}[a]"
    _run_ffmpeg(
        [
            "-i",
            str(video_path),
            "-stream_loop",
            "-1",
            "-i",
            str(music_path),
            "-filter_complex",
            graph,
            "-map",
            "0:v",
            "-map",
            "[a]",
            "-c:v",
            "copy",
            # YouTube's recommended audio: AAC-LC, 48 kHz, stereo, 384 kbps
            "-c:a",
            "aac",
            "-b:a",
            "384k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-t",
            f"{length:.3f}",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    )
    return output_path
