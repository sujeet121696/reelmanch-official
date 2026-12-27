"""Load and validate channel configuration from channels.yaml.

channels.yaml is gitignored (per-machine, references local secret files). The web UI's Admin
screen creates and edits it through add_channel, update_channel, remove_channel and
order_channels; channels.example.yaml shows every setting for editing it by hand.
"""

from __future__ import annotations

import re
import textwrap
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from tzlocal import get_localzone_name

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "channels.yaml"


class ConfigError(RuntimeError):
    """Raised when channels.yaml is missing, unreadable, or malformed."""


class NoChannelsError(ConfigError):
    """Raised when channels.yaml doesn't exist or lists no channels yet: a new setup."""


def local_timezone() -> str:
    """This computer's timezone, for a channel that doesn't name its own."""
    try:
        return get_localzone_name() or "UTC"
    except (ZoneInfoNotFoundError, ValueError):
        return "UTC"


@dataclass(frozen=True)
class CredentialProfile:
    """One OAuth client + cached token, tied to one Google Cloud project.

    YouTube Data API quota is per-project, not per-token - a second profile
    only helps if its client_secret comes from a genuinely different GCP
    project with its own YouTube Data API v3 enabled. Two profiles built
    from the same client_secret share the same quota pool.
    """

    label: str
    client_secret: Path
    token_file: Path


@dataclass(frozen=True)
class MetaAccount:
    """The Facebook Page a channel posts to, and the Instagram account linked to that Page."""

    page_id: str
    token_file: Path
    instagram_id: str | None = None  # None: the Page has no Instagram account, so Facebook only


@dataclass(frozen=True)
class ThreadsAccount:
    """The Threads account a channel posts to."""

    user_id: str
    token_file: Path


@dataclass(frozen=True)
class ChannelConfig:
    key: str
    display_name: str
    credentials: tuple[CredentialProfile, ...]
    # Posting queue (reelmanch/posts/): where this channel's video folders
    # and its posts ledger live, and the daily publish times ("HH:MM" in
    # `timezone`) that `reelmanch post schedule` fills in order. Optional:
    # a channel without them can still upload directly.
    media_dir: Path | None = None
    timezone: str = field(default_factory=local_timezone)
    slots: tuple[str, ...] = ()
    # The YouTube channel ID ("UC...") every sign-in must belong to. Optional: when set, calls
    # with a sign-in for any other channel are refused (see youtube/client.py).
    channel_id: str | None = None
    # Set by connecting Facebook and Instagram (see meta/accounts.py).
    meta: MetaAccount | None = None
    threads: ThreadsAccount | None = None  # see meta/threads_account.py

    @property
    def platforms(self) -> tuple[str, ...]:
        """The platforms this channel can post to."""
        instagram = self.meta is not None and self.meta.instagram_id is not None
        return (
            "youtube",
            *(("facebook",) if self.meta else ()),
            *(("instagram",) if instagram else ()),
            # Threads gets its videos from Instagram.
            *(("threads",) if instagram and self.threads else ()),
        )

    @property
    def client_secret(self) -> Path:
        """The primary (first) profile's client_secret - convenience for
        callers that only ever want one credential (e.g. the interactive
        `reelmanch auth` command authorizing a specific profile)."""
        return self.credentials[0].client_secret

    @property
    def token_file(self) -> Path:
        """The primary (first) profile's token_file - see client_secret."""
        return self.credentials[0].token_file


def load_channels(config_path: Path = DEFAULT_CONFIG_PATH) -> dict[str, ChannelConfig]:
    """Parse channels.yaml into a dict keyed by channel key, in the order the file lists them.

    That order is what the CLI and web UI show, and the first channel is the UI's default.

    Each channel needs at least one credential profile. The preferred shape
    is a `credentials:` list (each entry: label, client_secret, token_file)
    so a channel can list a fallback profile from a second Google Cloud
    project to use if the primary's quota is exhausted - see
    CredentialProfile. The older flat `client_secret`/`token_file` shape
    (a single implicit "primary" profile) still works unchanged, so
    existing channels.yaml files don't need to be touched to keep working.
    """
    if not config_path.exists():
        raise NoChannelsError(
            f"{config_path} not found. Add your first channel on the web UI's Admin screen "
            "(`reelmanch serve`), or copy channels.example.yaml to that path and edit it."
        )

    try:
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"{config_path} is not valid YAML: {exc}") from exc
    entries = raw.get("channels") or {}
    if not entries:
        raise NoChannelsError(f"No channels defined under 'channels:' in {config_path}.")

    base_dir = config_path.parent
    channels: dict[str, ChannelConfig] = {}
    for key, entry in entries.items():
        channels[key] = _parse_channel(base_dir, key, entry)

    return channels


