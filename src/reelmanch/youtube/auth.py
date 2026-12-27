"""OAuth2 authorization for the YouTube Data API, one cached token per channel.

Each channel authorizes once interactively (a browser window opens for Google's
consent screen); after that the refresh token in the cache file keeps it working
unattended. Delete a channel's token_file to force re-authorization.
"""

from __future__ import annotations

from functools import partial
from pathlib import Path
from typing import Literal

from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from oauthlib.oauth2 import OAuth2Error

from reelmanch.config import CredentialProfile
from reelmanch.youtube.errors import AuthRequiredError, YouTubeAPIError

# youtube.upload: upload/edit/delete videos.
# youtube: manage account — needed for thumbnails.set and playlistItems.insert.
# youtube.force-ssl: needed specifically for comments — commentThreads.list and
# comments.insert (posting replies) aren't covered by the broader `youtube` scope.
# yt-analytics.readonly: needed for youtube/analytics.py's channel reports.
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]

# False in the web server: a consent flow started inside a request would open a browser
# and hold that request until someone finished signing in. The CLI keeps it on.
consent_in_browser = True


def get_credentials_for_profile(profile: CredentialProfile) -> Credentials:
    """Return valid OAuth2 credentials for one credential profile.

    Loads the cached token if present, refreshes it if expired, or runs the
    interactive consent flow if there's no usable token yet. Always leaves a
    fresh token cached at profile.token_file.
    """
    creds: Credentials | None = None

    if profile.token_file.exists():
        try:
            creds = Credentials.from_authorized_user_file(str(profile.token_file), SCOPES)
        except ValueError:
            creds = None  # damaged or incomplete file: sign in again

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except RefreshError:
                # Refresh token expired or revoked (e.g. the 7-day expiry on an
                # OAuth consent screen still in "Testing") - re-consent instead
                # of crashing, same as having no token at all.
                creds = _run_consent_flow(profile)
            except TransportError as exc:
                raise YouTubeAPIError(f"Could not reach Google to sign in: {exc}") from exc
        else:
            creds = _run_consent_flow(profile)

        save_token(profile, creds)

    return creds


SignInState = Literal["signed_in", "expired", "not_signed_in", "unknown"]


def sign_in_state(profile: CredentialProfile) -> SignInState:
    """Ask Google whether a saved sign-in still works. Uses no YouTube quota, changes nothing.

    A saved file alone proves little: Google stops accepting it when it expires, when access is
    removed, or when its Google Cloud client is deleted. "unknown" means Google couldn't answer.
    """
    if not profile.token_file.exists():
        return "not_signed_in"
    try:
        creds = Credentials.from_authorized_user_file(str(profile.token_file), SCOPES)
        creds.refresh(partial(Request(), timeout=15))
    except TransportError:
        return "unknown"
    except RefreshError as exc:
        return "unknown" if exc.retryable else "expired"
    except ValueError:
        return "expired"  # damaged or incomplete file
    return "signed_in"


def save_token(profile: CredentialProfile, creds: Credentials) -> None:
    profile.token_file.parent.mkdir(parents=True, exist_ok=True)
    profile.token_file.write_text(creds.to_json(), encoding="utf-8")
    _restrict_to_owner(profile.token_file)


def _restrict_to_owner(path: Path) -> None:
    """Best-effort: remove group/other access from a freshly written secret file.

    No-op on filesystems that don't support POSIX-style permission bits
    (e.g. Windows without WSL) — this is defense-in-depth, not the primary
    guard, so a failure here should never break the auth flow.
    """
    try:
        path.chmod(0o600)
    except OSError:
        pass


def _run_consent_flow(profile: CredentialProfile) -> Credentials:
    if not consent_in_browser:
        raise AuthRequiredError(
            f"Credential profile '{profile.label}' needs signing in again: do it on the "
            f"Admin screen, or run `reelmanch auth <channel> --profile {profile.label}`."
        )
    return consent(profile)


def consent(profile: CredentialProfile, timeout_seconds: int | None = None) -> Credentials:
    """Open Google's consent screen on this computer and return the new sign-in, not yet saved.

    It always asks which account to use: a browser signed in to one Google account would
    otherwise pick it without asking.
    """
    if not profile.client_secret.exists():
        raise AuthRequiredError(
            f"OAuth client secret not found at {profile.client_secret}. Download it from "
            "Google Cloud Console > APIs & Services > Credentials (OAuth client, Desktop app type)."
        )
    try:
        flow = InstalledAppFlow.from_client_secrets_file(str(profile.client_secret), SCOPES)
    except ValueError as exc:
        raise AuthRequiredError(
            f"{profile.client_secret} isn't a Google OAuth client file (Desktop app type)."
        ) from exc
    try:
        return flow.run_local_server(
            port=0, timeout_seconds=timeout_seconds, prompt="select_account consent"
        )
    except AttributeError as exc:  # what the library's timeout error is based on
        raise AuthRequiredError("Google sign-in wasn't finished in time. Try again.") from exc
    except Warning as exc:  # oauthlib's way of saying that fewer permissions were granted
        raise AuthRequiredError(
            "Google sign-in is missing a permission. Run it again and tick every box on "
            "Google's consent screen."
        ) from exc
    except OAuth2Error as exc:
        raise AuthRequiredError(f"Google sign-in was not completed: {exc}") from exc
