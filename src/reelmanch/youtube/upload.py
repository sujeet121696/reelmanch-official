"""Upload a local video file to a YouTube channel via the Data API."""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from googleapiclient.discovery import Resource
from googleapiclient.errors import HttpError
from googleapiclient.http import HttpRequest, MediaFileUpload

from reelmanch.config import ChannelConfig
from reelmanch.youtube.client import with_fallback as _with_fallback
from reelmanch.youtube.comments import list_channel_videos, normalize_video_id
from reelmanch.youtube.errors import (
    CONNECTION_ERRORS,
    PartialUploadError,
    UploadOutcomeUnknownError,
    YouTubeAPIError,
    clean_message,
)
from reelmanch.youtube.limits import text_problems, thumbnail_type

if TYPE_CHECKING:
    from reelmanch.youtube.bulk import VideoText

VALID_PRIVACY = {"private", "unlisted", "public"}


def validate_snippet(
    *,
    title: str | None = None,
    description: str | None = None,
    tags: Sequence[str] | None = None,
) -> None:
    if title is not None and not title.strip():
        raise ValueError("Title cannot be empty.")
    problems = text_problems(title, description, tags)
    if problems:
        raise ValueError(f"{problems[0][0].upper()}{problems[0][1:]}.")


# Sent in pieces, not in one request (chunksize=-1): google-api-python-client asks for the wrong
# byte range when it resumes a one-request upload. Must be a multiple of 256 KiB.
_CHUNK_SIZE = 16 * 1024 * 1024
# Waits (seconds) before each attempt to resume an upload that broke off.
_RESUME_WAITS = (2, 4, 8, 16, 32)


def parse_publish_at(value: str) -> datetime:
    """Parse a user-supplied ISO 8601 datetime for scheduled publishing.

    Requires an explicit timezone (offset or "Z") — a naive datetime would be
    ambiguous about which timezone the scheduled time means.
    """
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(
            f"Invalid schedule time {value!r}. Use ISO 8601 with a timezone, "
            "e.g. 2026-09-20T18:30:00+05:30 or 2026-09-20T13:00:00Z."
        ) from exc
    if parsed.tzinfo is None:
        raise ValueError(
            f"Schedule time {value!r} has no timezone. Add one, e.g. "
            "2026-09-20T18:30:00+05:30 or 2026-09-20T13:00:00Z."
        )
    return parsed


def _send(request: HttpRequest) -> str:
    """Run a resumable videos.insert to the end and return the new video's ID.

    After a server error or a lost connection it resumes: next_chunk() first asks YouTube how
    much it has, so nothing is sent twice and a video that did arrive is recognised. If that
    keeps failing the video may exist, hence UploadOutcomeUnknownError. An HttpError means
    YouTube refused the upload and created nothing.
    """
    waits = iter(_RESUME_WAITS)
    interrupted = False  # broke off after the upload session opened: the video may exist
    while True:
        try:
            status, response = request.next_chunk()
        except (HttpError, *CONNECTION_ERRORS) as exc:
            refused = isinstance(exc, HttpError) and exc.resp.status < 500
            interrupted = interrupted or (not refused and request.resumable_uri is not None)
            wait = None if refused else next(waits, None)
            if wait is not None:
                print(f"  connection problem, resuming in {wait}s...")
                time.sleep(wait)
                continue
            if interrupted:
                raise UploadOutcomeUnknownError(
                    "The upload broke off and YouTube did not confirm it, so the video may be "
                    "on the channel. Check YouTube Studio before uploading it again."
                ) from exc
            if isinstance(exc, HttpError):
                raise
            raise YouTubeAPIError(f"Could not reach YouTube: {exc}") from exc
        if response is not None:
            return response["id"]  # type: ignore[no-any-return]
        # YouTube confirmed this piece and is waiting for the next: nothing exists yet.
        waits, interrupted = iter(_RESUME_WAITS), False
        print(f"  uploading... {int(status.progress() * 100)}%")


