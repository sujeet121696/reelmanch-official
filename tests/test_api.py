"""Smoke tests for the FastAPI layer — just confirms routing and error
mapping work; the platform logic itself is tested via the youtube/* and
edit/* modules.
"""

import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest
from api.main import app
from fastapi.testclient import TestClient

client = TestClient(app, base_url="http://127.0.0.1")


def test_channels_endpoint_reports_config_error_as_400(monkeypatch) -> None:
    # A ConfigError from the config layer should map to a clean HTTP 400,
    # not a raw 500 traceback.
    import api.main as api_main

    from reelmanch.config import ConfigError

    def _raise(*_args: object, **_kwargs: object) -> None:
        raise ConfigError("channels.yaml not found")

    monkeypatch.setattr(api_main, "load_channels", _raise)

    response = client.get("/api/channels")

    assert response.status_code == 400
    assert "not found" in response.json()["detail"]


def test_channel_endpoints(monkeypatch, tmp_path) -> None:
    import api.main as api_main

    from reelmanch import config

    config_path = tmp_path / "channels.yaml"
    for name in ("add_channel", "update_channel", "remove_channel", "order_channels"):
        monkeypatch.setattr(
            api_main, name, partial(getattr(config, name), config_path=config_path)
        )
    monkeypatch.setattr(api_main, "load_channels", lambda: config.load_channels(config_path))
    assert client.get("/api/channels").json() == []  # a new setup isn't an error
    for key in ("my-channel", "another"):
        response = client.post("/api/channels", json={"key": key, "display_name": key})
        assert response.status_code == 200

    repeat = client.post("/api/channels", json={"key": "another", "display_name": "Again"})
    assert repeat.status_code == 400
    assert "already exists" in repeat.json()["detail"]
    (tmp_path / "secrets").mkdir()
    (tmp_path / "secrets" / "token_my-channel.json").touch()
    first, second = client.get("/api/channels").json()
    assert (first["key"], first["signed_in"]) == ("my-channel", True)
    assert (second["key"], second["signed_in"]) == ("another", False)
    assert second["sign_ins"] == [
        {
            "label": "primary",
            "signed_in": False,
            "missing_client_file": str(tmp_path / "secrets" / "client_secret.json"),
        }
    ]

    settings = {
        "media_dir": None,
        "timezone": "Europe/London",
        "slots": ["7:00"],
        "channel_id": None,
    }
    edited = client.put("/api/channels/another", json={"display_name": "New", **settings})
    assert edited.json()["display_name"] == "New"
    assert edited.json()["slots"] == ["07:00"]
    order = client.put("/api/channels", json={"keys": ["another", "my-channel"]})
    assert [c["key"] for c in order.json()] == ["another", "my-channel"]
    assert client.delete("/api/channels/another").status_code == 204
    assert client.delete("/api/channels/my-channel").status_code == 400


def test_comments_endpoint_reports_youtube_api_error_as_400(monkeypatch) -> None:
    # This is the exact bug this test guards against: a rejected YouTube API
    # call (bad video ID, private video, etc.) used to leak as a raw 500.
    import api.main as api_main

    from reelmanch.config import ChannelConfig, CredentialProfile
    from reelmanch.youtube.errors import YouTubeAPIError

    monkeypatch.setattr(
        api_main,
        "get_channel",
        lambda key: ChannelConfig(
            key=key,
            display_name=key,
            credentials=(CredentialProfile(label="primary", client_secret=None, token_file=None),),  # type: ignore[arg-type]
        ),
    )

    def _raise(*_args: object, **_kwargs: object) -> None:
        raise YouTubeAPIError("video not found")

    monkeypatch.setattr(api_main, "list_comments", _raise)

    response = client.get("/api/comments/test-channel", params={"video_id": "not-a-real-video"})

    assert response.status_code == 400
    assert "video not found" in response.json()["detail"]


