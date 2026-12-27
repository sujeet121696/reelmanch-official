"""Shared helper for calling any Google API client with automatic
credential-profile fallback.

Used by every reelmanch.youtube.* module that talks to a Google API
(upload.py, comments.py, analytics.py) - not just the CLI/scratchpad
scripts, so the local web UI benefits too. See config.CredentialProfile
for why each profile needs its own Google Cloud project.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import TypeVar
from zoneinfo import ZoneInfo

from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import Resource, build
from googleapiclient.errors import HttpError

from reelmanch.config import ChannelConfig, CredentialProfile
from reelmanch.posts.ledger import data_dir
from reelmanch.youtube.auth import consent, get_credentials_for_profile, save_token
from reelmanch.youtube.errors import (
    CONNECTION_ERRORS,
    AuthRequiredError,
    WrongChannelError,
    YouTubeAPIError,
    clean_message,
)

T = TypeVar("T")

# Daily quotas that are used up, with when they reset. Skipping them saves a doomed request on
# every call - a scan across dozens of videos would otherwise retry a known-dead credential on
# every single one. Persisted in `REELMANCH_HOME/quota.json` so separate CLI invocations also
# skip an exhausted project until midnight Pacific Time. The key is (client_secret path, quota):
# Google counts quota per Cloud project, so profiles sharing a client_secret share it, and
# separately for uploads, other Data API calls and Analytics, so running out of one must not
# block the others.
# https://developers.google.com/youtube/v3/determine_quota_cost
_exhausted_until: dict[tuple[str, str], datetime] = {}
_QUOTA_TIMEZONE = ZoneInfo("America/Los_Angeles")


def _quota_cache_path() -> Path:
    return data_dir() / "quota.json"


def _load_exhausted() -> dict[tuple[str, str], datetime]:
    path = _quota_cache_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, list):
        return {}
    now = datetime.now(UTC)
    loaded: dict[tuple[str, str], datetime] = {}
    for entry in raw:
        try:
            secret, quota, until_str = entry["secret"], entry["quota"], entry["until"]
            until = datetime.fromisoformat(until_str)
            if until.tzinfo is None:
                continue
            if until > now:
                loaded[str(secret), str(quota)] = until.astimezone(UTC)
        except (KeyError, TypeError, ValueError):
            continue
    return loaded


def _save_exhausted(entries: dict[tuple[str, str], datetime]) -> None:
    now = datetime.now(UTC)
    payload = [
        {"secret": secret, "quota": quota, "until": until.astimezone(UTC).isoformat()}
        for (secret, quota), until in entries.items()
        if until > now
    ]
    path = _quota_cache_path()
    tmp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(payload), encoding="utf-8", newline="\n")
        tmp.replace(path)
    except OSError:
        tmp.unlink(missing_ok=True)


def _next_quota_reset(now: datetime) -> datetime:
    """Daily quotas reset at midnight Pacific Time."""
    tomorrow = now.astimezone(_QUOTA_TIMEZONE).date() + timedelta(days=1)
    return datetime.combine(tomorrow, time(), tzinfo=_QUOTA_TIMEZONE).astimezone(UTC)


def is_quota_error(exc: HttpError) -> bool:
    try:
        body = json.loads(exc.content.decode("utf-8"))
        errors = body.get("error", {}).get("errors", [])
        return any(e.get("reason") == "quotaExceeded" for e in errors)
    except Exception:
        return False


@dataclass(frozen=True)
class SignedInChannel:
    id: str
    title: str


# Sign-ins already found to belong to their configured channel, as (token file, channel ID).
_checked: set[tuple[Path, str]] = set()


def signed_in_channel(creds: Credentials) -> SignedInChannel:
    """The YouTube channel a sign-in acts as."""
    youtube = build("youtube", "v3", credentials=creds)
    items = youtube.channels().list(part="snippet", mine=True).execute().get("items")
    if not items:
        raise WrongChannelError("The Google account that signed in has no YouTube channel.")
    return SignedInChannel(id=items[0]["id"], title=items[0]["snippet"]["title"])


def check_signed_in_channel(
    channel: ChannelConfig, profile: CredentialProfile, actual: SignedInChannel
) -> None:
    """Raise WrongChannelError if `actual` isn't the channel's configured channel_id."""
    if channel.channel_id and actual.id != channel.channel_id:
        raise WrongChannelError(
            f"'{channel.key}' should be YouTube channel {channel.channel_id}, but the "
            f"'{profile.label}' sign-in is for '{actual.title}' ({actual.id}). Delete "
            f"{profile.token_file} and run "
            f"`reelmanch auth {channel.key} --profile {profile.label}` again."
        )


def sign_in(
    channel: ChannelConfig, profile: CredentialProfile, timeout_seconds: int = 180
) -> SignedInChannel:
    """Sign in through Google's consent screen, for the web UI's Sign in button.

    An earlier sign-in is replaced only once the new one works and belongs to the right channel.
    """
    creds = consent(profile, timeout_seconds)
    try:
        actual = signed_in_channel(creds)
    except HttpError as exc:
        raise YouTubeAPIError(f"YouTube refused the sign-in: {clean_message(exc)}") from exc
    except CONNECTION_ERRORS as exc:
        raise YouTubeAPIError(f"The connection to YouTube failed: {exc}") from exc
    if channel.channel_id and actual.id != channel.channel_id:
        raise WrongChannelError(
            f"That sign-in is for '{actual.title}' ({actual.id}), but {channel.display_name} is "
            f"set to {channel.channel_id}. It wasn't saved. Sign in again and pick the right one."
        )
    save_token(profile, creds)
    return actual


def with_fallback(
    channel: ChannelConfig,
    call: Callable[[Resource], T],
    *,
    service: str = "youtube",
    version: str = "v3",
    quota: str | None = None,
) -> T:
    """Run `call` against each of channel.credentials in order, moving to
    the next profile only on a quotaExceeded error.

    Each profile should come from its own Google Cloud project - quota is
    per-project, so retrying with a *different token from the same
    project* would just hit the same wall again. A non-quota HttpError
    (bad video ID, missing permission, ...) raises immediately without
    trying other profiles, since a different credential wouldn't fix it.
    A single-profile channel behaves exactly as before (no retry, whatever
    error comes back propagates straight up).

    `service`/`version` select which Google API to build (default the
    YouTube Data API v3) - analytics.py passes ("youtubeAnalytics", "v2")
    for the same fallback behavior against a different API. `quota` names
    the daily quota the call counts against, when that isn't simply the
    service's own: videos.insert passes "upload".

    If the channel has a channel_id, each sign-in is checked against it before its first use,
    so nothing is ever posted to another channel. A lost connection or a revoked sign-in is
    raised as a YouTubeAPIError.
    """
    last_exc: HttpError | None = None
    now = datetime.now(UTC)
    persisted = _load_exhausted()
    for pool, until in persisted.items():
        if pool not in _exhausted_until or until > _exhausted_until[pool]:
            _exhausted_until[pool] = until
    for i, profile in enumerate(channel.credentials):
        is_last = i == len(channel.credentials) - 1
        pool = (str(profile.client_secret), quota or service)
        cached_until = _exhausted_until.get(pool)
        if cached_until and now < cached_until and not is_last:
            continue
        creds = get_credentials_for_profile(profile)
        try:
            if channel.channel_id and (profile.token_file, channel.channel_id) not in _checked:
                main_pool, pool = pool, (pool[0], "youtube")  # what the check itself counts as
                check_signed_in_channel(channel, profile, signed_in_channel(creds))
                pool = main_pool
                _checked.add((profile.token_file, channel.channel_id))
            return call(build(service, version, credentials=creds))
        except (FileNotFoundError, PermissionError):
            raise  # a local file, not the connection
        except RefreshError as exc:
            raise AuthRequiredError(
                f"Google no longer accepts the '{profile.label}' sign-in: run "
                f"`reelmanch auth {channel.key} --profile {profile.label}`, then retry."
            ) from exc
        except CONNECTION_ERRORS as exc:
            raise YouTubeAPIError(f"The connection to YouTube failed: {exc}") from exc
        except HttpError as exc:
            if is_quota_error(exc):
                _exhausted_until[pool] = _next_quota_reset(datetime.now(UTC))
                _save_exhausted(_exhausted_until)
                if not is_last:
                    print(f"  quota exceeded on credential '{profile.label}', trying next...")
                    last_exc = exc
                    continue
            raise
    assert last_exc is not None  # unreachable if credentials is non-empty
    raise last_exc