def upload_video(
    channel: ChannelConfig,
    video_path: Path,
    title: str,
    description: str = "",
    tags: Sequence[str] = (),
    category_id: str = "24",  # 24 = Entertainment; see YouTube's videoCategories.list
    privacy_status: str = "private",
    thumbnail_path: Path | None = None,
    playlist_id: str | None = None,
    publish_at: datetime | None = None,
    contains_synthetic_media: bool = False,
    has_paid_promotion: bool = False,
    default_language: str | None = None,
    default_audio_language: str | None = None,
    related_video_id: str | None = None,
    made_for_kids: bool = False,
) -> str:
    """Upload video_path to `channel`, returning the new video's ID.

    Defaults to privacy_status="private" on purpose — review before publishing
    rather than have a scripting mistake go public.

    If `publish_at` is given, the video is scheduled: YouTube requires the
    video be private until then, so privacy_status is forced to "private"
    regardless of what was passed, and publish_at must be in the future.

    contains_synthetic_media maps to Studio's "Altered or synthetic content"
    disclosure — it's about REALISTIC content (a real person appearing to
    say/do something they didn't, altered real footage, a realistic scene
    that didn't happen), not stylized/cartoon AI content, so it defaults to
    False. has_paid_promotion maps to Studio's "Paid promotion" toggle,
    default_language/default_audio_language to "Title and description
    language" / "Video language" (BCP-47 codes, e.g. "hi" for Hindi) — all
    four are left unset by the API otherwise, which Studio then shows as an
    open, unanswered question on the video.

    made_for_kids is Studio's required "Is this video made for kids?" answer.

    related_video_id links this upload to another of your own videos (e.g.
    a Short linking to its full episode) - accepts a bare ID or a full
    URL. There's no dedicated API field for this (cards and end screens
    aren't settable via the Data API at all, Studio-only), so it's added
    as a plain link at the very top of the description, above YouTube's
    "show more" fold where it stays visible without a click.
    """
    if not video_path.exists():
        raise FileNotFoundError(video_path)
    if privacy_status not in VALID_PRIVACY:
        raise ValueError(f"privacy_status must be one of {sorted(VALID_PRIVACY)}")
    if publish_at is not None:
        if publish_at <= datetime.now(UTC):
            raise ValueError(f"Schedule time {publish_at.isoformat()!r} must be in the future.")
        privacy_status = "private"
    if related_video_id:
        related_id = normalize_video_id(related_video_id)
        description = f"Related video: https://youtu.be/{related_id}\n\n{description}"
    validate_snippet(title=title, description=description, tags=tags)

    status_body: dict[str, object] = {
        "privacyStatus": privacy_status,
        "selfDeclaredMadeForKids": made_for_kids,
        "containsSyntheticMedia": contains_synthetic_media,
    }
    if publish_at is not None:
        status_body["publishAt"] = (
            publish_at.astimezone(UTC).isoformat().replace("+00:00", "Z")
        )

    snippet_body: dict[str, object] = {
        "title": title,
        "description": description,
        "tags": list(tags),
        "categoryId": category_id,
    }
    if default_language:
        snippet_body["defaultLanguage"] = default_language
    if default_audio_language:
        snippet_body["defaultAudioLanguage"] = default_audio_language

    body = {
        "snippet": snippet_body,
        "status": status_body,
        "paidProductPlacementDetails": {"hasPaidProductPlacement": has_paid_promotion},
    }

    def _do_insert(youtube: Resource) -> str:
        # A fresh MediaFileUpload/request per attempt - if one credential
        # profile's quota rejects this partway through the chunk loop, the
        # retry with the next profile starts the resumable session over
        # rather than trying to hand off a session between two different
        # OAuth identities, which isn't possible.
        media = MediaFileUpload(
            str(video_path), chunksize=_CHUNK_SIZE, resumable=True, mimetype="video/*"
        )
        request = youtube.videos().insert(
            part="snippet,status,paidProductPlacementDetails", body=body, media_body=media
        )
        return _send(request)

    try:
        video_id = _with_fallback(channel, _do_insert, quota="upload")
    except HttpError as exc:
        raise YouTubeAPIError(f"YouTube rejected the upload: {clean_message(exc)}") from exc

    if publish_at is not None:
        scheduled_for = status_body["publishAt"]
        print(f"Scheduled for {scheduled_for}: https://youtu.be/{video_id} (private until then)")
    else:
        print(f"Uploaded: https://youtu.be/{video_id}")

    # The video exists from here on, so whatever goes wrong must carry its ID.
    if thumbnail_path:
        try:
            set_thumbnail(channel, video_id, thumbnail_path)
        except Exception as exc:
            raise PartialUploadError(
                video_id, "thumbnail", f"Video uploaded ({video_id}), but {exc}"
            ) from exc

    if playlist_id:
        try:
            add_to_playlist(channel, video_id, playlist_id)
        except Exception as exc:
            raise PartialUploadError(
                video_id, "playlist", f"Video uploaded ({video_id}), but {exc}"
            ) from exc

    return video_id


