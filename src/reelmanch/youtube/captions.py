"""Read the captions of an uploaded video, as the source for text suggestions."""

from __future__ import annotations

from googleapiclient.discovery import Resource
from googleapiclient.errors import HttpError

from reelmanch.config import ChannelConfig
from reelmanch.youtube.client import is_quota_error, with_fallback
from reelmanch.youtube.comments import normalize_video_id
from reelmanch.youtube.errors import YouTubeAPIError, clean_message

# Captions already read by this process, by (channel key, video ID): reading them again would
# cost 250 quota units each time.
_read: dict[tuple[str, str], str] = {}


def read_captions(channel: ChannelConfig, video_id: str, language: str | None = None) -> str:
    """The video's captions as SRT, or "" if it has none that can be read.

    Prefers the spoken language (`language`, or that of YouTube's automatic captions), and in it
    captions that a person added over automatic ones. Costs 50 quota units to look and 200 to
    download: https://developers.google.com/youtube/v3/determine_quota_cost
    """
    video_id = normalize_video_id(video_id)
    if (channel.key, video_id) in _read:
        return _read[channel.key, video_id]

    def _do_list(youtube: Resource) -> dict:
        return youtube.captions().list(part="snippet", videoId=video_id).execute()  # type: ignore[no-any-return]

    try:
        items = with_fallback(channel, _do_list).get("items", [])
    except HttpError as exc:
        raise YouTubeAPIError(
            f"Reading the captions of {video_id} failed: {clean_message(exc)}"
        ) from exc
    track = _best_track(items, language)
    if track is None:
        return ""

    def _do_download(youtube: Resource) -> bytes | str:
        return youtube.captions().download(id=track, tfmt="srt").execute()  # type: ignore[no-any-return]

    try:
        content = with_fallback(channel, _do_download)
    except HttpError as exc:
        if exc.resp.status in (403, 404) and not is_quota_error(exc):
            return ""  # YouTube doesn't hand out this track
        raise YouTubeAPIError(
            f"Reading the captions of {video_id} failed: {clean_message(exc)}"
        ) from exc
    text = content.decode("utf-8", "replace") if isinstance(content, bytes) else content
    _read[channel.key, video_id] = text
    return text


def _best_track(items: list[dict], language: str | None) -> str | None:
    def base(code: str | None) -> str:
        return (code or "").split("-")[0].lower()

    def automatic(item: dict) -> bool:
        return str(item["snippet"].get("trackKind", "")).lower() == "asr"

    tracks = [i for i in items if i["snippet"].get("status") == "serving"]
    if not tracks:
        return None
    spoken = base(language) or next(
        (base(i["snippet"].get("language")) for i in tracks if automatic(i)), ""
    )
    best = min(tracks, key=lambda i: (base(i["snippet"].get("language")) != spoken, automatic(i)))
    track_id: str = best["id"]
    return track_id
