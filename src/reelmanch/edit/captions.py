"""Local speech-to-text captioning with faster-whisper.

Transcribes a video/audio file entirely locally (no API key, no per-minute
cost) and writes an SRT file — for footage that doesn't already have
script-authored captions from your own pipeline.

Needs the optional "captions" extra: `pip install -e ".[captions]"` — it
pulls in a real ML runtime (ctranslate2), a much bigger install than
everything else in this repo, so it's kept out of the base install.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from reelmanch.edit.clips import require_audio
from reelmanch.edit.errors import EditError

_DEFAULT_MODEL = "small"

_TIMESTAMP_RE = re.compile(
    r"(\d+):(\d{2}):(\d{2}),(\d{3})\s*-->\s*(\d+):(\d{2}):(\d{2}),(\d{3})"
)


def _format_timestamp(seconds: float) -> str:
    """Convert seconds to SRT's HH:MM:SS,mmm timestamp format."""
    total_ms = round(max(seconds, 0) * 1000)
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def _parse_timestamp(h: str, m: str, s: str, ms: str) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


@dataclass
class _SrtEntry:
    start: float
    end: float
    text: str


def _parse_srt(srt_text: str) -> list[_SrtEntry]:
    entries: list[_SrtEntry] = []
    blocks = re.split(r"\n\s*\n", srt_text.strip())
    for block in blocks:
        lines = block.strip().splitlines()
        if len(lines) < 2:
            continue
        match = _TIMESTAMP_RE.search(lines[1])
        if not match:
            continue
        start = _parse_timestamp(*match.group(1, 2, 3, 4))
        end = _parse_timestamp(*match.group(5, 6, 7, 8))
        text = "\n".join(lines[2:]).strip()
        entries.append(_SrtEntry(start, end, text))
    return entries


def _format_srt(entries: list[_SrtEntry]) -> str:
    lines: list[str] = []
    for i, entry in enumerate(entries, 1):
        lines.append(str(i))
        lines.append(f"{_format_timestamp(entry.start)} --> {_format_timestamp(entry.end)}")
        lines.append(entry.text)
        lines.append("")
    return "\n".join(lines)


def transcribe_to_srt(
    input_path: Path,
    output_path: Path,
    model_size: str = _DEFAULT_MODEL,
    language: str | None = None,
) -> Path:
    """Transcribe input_path (video or audio) and write an SRT file to output_path.

    Runs entirely locally via faster-whisper — the first run downloads the
    model from Hugging Face (needs network once; cached under ~/.cache after
    that). language: force a language code (e.g. "hi" for Hindi); omit to
    auto-detect.
    """
    if not input_path.exists():
        raise FileNotFoundError(input_path)

    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise EditError(
            "faster-whisper isn't installed. Install the captions extra: "
            'pip install -e ".[captions]"'
        ) from exc
    require_audio(input_path)

    try:
        model = WhisperModel(model_size, device="cpu", compute_type="int8")
        segments, _info = model.transcribe(str(input_path), language=language)

        # Segments are transcribed one by one as this list is built.
        entries = [_SrtEntry(s.start, s.end, s.text.strip()) for s in segments]
    except Exception as exc:  # faster-whisper/ctranslate2 raise their own varied errors
        raise EditError(f"Transcription failed: {exc}") from exc

    if not entries:
        raise EditError("No speech was found, so there are no captions to write.")
    output_path.write_text(_format_srt(entries), encoding="utf-8", newline="\n")
    return output_path