def _kept_status(current_status: dict) -> dict[str, object]:
    """The status fields to send back unchanged in a status update.

    These carry a non-default value (true) that the API omits from a read
    when at its zero-value default (false) but NOT when true - confirmed by
    a real regression: an earlier version of this code that
    only round-tripped privacyStatus/publishAt/selfDeclaredMadeForKids
    silently flipped embeddable and publicStatsViewable from true to false
    on a live video, since status().update() replaces the whole part with
    whatever's sent. containsSyntheticMedia is NOT here: the API accepts it
    on write but never returns it on read, so callers must pass it themselves.
    """
    return {
        field: current_status[field]
        for field in ("selfDeclaredMadeForKids", "embeddable", "publicStatsViewable", "license")
        if field in current_status
    }


def _read_video(channel: ChannelConfig, video_id: str, parts: str) -> dict:
    """The `parts` (comma-separated) of one video on `channel`, as the API returns them."""

    def _do_list(youtube: Resource) -> dict:
        return youtube.videos().list(part=parts, id=video_id).execute()  # type: ignore[no-any-return]

    try:
        items = _with_fallback(channel, _do_list).get("items", [])
    except HttpError as exc:
        raise YouTubeAPIError(f"Reading video {video_id} failed: {clean_message(exc)}") from exc
    if not items:
        raise YouTubeAPIError(f"Video {video_id} not found on this channel.")
    return items[0]  # type: ignore[no-any-return]


def _write_video(channel: ChannelConfig, body: dict[str, object]) -> None:
    """Send `body`: the video's "id", and each part to replace."""
    parts = ",".join(part for part in body if part != "id")

    def _do_update(youtube: Resource) -> object:
        return youtube.videos().update(part=parts, body=body).execute()

    try:
        _with_fallback(channel, _do_update)
    except HttpError as exc:
        raise YouTubeAPIError(f"Updating {body['id']} failed: {clean_message(exc)}") from exc


def _changed_status(
    video_id: str,
    current: dict,
    *,
    publish_at: datetime | None = None,
    contains_synthetic_media: bool | None = None,
    made_for_kids: bool | None = None,
) -> dict[str, object]:
    """The whole status part to send: `current` with only the given fields changed."""
    privacy = current.get("privacyStatus", "private")
    if publish_at is not None and privacy != "private":
        raise YouTubeAPIError(
            f"Video {video_id} is {privacy}, not private - "
            "rescheduling would take it off the air until the new time."
        )
    status: dict[str, object] = {**_kept_status(current), "privacyStatus": privacy}
    if publish_at is not None:
        status["publishAt"] = publish_at.astimezone(UTC).isoformat().replace("+00:00", "Z")
    elif current.get("publishAt"):
        status["publishAt"] = current["publishAt"]
    if contains_synthetic_media is not None:
        status["containsSyntheticMedia"] = contains_synthetic_media
    if made_for_kids is not None:
        status["selfDeclaredMadeForKids"] = made_for_kids
    return status


