import httplib2
import pytest
from googleapiclient.errors import HttpError

from reelmanch.youtube.errors import YouTubeAPIError, clean_message


def _fake_http_error(message: str, status: int = 400) -> HttpError:
    resp = httplib2.Response({"status": str(status)})
    content = f'{{"error": {{"message": "{message}"}}}}'.encode()
    return HttpError(resp, content)


def test_clean_message_extracts_youtube_error_text() -> None:
    exc = _fake_http_error("The video identified by the videoId parameter could not be found.")
    assert clean_message(exc) == "The video identified by the videoId parameter could not be found."


def test_clean_message_falls_back_to_str_for_non_json_content() -> None:
    resp = httplib2.Response({"status": "500"})
    exc = HttpError(resp, b"not json")
    # Should never raise — always returns *something* usable.
    assert isinstance(clean_message(exc), str)


def test_youtube_api_error_is_a_runtime_error() -> None:
    with pytest.raises(RuntimeError):
        raise YouTubeAPIError("boom")
