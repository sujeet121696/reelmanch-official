"""post.yaml: one video and its texts, defined next to the video file.

    video: my-short-music.mp4          # file for every platform unless `files` overrides it
    files: {youtube: my-short-music.mp4}
    title: Will it fit? #Shorts
    description: |
      ...
    tags: [travel, cabin bag]
    youtube: {category_id: "26", language: en, audio_language: en}
    #   also: playlist_id, made_for_kids: true, paid_promotion: true, related_video_id, and
    #   privacy: public for a post without a time (default: private)
    caption: |                         # Instagram's text; default: the description, or the title
      ...
    threads_text: ...                  # default: the caption or description if it fits in 500
    #   characters, or the title
    ai_label: false                    # the "made with AI" disclosure of every platform
    thumbnail: my-short-thumbnail.png  # optional; YouTube only
    platforms: [youtube]               # default: youtube; also: facebook, instagram,
    #   threads (only together with instagram: it gets its video from there)
    collaborators: {instagram: [mybrand], facebook: ["1234567890"]}   # invited to share the
    #   post: up to 3 Instagram usernames, and Facebook Pages by their ID
    notes: anything for humans (e.g. a pinned comment to post by hand) - ignored by the tool

Paths are relative to the post's folder. Errors are collected and reported together, so a
batch can be fixed in one pass instead of one complaint at a time.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from reelmanch.meta.limits import THREADS_MAX_CHARS, threads_length
from reelmanch.text import split_list
from reelmanch.youtube.limits import text_problems

MANIFEST_NAME = "post.yaml"
PLATFORMS = ("youtube", "facebook", "instagram", "threads")
COLLABORATIVE = ("facebook", "instagram")
_PRIVACY = ("private", "unlisted", "public")


class ManifestError(ValueError):
    """A post.yaml is missing, unreadable, or invalid. `reasons`: the same without its path."""

    def __init__(self, message: str, reasons: str | None = None) -> None:
        super().__init__(message)
        self.reasons = reasons or message


@dataclass(frozen=True)
class YouTubeOptions:
    category_id: str = "24"  # same default as `reelmanch upload` (24 = Entertainment)
    language: str | None = None
    audio_language: str | None = None
    playlist_id: str | None = None
    # None: "no" on upload, and left as it is by `post update`.
    made_for_kids: bool | None = None
    paid_promotion: bool | None = None
    related_video_id: str | None = None
    privacy: str = "private"  # only for a post without a time; a scheduled one becomes public


@dataclass(frozen=True)
class Post:
    folder: Path
    title: str
    description: str
    tags: tuple[str, ...]
    files: dict[str, Path]  # platform -> video file
    platforms: tuple[str, ...]
    ai_label: bool = False
    thumbnail: Path | None = None
    youtube: YouTubeOptions = field(default_factory=YouTubeOptions)
    caption: str = ""
    own_threads_text: str = ""
    collaborators: dict[str, tuple[str, ...]] = field(default_factory=dict)  # by platform

    @property
    def instagram_caption(self) -> str:
        return self.caption or self.description or self.title

    @property
    def threads_text(self) -> str:
        if self.own_threads_text:
            return self.own_threads_text
        text = self.instagram_caption
        return text if threads_length(text) <= THREADS_MAX_CHARS else self.title

    def file_for(self, platform: str) -> Path:
        return self.files[platform]

    def collaborators_on(self, platform: str) -> tuple[str, ...]:
        return self.collaborators.get(platform, ())


def load_post(folder: Path, *, check_files: bool = True) -> Post:
    """Read and validate folder/post.yaml.

    Pass check_files=False when only reading metadata for an already-uploaded
    post (e.g. `post reschedule` after the local video file has been archived).
    """
    path = folder / MANIFEST_NAME
    if not path.is_file():
        raise ManifestError(f"{path} not found.")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ManifestError(f"{path} is not valid YAML: {exc}") from exc
    if not isinstance(raw, dict):
        raise ManifestError(f"{path} must be a mapping of fields.")

    problems: list[str] = []
    known = {
        "video",
        "files",
        "title",
        "description",
        "caption",
        "threads_text",
        "tags",
        "youtube",
        "ai_label",
        "thumbnail",
        "platforms",
        "collaborators",
        "notes",
    }
    for key in sorted(set(raw) - known):
        problems.append(f"unknown field {key!r}")

    platforms_raw = raw.get("platforms") or ["youtube"]
    if isinstance(platforms_raw, str):
        platforms_raw = [platforms_raw]
    platforms = tuple(str(p) for p in platforms_raw)
    for p in platforms:
        if p not in PLATFORMS:
            problems.append(f"platform {p!r} is not supported (supported: {', '.join(PLATFORMS)})")

    if "threads" in platforms and "instagram" not in platforms:
        problems.append("Threads gets its video from Instagram, so also post it to Instagram")

    overrides = raw.get("files") or {}
    if not isinstance(overrides, dict):
        problems.append("'files' must map platform -> file")
        overrides = {}
    files: dict[str, Path] = {}
    for p in platforms:
        name = overrides.get(p) or raw.get("video")
        if not name:
            problems.append(f"no video file for {p} (set 'video' or 'files.{p}')")
            continue
        files[p] = folder / str(name)
        if check_files and not files[p].is_file():
            problems.append(f"video file for {p} not found: {files[p]}")

    title = str(raw.get("title") or "").strip()
    description = str(raw.get("description") or "").strip()
    tags_raw = raw.get("tags") or []
    if isinstance(tags_raw, str):
        tags_raw = split_list(tags_raw)
    tags = tuple(str(t).strip() for t in tags_raw if str(t).strip())

    if "youtube" in platforms:
        if not title:
            problems.append("'title' is required for YouTube")
        problems += text_problems(title, description, tags)

    yt_raw = raw.get("youtube") or {}
    if not isinstance(yt_raw, dict):
        problems.append("'youtube' must be a mapping")
        yt_raw = {}
    flags = ("made_for_kids", "paid_promotion")
    unknown_yt = set(yt_raw) - {
        "category_id",
        "language",
        "audio_language",
        "playlist_id",
        "related_video_id",
        "privacy",
        *flags,
    }
    for key in sorted(unknown_yt):
        problems.append(f"unknown field 'youtube.{key}'")
    for key in flags:
        if not isinstance(yt_raw.get(key), bool | None):
            problems.append(f"'youtube.{key}' must be true or false")
    if yt_raw.get("privacy", "private") not in _PRIVACY:
        problems.append(f"'youtube.privacy' must be one of: {', '.join(_PRIVACY)}")
    youtube = YouTubeOptions(
        category_id=str(yt_raw.get("category_id", "24")),
        language=yt_raw.get("language"),
        audio_language=yt_raw.get("audio_language"),
        playlist_id=yt_raw.get("playlist_id"),
        made_for_kids=yt_raw.get("made_for_kids"),
        paid_promotion=yt_raw.get("paid_promotion"),
        related_video_id=yt_raw.get("related_video_id"),
        privacy=str(yt_raw.get("privacy", "private")),
    )

    ai_label = raw.get("ai_label", False)
    if not isinstance(ai_label, bool):
        problems.append("'ai_label' must be true or false")
        ai_label = False

    collaborators, found = _collaborators(raw.get("collaborators") or {}, platforms)
    problems += found

    thumbnail = folder / str(raw["thumbnail"]) if raw.get("thumbnail") else None
    if check_files and thumbnail and not thumbnail.is_file():
        problems.append(f"thumbnail not found: {thumbnail}")

    if problems:
        raise ManifestError(f"{path}:\n  - " + "\n  - ".join(problems), "; ".join(problems))
    return Post(
        folder=folder,
        title=title,
        description=description,
        tags=tags,
        files=files,
        platforms=platforms,
        ai_label=ai_label,
        thumbnail=thumbnail,
        youtube=youtube,
        caption=str(raw.get("caption") or "").strip(),
        own_threads_text=str(raw.get("threads_text") or "").strip(),
        collaborators=collaborators,
    )


def _collaborators(
    raw: object, platforms: tuple[str, ...]
) -> tuple[dict[str, tuple[str, ...]], list[str]]:
    """The collaborators by platform, and what is wrong with them."""
    if not isinstance(raw, dict):
        return {}, ["'collaborators' must map platform -> list of accounts"]
    found: dict[str, tuple[str, ...]] = {}
    problems = []
    for platform, value in raw.items():
        if platform not in COLLABORATIVE:
            problems.append(f"collaborators only work on {' and '.join(COLLABORATIVE)}")
            continue
        names = split_list(value) if isinstance(value, str) else value
        # A bare number would be a Page ID without its quotes.
        names = [names] if isinstance(names, int) else names or []
        if not isinstance(names, list):
            problems.append(f"'collaborators.{platform}' must be a list")
            continue
        cleaned = (str(n).strip().removeprefix("@") for n in names)
        found[platform] = tuple(dict.fromkeys(n for n in cleaned if n))
        if found[platform] and platform not in platforms:
            problems.append(f"collaborators for {platform}, but the post doesn't go there")
    return found, problems