def reschedule_video(
    channel: ChannelConfig,
    video_id: str,
    publish_at: datetime,
    *,
    contains_synthetic_media: bool | None = None,
) -> None:
    """Change an already-uploaded video's publish time. The video must be private.

    containsSyntheticMedia can't be read back, so pass the video's AI label as
    contains_synthetic_media to be sure it is kept; left as None, it isn't sent and
    YouTube decides what to keep.
    """
    if publish_at <= datetime.now(UTC):
        raise ValueError(f"Schedule time {publish_at.isoformat()!r} must be in the future.")
    video_id = normalize_video_id(video_id)
    current = _read_video(channel, video_id, "status").get("status", {})
    status = _changed_status(
        video_id,
        current,
        publish_at=publish_at,
        contains_synthetic_media=contains_synthetic_media,
    )
    _write_video(channel, {"id": video_id, "status": status})
    print(f"Rescheduled {video_id} for {status['publishAt']}")


@dataclass(frozen=True)
class VideoDetails:
    id: str
    title: str
    description: str
    tags: tuple[str, ...]
    category_id: str
    privacy: str
    publish_at: datetime | None
    default_language: str | None
    default_audio_language: str | None
    has_paid_promotion: bool


VIDEO_DETAILS_PARTS = "snippet,status,paidProductPlacementDetails"


def parse_video_details(item: dict) -> VideoDetails:
    """One item of a videos.list answer that asked for VIDEO_DETAILS_PARTS."""
    snippet = item.get("snippet", {})
    status = item.get("status", {})
    placement = item.get("paidProductPlacementDetails", {})
    at = status.get("publishAt")
    return VideoDetails(
        id=item["id"],
        title=snippet.get("title", ""),
        description=snippet.get("description", ""),
        tags=tuple(snippet.get("tags") or ()),
        category_id=str(snippet.get("categoryId", "24")),
        privacy=status.get("privacyStatus", ""),
        publish_at=datetime.fromisoformat(at.replace("Z", "+00:00")) if at else None,
        default_language=snippet.get("defaultLanguage"),
        default_audio_language=snippet.get("defaultAudioLanguage"),
        has_paid_promotion=bool(placement.get("hasPaidProductPlacement", False)),
    )


def get_video_details(channel: ChannelConfig, video_id: str) -> VideoDetails:
    """Read editable metadata and schedule state for one video on `channel`."""
    video_id = normalize_video_id(video_id)
    return parse_video_details(_read_video(channel, video_id, VIDEO_DETAILS_PARTS))