def add_channel(
    key: str,
    display_name: str,
    *,
    media_dir: str | None = None,
    timezone: str | None = None,
    slots: Sequence[str] = (),
    config_path: Path = DEFAULT_CONFIG_PATH,
) -> ChannelConfig:
    """Add a channel to the end of channels.yaml and return it.

    It uses the first channel's OAuth client and gets its own token file, so it still needs
    signing in. The timezone is this computer's unless given.
    """
    display_name = _parse_display_name(display_name)
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", key):
        raise ConfigError(
            f"Channel key {key!r} can only use a-z, 0-9 and single hyphens, like my-channel."
        )

    base_dir = config_path.parent
    text = _read(config_path) if config_path.exists() else ""
    try:
        channels = load_channels(config_path)
    except NoChannelsError:
        channels = {}
    if key in channels:
        raise ConfigError(f"Channel '{key}' already exists.")

    token_file = f"secrets/token_{key}.json"
    if (base_dir / token_file).exists():
        # Reusing it would connect the new channel to whichever account that sign-in is for.
        raise ConfigError(
            f"{token_file} already holds a saved sign-in. Use another key, or remove that file."
        )
    if media_dir:
        _require_folder(base_dir, media_dir)

    client_secret = "secrets/client_secret.json"
    if channels:
        path = next(iter(channels.values())).client_secret
        client_secret = (
            path.relative_to(base_dir) if path.is_relative_to(base_dir) else path
        ).as_posix()

    entry: dict[str, object] = {"display_name": display_name}
    if media_dir:
        entry["media_dir"] = media_dir
    entry["timezone"] = _parse_timezone(key, timezone or local_timezone())
    if slots:
        entry["slots"] = list(_parse_slots(key, list(slots)))
    entry |= {"client_secret": client_secret, "token_file": token_file}
    added = _parse_channel(base_dir, key, entry)

    block = yaml.safe_dump({key: entry}, allow_unicode=True, sort_keys=False)
    if channels:
        header = ""
        indent = " " * _channel_nodes(text)[0][0].start_mark.column
    else:
        header, indent = "channels:\n", "  "
        # A bare `channels:` left in the file would otherwise be there twice.
        text = re.sub(r"(?m)^channels:[ \t]*(\{\})?[ \t]*(?:\r?\n|\Z)", "", text)
    if text and not text.endswith("\n"):
        text += "\n"
    _save(
        config_path,
        text + header + "\n" + textwrap.indent(block, indent),
        {**channels, key: added},
    )
    return added


def update_channel(
    key: str,
    *,
    display_name: str,
    media_dir: str | None,
    timezone: str,
    slots: Sequence[str],
    channel_id: str | None,
    config_path: Path = DEFAULT_CONFIG_PATH,
) -> ChannelConfig:
    """Change a channel's settings in channels.yaml and return it.

    Only the lines of settings that really change are rewritten. The key and the credentials
    stay as they are: posts and saved sign-ins belong to them.
    """
    channels = load_channels(config_path)
    old = _find(channels, key)
    base_dir = config_path.parent
    new = replace(
        old,
        display_name=_parse_display_name(display_name),
        media_dir=_resolve(base_dir, media_dir) if media_dir else None,
        timezone=_parse_timezone(key, timezone),
        slots=_parse_slots(key, list(slots)),
        channel_id=_parse_channel_id(key, channel_id),
    )
    changes: dict[str, object] = {}
    if new.display_name != old.display_name:
        changes["display_name"] = new.display_name
    if new.media_dir != old.media_dir:
        # Only a new folder is checked, so a channel on an unplugged drive can still be edited.
        if media_dir:
            _require_folder(base_dir, media_dir)
        changes["media_dir"] = media_dir or None
    if new.timezone != old.timezone:
        changes["timezone"] = new.timezone
    if new.slots != old.slots:
        changes["slots"] = list(new.slots) or None
    if new.channel_id != old.channel_id:
        changes["channel_id"] = new.channel_id
    if changes:
        text = _edit_entry(_read(config_path), key, changes)
        _save(config_path, text, {**channels, key: new})
    return new