def test_comments_endpoint_accepts_a_full_pasted_url_as_video_id(monkeypatch) -> None:
    # Regression test for the exact bug reported live: pasting a full video
    # URL (with slashes) used to silently miss routing entirely and crash in
    # the static-file fallback with an OSError, before ever reaching this
    # handler. video_id must be a query param, not a path segment, for a
    # value containing "/" to ever arrive here at all.
    import api.main as api_main

    from reelmanch.config import ChannelConfig, CredentialProfile

    monkeypatch.setattr(
        api_main,
        "get_channel",
        lambda key: ChannelConfig(
            key=key,
            display_name=key,
            credentials=(CredentialProfile(label="primary", client_secret=None, token_file=None),),  # type: ignore[arg-type]
        ),
    )

    received = {}

    def _fake_list_comments(_channel: object, video_id: str, max_results: int = 20) -> list:
        received["video_id"] = video_id
        return []

    monkeypatch.setattr(api_main, "list_comments", _fake_list_comments)

    url = "https://www.youtube.com/shorts/abcDEFghi12"
    response = client.get("/api/comments/test-channel", params={"video_id": url})

    assert response.status_code == 200
    assert response.json() == []
    assert received["video_id"] == url


def test_upload_rejects_invalid_privacy_status(tmp_path) -> None:
    video_path = tmp_path / "video.mp4"
    video_path.write_bytes(b"not a real video, just for the request shape")

    with video_path.open("rb") as f:
        response = client.post(
            "/api/upload",
            data={
                "channel_key": "test-channel",
                "title": "Test",
                "privacy_status": "very-public",  # invalid on purpose
            },
            files={"video": ("video.mp4", f, "video/mp4")},
        )

    assert response.status_code == 400
    assert "privacy_status" in response.json()["detail"]


def test_edit_trim_endpoint_reports_missing_file_as_400(tmp_path) -> None:
    response = client.post(
        "/api/edit/trim",
        json={"input_path": str(tmp_path / "nope.mp4"), "output_path": str(tmp_path / "out.mp4")},
    )
    assert response.status_code == 400


def test_edit_concat_endpoint_reports_missing_file_as_400(tmp_path) -> None:
    response = client.post(
        "/api/edit/concat",
        json={
            "input_paths": [str(tmp_path / "a.mp4"), str(tmp_path / "b.mp4")],
            "output_path": str(tmp_path / "out.mp4"),
        },
    )
    assert response.status_code == 400


def test_edit_silence_cut_endpoint_reports_missing_file_as_400(tmp_path) -> None:
    response = client.post(
        "/api/edit/silence-cut",
        json={"input_path": str(tmp_path / "nope.mp4"), "output_path": str(tmp_path / "out.mp4")},
    )
    assert response.status_code == 400


def test_edit_captions_endpoint_reports_missing_file_as_400(tmp_path) -> None:
    response = client.post(
        "/api/edit/captions",
        json={"input_path": str(tmp_path / "nope.mp4"), "output_path": str(tmp_path / "out.srt")},
    )
    assert response.status_code == 400


def test_edit_burn_captions_endpoint_reports_missing_file_as_400(tmp_path) -> None:
    response = client.post(
        "/api/edit/burn-captions",
        json={
            "video_path": str(tmp_path / "nope.mp4"),
            "srt_path": str(tmp_path / "nope.srt"),
            "output_path": str(tmp_path / "out.mp4"),
        },
    )
    assert response.status_code == 400


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_edit_trim_endpoint_works_end_to_end(tmp_path) -> None:
    src = tmp_path / "src.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=red:size=64x64:rate=10:duration=4",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(src),
        ],
        check=True,
        capture_output=True,
    )
    out = tmp_path / "out.mp4"

    response = client.post(
        "/api/edit/trim",
        json={"input_path": str(src), "output_path": str(out), "start": "1", "duration": "2"},
    )

    assert response.status_code == 200
    assert response.json()["output_path"] == str(out)
    assert out.exists()


def test_post_queue_endpoint_lists_the_ledger(monkeypatch, tmp_path) -> None:
    import api.main as api_main

    from reelmanch.config import ChannelConfig, CredentialProfile
    from reelmanch.posts.ledger import Ledger

    monkeypatch.setenv("REELMANCH_HOME", str(tmp_path))
    Ledger().record("my-channel", "shorts/a", "youtube", "scheduled", remote_id="vid1")
    monkeypatch.setattr(
        api_main,
        "get_channel",
        lambda key: ChannelConfig(
            key=key,
            display_name=key,
            credentials=(CredentialProfile(label="primary", client_secret=None, token_file=None),),  # type: ignore[arg-type]
            timezone="Europe/London",
        ),
    )

    response = client.get("/api/posts/my-channel", params={"refresh": "false"})

    assert response.status_code == 200
    body = response.json()
    assert body["timezone"] == "Europe/London"
    assert body["publications"][0]["remote_id"] == "vid1"