def update_video(
    channel: ChannelConfig,
    video_id: str,
    *,
    title: str | None = None,
    description: str | None = None,
    tags: Sequence[str] | None = None,
    category_id: str | None = None,
    default_language: str | None = None,
    default_audio_language: str | None = None,
    contains_synthetic_media: bool | None = None,
    has_paid_promotion: bool | None = None,
    made_for_kids: bool | None = None,
    publish_at: datetime | None = None,
    thumbnail_path: Path | None = None,
    playlist_id: str | None = None,
    expected: VideoText | None = None,
) -> VideoDetails:
    """Update metadata, compliance fields, schedule, thumbnail, or playlist on an existing video.

    Always reads the video's current snippet/status first and round-trips untouched fields so
    `videos().update` never blanks title/description/tags or flips embeddable/stats flags.
    `publish_at` is only allowed when the video is currently private. With `expected`, the values
    a person saw before confirming, it refuses to overwrite a text that has changed since.
    """
    if all(
        v is None
        for v in (
            title,
            description,
            tags,
            category_id,
            default_language,
            default_audio_language,
            contains_synthetic_media,
            has_paid_promotion,
            made_for_kids,
            publish_at,
            thumbnail_path,
            playlist_id,
        )
    ):
        raise ValueError("update_video needs at least one field to change.")
    validate_snippet(title=title, description=description, tags=tags)
    if publish_at is not None and publish_at <= datetime.now(UTC):
        raise ValueError(f"Schedule time {publish_at.isoformat()!r} must be in the future.")

    video_id = normalize_video_id(video_id)
    parts: list[str] = []
    if any(
        v is not None
        for v in (title, description, tags, category_id, default_language, default_audio_language)
    ):
        parts.append("snippet")
    if any(v is not None for v in (contains_synthetic_media, made_for_kids, publish_at)):
        parts.append("status")
    if has_paid_promotion is not None:
        parts.append("paidProductPlacementDetails")

    if parts:
        resource = _read_video(channel, video_id, ",".join(parts))
        body: dict[str, object] = {"id": video_id}
        if "snippet" in parts:
            cur = resource.get("snippet", {})
            if expected is not None:
                now = parse_video_details(resource)
                seen = (
                    (title, now.title, expected.title),
                    (description, now.description, expected.description),
                    (tags, now.tags, expected.tags),
                    (category_id, now.category_id, expected.category_id),
                )
                if any(new is not None and value != old for new, value, old in seen):
                    raise YouTubeAPIError(
                        f"Video {video_id} was changed on YouTube after it was loaded here. "
                        "Load it again and check the change."
                    )
            snippet: dict[str, object] = {
                "title": cur["title"] if title is None else title,
                "description": (
                    cur.get("description", "") if description is None else description
                ),
                "tags": cur.get("tags", []) if tags is None else list(tags),
                "categoryId": cur["categoryId"] if category_id is None else category_id,
            }
            lang = cur.get("defaultLanguage") if default_language is None else default_language
            audio = (
                cur.get("defaultAudioLanguage")
                if default_audio_language is None
                else default_audio_language
            )
            if lang:
                snippet["defaultLanguage"] = lang
            if audio:
                snippet["defaultAudioLanguage"] = audio
            body["snippet"] = snippet

        if "status" in parts:
            body["status"] = _changed_status(
                video_id,
                resource.get("status", {}),
                publish_at=publish_at,
                contains_synthetic_media=contains_synthetic_media,
                made_for_kids=made_for_kids,
            )

        if "paidProductPlacementDetails" in parts:
            body["paidProductPlacementDetails"] = {
                "hasPaidProductPlacement": has_paid_promotion
            }

        _write_video(channel, body)

    if thumbnail_path is not None:
        set_thumbnail(channel, video_id, thumbnail_path)
    if playlist_id is not None:
        add_to_playlist(channel, video_id, playlist_id)

    return get_video_details(channel, video_id)


@dataclass(frozen=True)
class VideoState:
    id: str
    privacy: str
    publish_at: datetime | None  # set while a private video is scheduled
    title: str | None = None


def get_video_states(channel: ChannelConfig, video_ids: Sequence[str]) -> dict[str, VideoState]:
    """Current privacy/schedule/title of each video, 50 per API call. Missing IDs are left out."""
    states: dict[str, VideoState] = {}
    ids = [normalize_video_id(v) for v in video_ids]
    for i in range(0, len(ids), 50):
        batch = ",".join(ids[i : i + 50])

        def _do_list(youtube: Resource, _batch: str = batch) -> dict:
            return youtube.videos().list(part="snippet,status", id=_batch).execute()  # type: ignore[no-any-return]

        try:
            items = _with_fallback(channel, _do_list).get("items", [])
        except HttpError as exc:
            raise YouTubeAPIError(f"Reading video status failed: {clean_message(exc)}") from exc
        for item in items:
            status = item.get("status", {})
            snippet = item.get("snippet", {})
            at = status.get("publishAt")
            states[item["id"]] = VideoState(
                id=item["id"],
                privacy=status.get("privacyStatus", ""),
                publish_at=datetime.fromisoformat(at.replace("Z", "+00:00")) if at else None,
                title=snippet.get("title") or None,
            )
    return states


