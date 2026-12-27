"""Number a transcript's lines, so a model picks lines and never invents a time."""

from __future__ import annotations

from dataclasses import dataclass

from reelmanch.edit.captions import _parse_srt


@dataclass(frozen=True)
class Line:
    start: float
    end: float
    text: str


def read_lines(srt_text: str) -> list[Line]:
    """The lines of an SRT transcript in time order; empty if the text isn't SRT."""
    # Windows editors save SRT files with a byte order mark.
    entries = _parse_srt(srt_text.removeprefix("\ufeff").replace("\r\n", "\n"))
    lines = [Line(e.start, e.end, " ".join(e.text.split())) for e in entries if e.text]
    return sorted(lines, key=lambda line: line.start)


def number_lines(lines: list[Line]) -> str:
    return "\n".join(
        f"{i} [{line.start:.0f}s-{line.end:.0f}s] {line.text}" for i, line in enumerate(lines)
    )


def has_words(text: str) -> bool:
    """False for an empty text, or a "..." that a small model copied from its instructions."""
    return any(c.isalnum() for c in text)


def line_number(value: object, lines: list[Line]) -> int | None:
    """A line number from a model's answer, or None if there is no such line."""
    try:
        number = int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError, OverflowError):
        return None
    return number if 0 <= number < len(lines) else None
