import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import httplib2
import pytest
from googleapiclient.http import HttpRequest, MediaFileUpload

from reelmanch.config import ChannelConfig, CredentialProfile
from reelmanch.youtube import upload as upload_module
from reelmanch.youtube.comments import VideoRef
from reelmanch.youtube.errors import (
    PartialUploadError,
    UploadOutcomeUnknownError,
    YouTubeAPIError,
)
from reelmanch.youtube.upload import parse_publish_at, set_synthetic_media, upload_video


def test_parse_publish_at_accepts_utc_z() -> None:
    parsed = parse_publish_at("2030-01-01T12:00:00Z")
    assert parsed.tzinfo is not None
    assert parsed.year == 2030


def test_parse_publish_at_accepts_offset() -> None:
    parsed = parse_publish_at("2030-01-01T18:30:00+05:30")
    assert parsed.utcoffset() == timedelta(hours=5, minutes=30)


def test_parse_publish_at_rejects_missing_timezone() -> None:
    with pytest.raises(ValueError, match="no timezone"):
        parse_publish_at("2030-01-01T12:00:00")


def test_parse_publish_at_rejects_garbage() -> None:
    with pytest.raises(ValueError, match="Invalid schedule time"):
        parse_publish_at("not a date")


def test_upload_video_rejects_past_schedule(tmp_path: Path) -> None:
    video_path = tmp_path / "video.mp4"
    video_path.write_bytes(b"not a real video")

    # A dummy channel is fine here: a past publish_at is rejected before the
    # function ever touches credentials or the network.
    channel = ChannelConfig(
        key="test",
        display_name="Test",
        credentials=(
            CredentialProfile(
                label="primary",
                client_secret=tmp_path / "client_secret.json",
                token_file=tmp_path / "token.json",
            ),
        ),
    )
    past = datetime.now(UTC) - timedelta(days=1)

    with pytest.raises(ValueError, match="must be in the future"):
        upload_video(channel=channel, video_path=video_path, title="Test", publish_at=past)


def test_upload_video_rejects_overlong_description_with_related_link(tmp_path: Path) -> None:
    video_path = tmp_path / "video.mp4"
    video_path.write_bytes(b"not a real video")
    channel = _dummy_channel(tmp_path)

    with pytest.raises(ValueError, match="5000-byte limit"):
        upload_video(
            channel=channel,
            video_path=video_path,
            title="Test",
            description="a" * 4990,
            related_video_id="abcdefghijk",
        )


def _dummy_channel(tmp_path: Path) -> ChannelConfig:
    return ChannelConfig(
        key="test",
        display_name="Test",
        credentials=(
            CredentialProfile(
                label="primary",
                client_secret=tmp_path / "client_secret.json",
                token_file=tmp_path / "token.json",
            ),
        ),
    )


class _FakeVideos:
    """videos().list/update stand-in that records the update body."""

    def __init__(self, status: dict) -> None:
        self.status = status
        self.sent: dict | None = None
        self.all_sent: list[dict] = []

    def list(self, **_: object) -> "_FakeVideos":
        self._result: dict = {"items": [{"status": self.status}]}
        return self

    def update(self, part: str, body: dict) -> "_FakeVideos":
        assert part == "status"
        self.sent = body
        self.all_sent.append(body)
        self._result = {}
        return self

    def execute(self) -> dict:
        return self._result


def _use(monkeypatch: pytest.MonkeyPatch, videos: _FakeVideos) -> None:
    youtube = type("YT", (), {"videos": lambda self: videos})()
    monkeypatch.setattr(upload_module, "_with_fallback", lambda channel, call: call(youtube))


def test_set_synthetic_media_changes_only_that_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    status = {"privacyStatus": "private", "publishAt": "2099-01-01T00:00:00Z", "embeddable": True}
    videos = _FakeVideos(status)
    _use(monkeypatch, videos)
    monkeypatch.setattr(
        upload_module, "list_channel_videos", lambda channel: pytest.fail("should not list")
    )

    ids = set_synthetic_media(
        _dummy_channel(tmp_path), ["https://youtu.be/abcdefghijk", "AAAAAAAAAAA"], value=False
    )

    assert ids == ["abcdefghijk", "AAAAAAAAAAA"]
    sent = {**status, "containsSyntheticMedia": False}
    assert videos.all_sent == [{"id": video_id, "status": sent} for video_id in ids]


def test_set_synthetic_media_defaults_to_every_upload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    videos = _FakeVideos({"privacyStatus": "public"})
    _use(monkeypatch, videos)
    monkeypatch.setattr(
        upload_module,
        "list_channel_videos",
        lambda channel: [VideoRef(id="v1", title="One"), VideoRef(id="v2", title="Two")],
    )

    assert set_synthetic_media(_dummy_channel(tmp_path)) == ["v1", "v2"]
    assert [body["id"] for body in videos.all_sent] == ["v1", "v2"]


