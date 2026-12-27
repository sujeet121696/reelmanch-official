"""What Facebook Page Reels, Instagram Reels and Threads accept.

From developers.facebook.com/documentation, checked 2026-12-26: video-api/guides/reels-publishing,
instagram-platform/instagram-graph-api/reference/ig-user/media, and threads/posts.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from datetime import timedelta

from reelmanch.edit.reels import VideoInfo, is_upright

FACEBOOK_SECONDS = (3, 90)
FACEBOOK_FPS = (24, 60)
FACEBOOK_MIN_SIZE = (540, 960)
# Facebook takes a post 10 minutes to 29 days ahead. A day and two minutes are kept in reserve.
FACEBOOK_AHEAD = timedelta(days=28)
FACEBOOK_MIN_LEAD = timedelta(minutes=12)

INSTAGRAM_SECONDS = (3, 15 * 60)
INSTAGRAM_FPS = (23, 60)
INSTAGRAM_MAX_WIDTH = 1920
INSTAGRAM_MAX_BYTES = 300 * 1000 * 1000
INSTAGRAM_AUDIO_RATE = 48000
CAPTION_MAX_CHARS = 2200
CAPTION_MAX_HASHTAGS = 30
CAPTION_MAX_MENTIONS = 20
INSTAGRAM_COLLABORATORS = 3
FACEBOOK_INVITES = 10  # per Page in 24 hours

THREADS_MAX_SECONDS = 5 * 60
THREADS_MAX_CHARS = 500
THREADS_MAX_LINKS = 5

_PREPARE = "Use Prepare for Reels in Edit"


def _clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def _length_problem(video: VideoInfo, name: str, limits: tuple[int, int]) -> list[str]:
    low, high = limits
    if video.seconds is None:
        return []
    if video.seconds < low:
        return [f"Too short: {video.seconds:.1f} seconds. {name} needs at least {low}."]
    if video.seconds > high + 0.05:  # a rounding error in the file's own length
        most = f"{high} seconds" if high < 120 else f"{high // 60} minutes"
        return [f"Too long: {_clock(video.seconds)}. {name} allows up to {most}."]
    return []


def _fps_problem(video: VideoInfo, name: str, limits: tuple[int, int]) -> list[str]:
    low, high = limits
    # 23.976 counts as 24, and 59.94 as 60
    if video.fps is None or low - 0.05 <= round(video.fps, 1) <= high:
        return []
    return [f"{video.fps:.4g} frames a second. {name} takes {low} to {high}. {_PREPARE}."]


def facebook_problems(video: VideoInfo) -> list[str]:
    problems = _length_problem(video, "Facebook", FACEBOOK_SECONDS)
    if video.width and video.height:
        if not is_upright(video.width, video.height):
            problems.append(
                f"Wrong shape: {video.width} x {video.height}. "
                f"Facebook takes upright 9:16 videos. {_PREPARE}."
            )
        elif video.width < FACEBOOK_MIN_SIZE[0] or video.height < FACEBOOK_MIN_SIZE[1]:
            problems.append(
                f"Too small: {video.width} x {video.height}. "
                "Facebook needs at least 540 x 960."
            )
    return problems + _fps_problem(video, "Facebook", FACEBOOK_FPS)


def instagram_problems(video: VideoInfo) -> list[str]:
    problems = _length_problem(video, "Instagram", INSTAGRAM_SECONDS)
    if video.size and video.size > INSTAGRAM_MAX_BYTES:
        problems.append(
            f"Too big: {video.size / 1_000_000:.0f} MB. Instagram allows up to 300 MB. {_PREPARE}."
        )
    if video.width and video.width > INSTAGRAM_MAX_WIDTH:
        problems.append(
            f"Too wide: {video.width} pixels. Instagram allows up to {INSTAGRAM_MAX_WIDTH}. "
            f"{_PREPARE}."
        )
    problems += _fps_problem(video, "Instagram", INSTAGRAM_FPS)
    if video.codec and video.codec not in ("h264", "hevc"):
        problems.append(f"The video is {video.codec}. Instagram takes H.264 or HEVC. {_PREPARE}.")
    if video.audio_codec and video.audio_codec != "aac":
        problems.append(f"The sound is {video.audio_codec}. Instagram takes AAC. {_PREPARE}.")
    if video.audio_rate and video.audio_rate > INSTAGRAM_AUDIO_RATE:
        problems.append(
            f"The sound is {video.audio_rate} Hz. Instagram takes up to {INSTAGRAM_AUDIO_RATE}. "
            f"{_PREPARE}."
        )
    return problems


def hashtags(text: str) -> int:
    return len(re.findall(r"(?<!\w)#\w", text))


def caption_problems(caption: str) -> list[str]:
    problems = []
    if len(caption) > CAPTION_MAX_CHARS:
        problems.append(
            f"The caption is {len(caption)} characters. Instagram allows {CAPTION_MAX_CHARS}."
        )
    if (tags := hashtags(caption)) > CAPTION_MAX_HASHTAGS:
        problems.append(f"The caption has {tags} hashtags. Instagram allows 30.")
    if (mentions := len(re.findall(r"(?<!\w)@\w", caption))) > CAPTION_MAX_MENTIONS:
        problems.append(f"The caption has {mentions} @ tags. Instagram allows 20.")
    return problems


def threads_problems(video: VideoInfo) -> list[str]:
    """Only the length: Threads gets Instagram's own copy, so the file's format doesn't matter."""
    if video.seconds is None or video.seconds <= THREADS_MAX_SECONDS + 0.05:
        return []
    return [f"Too long: {_clock(video.seconds)}. Threads allows up to 5 minutes."]


def threads_length(text: str) -> int:
    """Characters as Threads counts them: an emoji counts as its bytes in UTF-8."""
    return sum(
        len(c.encode()) if ord(c) > 0xFFFF or unicodedata.category(c) == "So" else 1 for c in text
    )


def threads_text_problems(text: str) -> list[str]:
    problems = []
    if (used := threads_length(text)) > THREADS_MAX_CHARS:
        problems.append(f"The text is {used} characters. Threads allows {THREADS_MAX_CHARS}.")
    if (links := len(set(re.findall(r"https?://\S+", text)))) > THREADS_MAX_LINKS:
        problems.append(f"The text has {links} links. Threads allows {THREADS_MAX_LINKS}.")
    return problems


def instagram_collaborator_problems(names: Sequence[str], own_name: str | None) -> list[str]:
    problems = [
        f"{name!r} isn't an Instagram username."
        for name in names
        if not re.fullmatch(r"[A-Za-z0-9._]{1,30}", name)
    ]
    if len(names) > INSTAGRAM_COLLABORATORS:
        problems.append(
            f"{len(names)} Instagram collaborators. Instagram allows {INSTAGRAM_COLLABORATORS}."
        )
    if own_name and own_name.lower() in (n.lower() for n in names):
        problems.append(f"@{own_name} is the account that posts, so it can't be a collaborator.")
    return problems


def facebook_collaborator_problems(page_ids: Sequence[str], own_id: str | None) -> list[str]:
    problems = [
        f"{page_id!r} isn't a Facebook Page ID, which is a number."
        for page_id in page_ids
        if not re.fullmatch(r"[0-9]+", page_id)
    ]
    if len(page_ids) > FACEBOOK_INVITES:
        problems.append(
            f"{len(page_ids)} Facebook collaborators. Facebook allows {FACEBOOK_INVITES} "
            "invitations in 24 hours."
        )
    if own_id in page_ids:
        problems.append(f"Page {own_id} is the one that posts, so it can't be a collaborator.")
    return problems
