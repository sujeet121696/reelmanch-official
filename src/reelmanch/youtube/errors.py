"""Shared error handling for youtube/* modules.

Every googleapiclient call that can hit the network is wrapped so a rejected
request (bad video ID, missing permission, quota exceeded, ...) surfaces as a
clean YouTubeAPIError with YouTube's own message — never a raw HttpError
traceback leaking up to the CLI or the API layer.
"""

from __future__ import annotations

import http.client
import json

import httplib2
from google.auth.exceptions import TransportError
from googleapiclient.errors import HttpError

from reelmanch.publisher import PlatformError

# What a lost or unreachable connection raises, as opposed to an answer from YouTube.
CONNECTION_ERRORS = (
    OSError,
    http.client.HTTPException,
    httplib2.HttpLib2Error,
    TransportError,
)


class YouTubeAPIError(PlatformError):
    """Raised when the YouTube Data API rejects a request or can't be reached."""


class AuthRequiredError(YouTubeAPIError):
    """Raised when a credential needs the browser consent flow but this process can't run it."""


class WrongChannelError(YouTubeAPIError):
    """Raised when a sign-in belongs to a different YouTube channel than the configured one."""


class UploadOutcomeUnknownError(YouTubeAPIError):
    """Raised when an upload broke off and YouTube never said whether it has the video.

    Uploading again could create a duplicate, so a human has to check the channel first.
    """


class PartialUploadError(YouTubeAPIError):
    """Raised when a video was successfully created but a later step in the
    same upload_video() call (thumbnail, playlist) then failed.

    Carries video_id so a caller can record it (e.g. in a resume-state
    file) instead of only having it embedded in the error message - a real
    video existing on the channel with nothing tracking its ID would look
    like "nothing happened" on the next run and get uploaded again as a
    duplicate.
    """

    def __init__(self, video_id: str, failed_step: str, message: str) -> None:
        super().__init__(message)
        self.video_id = video_id
        self.failed_step = failed_step  # "thumbnail" or "playlist"


def clean_message(exc: HttpError) -> str:
    """Pull YouTube's own error message out of an HttpError, if present."""
    try:
        body = json.loads(exc.content.decode("utf-8"))
        message: str = body["error"]["message"]
        return message
    except Exception:
        return str(exc)
