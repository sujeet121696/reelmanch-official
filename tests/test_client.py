import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httplib2
import pytest
from google.auth.exceptions import RefreshError
from googleapiclient.errors import HttpError

from reelmanch.config import ChannelConfig, CredentialProfile
from reelmanch.youtube import client
from reelmanch.youtube.errors import WrongChannelError, YouTubeAPIError


def _quota_error() -> HttpError:
    body = {"error": {"errors": [{"reason": "quotaExceeded"}]}}
    return HttpError(httplib2.Response({"status": 403}), json.dumps(body).encode())


@pytest.fixture
def channel(monkeypatch, tmp_path: Path) -> ChannelConfig:
    monkeypatch.setenv("REELMANCH_HOME", str(tmp_path))
    monkeypatch.setattr(client, "_exhausted_until", {})
    monkeypatch.setattr(client, "get_credentials_for_profile", lambda profile: profile.label)
    monkeypatch.setattr(client, "build", lambda service, version, credentials: credentials)
    profiles = tuple(
        CredentialProfile(label, Path(f"{label}.json"), Path(f"{label}-token.json"))
        for label in ("primary", "fallback")
    )
    return ChannelConfig(key="my-channel", display_name="My Channel", credentials=profiles)


def test_an_exhausted_primary_is_tried_again_after_the_quota_resets(channel) -> None:
    tried: list[str] = []
    primary_out = True

    def call(label: str) -> str:
        tried.append(label)
        if label == "primary" and primary_out:
            raise _quota_error()
        return label

    assert client.with_fallback(channel, call) == "fallback"
    assert client.with_fallback(channel, call) == "fallback"
    assert tried == ["primary", "fallback", "fallback"]  # skipped while known exhausted

    primary_out = False
    client._exhausted_until["primary.json", "youtube"] = datetime.now(UTC) - timedelta(minutes=1)
    client._save_exhausted(client._exhausted_until)
    assert client.with_fallback(channel, call) == "primary"


def test_running_out_of_one_quota_leaves_the_others_alone(channel) -> None:
    def no_uploads_left(label: str) -> str:
        if label == "primary":
            raise _quota_error()
        return label

    def call(label: str) -> str:
        return label

    assert client.with_fallback(channel, no_uploads_left, quota="upload") == "fallback"
    assert client.with_fallback(channel, call, quota="upload") == "fallback"
    assert client.with_fallback(channel, call) == "primary"
    assert client.with_fallback(channel, call, service="youtubeAnalytics") == "primary"


@pytest.mark.parametrize(
    ("now", "reset"),
    [
        (datetime(2030, 1, 1, 7, 59, tzinfo=UTC), datetime(2030, 1, 1, 8, tzinfo=UTC)),
        (datetime(2030, 1, 1, 8, 0, tzinfo=UTC), datetime(2030, 1, 2, 8, tzinfo=UTC)),
        (datetime(2030, 7, 1, 12, 0, tzinfo=UTC), datetime(2030, 7, 2, 7, tzinfo=UTC)),  # DST
    ],
)
def test_quota_resets_at_midnight_pacific(now: datetime, reset: datetime) -> None:
    assert client._next_quota_reset(now) == reset


def test_exhausted_quota_persists_across_in_memory_resets(channel, monkeypatch) -> None:
    tried: list[str] = []

    def call(label: str) -> str:
        tried.append(label)
        if label == "primary":
            raise _quota_error()
        return label

    assert client.with_fallback(channel, call) == "fallback"
    monkeypatch.setattr(client, "_exhausted_until", {})  # simulate a fresh CLI process
    tried.clear()

    assert client.with_fallback(channel, call) == "fallback"
    assert tried == ["fallback"]


# --- which channel a sign-in belongs to -------------------------------------------------------

RIGHT, WRONG = "UC" + "a" * 22, "UC" + "b" * 22


@pytest.fixture
def signed_in(channel, monkeypatch) -> dict[str, str]:
    """Profile label -> the YouTube channel ID its sign-in is for."""
    ids = {"primary": RIGHT, "fallback": RIGHT}
    monkeypatch.setattr(client, "_checked", set())
    monkeypatch.setattr(
        client, "signed_in_channel", lambda creds: client.SignedInChannel(ids[creds], "A title")
    )
    return ids


def test_a_sign_in_for_another_channel_is_refused(channel, signed_in) -> None:
    locked = replace(channel, channel_id=RIGHT)
    assert client.with_fallback(locked, lambda label: label) == "primary"

    client._checked.clear()
    signed_in["primary"] = WRONG
    calls: list[str] = []
    with pytest.raises(WrongChannelError, match=WRONG):
        client.with_fallback(locked, calls.append)
    assert calls == []


def test_the_fallback_sign_in_is_checked_too(channel, signed_in) -> None:
    signed_in["fallback"] = WRONG

    def call(label: str) -> str:
        if label == "primary":
            raise _quota_error()
        return label

    with pytest.raises(WrongChannelError, match="fallback"):
        client.with_fallback(replace(channel, channel_id=RIGHT), call)


@pytest.mark.parametrize("error", [ConnectionResetError("gone"), RefreshError("revoked")])
def test_connection_and_sign_in_failures_are_clean_errors(channel, error: Exception) -> None:
    def call(label: str) -> str:
        raise error

    with pytest.raises(YouTubeAPIError):
        client.with_fallback(channel, call)


def test_a_missing_local_file_is_not_called_a_connection_problem(channel) -> None:
    def call(label: str) -> str:
        raise FileNotFoundError("thumb.png")

    with pytest.raises(FileNotFoundError):
        client.with_fallback(channel, call)