def set_meta_account(
    key: str,
    page_id: str | None,
    instagram_id: str | None = None,
    *,
    config_path: Path = DEFAULT_CONFIG_PATH,
) -> ChannelConfig:
    """Record which Page and Instagram account a channel posts to. No page_id disconnects it."""
    entry: dict[str, str] | None = None
    if page_id:
        entry = {"page_id": page_id, "token_file": f"secrets/meta_{key}.json"}
        if instagram_id:
            entry["instagram_id"] = instagram_id
    account = _parse_meta(config_path.parent, key, entry)
    return _set_account(config_path, key, "meta", entry, meta=account)


def set_threads_account(
    key: str, user_id: str | None, *, config_path: Path = DEFAULT_CONFIG_PATH
) -> ChannelConfig:
    """Record which Threads account a channel posts to. No user_id disconnects it."""
    entry = {"user_id": user_id, "token_file": f"secrets/threads_{key}.json"} if user_id else None
    account = _parse_threads(config_path.parent, key, entry)
    return _set_account(config_path, key, "threads", entry, threads=account)


def _set_account(
    config_path: Path, key: str, name: str, entry: dict[str, str] | None, **change: Any
) -> ChannelConfig:
    channels = load_channels(config_path)
    old = _find(channels, key)
    new = replace(old, **change)
    if new != old:
        text = _edit_entry(_read(config_path), key, {name: entry})
        _save(config_path, text, {**channels, key: new})
    return new


def remove_channel(key: str, *, config_path: Path = DEFAULT_CONFIG_PATH) -> None:
    """Take a channel out of channels.yaml. Its saved sign-in and post history are kept."""
    channels = load_channels(config_path)
    _find(channels, key)
    if len(channels) == 1:
        raise ConfigError("This is the only channel. Add another one before removing it.")
    before, blocks, after = _split_channels(_read(config_path))
    del blocks[key]
    del channels[key]
    _save(config_path, before + "".join(blocks.values()) + after, channels)


def order_channels(keys: Sequence[str], *, config_path: Path = DEFAULT_CONFIG_PATH) -> None:
    """Put the channels in channels.yaml in this order. The first is the web UI's default."""
    channels = load_channels(config_path)
    if sorted(keys) != sorted(channels):
        raise ConfigError("The order must list every channel once. Reload the page and try again.")
    before, blocks, after = _split_channels(_read(config_path))
    _save(
        config_path,
        before + "".join(blocks[k] for k in keys) + after,
        {k: channels[k] for k in keys},
    )


# channels.yaml belongs to the user, so it is edited as text: comments, quoting and settings
# this module doesn't know stay as they are. _save() then proves that the result loads as
# exactly the intended channels before it replaces the file.


def _read(config_path: Path) -> str:
    return config_path.read_bytes().decode("utf-8")  # read_text() would change CRLF to LF


def _save(config_path: Path, text: str, expected: dict[str, ChannelConfig]) -> None:
    newline = "\r\n" if "\r\n" in text else "\n"
    draft = config_path.with_name(config_path.name + ".tmp")
    try:
        draft.write_bytes(re.sub(r"\r?\n", newline, text).encode("utf-8"))
        try:
            saved = list(load_channels(draft).items())
        except ConfigError:
            saved = None
        if saved != list(expected.items()):
            raise ConfigError(
                f"Couldn't make this change without affecting the rest of {config_path.name}. "
                "Make it there by hand."
            )
        draft.replace(config_path)
    finally:
        draft.unlink(missing_ok=True)