@pytest.mark.parametrize(
    ("host", "origin"),
    [
        ("evil.example", None),  # DNS rebinding: a foreign name resolving to 127.0.0.1
        ("127.0.0.1", "https://evil.example"),  # another site's page posting here
        ("127.0.0.1", "null"),  # sandboxed iframe or file:// page
    ],
)
def test_requests_from_other_sites_are_refused(monkeypatch, host, origin) -> None:
    import api.main as api_main

    monkeypatch.setattr(api_main, "load_channels", lambda: {})
    headers = {"host": host} | ({"origin": origin} if origin else {})

    response = client.get("/api/channels", headers=headers)

    assert response.status_code == 403


@pytest.mark.parametrize(
    "origin", [None, "http://127.0.0.1:8787", "http://localhost:5173"]
)
def test_local_pages_are_served(monkeypatch, origin) -> None:
    import api.main as api_main

    monkeypatch.setattr(api_main, "load_channels", lambda: {})
    headers = {"origin": origin} if origin else {}

    response = client.get("/api/channels", headers=headers)

    assert response.status_code == 200


@pytest.mark.parametrize(
    "filename", ["{outside}", "../../x.mp4", "..\\..\\x.mp4", "C:\\x.mp4", ".."]
)
def test_upload_keeps_the_file_inside_its_own_folder(
    monkeypatch, tmp_path, queue_channel, filename
) -> None:
    from reelmanch.youtube import upload as youtube

    outside = tmp_path / "outside.mp4"
    used: dict[str, object] = {}

    def fake_upload(**kwargs: object) -> str:
        used["dir"] = Path(str(kwargs["video_path"])).parent
        return "abc123DEF45"

    monkeypatch.setattr(youtube, "upload_video", fake_upload)

    response = client.post(
        "/api/upload",
        data={"channel_key": "my-channel", "title": "Test"},
        files={"video": (filename.format(outside=outside), b"bytes", "video/mp4")},
    )

    assert response.status_code == 200
    assert not outside.exists()
    assert Path(str(used["dir"])).parent == tmp_path / "home" / "uploads"


def test_upload_reports_a_failed_thumbnail_as_an_uploaded_video(
    monkeypatch, queue_channel
) -> None:
    # A 400 here would look like "nothing was uploaded" and invite a duplicate upload.
    from reelmanch.youtube import upload as youtube
    from reelmanch.youtube.errors import PartialUploadError

    def fake_upload(**_kwargs: object) -> str:
        raise PartialUploadError("abc123DEF45", "thumbnail", "Video uploaded, but no thumbnail")

    monkeypatch.setattr(youtube, "upload_video", fake_upload)

    response = client.post(
        "/api/upload",
        data={"channel_key": "my-channel", "title": "Test"},
        files={"video": ("video.mp4", b"bytes", "video/mp4")},
    )

    assert response.status_code == 200
    [result] = response.json()["results"]
    assert (result["state"], result["url"]) == ("uploaded", "https://youtu.be/abc123DEF45")
    assert "no thumbnail" in result["error"]


def test_other_requests_are_answered_during_an_upload(monkeypatch, queue_channel) -> None:
    # upload_video blocks for minutes; on the event loop it froze every other screen.
    import api.main as api_main

    from reelmanch.youtube import upload as youtube

    started, release = threading.Event(), threading.Event()
    monkeypatch.setattr(api_main, "load_channels", lambda: {})

    def slow_upload(**_kwargs: object) -> str:
        started.set()
        assert release.wait(5), "nothing else was answered while the upload ran"
        return "abc123DEF45"

    monkeypatch.setattr(youtube, "upload_video", slow_upload)

    with TestClient(app, base_url="http://127.0.0.1") as shared, ThreadPoolExecutor() as pool:
        upload = pool.submit(
            shared.post,
            "/api/upload",
            data={"channel_key": "my-channel", "title": "Test"},
            files={"video": ("video.mp4", b"bytes", "video/mp4")},
        )
        assert started.wait(5)
        assert shared.get("/api/channels").status_code == 200
        release.set()
        assert upload.result(5).status_code == 200


