"""Change the details of many uploaded videos at once.

Working out a change and sending it are separate steps, so that a person always sees the old and
new values first: `list_videos()` reads the channel, `apply_edit()` only calculates, and
`save_changes()` sends what was confirmed.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace

from googleapiclient.discovery import Resource
from googleapiclient.errors import HttpError

from reelmanch.config import ChannelConfig
from reelmanch.youtube.client import is_quota_error, with_fallback
from reelmanch.youtube.comments import list_channel_videos, normalize_video_id
from reelmanch.youtube.errors import YouTubeAPIError, clean_message
from reelmanch.youtube.upload import (
    VIDEO_DETAILS_PARTS,
    VideoDetails,
    parse_video_details,
    update_video,
    validate_snippet,
)


@dataclass(frozen=True)
class VideoText:
    """The details that can be changed for many videos at once."""

    title: str
    description: str
    tags: tuple[str, ...]
    category_id: str


@dataclass(frozen=True)
class BulkEdit:
    """One edit for many videos. A field left empty changes nothing."""

    find: str = ""  # in the title and description, exact match
    replace: str = ""
    add_to_description: str = ""  # at the end
    add_tags: tuple[str, ...] = ()
    category_id: str = ""


def list_videos(channel: ChannelConfig, video_ids: Sequence[str] = ()) -> list[VideoDetails]:
    """Details of `video_ids`, or of every upload on the channel, newest first.

    Costs 1 quota unit per 50 videos, and as much again to find every upload.
    """
    ids = [normalize_video_id(v) for v in video_ids] or [
        v.id for v in list_channel_videos(channel)
    ]
    found: dict[str, VideoDetails] = {}
    for i in range(0, len(ids), 50):
        batch = ",".join(ids[i : i + 50])

        def _do_list(youtube: Resource, _batch: str = batch) -> dict:
            return youtube.videos().list(part=VIDEO_DETAILS_PARTS, id=_batch).execute()  # type: ignore[no-any-return]

        try:
            items = with_fallback(channel, _do_list).get("items", [])
        except HttpError as exc:
            raise YouTubeAPIError(f"Reading the videos failed: {clean_message(exc)}") from exc
        found.update((item["id"], parse_video_details(item)) for item in items)
    if video_ids:
        missing = [v for v in ids if v not in found]
        if missing:
            raise YouTubeAPIError(f"Not found on YouTube: {', '.join(missing)}.")
    return [found[v] for v in dict.fromkeys(ids) if v in found]


def text_of(video: VideoDetails) -> VideoText:
    return VideoText(video.title, video.description, video.tags, video.category_id)


def apply_edit(text: VideoText, edit: BulkEdit) -> VideoText:
    """`text` after `edit`. Applying the same addition twice adds it once."""
    title, description = text.title, text.description
    if edit.find:
        title = title.replace(edit.find, edit.replace)
        description = description.replace(edit.find, edit.replace)
    addition = edit.add_to_description.strip()
    if addition and addition not in description:
        description = f"{description.rstrip()}\n\n{addition}".lstrip()
    tags = list(text.tags)
    for tag in edit.add_tags:
        if tag.casefold() not in (t.casefold() for t in tags):
            tags.append(tag)
    return replace(
        text,
        title=title,
        description=description,
        tags=tuple(tags),
        category_id=edit.category_id or text.category_id,
    )


def problem_with(text: VideoText) -> str | None:
    """Why YouTube would refuse this text, or None."""
    try:
        validate_snippet(title=text.title, description=text.description, tags=text.tags)
    except ValueError as exc:
        return str(exc)
    return None


@dataclass(frozen=True)
class Change:
    video_id: str
    before: VideoText  # what the person was shown as the current values
    after: VideoText


def save_change(channel: ChannelConfig, change: Change) -> VideoDetails:
    """Send only the fields that differ. Refuses if one of them has changed on YouTube since."""
    before, after = change.before, change.after
    return update_video(
        channel,
        change.video_id,
        title=after.title if after.title != before.title else None,
        description=after.description if after.description != before.description else None,
        tags=after.tags if after.tags != before.tags else None,
        category_id=after.category_id if after.category_id != before.category_id else None,
        expected=before,
    )


def save_changes(
    channel: ChannelConfig,
    changes: Iterable[Change],
    on_result: Callable[[Change, VideoDetails | YouTubeAPIError], None],
) -> None:
    """Save each change and report it. A refused video doesn't stop the others; running out of
    quota does, because every later one would fail too."""
    for change in changes:
        try:
            on_result(change, save_change(channel, change))
        except YouTubeAPIError as exc:
            on_result(change, exc)
            if out_of_quota(exc):
                return


def out_of_quota(exc: YouTubeAPIError) -> bool:
    return isinstance(exc.__cause__, HttpError) and is_quota_error(exc.__cause__)
