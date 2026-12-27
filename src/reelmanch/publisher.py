"""What the posting queue needs from a platform.

A platform is a module with the functions of `Publisher` (see youtube/publisher.py and
meta/facebook.py). To add one, write its module, register it in posts/queue.py's PUBLISHERS and
accept its name in posts/manifest.py; the queue itself never mentions a platform.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Literal, Protocol

from reelmanch.config import ChannelConfig

if TYPE_CHECKING:
    from reelmanch.posts.manifest import Post


class PlatformError(RuntimeError):
    """The platform refused a request. From publish(): nothing was created, so a retry is safe."""


class TryLaterError(PlatformError):
    """It can't be done right now (no connection, a limit used up). Nothing was published."""


class OutcomeUnknownError(PlatformError):
    """publish() can't tell whether the post was created. Never retry without checking."""


@dataclass(frozen=True)
class Sent:
    """A post that is on the platform. `uploaded`: there, but not visible and without a time."""

    remote_id: str
    state: Literal["scheduled", "uploaded", "published"]
    permalink: str | None = None


class PartialPublishError(PlatformError):
    """The post exists (`sent`), but a later step such as the thumbnail failed."""

    def __init__(self, sent: Sent, message: str) -> None:
        super().__init__(message)
        self.sent = sent


@dataclass
class Upload:
    """An upload that isn't published yet. `save` keeps its ID in the ledger, so that the
    platform can still be asked what became of it when the answer to publishing gets lost."""

    id: str | None
    save: Callable[[str | None], None]
    copy_of: str | None = None  # the post's ID on the platform that `Publisher.copies` names

    def started(self, upload_id: str | None) -> None:
        self.id = upload_id
        self.save(upload_id)


@dataclass(frozen=True)
class RemoteState:
    live: bool  # viewers can open it
    publish_at: datetime | None  # set while it waits for its scheduled time
    title: str | None = None
    permalink: str | None = None
    failed: str | None = None  # the platform gave up on it: why. It was never published
    remote_id: str | None = None  # the real ID, if the one asked about was another name for it


PLATFORM_NAMES = {
    "youtube": "YouTube",
    "facebook": "Facebook",
    "instagram": "Instagram",
    "threads": "Threads",
}


class Publisher(Protocol):
    # Whether the platform publishes a post at its time by itself. If not, publish() is only
    # called once that time has come.
    schedules: bool
    # Whether published posts are asked about again on every refresh.
    rechecks_published: bool
    # Whether an upload gets its ID before it is published, so that look_up() can work.
    traceable: bool
    # The platform whose published post this one gets its video from, so that it always goes
    # second. None: it takes the file itself.
    copies: str | None

    def account(self, channel: ChannelConfig) -> str | None:
        """The ID of the account this channel posts to, to tell whether two channels share it.
        None if it isn't known."""

    def problems(self, channel: ChannelConfig, post: Post) -> list[str]:
        """Why the platform would refuse this post. Looks at the video file, sends nothing."""

    def hand_over_from(self, at: datetime) -> datetime | None:
        """The earliest moment to send a post that goes live at `at`. None: any time."""

    def prepare(self, channel: ChannelConfig, post: Post, upload: Upload) -> None:
        """Send what can be sent without publishing anything. May do nothing."""

    def publish(
        self, channel: ChannelConfig, post: Post, at: datetime | None, upload: Upload
    ) -> Sent:
        """Upload `post`, if prepare() didn't, to go live at `at`. None: now."""

    def look_up(self, channel: ChannelConfig, upload_id: str) -> RemoteState:
        """What became of an upload whose publishing was never confirmed. Only asked if
        `traceable`. `failed` is set only if it certainly wasn't published. Raises
        OutcomeUnknownError if the platform can't say."""

    def states(self, channel: ChannelConfig, remote_ids: Sequence[str]) -> dict[str, RemoteState]:
        """The current state of each post. IDs the platform doesn't know are left out."""

    def scheduled_times(
        self, channel: ChannelConfig, exclude: Sequence[str] = ()
    ) -> list[datetime]:
        """Publish times already taken on the channel, except by the IDs in `exclude`."""

    def reschedule(
        self, channel: ChannelConfig, post: Post, remote_id: str, when: datetime
    ) -> None:
        """Move a scheduled post to `when`."""

    def update(self, channel: ChannelConfig, post: Post, remote_id: str) -> None:
        """Update metadata (title/description/tags/etc.) on an existing post."""

    def normalize_id(self, value: str) -> str:
        """The bare ID from an ID or a link."""

    def link(self, remote_id: str) -> str | None:
        """The post's address, where it can be made from the ID alone."""
