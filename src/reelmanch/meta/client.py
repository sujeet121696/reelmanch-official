"""Requests to Meta's Graph API and its upload host, and what their errors mean.

Tokens go in the Authorization header, so they don't end up in a log. Connecting an account
(accounts.py) and reading from Threads have them in the address, because Meta documents no other
way there; errors raised here never include the address.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import requests

from reelmanch.publisher import PlatformError, TryLaterError

VERSION = "v27.0"
GRAPH_URL = "https://graph.facebook.com"
UPLOAD_URL = "https://rupload.facebook.com"
THREADS_URL = "https://graph.threads.net"  # its own API, with its own tokens and versions
THREADS_VERSION = "v1.0"
_TIMEOUT = (15, 120)  # seconds to connect, and between two answers

# Limits that end by themselves: developers.facebook.com/docs/graph-api/overview/rate-limiting,
# and 9 is Instagram's posts per day. -2, -1, 1 and 2 are problems on Meta's side.
# developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/error-codes
_AT_META = (-2, -1, 1, 2)
_LIMITS = (4, 9, 17, 32, 613)
_SPAM = 2207051  # comes with code 4, but trying again would only make it worse
_TOKEN = (102, 190)


class MetaError(PlatformError):
    """Meta refused a request, or couldn't be reached.

    `uncertain`: there was no clear answer, so the request may still have been carried out.
    """

    def __init__(
        self,
        message: str,
        *,
        code: int | None = None,
        subcode: int | None = None,
        uncertain: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.subcode = subcode
        self.uncertain = uncertain

    @property
    def temporary(self) -> bool:
        return self.uncertain or (self.code in _LIMITS and self.subcode != _SPAM)


def later(exc: MetaError) -> PlatformError:
    """The same error, as one to try again later if that can help."""
    return TryLaterError(str(exc)) if exc.temporary else exc


def _answer(response: requests.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        body = None
    if response.ok and isinstance(body, dict) and "error" not in body:
        return body
    error = body.get("error") if isinstance(body, dict) else None
    if not isinstance(error, dict):
        # The upload host answers with debug_info instead of the Graph API's error object.
        debug = body.get("debug_info") if isinstance(body, dict) else None
        text = debug.get("message") if isinstance(debug, dict) else None
        raise MetaError(
            f"Meta answered with an error (HTTP {response.status_code})"
            + (f": {text}" if text else "."),
            uncertain=response.status_code >= 500 or response.ok,
        )
    code = error.get("code")
    code = code if isinstance(code, int) else None
    message = str(error.get("error_user_msg") or error.get("message") or "no reason given")
    if code in _TOKEN:
        message = f"Meta no longer accepts the saved connection. Reconnect it in Admin. ({message})"
    raise MetaError(
        message,
        code=code,
        subcode=error.get("error_subcode"),
        uncertain=response.status_code >= 500 or code in _AT_META,
    )


def _request(method: str, url: str, token: str | None, **options: Any) -> dict[str, Any]:
    headers = options.pop("headers", {})
    if token:
        headers.setdefault("Authorization", f"Bearer {token}")
    try:
        response = requests.request(
            method, url, headers=headers, timeout=_TIMEOUT, allow_redirects=False, **options
        )
    except requests.RequestException as exc:
        # Only the kind of error: its text can hold the address.
        raise MetaError(
            f"Can't reach Meta. Check the internet connection. ({type(exc).__name__})",
            uncertain=True,
        ) from None
    return _answer(response)


def get(path: str, token: str | None, **params: object) -> dict[str, Any]:
    return _request("GET", f"{GRAPH_URL}/{VERSION}/{path}", token, params=params)


def post(path: str, token: str, fields: Mapping[str, object]) -> dict[str, Any]:
    return _request("POST", f"{GRAPH_URL}/{VERSION}/{path}", token, data=_form(fields))


def _form(fields: Mapping[str, object]) -> dict[str, str]:
    # Meta's booleans are written true and false.
    return {
        k: str(v).lower() if isinstance(v, bool) else str(v)
        for k, v in fields.items()
        if v is not None
    }


def threads_get(path: str, token: str, **params: object) -> dict[str, Any]:
    params["access_token"] = token
    return _request("GET", f"{THREADS_URL}/{THREADS_VERSION}/{path}", None, params=params)


def threads_post(path: str, token: str, fields: Mapping[str, object]) -> dict[str, Any]:
    data = {**_form(fields), "access_token": token}
    return _request("POST", f"{THREADS_URL}/{THREADS_VERSION}/{path}", None, data=data)


def threads_token(path: str, token: str, **params: object) -> dict[str, Any]:
    """Swap or renew a token. Meta documents these two addresses without a version."""
    params["access_token"] = token
    return _request("GET", f"{THREADS_URL}/{path}", None, params=params)


def send_file(path: str, token: str, file: Path) -> None:
    """Send a whole video to an upload that was started with post()."""
    with file.open("rb") as f:
        answer = _request(
            "POST",
            f"{UPLOAD_URL}/{path}",
            None,
            headers={
                "Authorization": f"OAuth {token}",
                "offset": "0",
                "file_size": str(file.stat().st_size),
                "Content-Type": "application/octet-stream",
            },
            data=f,
        )
    if answer.get("success") is not True:
        raise MetaError("Meta didn't accept the video file.")