def test_video_thumbnail_endpoint(monkeypatch) -> None:
    import api.main as api_main

    from reelmanch.youtube.errors import YouTubeAPIError

    monkeypatch.setattr(api_main, "get_channel", lambda key: key)
    sent = []
    monkeypatch.setattr(
        api_main, "set_thumbnail", lambda ch, vid, path: sent.append((ch, vid, path.read_bytes()))
    )
    post = partial(
        client.post,
        "/api/videos/my-channel/thumbnail",
        data={"video_id": "vid1"},
        files={"image": ("a.png", b"picture", "image/png")},
    )
    assert post().status_code == 204
    assert sent == [("my-channel", "vid1", b"picture")]

    def refuse(*_args: object) -> None:
        raise YouTubeAPIError("The channel is not verified")

    monkeypatch.setattr(api_main, "set_thumbnail", refuse)
    response = post()
    assert (response.status_code, response.json()["detail"]) == (400, "The channel is not verified")


@pytest.mark.parametrize("days", [0, -5, 366])
def test_analytics_rejects_out_of_range_days(days: int) -> None:
    response = client.get("/api/analytics/my-channel", params={"days": days})
    assert response.status_code == 422


def test_video_details_and_update_endpoints(monkeypatch, tmp_path) -> None:
    from datetime import UTC, datetime

    import api.main as api_main

    from reelmanch.config import ChannelConfig, CredentialProfile
    from reelmanch.posts.ledger import Ledger
    from reelmanch.youtube.upload import VideoDetails

    monkeypatch.setenv("REELMANCH_HOME", str(tmp_path))
    Ledger().record(
        "my-channel", "shorts/a", "youtube", "scheduled", remote_id="vid1", title="Old"
    )
    monkeypatch.setattr(
        api_main,
        "get_channel",
        lambda key: ChannelConfig(
            key=key,
            display_name=key,
            credentials=(CredentialProfile(label="primary", client_secret=None, token_file=None),),  # type: ignore[arg-type]
        ),
    )
    sample = VideoDetails(
        id="vid1",
        title="Updated",
        description="Desc",
        tags=("a", "b"),
        category_id="26",
        privacy="private",
        publish_at=datetime(2030, 1, 1, 12, 0, tzinfo=UTC),
        default_language="en",
        default_audio_language="hi",
        has_paid_promotion=False,
    )
    monkeypatch.setattr(api_main, "get_video_details", lambda ch, vid: sample)
    monkeypatch.setattr(api_main, "update_video", lambda *a, **kw: sample)

    got = client.get("/api/videos/my-channel", params={"video_id": "vid1"})
    assert got.status_code == 200 and got.json()["title"] == "Updated"

    res = client.post(
        "/api/videos/update",
        json={"channel_key": "my-channel", "video_id": "vid1", "title": "Updated"},
    )
    assert res.status_code == 200 and res.json()["title"] == "Updated"

    queue_res = client.get("/api/posts/my-channel", params={"refresh": "false"})
    assert queue_res.json()["publications"][0]["title"] == "Updated"


@pytest.mark.parametrize(
    ("route", "body"),
    [
        ("add-music", {"video_path": "nope.mp4", "music_path": "nope.mp3"}),
        ("vertical", {"input_path": "nope.mp4"}),
        ("thumbnail", {"input_path": "nope.mp4"}),
        ("frames", {"input_path": "nope.mp4"}),
    ],
)
def test_more_edit_endpoints_report_a_missing_file_as_400(tmp_path, route, body) -> None:
    paths = {key: str(tmp_path / name) for key, name in body.items()}
    paths["output_path"] = str(tmp_path / "out")
    response = client.post(f"/api/edit/{route}", json=paths)
    assert response.status_code == 400
    assert "not found" in response.json()["detail"].lower()


def test_every_screen_address_opens_the_web_app(tmp_path) -> None:
    from api.main import WebApp
    from fastapi import FastAPI

    (tmp_path / "index.html").write_text("the app", encoding="utf-8")
    (tmp_path / "app.js").write_text("code", encoding="utf-8")
    web = FastAPI()
    web.mount("/", WebApp(directory=str(tmp_path), html=True))
    pages = TestClient(web)

    for path in ("/", "/admin", "/help/ai", "/help/"):
        response = pages.get(path)
        assert (response.status_code, response.text) == (200, "the app")
        assert response.headers["content-type"].startswith("text/html")
    assert pages.get("/app.js").text == "code"
    for path in ("/old-build.js", "/api/no-such-endpoint", "/%2e%2e/secret.txt"):
        assert pages.get(path).status_code == 404


