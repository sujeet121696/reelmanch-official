"""What YouTube accepts in a video's title, description, tags and thumbnail.

From developers.google.com/youtube/v3/docs/videos, checked 2026-10-12, and
developers.google.com/youtube/v3/docs/thumbnails/set, checked 2026-12-25.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

TITLE_MAX_CHARS = 100
DESCRIPTION_MAX_BYTES = 5000
TAGS_MAX_CHARS = 500  # together, see tags_size
THUMBNAIL_MAX_BYTES = 50 * 1024 * 1024
_THUMBNAIL_TYPES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n\x1a\n": "image/png"}


def thumbnail_type(path: Path) -> str:
    """The image's MIME type, from its content. Refuses what YouTube wouldn't take."""
    with path.open("rb") as f:
        start = f.read(8)
    mime = next((m for magic, m in _THUMBNAIL_TYPES.items() if start.startswith(magic)), None)
    if mime is None:
        raise ValueError("The thumbnail has to be a JPEG or PNG image.")
    if path.stat().st_size > THUMBNAIL_MAX_BYTES:
        raise ValueError("The thumbnail is over YouTube's 50 MB limit.")
    return mime


def tags_size(tags: Sequence[str]) -> int:
    """Commas count, and a tag with a space is counted with the quotes YouTube adds."""
    return sum(len(t) + (2 if " " in t else 0) for t in tags) + max(len(tags) - 1, 0)


def text_problems(
    title: str | None = None, description: str | None = None, tags: Sequence[str] | None = None
) -> list[str]:
    """Everything YouTube would refuse in the given texts. An empty title is not checked here."""
    problems: list[str] = []
    if title is not None and len(title) > TITLE_MAX_CHARS:
        problems.append(f"title is {len(title)} characters; YouTube allows {TITLE_MAX_CHARS}")
    if description is not None:
        size = len(description.encode("utf-8"))
        if size > DESCRIPTION_MAX_BYTES:
            problems.append(
                f"description is over YouTube's {DESCRIPTION_MAX_BYTES}-byte limit ({size} bytes)"
            )
    for name, text in (("title", title), ("description", description)):
        if text and ("<" in text or ">" in text):
            problems.append(f"{name} contains '<' or '>', which YouTube rejects")
    if tags is not None and tags_size(tags) > TAGS_MAX_CHARS:
        problems.append(
            f"tags add up to {tags_size(tags)} characters; YouTube allows {TAGS_MAX_CHARS}"
        )
    return problems
