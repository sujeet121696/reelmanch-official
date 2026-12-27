"""Small text helpers used across the CLI, the API and the platform modules."""

from __future__ import annotations


def ascii_only(text: str) -> str:
    """`text` without what a Windows console (cp1252) may be unable to print, such as emoji."""
    return text.encode("ascii", "ignore").decode("ascii")


def split_list(text: str) -> list[str]:
    """The items of a comma-separated text, trimmed, without empty ones."""
    return [item.strip() for item in text.split(",") if item.strip()]