def test_ai_endpoints(monkeypatch) -> None:
    import api.main as api_main

    from reelmanch.ai import AIError, ClipIdea, VideoDetailsDraft

    monkeypatch.setattr(
        api_main, "suggest_details", lambda *_: VideoDetailsDraft(("T",), "D", ("a",))
    )
    monkeypatch.setattr(api_main, "find_clips", lambda _s, _n: [ClipIdea(1.0, 21.0, "C", "R")])
    assert client.post("/api/ai/details", json={"source": "x"}).json() == {
        "titles": ["T"],
        "description": "D",
        "tags": ["a"],
        "unconfirmed": [],
        "images": [],
    }
    assert client.post("/api/ai/clips", json={"srt": "x"}).json()[0]["end"] == 21.0

    bad = {"source": "x", "write_in": "klingon"}
    assert client.post("/api/ai/details", json=bad).status_code == 422

    def _fail(*_: object) -> None:
        raise AIError("no provider")

    monkeypatch.setattr(api_main, "suggest_details", _fail)
    assert client.post("/api/ai/details", json={"source": "x"}).status_code == 400


def test_ai_provider_list_never_returns_keys(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "super-secret")
    response = client.get("/api/ai")
    assert next(p for p in response.json() if p["name"] == "gemini")["ready"] is True
    assert "super-secret" not in response.text


@pytest.fixture
def queue_channel(monkeypatch, tmp_path):
    """A channel with one new post folder, a real ledger and no YouTube behind it."""
    import api.main as api_main

    from reelmanch.config import ChannelConfig, CredentialProfile
    from reelmanch.youtube import upload as youtube

    monkeypatch.setenv("REELMANCH_HOME", str(tmp_path / "home"))
    channel = ChannelConfig(
        key="my-channel",
        display_name="My Channel",
        credentials=(CredentialProfile("primary", tmp_path / "c.json", tmp_path / "t.json"),),
        media_dir=tmp_path / "media",
        timezone="Europe/London",
        slots=("07:00", "19:00"),
    )
    folder = tmp_path / "media" / "shorts" / "a"
    folder.mkdir(parents=True)
    (folder / "v.mp4").write_bytes(b"a")
    (folder / "post.yaml").write_text(
        "video: v.mp4\ntitle: A title\ndescription: about\ntags: [a]\n", encoding="utf-8"
    )
    monkeypatch.setattr(api_main, "get_channel", lambda key: channel)
    monkeypatch.setattr(youtube, "scheduled_times", lambda channel, exclude=(): [])
    return channel


def test_queue_uploads_only_the_plan_that_was_approved(monkeypatch, queue_channel) -> None:
    from reelmanch.youtube import upload as youtube

    uploads: list[dict] = []
    monkeypatch.setattr(youtube, "upload_video", lambda **kw: uploads.append(kw) or "vid1")
    url = "/api/posts/my-channel"

    assert client.get(f"{url}/new").json() == [
        {"post_key": "shorts/a", "title": "A title", "problem": None}
    ]
    keys = ["shorts/a"]
    [item] = client.post(f"{url}/plan", json={"post_keys": keys}).json()
    assert item["skip_reason"] is None and uploads == []

    approved = {k: item[k] for k in ("post_key", "platform", "publish_at")}
    other_time = approved | {"publish_at": "2031-01-01T07:00:00Z"}
    refused = client.post(f"{url}/schedule", json={"post_keys": keys, "approved": [other_time]})
    assert refused.status_code == 400 and "plan changed" in refused.json()["detail"]
    assert uploads == []

    done = client.post(f"{url}/schedule", json={"post_keys": keys, "approved": [approved]})
    assert done.json() == {"scheduled": 1, "problems": []}
    assert len(uploads) == 1
    assert client.get(f"{url}/new").json() == []
    queue = client.get(url, params={"refresh": "false"}).json()
    assert queue["uploading"] is False
    assert queue["publications"][0]["state"] == "scheduled"


