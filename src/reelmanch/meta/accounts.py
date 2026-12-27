"""Connecting a channel to a Facebook Page and the Instagram account linked to it.

The user makes one Meta app of their own (saved once, for all channels) and pastes a short-lived
access token from Meta's Graph API Explorer. find_pages() swaps it for a long-lived one, and
connect() saves the Page's own token, which Meta says has no end date:
https://developers.facebook.com/documentation/facebook-login/guides/access-tokens/get-long-lived
Access to data can still lapse after 90 days, so status() also asks Meta when that is.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from reelmanch.config import DEFAULT_CONFIG_PATH, ChannelConfig, ConfigError, set_meta_account
from reelmanch.meta import client
from reelmanch.meta.client import MetaError
from reelmanch.publisher import PlatformError

# What the token needs. For Instagram, Meta's pages also name ads_management and ads_read, but
# only for people whose role on the Page comes from Business Manager. Their Pages are also left
# out of the answer without business_management, say replies in Meta's developer forum. Not
# required here, because a Page outside a business portfolio needs none of the three.
# https://developers.facebook.com/documentation/instagram-platform/content-publishing
FACEBOOK_PERMISSIONS = ("pages_show_list", "pages_read_engagement", "pages_manage_posts")
INSTAGRAM_PERMISSIONS = ("instagram_basic", "instagram_content_publish")


@dataclass(frozen=True)
class MetaApp:
    app_id: str
    app_secret: str


@dataclass(frozen=True)
class Page:
    id: str
    name: str
    token: str
    can_post: bool  # the user may create content on it
    instagram_id: str | None
    instagram_name: str | None


@dataclass(frozen=True)
class SavedAccount:
    """What the token file of a channel holds."""

    page_name: str
    page_token: str
    instagram_name: str | None = None


@dataclass(frozen=True)
class ConnectionStatus:
    works: bool
    problem: str | None = None
    reconnect_by: datetime | None = None  # when Meta stops giving the app data


def write_secret(path: Path, content: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_name(path.name + ".tmp")
    draft.write_text(json.dumps(content), encoding="utf-8", newline="\n")
    try:
        draft.chmod(0o600)  # does nothing useful on Windows; the folder is the user's own there
    except OSError:
        pass
    draft.replace(path)


def _app_path(config_path: Path) -> Path:
    return config_path.parent / "secrets" / "meta_app.json"


def load_app(config_path: Path = DEFAULT_CONFIG_PATH) -> MetaApp | None:
    try:
        return MetaApp(**json.loads(_app_path(config_path).read_text(encoding="utf-8")))
    except FileNotFoundError:
        return None
    except (ValueError, TypeError) as exc:
        raise ConfigError("secrets/meta_app.json is damaged. Save the Meta app again.") from exc


def save_app(app_id: str, app_secret: str, *, config_path: Path = DEFAULT_CONFIG_PATH) -> MetaApp:
    """Check the app with Meta, then save it. Every channel uses the same one."""
    app = MetaApp(app_id.strip(), app_secret.strip())
    if not app.app_id.isdigit() or not app.app_secret:
        raise ConfigError("The App ID is a number, and the App secret can't be empty.")
    try:
        client.get(app.app_id, _app_token(app), fields="id")
    except MetaError as exc:
        if exc.uncertain:
            raise
        raise MetaError(
            f"Meta doesn't accept this App ID and secret. Copy both again. ({exc})", code=exc.code
        ) from exc
    write_secret(_app_path(config_path), asdict(app))
    return app


def _app_token(app: MetaApp) -> str:
    return f"{app.app_id}|{app.app_secret}"


def _require_app(config_path: Path) -> MetaApp:
    app = load_app(config_path)
    if app is None:
        raise ConfigError("Save your Meta app's ID and secret first.")
    return app


def _token_info(app: MetaApp, token: str) -> dict[str, Any]:
    data = client.get("debug_token", _app_token(app), input_token=token).get("data")
    return data if isinstance(data, dict) else {}


def find_pages(user_token: str, *, config_path: Path = DEFAULT_CONFIG_PATH) -> list[Page]:
    """The Pages an access token gives access to, each with its Instagram account, if any."""
    app = _require_app(config_path)
    user_token = user_token.strip()
    if not user_token:
        raise ConfigError("Paste an access token first.")
    try:
        long_lived = client.get(
            "oauth/access_token",
            None,
            grant_type="fb_exchange_token",
            client_id=app.app_id,
            client_secret=app.app_secret,
            fb_exchange_token=user_token,
        )["access_token"]
    except (MetaError, KeyError) as exc:
        if isinstance(exc, MetaError) and exc.uncertain:
            raise
        raise MetaError(
            "Meta doesn't accept this access token. Make a new one in the Graph API Explorer, "
            f"with your own Meta app picked there. ({exc})"
        ) from exc
    granted = _token_info(app, long_lived).get("scopes") or []
    if missing := [p for p in FACEBOOK_PERMISSIONS if p not in granted]:
        raise MetaError(
            f"The access token is missing: {', '.join(missing)}. Tick that in the Graph API "
            "Explorer and make a new token."
        )
    pages: list[Page] = []
    after: dict[str, object] = {}
    while True:
        answer = client.get(
            "me/accounts", long_lived, fields="id,name,access_token,tasks", limit=100, **after
        )
        pages += [_page(entry) for entry in answer.get("data", []) if entry.get("access_token")]
        cursor = answer.get("paging", {}).get("cursors", {}).get("after")
        if not cursor or not answer.get("paging", {}).get("next"):
            break
        after = {"after": cursor}
    if not pages:
        raise MetaError(
            "No Facebook Pages found. When Meta asks which Pages the app may use, tick yours. If "
            "your Page is in a business portfolio, also add business_management to the token."
        )
    if missing := [p for p in INSTAGRAM_PERMISSIONS if p not in granted]:
        if any(p.instagram_id for p in pages):
            raise MetaError(
                f"For Instagram, the access token is missing: {', '.join(missing)}. Tick that in "
                "the Graph API Explorer and make a new token."
            )
    return pages


def _page(entry: dict[str, Any]) -> Page:
    token = str(entry["access_token"])
    linked = client.get(str(entry["id"]), token, fields="instagram_business_account").get(
        "instagram_business_account"
    )
    instagram_id = str(linked["id"]) if linked else None
    return Page(
        id=str(entry["id"]),
        name=str(entry.get("name") or entry["id"]),
        token=token,
        can_post="CREATE_CONTENT" in (entry.get("tasks") or []),
        instagram_id=instagram_id,
        instagram_name=_instagram_name(instagram_id, token) if instagram_id else None,
    )


def _instagram_name(instagram_id: str, token: str) -> str | None:
    try:
        return client.get(instagram_id, token, fields="username").get("username")
    except MetaError as exc:
        if exc.uncertain:
            raise
        return None  # only a name: a missing instagram_basic is reported by find_pages()


def connect(
    channel: ChannelConfig,
    user_token: str,
    page_id: str,
    *,
    config_path: Path = DEFAULT_CONFIG_PATH,
) -> ChannelConfig:
    """Let `channel` post to this Page and its Instagram account. Posts nothing."""
    pages = find_pages(user_token, config_path=config_path)
    page = next((p for p in pages if p.id == page_id), None)
    if page is None:
        raise MetaError("That Page isn't one this access token can use.")
    if not page.can_post:
        raise MetaError(f"Your Facebook account isn't allowed to post on {page.name}.")
    connected = set_meta_account(
        channel.key, page.id, page.instagram_id, config_path=config_path
    )
    assert connected.meta is not None
    write_secret(
        connected.meta.token_file,
        asdict(SavedAccount(page.name, page.token, page.instagram_name)),
    )
    return connected


def disconnect(channel: ChannelConfig, *, config_path: Path = DEFAULT_CONFIG_PATH) -> ChannelConfig:
    """Forget the Page and Instagram account, and delete the saved token. Posts stay online."""
    if channel.meta:
        channel.meta.token_file.unlink(missing_ok=True)
    return set_meta_account(channel.key, None, config_path=config_path)


def saved_account(channel: ChannelConfig) -> SavedAccount:
    if channel.meta is None:
        raise PlatformError(f"{channel.display_name} isn't connected to Facebook. See Admin.")
    try:
        content = channel.meta.token_file.read_text(encoding="utf-8")
        return SavedAccount(**json.loads(content))
    except (OSError, ValueError, TypeError) as exc:
        raise PlatformError(
            f"The saved Facebook connection of {channel.display_name} can't be read. "
            "Reconnect it in Admin."
        ) from exc


def page_access(channel: ChannelConfig) -> tuple[str, str]:
    """The Page's ID and token."""
    token = saved_account(channel).page_token
    assert channel.meta is not None
    return channel.meta.page_id, token