def scheduled_times(channel: ChannelConfig, exclude: Sequence[str] = ()) -> list[datetime]:
    """Publish times of every video on the channel that is still waiting to go out.

    Videos whose ID is in `exclude` are left out (e.g. the one being rescheduled).
    """
    skip = {normalize_video_id(v) for v in exclude}
    ids = [v.id for v in list_channel_videos(channel) if v.id not in skip]
    return [s.publish_at for s in get_video_states(channel, ids).values() if s.publish_at]


def set_synthetic_media(
    channel: ChannelConfig, video_ids: Sequence[str] = (), value: bool = True
) -> list[str]:
    """Set Studio's "Altered or synthetic content" (AI-generated) flag on
    video_ids, or on every upload on the channel when video_ids is empty.

    One video at a time: its status is read first and sent back with only
    this flag changed, so its privacy and publish time stay as they are.
    Note the Data API accepts containsSyntheticMedia on write but doesn't
    return it on read - confirm in Studio, not via videos().list.
    Returns the IDs that were updated.
    """
    ids = [normalize_video_id(v) for v in video_ids] or [
        v.id for v in list_channel_videos(channel)
    ]
    for video_id in ids:
        current = _read_video(channel, video_id, "status").get("status", {})
        status = _changed_status(video_id, current, contains_synthetic_media=value)
        _write_video(channel, {"id": video_id, "status": status})
        print(f"AI-generated label {'set on' if value else 'removed from'} {video_id}")
    return ids


def delete_video(channel: ChannelConfig, video_id: str) -> None:
    """Permanently delete a video from `channel`. There is no undo.

    The Data API has no way to replace an already-uploaded video's file -
    fixing something baked into the video image (captions, overlays) after
    upload means delete + re-upload, not an in-place update.
    """

    def _do_delete(youtube: Resource) -> object:
        return youtube.videos().delete(id=video_id).execute()

    try:
        _with_fallback(channel, _do_delete)
    except HttpError as exc:
        raise YouTubeAPIError(f"Deleting {video_id} failed: {clean_message(exc)}") from exc
    print(f"Deleted {video_id}")


def set_thumbnail(channel: ChannelConfig, video_id: str, thumbnail_path: Path) -> None:
    """Set (or retry) a video's thumbnail independently of upload_video().

    Useful when upload_video() succeeded but its own thumbnail step failed
    partway (e.g. a quota error) - avoids re-uploading the whole video just
    to attach the thumbnail.
    """
    if not thumbnail_path.exists():
        raise FileNotFoundError(thumbnail_path)
    mimetype = thumbnail_type(thumbnail_path)

    def _do_set(youtube: Resource) -> object:
        return youtube.thumbnails().set(
            videoId=video_id, media_body=MediaFileUpload(str(thumbnail_path), mimetype=mimetype)
        ).execute()

    try:
        _with_fallback(channel, _do_set)
    except HttpError as exc:
        raise YouTubeAPIError(
            f"Setting thumbnail for {video_id} failed: {clean_message(exc)}"
        ) from exc
    print(f"Thumbnail set on {video_id}.")


def add_to_playlist(channel: ChannelConfig, video_id: str, playlist_id: str) -> None:
    """Add a video to a playlist independently of upload_video().

    Same rationale as set_thumbnail() - completes a step that failed
    partway without re-uploading the video. Does nothing if the playlist already has it, so
    running `post update` twice doesn't list the video twice.
    """

    def _do_insert(youtube: Resource) -> object:
        found = (
            youtube.playlistItems()
            .list(part="id", playlistId=playlist_id, videoId=video_id)
            .execute()
        )
        if found.get("items"):
            return found
        return youtube.playlistItems().insert(
            part="snippet",
            body={
                "snippet": {
                    "playlistId": playlist_id,
                    "resourceId": {"kind": "youtube#video", "videoId": video_id},
                }
            },
        ).execute()

    try:
        _with_fallback(channel, _do_insert)
    except HttpError as exc:
        raise YouTubeAPIError(
            f"Adding {video_id} to playlist {playlist_id} failed: {clean_message(exc)}"
        ) from exc
    print(f"{video_id} is in playlist {playlist_id}.")
