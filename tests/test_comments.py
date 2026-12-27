import json
from unittest.mock import MagicMock

import httplib2
import pytest
from googleapiclient.errors import HttpError

from reelmanch.text import ascii_only
from reelmanch.youtube import comments as comments_module
from reelmanch.youtube.comments import (
    Comment,
    _display_ascii,
    filter_unanswered,
    normalize_video_id,
)


def test_filter_unanswered_keeps_zero_reply_comments() -> None:
    comments = [
        Comment(id="a", author="Alice", text="Nice video!", reply_count=0),
        Comment(id="b", author="Bob", text="Already answered", reply_count=2),
        Comment(id="c", author="Carol", text="Another unanswered one", reply_count=0),
    ]

    result = filter_unanswered(comments)

    assert [c.id for c in result] == ["a", "c"]


def test_filter_unanswered_empty_list() -> None:
    assert filter_unanswered([]) == []


def test_filter_unanswered_all_answered() -> None:
    comments = [Comment(id="a", author="Alice", text="hi", reply_count=1)]
    assert filter_unanswered(comments) == []


def test_normalize_video_id_accepts_bare_id() -> None:
    assert normalize_video_id("ArttPXZSEas") == "ArttPXZSEas"


def test_normalize_video_id_accepts_shorts_url() -> None:
    assert normalize_video_id("https://www.youtube.com/shorts/ArttPXZSEas") == "ArttPXZSEas"


def test_normalize_video_id_accepts_watch_url() -> None:
    url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10s"
    assert normalize_video_id(url) == "dQw4w9WgXcQ"


def test_normalize_video_id_accepts_youtu_be_url() -> None:
    assert normalize_video_id("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"


def test_normalize_video_id_strips_whitespace() -> None:
    assert normalize_video_id("  ArttPXZSEas  ") == "ArttPXZSEas"


def test_ascii_drops_non_ascii_for_console_output() -> None:
    assert ascii_only("नमस्ते 👍 hello") == "  hello"


def test_display_ascii_marks_pure_non_ascii_text() -> None:
    assert _display_ascii("नमस्ते 👍") == "[non-ASCII text - view in web UI]"
    assert _display_ascii("नमस्ते hello") == "hello"
    assert _display_ascii("") == ""


# --- against a stubbed API --------------------------------------------------------------------


@pytest.fixture
def youtube(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    api = MagicMock()
    monkeypatch.setattr(comments_module, "with_fallback", lambda channel, call: call(api))
    return api


def test_the_channels_own_comment_is_not_unanswered(youtube: MagicMock) -> None:
    def thread(comment_id: str, author: str) -> dict:
        top = {
            "authorDisplayName": author,
            "authorChannelId": {"value": author},
            "textDisplay": "hi",
        }
        return {
            "snippet": {
                "channelId": "UCme",
                "totalReplyCount": 0,
                "topLevelComment": {"id": comment_id, "snippet": top},
            }
        }

    youtube.commentThreads().list().execute.return_value = {
        "items": [thread("pinned", "UCme"), thread("fan", "UCfan")]
    }
    found = comments_module.list_comments(MagicMock(), "ArttPXZSEas")
    assert [c.id for c in filter_unanswered(found)] == ["fan"]


def test_a_channel_with_no_uploads_yet_has_no_videos(youtube: MagicMock) -> None:
    body = json.dumps({"error": {"errors": [{"reason": "playlistNotFound"}]}}).encode()
    youtube.playlistItems().list().execute.side_effect = HttpError(
        httplib2.Response({"status": 404}), body
    )
    assert comments_module.list_channel_videos(MagicMock()) == []