def _channel_nodes(text: str) -> list[tuple[yaml.Node, yaml.Node]]:
    """The (key, settings) nodes of each channel. load_channels has already read the file."""
    root = yaml.compose(text, Loader=yaml.SafeLoader)
    assert isinstance(root, yaml.MappingNode)
    channels = next(value for name, value in root.value if name.value == "channels")
    return channels.value


def _split_channels(text: str) -> tuple[str, dict[str, str], str]:
    """Split the file into the text before the channels, each channel's own, and the rest.

    A comment directly above a channel, at the same indentation, belongs to that channel.
    """
    lines = text.splitlines(keepends=True)
    if not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    starts: dict[str, int] = {}
    for name, _ in _channel_nodes(text):
        start = name.start_mark.line
        comment = " " * name.start_mark.column + "#"
        while start and lines[start - 1].startswith(comment):
            start -= 1
        starts[name.value] = start
    first, last = next(iter(starts.values())), list(starts.values())[-1]
    # Anything less indented than the channels is another setting or a note under the list.
    column = _channel_nodes(text)[0][0].start_mark.column
    end = next(
        (
            i
            for i in range(last + 1, len(lines))
            if lines[i].strip() and len(lines[i]) - len(lines[i].lstrip()) < column
        ),
        len(lines),
    )
    bounds = [*starts.values(), end]
    blocks = {
        key: "".join(lines[a:b])
        for key, a, b in zip(starts, bounds, bounds[1:], strict=False)
    }
    return "".join(lines[:first]), blocks, "".join(lines[end:])


def _edit_entry(text: str, key: str, changes: dict[str, object]) -> str:
    """Set these fields in a channel's entry. None removes the field."""
    entry = next(value for name, value in _channel_nodes(text) if name.value == key)
    fields = {name.value: (name, value) for name, value in entry.value}
    edits: list[tuple[int, int, str]] = []
    for field_name, value in changes.items():
        line = ""
        if value is not None:
            # Dumped inside a list, so it stays on one line: slots: ['07:00', '19:00']
            listed = yaml.safe_dump(
                [value], allow_unicode=True, default_flow_style=True, width=float("inf")
            )
            line = f"{field_name}: {listed.strip()[1:-1]}"
        if field_name in fields:
            name, node = fields[field_name]
            start = name.start_mark.index
            end = _last_node(node).end_mark.index
            if value is None:
                start -= name.start_mark.column
                newline = text.find("\n", end)
                end = len(text) if newline == -1 else newline + 1
            edits.append((start, end, line))
        else:
            name, _ = fields["display_name"]
            start = name.start_mark.index
            edits.append((start, start, line + "\n" + " " * name.start_mark.column))
    for start, end, line in sorted(edits, reverse=True):
        text = text[:start] + line + text[end:]
    return text


def _last_node(node: yaml.Node) -> yaml.Node:
    """Where a value's text really ends: the end mark of a block list or mapping itself is past
    the blank lines and comments after it."""
    if isinstance(node, yaml.CollectionNode) and node.value and not node.flow_style:
        last = node.value[-1]
        return _last_node(last[1] if isinstance(last, tuple) else last)
    return node


def _find(channels: dict[str, ChannelConfig], key: str) -> ChannelConfig:
    if key not in channels:
        available = ", ".join(sorted(channels)) or "(none configured)"
        raise ConfigError(f"Unknown channel '{key}'. Configured channels: {available}")
    return channels[key]


def _parse_display_name(value: str) -> str:
    if not value.strip():
        raise ConfigError("The channel needs a name.")
    return value.strip()


def _require_folder(base_dir: Path, media_dir: str) -> None:
    if not _resolve(base_dir, media_dir).is_dir():
        raise ConfigError(f"Video folder not found: {media_dir}")


