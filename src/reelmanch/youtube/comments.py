"""Read and reply to comments on a YouTube video.

`review()` is the interactive flow the CLI calls: for each unanswered comment
it tries to draft a suggested reply (reelmanch.ai) and asks you to accept,
edit, or skip before posting anything. If no AI provider is available, it
just asks you to type the reply yourself — drafting is a convenience, never
a requirement.

`scan_unanswered()` finds which videos on a channel actually have unanswered
comments, so `review()` doesn't need to be run video-by-video against a
whole channel's back catalog to find out where the activity is.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

import click
from googleapiclient.discovery import Resource
from googleapiclient.errors import HttpError

from reelmanch.ai import AIError, draft_reply
from reelmanch.config import ChannelConfig
from reelmanch.text import ascii_only
from reelmanch.youtube.client import with_fallback
from reelmanch.youtube.errors import YouTubeAPIError, clean_message

MAX_COMMENTS = 100  # the most commentThreads.list returns at once, for the same 1 quota unit

_VIDEO_URL_PATTERNS = [re.compile(p) for p in (
    r"youtu\.be/([\w-]{11})",
    r"youtube\.com/watch\?v=([\w-]{11})",
    r"youtube\.com/shorts/([\w-]{11})",
    r"youtube\.com/embed/([\w-]{11})",
    r"youtube\.com/live/([\w-]{11})",
)]


def normalize_video_id(value: str) -> str:
    """Accept either a bare video ID or a full YouTube URL, return just the ID.

    Handles youtu.be, watch?v=, /shorts/, /embed/, and /live/ links — anything
    else (including an already-bare ID) is returned unchanged.
    """
    value = value.strip()
    for pattern in _VIDEO_URL_PATTERNS:
        match = pattern.search(value)
        if match:
            return match.group(1)
    return value


@dataclass(frozen=True)
class Comment:
    id: str
    author: str
    text: str
    reply_count: int
    by_owner: bool = False  # written by the channel the video is on, e.g. a pinned comment


@dataclass(frozen=True)
class VideoRef:
    id: str
    title: str


def _has_reason(exc: BaseException | None, reason: str) -> bool:
    if not isinstance(exc, HttpError):
        return False
    try:
        body = json.loads(exc.content.decode("utf-8"))
        errors = body.get("error", {}).get("errors", [])
        return any(e.get("reason") == reason for e in errors)
    except Exception:
        return False


def list_channel_videos(channel: ChannelConfig, limit: int | None = None) -> list[VideoRef]:
    """List a channel's uploads (newest first), paginating as needed.

    `limit` caps how many are returned (None = all) - useful to bound a
    scan's API cost on a channel with a large back catalog.
    """

    def _do_get_uploads_id(youtube: Resource) -> str:
        resp = youtube.channels().list(part="contentDetails", mine=True).execute()
        return resp["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]  # type: ignore[no-any-return]

    try:
        uploads_id = with_fallback(channel, _do_get_uploads_id)
    except HttpError as exc:
        raise YouTubeAPIError(f"Listing channel videos failed: {clean_message(exc)}") from exc

    videos: list[VideoRef] = []
    page_token: str | None = None
    while limit is None or len(videos) < limit:
        page_size = 50 if limit is None else min(50, limit - len(videos))

        # Default-arg binding, not closure capture: page_token/page_size are
        # reassigned each iteration, so a plain closure would see whatever
        # they hold when with_fallback() eventually calls this - binding
        # them as defaults freezes this iteration's values instead.
        def _do_list(
            youtube: Resource, _token: str | None = page_token, _size: int = page_size
        ) -> dict:
            return (  # type: ignore[no-any-return]
                youtube.playlistItems()
                .list(part="snippet", playlistId=uploads_id, maxResults=_size, pageToken=_token)
                .execute()
            )

        try:
            resp = with_fallback(channel, _do_list)
        except HttpError as exc:
            if _has_reason(exc, "playlistNotFound"):
                return videos  # a channel with no uploads yet has no uploads playlist
            raise YouTubeAPIError(f"Listing channel videos failed: {clean_message(exc)}") from exc

        for item in resp.get("items", []):
            video_id = item["snippet"]["resourceId"]["videoId"]
            videos.append(VideoRef(id=video_id, title=item["snippet"]["title"]))
        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    return videos


@dataclass(frozen=True)
class ScanResult:
    video: VideoRef
    unanswered_count: int


def scan_unanswered(
    channel: ChannelConfig, video_limit: int | None = None, comments_per_video: int = MAX_COMMENTS
) -> list[ScanResult]:
    """Check every video on `channel` (newest first) for unanswered top-level
    comments, returning only the ones that have any. Looks at each video's
    newest `comments_per_video` comments.

    Videos with comments disabled are silently skipped (there's nothing to
    review there). Any other error - most importantly quota exhausted on
    every configured credential profile - stops the scan and raises,
    rather than reporting an incomplete result as if it were complete.
    """
    videos = list_channel_videos(channel, limit=video_limit)
    results = []
    for video in videos:
        try:
            comments = list_comments(channel, video.id, max_results=comments_per_video)
        except YouTubeAPIError as exc:
            if _has_reason(exc.__cause__, "commentsDisabled"):
                continue
            raise
        unanswered = filter_unanswered(comments)
        if unanswered:
            results.append(ScanResult(video=video, unanswered_count=len(unanswered)))
    return results


def list_comments(
    channel: ChannelConfig, video_id: str, max_results: int = MAX_COMMENTS
) -> list[Comment]:
    """List top-level comments on a video, most recent first (at most MAX_COMMENTS)."""
    video_id = normalize_video_id(video_id)

    def _do_list(youtube: Resource) -> dict:
        return (  # type: ignore[no-any-return]
            youtube.commentThreads()
            .list(
                part="snippet",
                videoId=video_id,
                maxResults=max_results,
                order="time",
                textFormat="plainText",
            )
            .execute()
        )

    try:
        response = with_fallback(channel, _do_list)
    except HttpError as exc:
        raise YouTubeAPIError(
            f"YouTube rejected the request for video '{video_id}': {clean_message(exc)}"
        ) from exc

    comments = []
    for item in response.get("items", []):
        top = item["snippet"]["topLevelComment"]
        author_id = top["snippet"].get("authorChannelId", {}).get("value")
        comments.append(
            Comment(
                id=top["id"],
                author=top["snippet"]["authorDisplayName"],
                text=top["snippet"]["textDisplay"],
                reply_count=item["snippet"]["totalReplyCount"],
                by_owner=author_id is not None and author_id == item["snippet"].get("channelId"),
            )
        )
    return comments


def filter_unanswered(comments: list[Comment]) -> list[Comment]:
    """Keep only other people's comments with zero replies so far.

    A simple heuristic (not a guarantee no one else has replied) — always
    look at what's shown before approving a reply.
    """
    return [c for c in comments if c.reply_count == 0 and not c.by_owner]


def reply_to_comment(channel: ChannelConfig, parent_id: str, text: str) -> str:
    """Post `text` as a reply to comment `parent_id`, returning the new comment's ID."""

    def _do_insert(youtube: Resource) -> dict:
        return (  # type: ignore[no-any-return]
            youtube.comments()
            .insert(
                part="snippet", body={"snippet": {"parentId": parent_id, "textOriginal": text}}
            )
            .execute()
        )

    try:
        response = with_fallback(channel, _do_insert)
    except HttpError as exc:
        raise YouTubeAPIError(f"YouTube rejected the reply: {clean_message(exc)}") from exc
    new_id: str = response["id"]
    return new_id


