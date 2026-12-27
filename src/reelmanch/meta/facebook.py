"""Facebook Page Reels as a Publisher (see reelmanch/publisher.py) for the posting queue.

https://developers.facebook.com/documentation/video-api/guides/reels-publishing: start an upload,
send the file, then finish it as published or scheduled. Facebook names the video in the first
step, so after a lost answer it can be asked what became of it.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from reelmanch.config import ChannelConfig
from reelmanch.edit.errors import EditError
from reelmanch.edit.reels import read_video
from reelmanch.meta import client
from reelmanch.meta.accounts import page_access
from reelmanch.meta.client import MetaError, later
from reelmanch.meta.limits import (
    FACEBOOK_AHEAD,
    FACEBOOK_MIN_LEAD,
    facebook_collaborator_problems,
    facebook_problems,
)
from reelmanch.publisher import (
    OutcomeUnknownError,
    PartialPublishError,
    PlatformError,
    RemoteState,
    Sent,
    Upload,
)

if TYPE_CHECKING:
    from reelmanch.posts.manifest import Post

schedules = True
rechecks_published = False
traceable = True
copies: str | None = None

_NO_MOVE = (
    "Meta doesn't say whether an app can change a Reel that is already scheduled. "
    "Change it in Meta Business Suite."
)


def account(channel: ChannelConfig) -> str | None:
    return channel.meta.page_id if channel.meta else None


def problems(channel: ChannelConfig, post: Post) -> list[str]:
    found = facebook_collaborator_problems(post.collaborators_on("facebook"), account(channel))
    try:
        return facebook_problems(read_video(post.file_for("facebook"))) + found
    except EditError as exc:
        return [str(exc), *found]


def hand_over_from(at: datetime) -> datetime | None:
    return at - FACEBOOK_AHEAD


def prepare(channel: ChannelConfig, post: Post, upload: Upload) -> None:
    pass  # an upload can wait at Facebook only as a scheduled post, which publish() makes


def publish(channel: ChannelConfig, post: Post, at: datetime | None, upload: Upload) -> Sent:
    page_id, token = page_access(channel)
    try:
        video_id = str(client.post(f"{page_id}/video_reels", token, {"upload_phase": "start"})
                       ["video_id"])
        upload.started(video_id)
        client.send_file(f"video-upload/{client.VERSION}/{video_id}", token,
                         post.file_for("facebook"))
    except MetaError as exc:
        raise later(exc) from exc
    except KeyError as exc:
        raise PlatformError("Facebook didn't start the upload.") from exc

    # Sending a big file takes time, so only now is it clear whether the time is still far enough.
    if at is not None and at - datetime.now(UTC) < FACEBOOK_MIN_LEAD:
        at = None
    try:
        client.post(
            f"{page_id}/video_reels",
            token,
            {
                "upload_phase": "finish",
                "video_id": video_id,
                "video_state": "SCHEDULED" if at else "PUBLISHED",
                "scheduled_publish_time": int(at.timestamp()) if at else None,
                "title": post.title or None,
                "description": post.description or None,
                "is_ai_generated": True if post.ai_label else None,
            },
        )
    except MetaError as exc:
        if exc.uncertain:
            not_invited = (
                " No collaborators were invited: do that on Facebook if it is there."
                if post.collaborators_on("facebook")
                else ""
            )
            raise OutcomeUnknownError(f"Facebook didn't confirm the post.{not_invited}") from exc
        raise later(exc) from exc
    # Published ones are still processed for a while, so they only count as live once
    # states() has seen them.
    sent = Sent(video_id, "scheduled" if at else "uploaded", link(video_id))
    if missed := _invite(video_id, token, post.collaborators_on("facebook")):
        raise PartialPublishError(
            sent,
            f"The Reel is there, but these collaborators may not be invited: {'; '.join(missed)}. "
            "Invite them on Facebook.",
        )
    return sent


def _invite(video_id: str, token: str, page_ids: Sequence[str]) -> list[str]:
    """Invite other Pages to share the Reel. Returns the ones that failed, and why.

    Only once the post itself is certain, so that a refused invitation never stops it. Meta also
    allows it before: a scheduled Reel then goes out on both Pages at its time.
    """
    missed = []
    for page_id in page_ids:
        try:
            answer = client.post(f"{video_id}/collaborators", token, {"target_id": page_id})
            if answer.get("success") is False:
                missed.append(f"Page {page_id}")
        except MetaError as exc:
            missed.append(f"Page {page_id} ({str(exc).rstrip('.')})")
    return missed


def _state(token: str, video_id: str) -> RemoteState:
    status = client.get(video_id, token, fields="status").get("status") or {}
    phase = status.get("publishing_phase") or {}
    published = phase.get("publish_status")
    time = phase.get("publish_time")
    failed = None
    if published != "published" and (
        published == "error" or status.get("video_status") in ("error", "expired", "upload_failed")
    ):
        reasons = [
            part["error"].get("message")
            for name in ("uploading_phase", "processing_phase", "publishing_phase")
            if isinstance(part := status.get(name), dict) and isinstance(part.get("error"), dict)
        ]
        failed = next((r for r in reasons if r), None) or "Facebook couldn't process the video."
    return RemoteState(
        live=published == "published",
        publish_at=(
            datetime.fromtimestamp(int(time), UTC) if published == "scheduled" and time else None
        ),
        permalink=link(video_id),
        failed=failed,
        remote_id=video_id,
    )


def look_up(channel: ChannelConfig, upload_id: str) -> RemoteState:
    state = _state(page_access(channel)[1], upload_id)
    if state.live or state.publish_at or state.failed:
        return state
    raise OutcomeUnknownError("Facebook doesn't say yet whether it is posted.")


def states(channel: ChannelConfig, remote_ids: Sequence[str]) -> dict[str, RemoteState]:
    if not remote_ids:
        return {}
    token = page_access(channel)[1]
    found = {}
    for video_id in remote_ids:
        try:
            found[video_id] = _state(token, video_id)
        except MetaError as exc:
            if exc.code != 100:  # "Unsupported get request": there is no such video
                raise
    return found


def scheduled_times(channel: ChannelConfig, exclude: Sequence[str] = ()) -> list[datetime]:
    """None: Meta doesn't document how to list scheduled Reels. The ledger has those sent from
    here; ones scheduled by hand in Meta Business Suite aren't seen."""
    return []


def reschedule(channel: ChannelConfig, post: Post, remote_id: str, when: datetime) -> None:
    raise PlatformError(_NO_MOVE)


def update(channel: ChannelConfig, post: Post, remote_id: str) -> None:
    raise PlatformError(
        "Meta doesn't say how an app can change a Reel's text. Change it on Facebook."
    )


def normalize_id(value: str) -> str:
    match = re.search(r"(?:reel/|videos/(?:[^/]+/)?|[?&]v=)(\d+)", value) or re.fullmatch(
        r"\s*(\d+)\s*", value
    )
    if not match:
        raise ValueError("Paste the Reel's address, like https://www.facebook.com/reel/123456.")
    return match[1]


def link(remote_id: str) -> str | None:
    # The address Facebook itself uses for Reels. Unchecked: Meta's API pages don't mention it.
    return f"https://www.facebook.com/reel/{remote_id}"