def test_reschedule_video_keeps_other_status_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    videos = _FakeVideos(
        {"privacyStatus": "private", "publishAt": "2099-01-01T00:00:00Z",
         "embeddable": True, "publicStatsViewable": True, "selfDeclaredMadeForKids": False}
    )
    _use(monkeypatch, videos)

    when = datetime(2099, 1, 2, 6, 30, tzinfo=UTC)
    upload_module.reschedule_video(
        _dummy_channel(tmp_path),
        "https://youtu.be/abcdefghijk",
        when,
        contains_synthetic_media=False,
    )

    assert videos.sent == {
        "id": "abcdefghijk",
        "status": {
            "selfDeclaredMadeForKids": False,
            "embeddable": True,
            "publicStatsViewable": True,
            "privacyStatus": "private",
            "publishAt": "2099-01-02T06:30:00Z",
            "containsSyntheticMedia": False,
        },
    }


def test_reschedule_video_refuses_a_public_video(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    videos = _FakeVideos({"privacyStatus": "public"})
    _use(monkeypatch, videos)

    with pytest.raises(upload_module.YouTubeAPIError, match="not private"):
        upload_module.reschedule_video(
            _dummy_channel(tmp_path), "abcdefghijk", datetime(2099, 1, 2, tzinfo=UTC)
        )
    assert videos.sent is None


def test_update_video_round_trips_snippet_and_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    current = {
        "id": "abcdefghijk",
        "snippet": {
            "title": "Old",
            "description": "Old desc",
            "tags": ["old"],
            "categoryId": "24",
            "defaultLanguage": "en",
            "defaultAudioLanguage": "hi",
        },
        "status": {
            "privacyStatus": "private",
            "publishAt": "2099-01-01T00:00:00Z",
            "embeddable": True,
            "publicStatsViewable": True,
            "selfDeclaredMadeForKids": False,
        },
        "paidProductPlacementDetails": {"hasPaidProductPlacement": False},
    }
    sent: dict[str, object] = {}

    class _Videos:
        def list(self, **_: object) -> "_Videos":
            return self

        def update(self, part: str, body: dict) -> "_Videos":
            sent["part"] = part
            sent["body"] = body
            current["snippet"]["title"] = body["snippet"]["title"]
            return self

        def execute(self) -> dict:
            return {"items": [current]}

    youtube = SimpleNamespace(videos=_Videos)
    monkeypatch.setattr(upload_module, "_with_fallback", lambda channel, call: call(youtube))

    details = upload_module.update_video(
        _dummy_channel(tmp_path),
        "https://youtu.be/abcdefghijk",
        title="New title",
        contains_synthetic_media=True,
    )

    assert details.title == "New title"
    assert sent["part"] == "snippet,status"
    body = sent["body"]
    assert isinstance(body, dict)
    assert body["snippet"] == {
        "title": "New title",
        "description": "Old desc",
        "tags": ["old"],
        "categoryId": "24",
        "defaultLanguage": "en",
        "defaultAudioLanguage": "hi",
    }
    assert body["status"] == {
        "selfDeclaredMadeForKids": False,
        "embeddable": True,
        "publicStatsViewable": True,
        "privacyStatus": "private",
        "publishAt": "2099-01-01T00:00:00Z",
        "containsSyntheticMedia": True,
    }


# --- interrupted uploads --------------------------------------------------------------------


class _FakeHttp:
    """Answers each request with the next scripted (status, headers, body), or raises it."""

    def __init__(self, *script: object) -> None:
        self.script = list(script)
        self.sent: list[dict] = []

    def request(self, uri: str, method: str = "GET", **kwargs: object) -> tuple:
        self.sent.append(dict(kwargs["headers"]))  # type: ignore[call-overload]
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        status, headers, body = step  # type: ignore[misc]
        return httplib2.Response({"status": status, **headers}), json.dumps(body).encode()


_OPENED = (200, {"location": "https://upload.example/session"}, {})
_DONE = (200, {}, {"id": "vid1"})
_SERVER_ERROR = (503, {}, {})
_REFUSED = (400, {}, {"error": {"message": "bad title"}})


@pytest.fixture
def upload_over(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    """Run upload_video() against scripted HTTP answers, through the real Google client."""
    video = tmp_path / "v.mp4"
    video.write_bytes(b"0123456789")
    channel = ChannelConfig(
        key="my-channel",
        display_name="My Channel",
        credentials=(CredentialProfile("primary", tmp_path / "c.json", tmp_path / "t.json"),),
    )
    monkeypatch.setattr(upload_module.time, "sleep", lambda seconds: None)

    def _run(http: _FakeHttp, **kwargs: object) -> str:
        class _Videos:
            def insert(self, *, media_body: MediaFileUpload, **_: object) -> HttpRequest:
                return HttpRequest(
                    http,
                    lambda resp, content: json.loads(content),
                    "https://upload.example/videos",
                    method="POST",
                    body="{}",
                    headers={},
                    resumable=media_body,
                )

        youtube = SimpleNamespace(videos=_Videos)
        monkeypatch.setattr(
            upload_module, "_with_fallback", lambda channel, call, **kw: call(youtube)
        )
        return upload_video(channel=channel, video_path=video, title="t", **kwargs)  # type: ignore[arg-type]

    return _run


def test_upload_resumes_from_where_it_broke_off(upload_over) -> None:  # type: ignore[no-untyped-def]
    http = _FakeHttp(
        _OPENED, ConnectionResetError("reset"), (308, {"range": "bytes=0-3"}, {}), _DONE
    )
    assert upload_over(http) == "vid1"
    assert http.sent[-1]["Content-Range"] == "bytes 4-9/10"


def test_upload_refused_after_confirmed_progress_created_nothing(  # type: ignore[no-untyped-def]
    upload_over, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(upload_module, "_CHUNK_SIZE", 4)
    first_piece = (308, {"range": "bytes=0-3"}, {})
    second_piece = (308, {"range": "bytes=0-7"}, {})
    http = _FakeHttp(_OPENED, _SERVER_ERROR, first_piece, second_piece, _REFUSED)
    with pytest.raises(YouTubeAPIError, match="bad title"):
        upload_over(http)
    assert http.sent[-1]["Content-Range"] == "bytes 8-9/10"


def test_upload_recognises_a_video_that_arrived_despite_the_error(upload_over) -> None:  # type: ignore[no-untyped-def]
    http = _FakeHttp(_OPENED, _SERVER_ERROR, _DONE)
    assert upload_over(http) == "vid1"
    assert http.sent[-1]["Content-Range"] == "bytes */10"  # only asked, sent nothing again


@pytest.mark.parametrize(
    "answers",
    [
        [_SERVER_ERROR] * 6,
        [ConnectionResetError("reset")] * 6,
        [_SERVER_ERROR, (404, {}, {})],  # the session is gone, so YouTube can't say
    ],
)
def test_upload_that_stays_broken_has_an_unknown_outcome(upload_over, answers) -> None:  # type: ignore[no-untyped-def]
    http = _FakeHttp(_OPENED, *answers)
    with pytest.raises(UploadOutcomeUnknownError, match="Check YouTube Studio"):
        upload_over(http)
    assert not http.script


@pytest.mark.parametrize(
    "script",
    [
        [_REFUSED],
        [_OPENED, _REFUSED],
        [_SERVER_ERROR] * 6,  # the upload never started
        [ConnectionRefusedError("offline")] * 6,
    ],
)
def test_upload_that_created_nothing_is_a_plain_failure(upload_over, script) -> None:  # type: ignore[no-untyped-def]
    http = _FakeHttp(*script)
    with pytest.raises(YouTubeAPIError) as err:
        upload_over(http)
    assert not isinstance(err.value, UploadOutcomeUnknownError) and not http.script


def test_connection_lost_at_the_thumbnail_step_keeps_the_video_id(  # type: ignore[no-untyped-def]
    upload_over, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _reset(*args: object) -> None:
        raise ConnectionResetError("reset")

    monkeypatch.setattr(upload_module, "set_thumbnail", _reset)
    with pytest.raises(PartialUploadError) as err:
        upload_over(_FakeHttp(_OPENED, _DONE), thumbnail_path=tmp_path / "t.png")
    assert err.value.video_id == "vid1"


def test_a_video_is_added_to_a_playlist_only_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    youtube = MagicMock()
    monkeypatch.setattr(upload_module, "_with_fallback", lambda channel, call: call(youtube))
    items = youtube.playlistItems()
    items.list().execute.return_value = {"items": []}
    upload_module.add_to_playlist(_dummy_channel(tmp_path), "vid", "PL1")
    items.list().execute.return_value = {"items": [{"id": "x"}]}
    upload_module.add_to_playlist(_dummy_channel(tmp_path), "vid", "PL1")
    assert items.insert.call_count == 1


def test_a_thumbnail_is_sent_as_what_it_is_and_only_if_youtube_takes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    youtube = MagicMock()
    monkeypatch.setattr(upload_module, "_with_fallback", lambda channel, call: call(youtube))
    image = tmp_path / "thumbnail"  # no extension to go by
    image.write_bytes(b"\x89PNG\r\n\x1a\n...")
    upload_module.set_thumbnail(MagicMock(), "vid1", image)
    sent = youtube.thumbnails().set.call_args.kwargs
    assert (sent["videoId"], sent["media_body"].mimetype()) == ("vid1", "image/png")

    youtube.thumbnails().set.reset_mock()
    image.write_bytes(b"RIFF....WEBP")
    with pytest.raises(ValueError, match="JPEG or PNG"):
        upload_module.set_thumbnail(MagicMock(), "vid1", image)
    monkeypatch.setattr("reelmanch.youtube.limits.THUMBNAIL_MAX_BYTES", 10)
    image.write_bytes(b"\xff\xd8\xff" + b"x" * 8)
    with pytest.raises(ValueError, match="50 MB"):
        upload_module.set_thumbnail(MagicMock(), "vid1", image)
    youtube.thumbnails().set.assert_not_called()
