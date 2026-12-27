"""What Instagram and Threads have in common: a post is first made as a container, which is
published once the video in it has been processed. A container expires after 24 hours.

https://developers.facebook.com/documentation/instagram-platform/content-publishing
https://developers.facebook.com/documentation/threads/posts
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from reelmanch.meta.client import MetaError, later
from reelmanch.publisher import (
    OutcomeUnknownError,
    PlatformError,
    RemoteState,
    Sent,
    TryLaterError,
    Upload,
)

# Meta: ask once a minute, for no more than 5 minutes. Short videos are often ready sooner, so
# the first looks come earlier.
_WAITS = (5, 10, 15, 30, 60, 60, 60, 60)
_CONTAINER_GONE = 24  # publishing a container that expired or isn't there yet


@dataclass(frozen=True)
class Containers:
    """One platform's names for the same requests. Paths are under the account's ID."""

    name: str
    get: Callable[..., dict[str, Any]]
    post: Callable[..., dict[str, Any]]
    status_fields: tuple[str, ...]  # the status, then what explains an error, if there is that
    posts_path: str
    publish_path: str
    limit_path: str

    def _status(self, container: str, token: str) -> tuple[str, str | None]:
        answer = self.get(container, token, fields=",".join(self.status_fields))
        status, *why = (answer.get(field) for field in self.status_fields)
        return str(status), next((str(w) for w in why if w), None)

    def wait_until_ready(self, token: str, upload: Upload) -> None:
        assert upload.id is not None
        for wait in (*_WAITS, None):
            status, why = self._status(upload.id, token)
            if status in ("FINISHED", "PUBLISHED"):
                return
            if status != "IN_PROGRESS":
                upload.started(None)
                raise PlatformError(
                    f"{self.name} couldn't process the video." + (f" ({why})" if why else "")
                )
            if wait is None:
                raise TryLaterError(f"{self.name} is still processing the video.")
            time.sleep(wait)

    def _check_daily_limit(self, account: str, token: str) -> None:
        try:
            answer = self.get(f"{account}/{self.limit_path}", token, fields="config,quota_usage")
            usage = answer["data"][0]
            used, most = int(usage["quota_usage"]), int(usage["config"]["quota_total"])
        except (MetaError, KeyError, IndexError, TypeError, ValueError):
            return  # only a courtesy: the platform itself refuses a post over the limit
        if used >= most:
            raise TryLaterError(f"{self.name}'s limit of {most} posts in 24 hours is used up.")

    def publish(
        self, account: str, token: str, upload: Upload, prepare: Callable[[], None]
    ) -> Sent:
        """Publish the container in `upload`. `prepare` makes one if there is none to use."""
        try:
            # One from an earlier run may have expired, for example while the PC was off.
            if upload.id is not None:
                status, _ = self._status(upload.id, token)
                if status == "PUBLISHED":
                    raise OutcomeUnknownError(
                        f"{self.name} says that this video is already posted."
                    )
                if status in ("EXPIRED", "ERROR"):
                    upload.started(None)
                elif status == "IN_PROGRESS":
                    self.wait_until_ready(token, upload)
        except MetaError as exc:
            raise later(exc) from exc
        if upload.id is None:
            prepare()
        self._check_daily_limit(account, token)
        try:
            fields = {"creation_id": upload.id}
            media_id = str(self.post(f"{account}/{self.publish_path}", token, fields)["id"])
        except (MetaError, KeyError) as exc:
            if isinstance(exc, KeyError) or exc.uncertain:
                raise OutcomeUnknownError(f"{self.name} didn't confirm the post.") from exc
            if exc.code == _CONTAINER_GONE:
                upload.started(None)
                raise TryLaterError(str(exc)) from exc
            raise later(exc) from exc
        try:
            permalink = self.get(media_id, token, fields="permalink").get("permalink")
        except MetaError:
            permalink = None  # it is posted; the next refresh gets the link
        return Sent(media_id, "published", permalink)

    def look_up(self, token: str, container: str) -> RemoteState:
        status, _ = self._status(container, token)
        if status == "PUBLISHED":
            return RemoteState(live=True, publish_at=None)
        if status in ("FINISHED", "EXPIRED", "ERROR"):
            return RemoteState(
                live=False, publish_at=None, failed=f"{self.name} says it isn't posted."
            )
        raise OutcomeUnknownError(f"{self.name} doesn't say yet whether it is posted.")

    def states(
        self, account: str, token: str, remote_ids: Sequence[str]
    ) -> dict[str, RemoteState]:
        found = {}
        for remote_id in remote_ids:
            if not remote_id.isdigit():
                if state := self._find_by_shortcode(account, token, remote_id):
                    found[remote_id] = state
                continue
            try:
                permalink = self.get(remote_id, token, fields="permalink").get("permalink")
            except MetaError as exc:
                if exc.code != 100:  # "Unsupported get request": there is no such post
                    raise
                continue
            found[remote_id] = RemoteState(live=True, publish_at=None, permalink=permalink)
        return found

    def _find_by_shortcode(self, account: str, token: str, shortcode: str) -> RemoteState | None:
        """A link has only the post's short name, so look for it among the newest 100 posts."""
        newest = self.get(f"{account}/{self.posts_path}", token, fields="id,permalink", limit=100)
        for media in newest.get("data", []):
            if f"/{shortcode}/" in str(media.get("permalink")) + "/":
                return RemoteState(
                    live=True,
                    publish_at=None,
                    permalink=media["permalink"],
                    remote_id=str(media["id"]),
                )
        return None
