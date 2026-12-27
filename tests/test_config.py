from pathlib import Path

import pytest

from reelmanch import config
from reelmanch.config import (
    ConfigError,
    add_channel,
    get_channel,
    load_channels,
    order_channels,
    remove_channel,
    update_channel,
)

VALID_YAML = """
channels:
  test-channel:
    display_name: "Test Channel"
    client_secret: secrets/client_secret.json
    token_file: secrets/token.json
"""


def test_missing_config_raises(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_channels(tmp_path / "does-not-exist.yaml")


def test_empty_channels_raises(tmp_path: Path) -> None:
    config_path = tmp_path / "channels.yaml"
    config_path.write_text("channels: {}\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_channels(config_path)


def test_missing_field_raises(tmp_path: Path) -> None:
    config_path = tmp_path / "channels.yaml"
    config_path.write_text(
        "channels:\n  test-channel:\n    display_name: 'Test'\n", encoding="utf-8"
    )
    with pytest.raises(ConfigError):
        load_channels(config_path)


def test_loads_channel_with_resolved_paths(tmp_path: Path) -> None:
    config_path = tmp_path / "channels.yaml"
    config_path.write_text(VALID_YAML, encoding="utf-8")

    channels = load_channels(config_path)

    assert set(channels) == {"test-channel"}
    ch = channels["test-channel"]
    assert ch.display_name == "Test Channel"
    assert ch.client_secret == tmp_path / "secrets" / "client_secret.json"
    assert ch.token_file == tmp_path / "secrets" / "token.json"


def test_get_channel_unknown_key_lists_available(tmp_path: Path) -> None:
    config_path = tmp_path / "channels.yaml"
    config_path.write_text(VALID_YAML, encoding="utf-8")

    with pytest.raises(ConfigError, match="test-channel"):
        get_channel("nope", config_path)


def test_channels_keep_the_order_of_the_file(tmp_path: Path) -> None:
    config_path = tmp_path / "channels.yaml"
    config_path.write_text(
        VALID_YAML + "  a-second-channel:\n    display_name: Second\n"
        "    client_secret: secrets/client_secret.json\n    token_file: secrets/second.json\n",
        encoding="utf-8",
    )

    assert list(load_channels(config_path)) == ["test-channel", "a-second-channel"]


def test_invalid_yaml_raises_config_error(tmp_path: Path) -> None:
    config_path = tmp_path / "channels.yaml"
    config_path.write_text("channels: [", encoding="utf-8")

    with pytest.raises(ConfigError, match="not valid YAML"):
        load_channels(config_path)


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_add_channel_only_appends(tmp_path: Path, newline: str) -> None:
    config_path = tmp_path / "channels.yaml"
    before = ("# my notes" + VALID_YAML).rstrip().replace("\n", newline).encode()
    config_path.write_bytes(before)
    old = load_channels(config_path)["test-channel"]

    added = add_channel(
        "new-channel",
        "नया: Channel #2",
        media_dir=str(tmp_path),
        slots=["19:00", "7:00"],
        config_path=config_path,
    )

    assert config_path.read_bytes().startswith(before)
    assert load_channels(config_path) == {"test-channel": old, "new-channel": added}
    assert added.display_name == "नया: Channel #2"
    assert added.client_secret == old.client_secret
    assert added.token_file == tmp_path / "secrets" / "token_new-channel.json"
    assert added.media_dir == tmp_path
    assert added.slots == ("07:00", "19:00")
    assert [p.name for p in tmp_path.iterdir()] == ["channels.yaml"]


def test_add_channel_creates_the_file(tmp_path: Path) -> None:
    config_path = tmp_path / "channels.yaml"

    add_channel("first", "First", config_path=config_path)

    assert list(load_channels(config_path)) == ["first"]


@pytest.mark.parametrize(
    ("key", "options", "message"),
    [
        ("test-channel", {}, "already exists"),
        ("../evil", {}, "can only use"),
        ("signed-in", {}, "saved sign-in"),
        ("new", {"display_name": " "}, "needs a name"),
        ("new", {"media_dir": "no-such-folder"}, "folder not found"),
        ("new", {"slots": ["25:00"]}, "not a time"),
        ("new", {"timezone": "Mars/Base"}, "unknown timezone"),
    ],
)
def test_add_channel_refuses_bad_input(
    tmp_path: Path, key: str, options: dict, message: str
) -> None:
    config_path = tmp_path / "channels.yaml"
    config_path.write_text(VALID_YAML, encoding="utf-8")
    (tmp_path / "secrets").mkdir()
    (tmp_path / "secrets" / "token_signed-in.json").touch()

    with pytest.raises(ConfigError, match=message):
        add_channel(key, **{"display_name": "New", **options}, config_path=config_path)

    assert config_path.read_text(encoding="utf-8") == VALID_YAML
    assert not (tmp_path / "channels.yaml.tmp").exists()


def test_add_channel_leaves_a_layout_it_cannot_append_to(tmp_path: Path) -> None:
    config_path = tmp_path / "channels.yaml"
    text = VALID_YAML + "other:\n  key: value\n"
    config_path.write_text(text, encoding="utf-8")

    with pytest.raises(ConfigError, match="by hand"):
        add_channel("new", "New", config_path=config_path)

    assert config_path.read_text(encoding="utf-8") == text


def test_channel_id_is_optional_and_validated(tmp_path: Path) -> None:
    path = tmp_path / "channels.yaml"
    base = "channels:\n  c:\n    display_name: C\n    client_secret: a\n    token_file: b\n"
    path.write_text(base, encoding="utf-8")
    assert load_channels(path)["c"].channel_id is None
    path.write_text(base + f"    channel_id: UC{'x' * 22}\n", encoding="utf-8")
    assert load_channels(path)["c"].channel_id == "UC" + "x" * 22
    path.write_text(base + "    channel_id: '@myhandle'\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="starting with UC"):
        load_channels(path)


# A file as people write it: notes above, inside and after channels, two list styles, a setting
# this version doesn't know, and something after the list.
HAND_WRITTEN = """\
# my notes
channels:
  first:
    display_name: "First"  # inline note
    media_dir: "D:/videos/first"
    slots:
      - "07:00"
      - "12:00"

    client_secret: secrets/client_secret.json
    token_file: secrets/token_first.json

  # about second
  second:
    display_name: Second
    timezone: Europe/London
    slots: ["19:00"]
    future_setting: keep me
    credentials:
      - label: primary
        client_secret: secrets/client_secret.json
        token_file: secrets/token_second.json
      - label: fallback
        client_secret: secrets/other.json
        token_file: secrets/token_second_fallback.json
    # second's own closing note

  third:
    display_name: Third
    client_secret: secrets/client_secret.json
    token_file: secrets/token_third.json
# after the list
other: 1
"""


@pytest.fixture(params=["\n", "\r\n"], ids=["lf", "crlf"])
def hand_written(request: pytest.FixtureRequest, tmp_path: Path) -> Path:
    config_path = tmp_path / "channels.yaml"
    config_path.write_bytes(HAND_WRITTEN.replace("\n", request.param).encode())
    return config_path


def _text(config_path: Path) -> str:
    return config_path.read_bytes().decode().replace("\r\n", "\n")


def _update(config_path: Path, key: str, **changes: object) -> None:
    old = load_channels(config_path)[key]
    settings = {
        "display_name": old.display_name,
        "media_dir": str(old.media_dir) if old.media_dir else None,
        "timezone": old.timezone,
        "slots": old.slots,
        "channel_id": old.channel_id,
    }
    update_channel(key, **{**settings, **changes}, config_path=config_path)  # type: ignore[arg-type]


def test_update_channel_rewrites_only_what_changed(hand_written: Path) -> None:
    before = hand_written.read_bytes()
    _update(hand_written, "first")
    assert hand_written.read_bytes() == before

    _update(hand_written, "first", display_name="नया: #1", slots=["9:05", "08:00"])

    assert _text(hand_written) == HAND_WRITTEN.replace(
        'display_name: "First"', "display_name: 'नया: #1'"
    ).replace('slots:\n      - "07:00"\n      - "12:00"\n', "slots: ['08:00', '09:05']\n")
    assert hand_written.read_bytes().count(b"\r\n") in (0, hand_written.read_bytes().count(b"\n"))


def test_update_channel_adds_and_removes_settings(hand_written: Path) -> None:
    _update(hand_written, "first", media_dir=None, slots=[])
    _update(
        hand_written,
        "third",
        media_dir=str(hand_written.parent),
        timezone="America/New_York",
        channel_id="UC" + "x" * 22,
    )

    channels = load_channels(hand_written)
    assert channels["first"].media_dir is None and channels["first"].slots == ()
    assert channels["third"].media_dir == hand_written.parent
    assert channels["third"].channel_id == "UC" + "x" * 22
    assert channels["third"].timezone == "America/New_York"
    assert "future_setting: keep me" in _text(hand_written)


def test_order_channels_moves_each_channel_with_its_notes(hand_written: Path) -> None:
    before = load_channels(hand_written)

    order_channels(["second", "third", "first"], config_path=hand_written)

    after = load_channels(hand_written)
    assert list(after) == ["second", "third", "first"]
    assert after == before
    text = _text(hand_written)
    assert text.startswith("# my notes\nchannels:\n  # about second\n  second:\n")
    assert text.index("closing note") < text.index("  third:") < text.index("  first:")
    assert text.endswith("# after the list\nother: 1\n")
    with pytest.raises(ConfigError, match="every channel once"):
        order_channels(["first"], config_path=hand_written)


def test_remove_channel(hand_written: Path) -> None:
    remove_channel("second", config_path=hand_written)
    assert list(load_channels(hand_written)) == ["first", "third"]
    assert "about second" not in _text(hand_written)

    remove_channel("first", config_path=hand_written)
    with pytest.raises(ConfigError, match="only channel"):
        remove_channel("third", config_path=hand_written)


def test_a_change_that_would_reach_another_channel_is_refused(tmp_path: Path) -> None:
    config_path = tmp_path / "channels.yaml"
    text = (
        "channels:\n  a: &a\n    display_name: A\n    client_secret: s.json\n"
        "    token_file: t.json\n  b: *a\n"
    )
    config_path.write_text(text, encoding="utf-8")

    with pytest.raises(ConfigError, match="by hand"):
        _update(config_path, "b", display_name="B")
    assert config_path.read_text(encoding="utf-8") == text


@pytest.mark.parametrize("text", ["", "# only notes\n", "channels:\n", "channels: {}"])
def test_first_channel_in_a_file_without_any(tmp_path: Path, text: str) -> None:
    config_path = tmp_path / "channels.yaml"
    config_path.write_text(text, encoding="utf-8")

    add_channel("first", "First", config_path=config_path)

    assert list(load_channels(config_path)) == ["first"]
    assert config_path.read_text(encoding="utf-8").count("channels:") == 1


def test_timezone_defaults_to_this_computers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path = tmp_path / "channels.yaml"
    config_path.write_text(VALID_YAML, encoding="utf-8")
    monkeypatch.setattr(config, "get_localzone_name", lambda: "America/Sao_Paulo")

    assert load_channels(config_path)["test-channel"].timezone == "America/Sao_Paulo"