def _display_ascii(text: str) -> str:
    """ASCII-safe text for cp1252 CLI output, noting when nothing ASCII remained."""
    cleaned = ascii_only(text).strip()
    if cleaned:
        return cleaned
    return "[non-ASCII text - view in web UI]" if text.strip() else ""


def review(channel: ChannelConfig, video_id: str, max_results: int = MAX_COMMENTS) -> None:
    """Interactively draft-and-post replies to unanswered comments on a video.

    For each comment: try to draft a suggested reply, then loop on
    accept/edit/skip/quit until you decide what to do with it. If no AI
    provider is available, skips straight to asking you to type a reply.
    """
    comments = filter_unanswered(list_comments(channel, video_id, max_results))
    if not comments:
        click.echo("No unanswered comments found.")
        return

    click.echo(f"{len(comments)} unanswered comment(s) on this video.\n")
    for i, comment in enumerate(comments, 1):
        click.echo(
            f"[{i}/{len(comments)}] {_display_ascii(comment.author)}: "
            f"{_display_ascii(comment.text)}"
        )

        try:
            draft = draft_reply(comment.text)
        except AIError as exc:
            click.echo(f"  (no AI draft - {exc})")
            draft = ""

        while True:
            if draft:
                click.echo(f"  Draft reply: {_display_ascii(draft)}")
                default_choice = "a"
            else:
                default_choice = "e"
            raw = click.prompt("  [a]ccept / [e]dit / [s]kip / [q]uit", default=default_choice)
            choice = raw.strip().lower()
            if choice == "a":
                if not draft:
                    click.echo("  Nothing to accept yet - use 'e' to type a reply.")
                    continue
                reply_to_comment(channel, comment.id, draft)
                click.echo("  Posted.\n")
                break
            elif choice == "e":
                draft = click.prompt("  Reply text", default=draft)
                continue
            elif choice == "s":
                click.echo("  Skipped.\n")
                break
            elif choice == "q":
                click.echo("Stopped.")
                return
            else:
                click.echo("  Please enter a, e, s, or q.")