def _parse_channel(base_dir: Path, key: str, entry: dict) -> ChannelConfig:
    try:
        return ChannelConfig(
            key=key,
            display_name=entry["display_name"],
            credentials=_parse_credentials(base_dir, key, entry),
            media_dir=_resolve(base_dir, entry["media_dir"]) if entry.get("media_dir") else None,
            timezone=_parse_timezone(key, entry.get("timezone") or local_timezone()),
            slots=_parse_slots(key, entry.get("slots") or []),
            channel_id=_parse_channel_id(key, entry.get("channel_id")),
            meta=_parse_meta(base_dir, key, entry.get("meta")),
            threads=_parse_threads(base_dir, key, entry.get("threads")),
        )
    except KeyError as exc:
        raise ConfigError(f"Channel '{key}' is missing required field {exc}.") from exc


def _parse_credentials(
    base_dir: Path, channel_key: str, entry: dict
) -> tuple[CredentialProfile, ...]:
    if "credentials" in entry:
        profiles = entry["credentials"]
        if not profiles:
            raise ConfigError(f"Channel '{channel_key}' has an empty 'credentials:' list.")
        result = []
        for i, profile in enumerate(profiles):
            try:
                result.append(
                    CredentialProfile(
                        label=profile.get("label", f"profile{i}"),
                        client_secret=_resolve(base_dir, profile["client_secret"]),
                        token_file=_resolve(base_dir, profile["token_file"]),
                    )
                )
            except KeyError as exc:
                raise ConfigError(
                    f"Channel '{channel_key}' credentials[{i}] is missing field {exc}."
                ) from exc
        return tuple(result)

    # Legacy flat shape: one implicit "primary" profile.
    return (
        CredentialProfile(
            label="primary",
            client_secret=_resolve(base_dir, entry["client_secret"]),
            token_file=_resolve(base_dir, entry["token_file"]),
        ),
    )


def _parse_timezone(channel_key: str, value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ConfigError(f"Channel '{channel_key}' has unknown timezone {value!r}.") from exc
    return value


def _parse_channel_id(channel_key: str, value: object) -> str | None:
    if not value:
        return None
    if not re.fullmatch(r"UC[\w-]{22}", str(value)):
        raise ConfigError(
            f"Channel '{channel_key}' channel_id {str(value)!r} is not a YouTube channel ID "
            "(24 characters, starting with UC)."
        )
    return str(value)


def _parse_meta(base_dir: Path, channel_key: str, entry: object) -> MetaAccount | None:
    if not entry:
        return None
    if not isinstance(entry, dict) or not entry.get("page_id") or not entry.get("token_file"):
        raise ConfigError(
            f"Channel '{channel_key}' meta: needs a page_id and a token_file. Connect Facebook "
            "again in Admin."
        )
    return MetaAccount(
        page_id=str(entry["page_id"]),
        token_file=_resolve(base_dir, str(entry["token_file"])),
        instagram_id=str(entry["instagram_id"]) if entry.get("instagram_id") else None,
    )


def _parse_threads(base_dir: Path, channel_key: str, entry: object) -> ThreadsAccount | None:
    if not entry:
        return None
    if not isinstance(entry, dict) or not entry.get("user_id") or not entry.get("token_file"):
        raise ConfigError(
            f"Channel '{channel_key}' threads: needs a user_id and a token_file. Connect Threads "
            "again in Admin."
        )
    return ThreadsAccount(str(entry["user_id"]), _resolve(base_dir, str(entry["token_file"])))


def _parse_slots(channel_key: str, values: list) -> tuple[str, ...]:
    slots = []
    for value in values:
        text = str(value)
        match = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", text)
        if not match:
            # YAML reads an unquoted 12:00 as the number 720.
            hint = "" if isinstance(value, str) else " (quote it in YAML: '07:00')"
            raise ConfigError(
                f"Channel '{channel_key}' slot {text!r} is not a time like 07:00{hint}."
            )
        slots.append(f"{int(match[1]):02d}:{match[2]}")
    if len(set(slots)) != len(slots):
        raise ConfigError(f"Channel '{channel_key}' lists the same slot twice.")
    return tuple(sorted(slots))


def get_channel(key: str, config_path: Path = DEFAULT_CONFIG_PATH) -> ChannelConfig:
    """Look up a single channel by key, raising ConfigError with the valid options if unknown."""
    return _find(load_channels(config_path), key)


def _resolve(base_dir: Path, value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else base_dir / path
