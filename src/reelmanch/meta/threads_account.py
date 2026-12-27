"""Connecting a channel to a Threads account.

Threads has its own sign-in, apart from Facebook's: the Meta app needs the Threads use case, which
has an app secret of its own, and the account must be a Threads Tester of the app. The user pastes
an access token from the app's Threads settings. connect() swaps a short-lived one for one that
lasts 60 days, and renew() keeps that alive:
https://developers.facebook.com/docs/threads/get-started/long-lived-tokens
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from reelmanch.config import (
    DEFAULT_CONFIG_PATH,
    ChannelConfig,
    ConfigError,
    ThreadsAccount,
    set_threads_account,
)
from reelmanch.meta import client
from reelmanch.meta.accounts import ConnectionStatus, write_secret
from reelmanch.meta.client import MetaError
from reelmanch.publisher import PlatformError

PERMISSIONS = ("threads_basic", "threads_content_publish")

# A token that ends sooner than this is a short-lived one.
_SHORT = timedelta(days=2)
# Renewing starts early, so that a computer that is off for a few weeks doesn't lose the account.
_RENEW_BEFORE = timedelta(days=45)


@dataclass(frozen=True)
class SavedThreads:
    """What the token file of a channel holds."""

    username: str
    token: str
    expires_at: int  # Unix time


def _token_info(token: str) -> dict[str, Any]:
    data = client.threads_get("debug_token", token, input_token=token).get("data")
    return data if isinstance(data, dict) else {}


def _lasting(answer: dict[str, Any]) -> tuple[str, int]:
    ends = datetime.now(UTC) + timedelta(seconds=int(answer["expires_in"]))
    return str(answer["access_token"]), int(ends.timestamp())


def connect(
    channel: ChannelConfig,
    token: str,
    app_secret: str,
    *,
    config_path: Path = DEFAULT_CONFIG_PATH,
) -> ChannelConfig:
    """Let `channel` post to the account this token belongs to. Posts nothing.

    The secret is only used here, to make the token last, and isn't saved.
    """
    token, app_secret = token.strip(), app_secret.strip()
    if not token or not app_secret:
        raise ConfigError("Fill in the Threads app secret and the access token.")
    try:
        info = _token_info(token)
        if missing := [p for p in PERMISSIONS if p not in (info.get("scopes") or [])]:
            raise PlatformError(
                f"The access token is missing: {', '.join(missing)}. Add that to the Threads use "
                "case of your Meta app and make a new token."
            )
        ends = int(info.get("expires_at") or 0)
        if ends < (datetime.now(UTC) + _SHORT).timestamp():
            token, ends = _lasting(
                client.threads_token(
                    "access_token", token, grant_type="th_exchange_token", client_secret=app_secret
                )
            )
        account = client.threads_get("me", token, fields="id,username")
        user_id, username = str(account["id"]), str(account["username"])
    except (MetaError, KeyError, ValueError) as exc:
        if isinstance(exc, MetaError) and exc.uncertain:
            raise
        raise PlatformError(
            "Threads doesn't accept this. Make a new access token, and copy the Threads app "
            f"secret, which isn't the same as the App secret. ({exc})"
        ) from exc
    connected = set_threads_account(channel.key, user_id, config_path=config_path)
    assert connected.threads is not None
    write_secret(connected.threads.token_file, asdict(SavedThreads(username, token, ends)))
    return connected


def disconnect(channel: ChannelConfig, *, config_path: Path = DEFAULT_CONFIG_PATH) -> ChannelConfig:
    """Forget the Threads account, and delete the saved token. Posts stay online."""
    if channel.threads:
        channel.threads.token_file.unlink(missing_ok=True)
    return set_threads_account(channel.key, None, config_path=config_path)


def saved_threads(channel: ChannelConfig) -> SavedThreads:
    try:
        content = _account(channel).token_file.read_text(encoding="utf-8")
        return SavedThreads(**json.loads(content))
    except (OSError, ValueError, TypeError) as exc:
        raise PlatformError(
            f"The saved Threads connection of {channel.display_name} can't be read. "
            "Reconnect it in Admin."
        ) from exc


def _account(channel: ChannelConfig) -> ThreadsAccount:
    if channel.threads is None:
        raise PlatformError(f"{channel.display_name} isn't connected to Threads. See Admin.")
    return channel.threads


def threads_access(channel: ChannelConfig) -> tuple[str, str]:
    """The account's ID and token."""
    return _account(channel).user_id, saved_threads(channel).token


def renew(channel: ChannelConfig) -> None:
    """Give the saved token another 60 days, once a good part of them is over.

    One that has already ended can't be renewed: the account has to be connected again.
    """
    saved = saved_threads(channel)
    left = datetime.fromtimestamp(saved.expires_at, UTC) - datetime.now(UTC)
    if not timedelta(0) < left < _RENEW_BEFORE:
        return
    answer = client.threads_token(
        "refresh_access_token", saved.token, grant_type="th_refresh_token"
    )
    try:
        token, ends = _lasting(answer)
    except (KeyError, ValueError) as exc:
        raise PlatformError("Threads didn't renew the connection.") from exc
    write_secret(_account(channel).token_file, asdict(SavedThreads(saved.username, token, ends)))


def status(channel: ChannelConfig) -> ConnectionStatus:
    """Ask Threads whether the saved connection still works. Raises MetaError if it can't say."""
    try:
        info = _token_info(saved_threads(channel).token)
    except PlatformError as exc:
        if isinstance(exc, MetaError) and exc.temporary:
            raise
        return ConnectionStatus(False, str(exc))
    if not info.get("is_valid"):
        return ConnectionStatus(False, "Threads no longer accepts this connection.")
    if missing := [p for p in PERMISSIONS if p not in (info.get("scopes") or [])]:
        return ConnectionStatus(False, f"These permissions are gone: {', '.join(missing)}.")
    ends = int(info.get("expires_at") or 0)
    return ConnectionStatus(True, None, datetime.fromtimestamp(ends, UTC) if ends else None)
