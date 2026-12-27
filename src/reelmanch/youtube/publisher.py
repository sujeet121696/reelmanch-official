"""YouTube as a Publisher (see reelmanch/publisher.py) for the posting queue."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Literal

from reelmanch.config import ChannelConfig
from reelmanch.publisher import (
    OutcomeUnknownError,
    PartialPublishError,
    RemoteState,
    Sent,
    Upload,
)
from reelmanch.youtube import upload as youtube_upload
from reelmanch.youtube.errors import PartialUploadError, UploadOutcomeUnknownError

if TYPE_CHECKING:
    from reelmanch.posts.manifest import Post


schedules = True
rechecks_published = True
traceable = False
copies: str | None = None


def account(channel: ChannelConfig) -> str | None:
    return channel.channel_id


def problems(channel: ChannelConfig, post: Post) -> list[str]:
    return []  # load_post() has checked the texts, and YouTube takes nearly any video


def hand_over_from(at: datetime) -> datetime | None:
    return None


def prepare(channel: ChannelConfig, post: Post, upload: Upload) -> None:
    pass  # publish() does it all in one request


def publish(channel: ChannelConfig, post: Post, at: datetime | None, upload: Upload) -> Sent:
    def sent(video_id: str) -> Sent:
        now: Literal["uploaded", "published"] = (
            "uploaded" if post.youtube.privacy == "private" else "published"
        )
        return Sent(video_id, "scheduled" if at else now, link(video_id))

    try:
        return sent(
            youtube_upload.upload_video(
                channel=channel,
                video_path=post.file_for("youtube"),
                title=post.title,
                description=post.description,
                tags=post.tags,
                category_id=post.youtube.category_id,
                privacy_status=post.youtube.privacy,
                thumbnail_path=post.thumbnail,
                playlist_id=post.youtube.playlist_id,
                publish_at=at,
                contains_synthetic_media=post.ai_label,
                default_language=post.youtube.language,
                default_audio_language=post.youtube.audio_language,
                made_for_kids=bool(post.youtube.made_for_kids),
                has_paid_promotion=bool(post.youtube.paid_promotion),
                related_video_id=post.youtube.related_video_id,
            )
        )
    except PartialUploadError as exc:
        raise PartialPublishError(sent(exc.video_id), str(exc)) from exc
    except UploadOutcomeUnknownError as exc:
        raise OutcomeUnknownError(str(exc)) from exc


def look_up(channel: ChannelConfig, upload_id: str) -> RemoteState:
    # YouTube names a video only once it has all of it, so there is no ID to ask about.
    raise OutcomeUnknownError("Only a look at the channel can tell.")


def states(channel: ChannelConfig, remote_ids: Sequence[str]) -> dict[str, RemoteState]:
    return {
        video_id: RemoteState(
            live=state.privacy in ("public", "unlisted"),
            publish_at=state.publish_at,
            title=state.title,
        )
        for video_id, state in youtube_upload.get_video_states(channel, remote_ids).items()
    }


def scheduled_times(channel: ChannelConfig, exclude: Sequence[str] = ()) -> list[datetime]:
    return youtube_upload.scheduled_times(channel, exclude)


def reschedule(channel: ChannelConfig, post: Post, remote_id: str, when: datetime) -> None:
    youtube_upload.reschedule_video(
        channel, remote_id, when, contains_synthetic_media=post.ai_label
    )


def update(channel: ChannelConfig, post: Post, remote_id: str) -> None:
    youtube_upload.update_video(
        channel,
        remote_id,
        title=post.title,
        description=post.description,
        tags=post.tags,
        category_id=post.youtube.category_id,
        default_language=post.youtube.language,
        default_audio_language=post.youtube.audio_language,
        contains_synthetic_media=post.ai_label,
        made_for_kids=post.youtube.made_for_kids,
        has_paid_promotion=post.youtube.paid_promotion,
        thumbnail_path=post.thumbnail if post.thumbnail and post.thumbnail.is_file() else None,
        playlist_id=post.youtube.playlist_id,
    )


def normalize_id(value: str) -> str:
    return youtube_upload.normalize_video_id(value)


def link(remote_id: str) -> str | None:
    return f"https://youtu.be/{remote_id}"
