"""Instagram Reels as a Publisher (see reelmanch/publisher.py) for the posting queue.

https://developers.facebook.com/documentation/instagram-platform/content-publishing: make a
container, send the file into it, wait until Instagram has processed it, then publish it.
Instagram can't hold a post for later, and a container expires after 24 hours, so prepare() runs
shortly before the time and publish() at the time.
"""

from __future__ import annotations

import json
import re
import tempfile
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from reelmanch.config import ChannelConfig
from reelmanch.edit.errors import EditError
from reelmanch.edit.reels import make_fast_start, read_video, starts_fast
from reelmanch.meta import client
from reelmanch.meta.accounts import instagram_access, saved_account
from reelmanch.meta.client import MetaError, later
from reelmanch.meta.containers import Containers
from reelmanch.meta.limits import (
    caption_problems,
    instagram_collaborator_problems,
    instagram_problems,
)
from reelmanch.publisher import PlatformError, RemoteState, Sent, Upload

if TYPE_CHECKING:
    from reelmanch.posts.manifest import Post

schedules = False
rechecks_published = False
traceable = True
copies: str | None = None

_PREPARE_AHEAD = timedelta(minutes=15)
_containers = Containers(
    name="Instagram",
    get=client.get,
    post=client.post,
    status_fields=("status_code",),
    posts_path="media",
    publish_path="media_publish",
    limit_path="content_publishing_limit",
)


def account(channel: ChannelConfig) -> str | None:
    return channel.meta.instagram_id if channel.meta else None


def problems(channel: ChannelConfig, post: Post) -> list[str]:
    found = caption_problems(post.instagram_caption)
    if names := post.collaborators_on("instagram"):
        try:
            own_name = saved_account(channel).instagram_name
        except PlatformError:
            own_name = None  # posting will say what is wrong with the connection
        found += instagram_collaborator_problems(names, own_name)
    try:
        return instagram_problems(read_video(post.file_for("instagram"))) + found
    except EditError as exc:
        return [str(exc), *found]


def hand_over_from(at: datetime) -> datetime | None:
    return at - _PREPARE_AHEAD


def prepare(channel: ChannelConfig, post: Post, upload: Upload) -> None:
    account_id, token = instagram_access(channel)
    names = post.collaborators_on("instagram")
    try:
        container = str(
            client.post(
                f"{account_id}/media",
                token,
                {
                    "media_type": "REELS",
                    "upload_type": "resumable",
                    "caption": post.instagram_caption or None,
                    "is_ai_generated": True if post.ai_label else None,
                    # Instagram invites them once the Reel is published.
                    "collaborators": json.dumps(names) if names else None,
                },
            )["id"]
        )
        _send(container, token, post.file_for("instagram"))
        upload.started(container)
        _containers.wait_until_ready(token, upload)
    except MetaError as exc:
        if names and not exc.temporary:
            # Meta doesn't document how it refuses a collaborator, so this can only be a hint.
            raise PlatformError(
                f"{exc} (Collaborators: {', '.join('@' + n for n in names)}. If one of them is "
                "the reason, remove this post and send it again without that one.)"
            ) from exc
        raise later(exc) from exc
    except KeyError as exc:
        raise PlatformError("Instagram didn't start the upload.") from exc


def _send(container: str, token: str, video: Path) -> None:
    path = f"ig-api-upload/{client.VERSION}/{container}"
    if starts_fast(video):
        client.send_file(path, token, video)
        return
    with tempfile.TemporaryDirectory() as tmp:
        try:
            ready = make_fast_start(video, Path(tmp) / f"video{video.suffix}")
        except EditError as exc:
            raise PlatformError(f"Couldn't make the file ready for Instagram: {exc}") from exc
        client.send_file(path, token, ready)


def publish(channel: ChannelConfig, post: Post, at: datetime | None, upload: Upload) -> Sent:
    account_id, token = instagram_access(channel)
    return _containers.publish(account_id, token, upload, lambda: prepare(channel, post, upload))


def video_address(channel: ChannelConfig, media_id: str) -> str:
    """Where Instagram's own copy of a posted Reel can be downloaded, for Threads.

    Instagram leaves it out if the Reel has copyrighted audio, or if downloads are turned off.
    https://developers.facebook.com/documentation/instagram-platform/changelog/ (30 July 2026)
    """
    try:
        answer = client.get(media_id, instagram_access(channel)[1], fields="media_url")
    except MetaError as exc:
        raise later(exc) from exc
    if not answer.get("media_url"):
        raise PlatformError(
            "Instagram doesn't give out this video. That happens when it has copyrighted sound, or "
            "when downloads of your Reels are turned off in Instagram. Turn them on and try again, "
            "or post it on Threads by hand."
        )
    return str(answer["media_url"])


def look_up(channel: ChannelConfig, upload_id: str) -> RemoteState:
    return _containers.look_up(instagram_access(channel)[1], upload_id)


def states(channel: ChannelConfig, remote_ids: Sequence[str]) -> dict[str, RemoteState]:
    if not remote_ids:
        return {}
    return _containers.states(*instagram_access(channel), remote_ids)


def scheduled_times(channel: ChannelConfig, exclude: Sequence[str] = ()) -> list[datetime]:
    return []  # nothing is ever scheduled at Instagram; the ledger has what waits here


def reschedule(channel: ChannelConfig, post: Post, remote_id: str, when: datetime) -> None:
    raise PlatformError("A posted Reel can't be moved.")


def update(channel: ChannelConfig, post: Post, remote_id: str) -> None:
    raise PlatformError("Meta doesn't say how an app can change a caption. Change it in Instagram.")


def normalize_id(value: str) -> str:
    match = re.search(r"instagram\.com/(?:[^/]+/)?(?:reels?|p)/([\w-]+)", value) or re.fullmatch(
        r"\s*(\d+)\s*", value
    )
    if not match:
        raise ValueError("Paste the Reel's address, like https://www.instagram.com/reel/abc123/.")
    return match[1]


def link(remote_id: str) -> str | None:
    return None  # only Instagram knows it: `permalink`