def test_queue_rows_are_left_alone_while_the_channel_uploads(monkeypatch, queue_channel) -> None:
    import api.main as api_main

    monkeypatch.setattr(api_main, "_uploading", {"my-channel"})
    row = {"post_key": "shorts/a", "platform": "youtube"}
    url = "/api/posts/my-channel"

    assert client.get(url, params={"refresh": "false"}).json()["uploading"] is True
    assert client.post(f"{url}/forget", json=row).status_code == 409
    assert client.post(f"{url}/adopt", json=row | {"video_id": "v"}).status_code == 409
    again = client.post(f"{url}/schedule", json={"post_keys": ["shorts/a"], "approved": []})
    assert again.status_code == 409
    assert api_main._uploading == {"my-channel"}  # the refused request must not clear it


def test_queue_forget_makes_a_post_new_again(queue_channel) -> None:
    from reelmanch.posts.ledger import Ledger

    Ledger().record("my-channel", "shorts/a", "youtube", "needs_check")
    url = "/api/posts/my-channel"
    row = {"post_key": "shorts/a", "platform": "youtube"}

    assert client.get(f"{url}/new").json() == []
    assert client.post(f"{url}/forget", json=row).status_code == 204
    assert client.post(f"{url}/forget", json=row).status_code == 404
    assert [p["post_key"] for p in client.get(f"{url}/new").json()] == ["shorts/a"]


def test_queue_refuses_a_post_outside_the_video_folder(queue_channel) -> None:
    res = client.post("/api/posts/my-channel/plan", json={"post_keys": ["../../etc"]})
    assert res.status_code == 400


@pytest.fixture
def meta_channel(monkeypatch, tmp_path, queue_channel):
    """queue_channel, connected to a stand-in for Meta."""
    import json
    from dataclasses import replace

    import api.main as api_main

    from reelmanch.config import MetaAccount
    from reelmanch.edit.reels import VideoInfo
    from reelmanch.meta import client as meta_client
    from reelmanch.meta import facebook, instagram
    from tests.fake_meta import INSTAGRAM, PAGE, PAGE_TOKEN, FakeMeta

    fake = FakeMeta()
    token = tmp_path / "meta.json"
    token.write_text(json.dumps({"page_name": "Kitchen Lab Page", "page_token": PAGE_TOKEN}))
    channel = replace(queue_channel, meta=MetaAccount(PAGE, token, INSTAGRAM))
    monkeypatch.setattr(api_main, "get_channel", lambda key: channel)
    monkeypatch.setattr(meta_client, "GRAPH_URL", fake.url)
    monkeypatch.setattr(meta_client, "UPLOAD_URL", fake.url)
    for module in (facebook, instagram):
        monkeypatch.setattr(module, "read_video", lambda path: VideoInfo(seconds=30))
    yield fake
    fake.close()


def _upload(**data):
    return client.post(
        "/api/upload",
        data={"channel_key": "my-channel", "title": "Dal", **data},
        files={
            "video": ("v.mp4", b"with music", "video/mp4"),
            "meta_video": ("v.mp4", b"no music", "video/mp4"),
        },
    )


def test_upload_to_three_platforms(monkeypatch, meta_channel) -> None:
    from reelmanch.youtube import upload as youtube

    used: dict[str, bytes] = {}
    monkeypatch.setattr(
        youtube,
        "upload_video",
        lambda **kw: used.update(video=kw["video_path"].read_bytes()) or "yt1",
    )
    platforms = ["youtube", "facebook", "instagram"]
    done = _upload(platforms=platforms, caption="Hi #dal").json()
    assert [(r["platform"], r["state"], r["error"]) for r in done["results"]] == [
        ("youtube", "uploaded", None),
        ("facebook", "uploaded", None),
        ("instagram", "published", None),
    ]
    assert done["results"][2]["url"].startswith("https://www.instagram.com/reel/")
    [container], [reel] = meta_channel.containers.values(), meta_channel.reels.values()
    assert used["video"] == b"with music"
    assert container["file"] == reel["file"] == b"no music"
    assert container["caption"] == "Hi #dal"

    again = _upload(platforms=platforms)
    assert again.status_code == 409 and "already in the queue" in again.json()["detail"]
    queue = client.get("/api/posts/my-channel", params={"refresh": "false"}).json()
    assert len(queue["publications"]) == 3


