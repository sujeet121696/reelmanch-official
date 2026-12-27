"""Threads as a Publisher (see reelmanch/publisher.py) for the posting queue.

https://developers.facebook.com/documentation/threads/posts: Threads takes no video file, only an
address it can download the video from. This computer has none, so Threads gets the address of
Instagram's own copy, once the post is out on Instagram.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING

from reelmanch.config import ChannelConfig
from reelmanch.edit.errors import EditError
from reelmanch.edit.reels import read_video
from reelmanch.meta import client, instagram
from reelmanch.meta.client import MetaError, later
from reelmanch.meta.containers import Containers
from reelmanch.meta.limits import threads_problems, threads_text_problems
from reelmanch.meta.threads_account import threads_access
from reelmanch.publisher import PlatformError, RemoteState, Sent, Upload

if TYPE_CHECKING:
    from reelmanch.posts.manifest import Post

schedules = False
rechecks_published = False
traceable = True
copies: str | None = "instagram"

_containers = Containers(
    name="Threads",
    get=client.threads_get,
    post=client.threads_post,
    status_fields=("status", "error_message"),
    posts_path="threads",
    publish_path="threads_publish",
    limit_path="threads_publishing_limit",
)


def account(channel: ChannelConfig) -> str | None:
    return channel.threads.user_id if channel.threads else None


def problems(channel: ChannelConfig, post: Post) -> list[str]:
    found = threads_text_problems(post.threads_text)
    try:
        return threads_problems(read_video(post.file_for("threads"))) + found
    except EditError as exc:
        return [str(exc), *found]


def hand_over_from(at: datetime) -> datetime | None:
    return at


def prepare(channel: ChannelConfig, post: Post, upload: Upload) -> None:
    account_id, token = threads_access(channel)
    if upload.copy_of is None:
        raise PlatformError("Threads gets its video from Instagram, and it isn't there.")
    video = instagram.video_address(channel, upload.copy_of)
    try:
        container = client.threads_post(
            f"{account_id}/threads",
            token,
            {"media_type": "VIDEO", "video_url": video, "text": post.threads_text or None},
        )
        upload.started(str(container["id"]))
        _containers.wait_until_ready(token, upload)
    except MetaError as exc:
        raise later(exc) from exc
    except KeyError as exc:
        raise PlatformError("Threads didn't start the post.") from exc


def publish(channel: ChannelConfig, post: Post, at: datetime | None, upload: Upload) -> Sent:
    account_id, token = threads_access(channel)
    return _containers.publish(account_id, token, upload, lambda: prepare(channel, post, upload))


def look_up(channel: ChannelConfig, upload_id: str) -> RemoteState:
    return _containers.look_up(threads_access(channel)[1], upload_id)


def states(channel: ChannelConfig, remote_ids: Sequence[str]) -> dict[str, RemoteState]:
    if not remote_ids:
        return {}
    return _containers.states(*threads_access(channel), remote_ids)


def scheduled_times(channel: ChannelConfig, exclude: Sequence[str] = ()) -> list[datetime]:
    return []  # nothing is ever scheduled at Threads; the ledger has what waits here


def reschedule(channel: ChannelConfig, post: Post, remote_id: str, when: datetime) -> None:
    raise PlatformError("A post on Threads can't be moved.")


def update(channel: ChannelConfig, post: Post, remote_id: str) -> None:
    raise PlatformError("Meta doesn't say how an app can change a post. Change it in Threads.")


def normalize_id(value: str) -> str:
    match = re.search(r"threads\.(?:com|net)/@[^/]+/post/([\w-]+)", value) or re.fullmatch(
        r"\s*(\d+)\s*", value
    )
    if not match:
        raise ValueError(
            "Paste the post's address, like https://www.threads.com/@mybrand/post/abc123."
        )
    return match[1]


def link(remote_id: str) -> str | None:
    return None  # only Threads knows it: `permalink`