def instagram_access(channel: ChannelConfig) -> tuple[str, str]:
    """The Instagram account's ID, and the token of its Page, which is what Meta wants for it."""
    token = saved_account(channel).page_token
    assert channel.meta is not None
    if not channel.meta.instagram_id:
        raise PlatformError(
            f"{channel.display_name} has no Instagram account connected. See Admin."
        )
    return channel.meta.instagram_id, token


def status(channel: ChannelConfig, *, config_path: Path = DEFAULT_CONFIG_PATH) -> ConnectionStatus:
    """Ask Meta whether the saved connection still works. Raises MetaError if it can't say."""
    try:
        info = _token_info(_require_app(config_path), saved_account(channel).page_token)
    except (ConfigError, PlatformError) as exc:
        if isinstance(exc, MetaError):
            raise
        return ConnectionStatus(False, str(exc))
    if not info.get("is_valid"):
        return ConnectionStatus(False, "Meta no longer accepts this connection.")
    lapses = info.get("data_access_expires_at") or 0
    by = datetime.fromtimestamp(lapses, UTC) if lapses else None
    needed = FACEBOOK_PERMISSIONS + (
        INSTAGRAM_PERMISSIONS if channel.meta and channel.meta.instagram_id else ()
    )
    if missing := [p for p in needed if p not in (info.get("scopes") or [])]:
        return ConnectionStatus(False, f"These permissions are gone: {', '.join(missing)}.", by)
    if by and by <= datetime.now(UTC):
        return ConnectionStatus(False, "Meta's 90 days of data access are over.", by)
    return ConnectionStatus(True, None, by)