def test_videos_uploaded_one_after_the_other_keep_their_own_texts(meta_channel) -> None:
    # The Upload screen sends several videos like this. The second has no text of its own.
    def upload(title: str, video: bytes, **data: str):
        return client.post(
            "/api/upload",
            data={"channel_key": "my-channel", "title": title, "platforms": "instagram", **data},
            files={"video": ("v.mp4", video, "video/mp4")},
        )

    assert upload("Dal", b"one", description="About dal", caption="Hi #dal").status_code == 200
    assert upload("Rice", b"two").status_code == 200
    assert upload("Dal again", b"one").status_code == 409
    sent = [(c["file"], c["caption"]) for c in meta_channel.containers.values()]
    assert sent == [(b"one", "Hi #dal"), (b"two", "Rice")]


def test_upload_on_a_second_channel_only_if_it_is_named(
    monkeypatch, meta_channel, tmp_path
) -> None:
    import json
    from dataclasses import replace

    import api.main as api_main

    from reelmanch.config import MetaAccount
    from tests.fake_meta import INSTAGRAM, OTHER_INSTAGRAM, OTHER_PAGE, OTHER_TOKEN

    first = api_main.get_channel("my-channel")
    token = tmp_path / "other.json"
    token.write_text(json.dumps({"page_name": "Garden Notes Page", "page_token": OTHER_TOKEN}))
    second = replace(
        first, key="other", display_name="Other",
        meta=MetaAccount(OTHER_PAGE, token, OTHER_INSTAGRAM),
    )
    monkeypatch.setattr(api_main, "get_channel", {first.key: first, second.key: second}.get)

    def used() -> list[str]:
        return [c["account"] for c in meta_channel.containers.values()]

    assert _upload(platforms=["instagram"]).status_code == 200
    assert used() == [INSTAGRAM]

    also = json.dumps([{"channel_key": "other", "platforms": ["instagram"]}])
    repeated = _upload(platforms=["instagram"], also=also)
    assert repeated.status_code == 409 and used() == [INSTAGRAM]
    done = _upload(
        platforms=["instagram", "facebook"],
        also=also,
        again=True,
        instagram_collaborators=["friend"],
        facebook_collaborators=["7001"],
    ).json()
    assert [(r["channel_key"], r["platform"], r["error"]) for r in done["results"]] == [
        ("my-channel", "instagram", None),
        ("my-channel", "facebook", None),
        ("other", "instagram", None),
    ]
    assert used() == [INSTAGRAM, INSTAGRAM, OTHER_INSTAGRAM]
    assert [c.get("collaborators") for c in meta_channel.containers.values()] == [
        None, '["friend"]', None,
    ]
    [reel] = meta_channel.reels.values()
    assert reel["invited"] == ["7001"] and reel["file"] == b"no music"


def test_an_upload_that_failed_everywhere_leaves_nothing_behind(meta_channel, tmp_path) -> None:
    meta_channel.refuse["video_reels"] = {"message": "Not allowed", "code": 200}
    response = _upload(platforms=["facebook"])
    assert response.status_code == 400 and response.json()["detail"] == "Not allowed"
    queue = client.get("/api/posts/my-channel", params={"refresh": "false"}).json()
    assert queue["publications"] == []
    assert list((tmp_path / "home" / "uploads").iterdir()) == []


def test_queue_actions_for_waiting_and_failed_posts(meta_channel) -> None:
    from datetime import UTC, datetime, timedelta

    at = datetime.now(UTC) + timedelta(hours=2)
    done = _upload(platforms=["youtube", "instagram"], publish_at=at.isoformat())
    if done.json()["results"][0]["state"] != "failed":
        pytest.fail("YouTube has no sign-in here, so it can only fail")
    url = "/api/posts/my-channel"
    rows = client.get(url, params={"refresh": "false"}).json()["publications"]
    row = next(r for r in rows if r["platform"] == "instagram")
    assert row["state"] == "queued" and row["late"] is False
    post = {"post_key": row["post_key"], "platform": "instagram"}

    soon = {"publish_at": (at - timedelta(minutes=119)).isoformat()}
    assert client.post(f"{url}/reschedule", json=post | soon).status_code == 400
    later = {"publish_at": (at + timedelta(hours=1)).isoformat()}
    assert client.post(f"{url}/reschedule", json=post | later).status_code == 204
    assert client.post(f"{url}/check", json=post).status_code == 400
    assert client.post(f"{url}/forget", json=post).status_code == 204
    failed = {"post_key": row["post_key"], "platform": "youtube"}
    assert client.post(f"{url}/retry", json=failed).status_code == 400


