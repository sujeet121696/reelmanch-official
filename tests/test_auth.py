from pathlib import Path
from unittest.mock import MagicMock

import pytest
from google.auth.exceptions import RefreshError, TransportError
from oauthlib.oauth2 import AccessDeniedError

from reelmanch.config import ChannelConfig, CredentialProfile
from reelmanch.youtube import auth, client
from reelmanch.youtube.errors import AuthRequiredError, WrongChannelError


def test_revoked_refresh_token_falls_back_to_consent_flow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    token_file = tmp_path / "token.json"
    token_file.write_text("{}", encoding="utf-8")
    profile = CredentialProfile(
        label="primary", client_secret=tmp_path / "client_secret.json", token_file=token_file
    )

    stale = MagicMock(valid=False, expired=True, refresh_token="old")
    stale.refresh.side_effect = RefreshError("invalid_grant: Token has been expired or revoked.")
    monkeypatch.setattr(auth.Credentials, "from_authorized_user_file", lambda *a: stale)

    fresh = MagicMock()
    fresh.to_json.return_value = '{"token": "new"}'
    monkeypatch.setattr(auth, "_run_consent_flow", lambda p: fresh)

    assert auth.get_credentials_for_profile(profile) is fresh
    assert token_file.read_text(encoding="utf-8") == '{"token": "new"}'


def test_server_asks_for_the_auth_command_instead_of_opening_a_browser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = CredentialProfile(
        label="primary",
        client_secret=tmp_path / "client_secret.json",
        token_file=tmp_path / "token.json",
    )
    monkeypatch.setattr(auth, "consent_in_browser", False)
    monkeypatch.setattr(auth, "InstalledAppFlow", None)  # any use of it would fail the test

    with pytest.raises(AuthRequiredError, match="reelmanch auth"):
        auth.get_credentials_for_profile(profile)


def test_a_damaged_token_file_asks_for_a_new_sign_in(tmp_path: Path, monkeypatch) -> None:
    token = tmp_path / "token.json"
    token.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(auth, "consent_in_browser", False)
    with pytest.raises(AuthRequiredError):
        auth.get_credentials_for_profile(CredentialProfile("primary", tmp_path / "s.json", token))


def test_sign_in_saves_only_a_working_sign_in_for_the_right_channel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = CredentialProfile(
        "primary", tmp_path / "client_secret.json", tmp_path / "secrets" / "token.json"
    )
    mine, other = "UC" + "a" * 22, "UC" + "b" * 22
    channel = ChannelConfig("mine", "Mine", (profile,), channel_id=mine)
    with pytest.raises(AuthRequiredError, match="not found"):
        client.sign_in(channel, profile)
    profile.client_secret.write_text("{}", encoding="utf-8")
    with pytest.raises(AuthRequiredError, match="isn't a Google"):
        client.sign_in(channel, profile)

    flow = MagicMock()
    flow.run_local_server.return_value.to_json.return_value = "new"
    monkeypatch.setattr(auth.InstalledAppFlow, "from_client_secrets_file", lambda *a: flow)
    acts_as = {"id": other}
    monkeypatch.setattr(
        client, "signed_in_channel", lambda c: client.SignedInChannel(acts_as["id"], "Title")
    )
    with pytest.raises(WrongChannelError, match="wasn't saved"):
        client.sign_in(channel, profile)
    for problem in (AttributeError("timed out"), AccessDeniedError(), Warning("Scope changed")):
        flow.run_local_server.side_effect = problem
        with pytest.raises(AuthRequiredError):
            client.sign_in(channel, profile)
    assert not profile.token_file.exists()

    flow.run_local_server.side_effect = None
    acts_as["id"] = mine
    assert client.sign_in(channel, profile).id == mine
    assert profile.token_file.read_text(encoding="utf-8") == "new"


@pytest.mark.parametrize(
    ("answer", "state"),
    [
        (None, "signed_in"),
        (RefreshError("deleted_client"), "expired"),
        (RefreshError("server error", retryable=True), "unknown"),
        (TransportError("offline"), "unknown"),
    ],
)
def test_sign_in_state_is_googles_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: Exception | None, state: str
) -> None:
    profile = CredentialProfile("primary", tmp_path / "client.json", tmp_path / "token.json")
    assert auth.sign_in_state(profile) == "not_signed_in"
    profile.token_file.write_text("{}", encoding="utf-8")
    assert auth.sign_in_state(profile) == "expired"  # damaged

    # The access token hasn't run out yet, which must not count as proof.
    creds = MagicMock(valid=True)
    creds.refresh.side_effect = answer
    monkeypatch.setattr(auth.Credentials, "from_authorized_user_file", lambda *a: creds)
    assert auth.sign_in_state(profile) == state
    assert profile.token_file.read_text(encoding="utf-8") == "{}"