def test_upload_check_uses_what_the_browser_knows() -> None:
    facts = {"seconds": 130, "width": 1920, "height": 1080, "size": 1000}
    found = client.post("/api/upload/check", json=facts).json()
    assert len(found["facebook"]) == 2 and found["instagram"] == []


def test_meta_endpoints(monkeypatch, tmp_path) -> None:
    import api.main as api_main

    from reelmanch import config
    from reelmanch.meta import accounts
    from reelmanch.meta import client as meta_client
    from tests.fake_meta import APP_ID, APP_SECRET, PAGE, USER_TOKEN, FakeMeta

    path = tmp_path / "channels.yaml"
    config.add_channel("my-channel", "My Channel", config_path=path)
    monkeypatch.setattr(api_main, "get_channel", partial(config.get_channel, config_path=path))
    names = ("load_app", "save_app", "find_pages", "connect", "disconnect", "status")
    here = {name: partial(getattr(accounts, name), config_path=path) for name in names}
    meta = SimpleNamespace(**here, saved_account=accounts.saved_account)
    monkeypatch.setattr(api_main, "meta", meta)
    fake = FakeMeta()
    monkeypatch.setattr(meta_client, "GRAPH_URL", fake.url)
    try:
        assert client.get("/api/meta/app").json() == {"app_id": None}
        saved = client.put("/api/meta/app", json={"app_id": APP_ID, "app_secret": APP_SECRET})
        assert saved.json() == {"app_id": APP_ID}
        pages = client.post("/api/meta/pages", json={"token": USER_TOKEN})
        assert "page-token" not in pages.text and len(pages.json()) == 2
        url = "/api/channels/my-channel/meta"
        channel = client.put(url, json={"token": USER_TOKEN, "page_id": PAGE}).json()
        assert channel["platforms"] == ["youtube", "facebook", "instagram"]
        assert channel["meta"]["instagram_name"] == "kitchenlab.example"
        assert channel["meta"]["page_id"] == PAGE
        assert client.get(url).json()["state"] == "connected"
        assert client.delete(url).json()["meta"] is None
    finally:
        fake.close()


def test_threads_endpoints(monkeypatch, tmp_path) -> None:
    import api.main as api_main

    from reelmanch import config
    from reelmanch.meta import client as meta_client
    from reelmanch.meta import threads_account
    from tests.fake_meta import SHORT_TOKEN, THREADS_SECRET, THREADS_TOKEN, FakeMeta

    path = tmp_path / "channels.yaml"
    config.add_channel("my-channel", "My Channel", config_path=path)
    config.set_meta_account("my-channel", "1001", "2001", config_path=path)
    monkeypatch.setattr(api_main, "get_channel", partial(config.get_channel, config_path=path))
    for name in ("connect", "disconnect"):
        here = partial(getattr(threads_account, name), config_path=path)
        monkeypatch.setattr(threads_account, name, here)
    fake = FakeMeta()
    monkeypatch.setattr(meta_client, "THREADS_URL", fake.url)
    url = "/api/channels/my-channel/threads"
    try:
        body = {"token": SHORT_TOKEN, "app_secret": THREADS_SECRET}
        assert client.put(url, json=body | {"app_secret": "wrong"}).status_code == 400
        connected = client.put(url, json=body)
        assert THREADS_TOKEN not in connected.text
        assert connected.json()["threads"] == {
            "user_id": "3001", "username": "kitchenlab.threads"
        }
        assert connected.json()["platforms"][-1] == "threads"
        assert client.get(url).json()["state"] == "connected"
        assert client.delete(url).json()["threads"] is None
        assert client.get(url).json()["state"] == "broken"
    finally:
        fake.close()


def test_wake_task_is_refused_where_there_is_none(monkeypatch, tmp_path) -> None:
    from reelmanch.posts import wake_task

    monkeypatch.setenv("REELMANCH_HOME", str(tmp_path))
    monkeypatch.setattr(wake_task, "available", False)
    assert client.get("/api/wake-task").json() == {"available": False, "on": False}
    assert client.put("/api/wake-task", json={"on": True}).status_code == 400
