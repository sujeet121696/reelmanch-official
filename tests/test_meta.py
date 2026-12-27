import json
import shutil
import subprocess
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from click.testing import CliRunner

from reelmanch import cli
from reelmanch.config import (
    ChannelConfig,
    ConfigError,
    CredentialProfile,
    MetaAccount,
    get_channel,
    load_channels,
    set_meta_account,
)
from reelmanch.edit.reels import VideoInfo, make_fast_start, read_video, starts_fast
from reelmanch.meta import accounts, client, facebook, instagram
from reelmanch.meta.client import MetaError
from reelmanch.meta.limits import caption_problems, facebook_problems, instagram_problems
from reelmanch.posts import queue, uploads, wake_task, worker
from reelmanch.posts.ledger import Ledger
from reelmanch.posts.manifest import ManifestError, load_post
from reelmanch.youtube import upload as youtube
from reelmanch.youtube.errors import YouTubeAPIError
from tests.fake_meta import (
    APP_ID,
    APP_SECRET,
    INSTAGRAM,
    OTHER_INSTAGRAM,
    OTHER_PAGE,
    OTHER_TOKEN,
    PAGE,
    PAGE_TOKEN,
    USER_TOKEN,
    FakeMeta,
)

KEY = "my-channel"
BOTH = "platforms: [facebook, instagram]\n"
ALL = "platforms: [youtube, facebook, instagram]\n"


@pytest.fixture
def meta(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    fake = FakeMeta()
    monkeypatch.setenv("REELMANCH_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(client, "GRAPH_URL", fake.url)
    monkeypatch.setattr(client, "UPLOAD_URL", fake.url)
    good = VideoInfo(seconds=30, width=1080, height=1920, size=1000, fps=30, codec="h264")
    monkeypatch.setattr(facebook, "read_video", lambda path: good)
    monkeypatch.setattr(instagram, "read_video", lambda path: good)
    monkeypatch.setattr(youtube, "scheduled_times", lambda channel, exclude=(): [])
    monkeypatch.setattr(youtube, "upload_video", lambda **kwargs: "yt1")
    yield fake
    fake.close()


@pytest.fixture
def channel(tmp_path: Path) -> ChannelConfig:
    token = tmp_path / "secrets" / f"meta_{KEY}.json"
    token.parent.mkdir()
    token.write_text(json.dumps({"page_name": "P", "page_token": PAGE_TOKEN}), encoding="utf-8")
    return ChannelConfig(
        key=KEY,
        display_name="My Channel",
        credentials=(CredentialProfile("primary", tmp_path / "c.json", tmp_path / "t.json"),),
        media_dir=tmp_path / "media",
        timezone="Asia/Kolkata",
        slots=("07:00", "19:00"),
        meta=MetaAccount(PAGE, token, INSTAGRAM),
    )


def _post(tmp_path: Path, name: str, extra: str = BOTH) -> Path:
    folder = tmp_path / "media" / name
    folder.mkdir(parents=True)
    (folder / "v.mp4").write_bytes(name.encode())
    (folder / "post.yaml").write_text(
        f"video: v.mp4\ntitle: {name} title\ndescription: about {name}\n{extra}", encoding="utf-8"
    )
    return folder


def _due(ledger: Ledger, name: str, platform: str, at: datetime, folder: Path) -> None:
    ledger.claim(KEY, name, platform, at, queue._video_hash(folder / "v.mp4"), state="queued")


def _states(ledger: Ledger) -> dict[str, str]:
    return {r.platform: r.state for r in ledger.list(KEY)}


# --- connecting -------------------------------------------------------------------------------


@pytest.fixture
def config_path(tmp_path: Path) -> Path:
    path = tmp_path / "channels.yaml"
    path.write_text(
        "channels:\n  my-channel:\n    display_name: My Channel  # a note\n"
        "    client_secret: secrets/c.json\n    token_file: secrets/t.json\n",
        encoding="utf-8",
    )
    return path


def test_connect_saves_the_page_token_and_disconnect_forgets_it(
    meta: FakeMeta, config_path: Path
) -> None:
    with pytest.raises(MetaError, match="App ID and secret"):
        accounts.save_app(APP_ID, "wrong", config_path=config_path)
    accounts.save_app(APP_ID, f" {APP_SECRET} ", config_path=config_path)
    first, second = accounts.find_pages(USER_TOKEN, config_path=config_path)
    assert (first.name, first.instagram_name) == ("Kitchen Lab Page", "kitchenlab.example")
    assert second.instagram_id is None

    channel = get_channel(KEY, config_path)
    assert channel.platforms == ("youtube",)
    connected = accounts.connect(channel, USER_TOKEN, first.id, config_path=config_path)
    assert connected == get_channel(KEY, config_path)
    assert connected.platforms == ("youtube", "facebook", "instagram")
    assert "# a note" in config_path.read_text("utf-8")
    assert PAGE_TOKEN not in config_path.read_text("utf-8")
    assert accounts.page_access(connected) == (PAGE, PAGE_TOKEN)
    found = accounts.status(connected, config_path=config_path)
    assert found.works and found.reconnect_by and found.reconnect_by > datetime.now(UTC)

    only_page = accounts.connect(connected, USER_TOKEN, second.id, config_path=config_path)
    assert only_page.platforms == ("youtube", "facebook")
    accounts.disconnect(only_page, config_path=config_path)
    assert load_channels(config_path)[KEY].meta is None
    assert not (config_path.parent / "secrets" / f"meta_{KEY}.json").exists()


def test_connect_says_which_permission_is_missing(meta: FakeMeta, config_path: Path) -> None:
    with pytest.raises(ConfigError, match="Meta app"):
        accounts.find_pages(USER_TOKEN, config_path=config_path)
    accounts.save_app(APP_ID, APP_SECRET, config_path=config_path)
    meta.scopes.remove("instagram_content_publish")
    with pytest.raises(MetaError, match="instagram_content_publish"):
        accounts.find_pages(USER_TOKEN, config_path=config_path)
    meta.scopes.remove("pages_manage_posts")
    with pytest.raises(MetaError, match="pages_manage_posts"):
        accounts.find_pages(USER_TOKEN, config_path=config_path)
    with pytest.raises(MetaError, match="access token"):
        accounts.find_pages("nonsense", config_path=config_path)


def test_meta_settings_written_as_a_block_are_replaced_whole(config_path: Path) -> None:
    text = config_path.read_text("utf-8") + (
        "    meta:\n      page_id: '1'\n      token_file: secrets/x.json\n"
        "      # about the page\n\n  another:\n    display_name: Another\n"
        "    client_secret: secrets/c.json\n    token_file: secrets/a.json\n"
    )
    config_path.write_text(text, encoding="utf-8")
    set_meta_account(KEY, "2", "3", config_path=config_path)
    assert load_channels(config_path)[KEY].platforms == ("youtube", "facebook", "instagram")
    set_meta_account(KEY, None, config_path=config_path)
    assert load_channels(config_path)[KEY].platforms == ("youtube",)
    assert load_channels(config_path)["another"].display_name == "Another"


def test_errors_never_show_a_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client, "GRAPH_URL", "http://127.0.0.1:9")
    with pytest.raises(MetaError) as err:
        client.get("oauth/access_token", None, client_secret="very-secret")
    assert err.value.uncertain and "very-secret" not in str(err.value)
    assert err.value.__cause__ is None


# --- limits -----------------------------------------------------------------------------------


def test_limits() -> None:
    fine = VideoInfo(seconds=42, width=1080, height=1920, size=10**7, fps=29.97, codec="h264",
                     audio_codec="aac", audio_rate=48000)
    assert facebook_problems(fine) == instagram_problems(fine) == []
    assert facebook_problems(VideoInfo()) == instagram_problems(VideoInfo()) == []
    [long] = facebook_problems(replace(fine, seconds=112))
    assert long == "Too long: 1:52. Facebook allows up to 90 seconds."
    assert instagram_problems(replace(fine, seconds=112)) == []
    wide = replace(fine, width=1920, height=1080)
    assert "Wrong shape" in facebook_problems(wide)[0] and instagram_problems(wide) == []
    assert facebook_problems(replace(fine, width=360, height=640))
    assert facebook_problems(replace(fine, fps=23.976)) == []
    assert facebook_problems(replace(fine, fps=15)) and instagram_problems(replace(fine, fps=120))
    for bad in ({"size": 301 * 10**6}, {"width": 3840}, {"codec": "vp9"}, {"audio_codec": "opus"},
                {"audio_rate": 96000}, {"seconds": 2}):
        assert len(instagram_problems(replace(fine, **bad))) == 1  # type: ignore[arg-type]


def test_caption_limits() -> None:
    assert caption_problems("Dal #dal #easy") == []
    assert caption_problems("x" * 2201) and caption_problems("#a " * 31)
    assert caption_problems("@a " * 21) and caption_problems("a@b.example " * 21) == []


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_reading_a_file_and_moving_its_index_first(tmp_path: Path) -> None:
    source = tmp_path / "a.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=s=54x96:r=30:d=1", "-f", "lavfi", "-i",
         "sine=d=1:r=44100", "-pix_fmt", "yuv420p", "-c:a", "aac", str(source)],
        check=True, capture_output=True,
    )
    video = read_video(source)
    assert (video.width, video.height, video.fps, video.codec) == (54, 96, 30, "h264")
    assert (video.audio_codec, video.audio_rate) == ("aac", 44100)
    assert not starts_fast(source)
    assert starts_fast(make_fast_start(source, tmp_path / "b.mp4"))


# --- the queue with several platforms ---------------------------------------------------------


def test_all_platforms_of_a_post_share_one_time(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path
) -> None:
    ledger = Ledger()
    a, b = _post(tmp_path, "a", ALL), _post(tmp_path, "b", ALL)
    items = queue.plan(channel, [a, b], ledger)
    times = [i.publish_at for i in items]
    assert times[0] == times[1] == times[2] != times[3]
    assert len(set(times)) == 2
    outcomes = queue.schedule(channel, [a, b], ledger, planned=items)
    assert [o.queued for o in outcomes[:3]] == [False, False, True]
    assert {r.state for r in ledger.list(KEY)} == {"scheduled", "queued"}
    [first, _] = meta.reels.values()
    assert first["video_state"] == "SCHEDULED" and first["title"] == "a title"
    assert int(first["scheduled_publish_time"]) == int(times[0].timestamp())  # type: ignore[union-attr]
    assert meta.containers == {}  # Instagram gets nothing before its time


def test_a_platform_added_later_joins_the_waiting_ones(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path
) -> None:
    ledger = Ledger()
    waits, live = _post(tmp_path, "a", ALL), _post(tmp_path, "b", ALL)
    at = datetime.now(UTC).replace(microsecond=0) + timedelta(days=9)
    ledger.record(KEY, "a", "youtube", "scheduled", remote_id="x", publish_at=at)
    ledger.record(KEY, "b", "youtube", "published", remote_id="y",
                  publish_at=datetime.now(UTC) - timedelta(days=1))
    items = queue.plan(channel, [waits, live], ledger)
    by = {(i.post_key, i.platform): i for i in items}
    assert by["a", "facebook"].publish_at == by["a", "instagram"].publish_at == at
    assert by["b", "facebook"].publish_at not in (None, at)
    assert by["b", "youtube"].skip_reason


def test_one_platforms_failure_leaves_the_others_alone(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_quota(**_kwargs: object) -> str:
        raise YouTubeAPIError("quota exceeded")

    monkeypatch.setattr(youtube, "upload_video", no_quota)
    ledger = Ledger()
    folders = [_post(tmp_path, "a", ALL), _post(tmp_path, "b", ALL)]
    outcomes = queue.schedule(channel, folders, ledger)
    assert [o.error for o in outcomes if o.item.platform == "youtube"] == ["quota exceeded"]
    assert len(meta.reels) == 2


def test_what_a_platform_would_refuse_is_in_the_plan(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    long = VideoInfo(seconds=112, width=1080, height=1920)
    monkeypatch.setattr(facebook, "read_video", lambda path: long)
    folder = _post(tmp_path, "a", ALL)
    youtube_item, facebook_item, instagram_item = queue.plan(channel, [folder], Ledger())
    assert facebook_item.refused and "Too long" in str(facebook_item.skip_reason)
    assert youtube_item.publish_at == instagram_item.publish_at is not None
    alone = queue.plan(replace(channel, meta=None), [folder], Ledger())
    assert [i.refused for i in alone] == [False, True, True]


def test_facebook_far_ahead_waits_here_first(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path
) -> None:
    ledger = Ledger()
    folder = _post(tmp_path, "a", "platforms: [facebook]\n")
    now = datetime.now(UTC)
    [outcome] = queue.schedule(channel, [folder], ledger, start=now + timedelta(days=40))
    assert outcome.queued and meta.reels == {}
    assert queue.run_due(channel, ledger) == []
    queue.reschedule(channel, ledger, "a", now + timedelta(days=20), platform="facebook")
    [sent] = queue.run_due(channel, ledger)
    assert sent.remote_id and _states(ledger) == {"facebook": "scheduled"}


# --- Instagram's worker -----------------------------------------------------------------------


def test_worker_uploads_before_the_time_and_publishes_at_it(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path
) -> None:
    ledger, folder = Ledger(), _post(tmp_path, "a", "platforms: [instagram]\ncaption: 'Hi #dal'\n")
    now = datetime.now(UTC)
    _due(ledger, "a", "instagram", now + timedelta(hours=2), folder)
    assert queue.run_due(channel, ledger) == []
    queue.reschedule(channel, ledger, "a", now + timedelta(minutes=16), platform="instagram")
    assert queue.run_due(channel, ledger) == []

    soon = now + timedelta(seconds=0.5)
    ledger.claim(KEY, "a", "instagram", soon, ledger.list(KEY)[0].video_hash, state="queued",
                 from_states=("queued",))
    [prepared] = queue.run_due(channel, ledger)
    assert prepared.queued and meta.media == {}
    [container] = meta.containers.values()
    assert container["caption"] == "Hi #dal" and container["file"] == b"a"
    assert container["media_type"] == "REELS" and container["upload_type"] == "resumable"

    time.sleep(0.6)
    [posted] = queue.run_due(channel, ledger)
    [media] = meta.media.values()
    row = ledger.get(KEY, "a", "instagram")
    assert posted.remote_id == media["id"] and len(meta.containers) == 1
    assert row and row.state == "published" and row.permalink == media["permalink"]
    assert row.published_at and queue.run_due(channel, ledger) == []


def test_late_posts_go_out_up_to_a_day_late_then_wait_for_the_user(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path
) -> None:
    ledger, now = Ledger(), datetime.now(UTC)
    _due(ledger, "a", "instagram", now - timedelta(hours=3), _post(tmp_path, "a"))
    _due(ledger, "b", "instagram", now - timedelta(days=2), _post(tmp_path, "b"))
    assert [o.item.post_key for o in queue.run_due(channel, ledger)] == ["a"]
    late = ledger.get(KEY, "b", "instagram")
    assert late and queue.is_late(late, now)
    assert queue.retry(channel, ledger, "b", "instagram").remote_id
    assert len(meta.media) == 2


def test_a_changed_or_missing_file_is_not_posted(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path
) -> None:
    ledger, now = Ledger(), datetime.now(UTC)
    changed, missing = _post(tmp_path, "a"), _post(tmp_path, "b")
    for name, folder in (("a", changed), ("b", missing)):
        _due(ledger, name, "instagram", now, folder)
    (changed / "v.mp4").write_bytes(b"other")
    (missing / "v.mp4").unlink()
    first, second = queue.run_due(channel, ledger)
    assert "changed" in str(first.error) and "not found" in str(second.error)
    assert meta.calls == []
    assert [r.state for r in ledger.list(KEY)] == ["failed", "failed"]


def test_no_connection_puts_the_post_back_in_the_queue(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path
) -> None:
    ledger, now = Ledger(), datetime.now(UTC)
    _due(ledger, "a", "instagram", now, _post(tmp_path, "a"))
    meta.lost.append("ig-api-upload")
    [outcome] = queue.run_due(channel, ledger)
    assert "Can't reach Meta" in str(outcome.error)
    assert _states(ledger) == {"instagram": "queued"}
    assert queue.run_due(channel, ledger) == []  # left alone for a few minutes
    assert queue.run_due(channel, ledger, now=now + timedelta(minutes=6))[0].remote_id


def test_instagrams_daily_limit_is_read_first(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path
) -> None:
    ledger = Ledger()
    _due(ledger, "a", "instagram", datetime.now(UTC), _post(tmp_path, "a"))
    meta.quota_used = 50
    [outcome] = queue.run_due(channel, ledger)
    assert "limit of 50 posts" in str(outcome.error) and meta.media == {}
    assert _states(ledger) == {"instagram": "queued"}


def test_an_expired_upload_is_sent_again(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path
) -> None:
    ledger = Ledger()
    _due(ledger, "a", "instagram", datetime.now(UTC), _post(tmp_path, "a"))
    ledger.set_upload_id(KEY, "a", "instagram", "77")
    meta.containers["77"] = {"status_code": "EXPIRED"}
    assert queue.run_due(channel, ledger)[0].remote_id
    assert len(meta.containers) == 2


@pytest.mark.parametrize("platform", ["facebook", "instagram"])
def test_a_lost_answer_is_looked_up_and_never_sent_twice(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path, platform: str
) -> None:
    ledger, now = Ledger(), datetime.now(UTC)
    folder = _post(tmp_path, "a", f"platforms: [{platform}]\n")
    _due(ledger, "a", platform, now, folder)
    if platform == "instagram":
        meta.lost.append("media_publish")
        [outcome] = queue.run_due(channel, ledger)
    else:
        real = client.post

        def lose_the_finish(path, token, fields):  # type: ignore[no-untyped-def]
            answer = real(path, token, fields)
            if fields.get("upload_phase") == "finish":
                raise MetaError("no answer", uncertain=True)
            return answer

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(client, "post", lose_the_finish)
            [outcome] = queue.run_due(channel, ledger)
    assert "didn't confirm" in str(outcome.error)
    assert _states(ledger) == {platform: "needs_check"}
    assert queue.run_due(channel, ledger) == []
    row = queue.check(channel, ledger, "a", platform)
    assert row.state == "published" and row.error is None
    assert len(meta.media) + len(meta.reels) == 1


def test_an_upload_that_never_got_through_goes_back_in_the_queue(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path
) -> None:
    ledger, now = Ledger(), datetime.now(UTC)
    _due(ledger, "a", "instagram", now, _post(tmp_path, "a"))
    ledger.set_upload_id(KEY, "a", "instagram", "77")
    meta.containers["77"] = {"status_code": "FINISHED", "file": b"a"}
    ledger.record(KEY, "a", "instagram", "needs_check", publish_at=now)
    with pytest.raises(queue.PlatformError, match="few minutes"):
        queue.check(channel, ledger, "a", "instagram")
    assert _states(ledger) == {"instagram": "needs_check"}
    row = queue.check(channel, ledger, "a", "instagram", now=now + timedelta(minutes=11))
    assert row.state == "queued"
    assert queue.run_due(channel, ledger)[0].remote_id and len(meta.media) == 1


def test_a_run_that_was_cut_off_is_picked_up_again_but_not_for_youtube(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path
) -> None:
    ledger, now = Ledger(), datetime.now(UTC)
    folder = _post(tmp_path, "a", ALL)
    for platform in ("youtube", "instagram"):
        ledger.claim(KEY, "a", platform, now, queue._video_hash(folder / "v.mp4"))
    assert queue.run_due(channel, ledger) == []  # may still be running
    [outcome] = queue.run_due(channel, ledger, now=now + timedelta(hours=3))
    assert outcome.item.platform == "instagram"
    assert _states(ledger) == {"youtube": "uploading", "instagram": "published"}


def test_two_workers_never_take_the_same_post(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = Ledger()
    _due(ledger, "a", "instagram", datetime.now(UTC), _post(tmp_path, "a"))
    prepare = instagram.prepare
    inner: list[object] = []

    def slow(*args):  # type: ignore[no-untyped-def]
        inner.extend(queue.run_due(channel, ledger))
        prepare(*args)

    monkeypatch.setattr(instagram, "prepare", slow)
    assert len(queue.run_due(channel, ledger)) == 1
    assert inner == [] and len(meta.media) == 1


# --- status -----------------------------------------------------------------------------------


def test_status_asks_only_connected_platforms_and_follows_facebook(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(youtube, "get_video_states", lambda channel, ids: {})
    ledger, now = Ledger(), datetime.now(UTC)
    queue.status(replace(channel, meta=None), ledger)
    assert meta.calls == []
    for name in ("a", "b"):
        _due(ledger, name, "facebook", now, _post(tmp_path, name, "platforms: [facebook]\n"))
    queue.run_due(channel, ledger)
    assert [r.state for r in ledger.list(KEY)] == ["uploaded", "uploaded"]
    second = list(meta.reels.values())[1]
    second["status"] = {
        "video_status": "error",
        "processing_phase": {"status": "error", "error": {"message": "Resolution too low."}},
        "publishing_phase": {"status": "not_started"},
    }
    worker.run_once({KEY: channel})
    first, failed = ledger.list(KEY)
    assert first.state == "published"
    assert first.permalink == f"https://www.facebook.com/reel/{first.remote_id}"
    assert (failed.state, failed.error) == ("failed", "Resolution too low.")


def test_adopt_takes_links(meta: FakeMeta, channel: ChannelConfig, tmp_path: Path) -> None:
    ledger, folder = Ledger(), _post(tmp_path, "a")
    link = "https://www.instagram.com/reel/Cabc/"
    meta.media["900"] = {"id": "900", "permalink": link}
    row = queue.adopt(channel, ledger, folder, link + "?utm=1", platform="instagram")
    assert (row.remote_id, row.permalink, row.state) == ("900", link, "published")
    assert facebook.normalize_id("https://www.facebook.com/reel/123/?s=1") == "123"
    for module in (facebook, instagram):
        with pytest.raises(ValueError, match="address"):
            module.normalize_id("https://example.com/x")


# --- one post from the Upload screen ----------------------------------------------------------


def _upload(platforms: list[str]) -> Path:
    folder = uploads.new_folder("Dal tadka!")
    (folder / "v.mp4").write_bytes(b"dal")
    uploads.write_post(folder, {"video": "v.mp4", "title": "Dal", "platforms": platforms})
    return folder


def test_send_now_records_every_platform_and_then_drops_the_file(
    meta: FakeMeta, channel: ChannelConfig
) -> None:
    ledger = Ledger()
    folder = _upload(["youtube", "facebook", "instagram"])
    outcomes = queue.send(channel, ledger, folder, None)
    assert [bool(o.remote_id) for o in outcomes] == [True, True, True]
    assert _states(ledger) == {
        "youtube": "uploaded", "facebook": "uploaded", "instagram": "published"
    }
    key = ledger.list(KEY)[0].post_key
    assert key.startswith("@upload/") and queue.folder_for(channel, key) == folder
    assert [p.name for p in folder.iterdir()] == ["post.yaml"]
    [reel] = meta.reels.values()
    assert reel["video_state"] == "PUBLISHED"

    with pytest.raises(queue.RepeatError, match="already in the queue"):
        queue.send(channel, ledger, _upload(["facebook"]), None)
    assert queue.send(channel, ledger, _upload(["facebook"]), None, again=True)[0].remote_id


def test_send_later_keeps_the_file_until_instagram_has_it(
    meta: FakeMeta, channel: ChannelConfig
) -> None:
    ledger, folder = Ledger(), _upload(["youtube", "instagram"])
    with pytest.raises(queue.QueueError, match="15 minutes"):
        queue.send(channel, ledger, folder, datetime.now(UTC) + timedelta(minutes=5))
    queue.send(channel, ledger, folder, datetime.now(UTC) + timedelta(hours=1))
    assert (folder / "v.mp4").exists()
    key = ledger.list(KEY)[0].post_key
    ledger.forget(KEY, key, "instagram")
    uploads.clean_up(ledger, KEY, key)
    assert not (folder / "v.mp4").exists() and folder.exists()
    ledger.forget(KEY, key, "youtube")
    uploads.clean_up(ledger, KEY, key)
    assert not folder.exists()
    with pytest.raises(ValueError):
        uploads.folder_of("@upload/../x")


def test_send_refuses_everything_before_sending_anything(
    meta: FakeMeta, channel: ChannelConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(instagram, "read_video", lambda path: VideoInfo(seconds=1))
    folder = _upload(["facebook", "instagram"])
    with pytest.raises(queue.QueueError, match="Too short"):
        queue.send(channel, Ledger(), folder, None)
    assert meta.calls == [] and Ledger().list(KEY) == []


def test_instagram_caption_falls_back(tmp_path: Path) -> None:
    assert load_post(_post(tmp_path, "a")).instagram_caption == "about a"
    assert load_post(_post(tmp_path, "b", BOTH + "caption: own\n")).instagram_caption == "own"


# --- the Windows task -------------------------------------------------------------------------


def test_windows_task_starts_when_posts_are_due(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import xml.etree.ElementTree as ET

    monkeypatch.setattr(worker, "load_channels", lambda: {KEY: channel})
    ledger, now = Ledger(), datetime.now(UTC).replace(microsecond=0)
    folder = _post(tmp_path, "a")
    _due(ledger, "a", "instagram", now + timedelta(hours=2), folder)
    _due(ledger, "a", "facebook", now + timedelta(days=30), folder)
    starts = worker.next_runs()
    assert starts == [now + timedelta(hours=1, minutes=45), now + timedelta(days=2)]
    task = ET.fromstring(wake_task.task_xml(starts).split("?>", 1)[1])
    names = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
    found = [e.text for e in task.findall(".//t:StartBoundary", names)]
    assert found == [f"{t:%Y-%m-%dT%H:%M:%SZ}" for t in starts]
    assert task.findtext(".//t:WakeToRun", namespaces=names) == "true"
    assert task.findtext(".//t:StartWhenAvailable", namespaces=names) == "true"


def test_windows_task_off_or_elsewhere_does_nothing(
    meta: FakeMeta, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(wake_task, "available", False)
    wake_task.sync()
    assert not wake_task.is_on()
    with pytest.raises(wake_task.TaskError, match="Windows only"):
        wake_task.turn_on()


# --- collaborators ----------------------------------------------------------------------------

INVITING = BOTH + 'collaborators: {instagram: ["@friend.one", friend_two], facebook: ["7001"]}\n'


def test_collaborators_are_invited_on_both_platforms(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path
) -> None:
    outcomes = queue.send(channel, Ledger(), _post(tmp_path, "a", INVITING), None)
    assert [o.error for o in outcomes] == [None, None]
    [container], [reel] = meta.containers.values(), meta.reels.values()
    assert json.loads(container["collaborators"]) == ["friend.one", "friend_two"]
    assert reel["invited"] == ["7001"]


def test_nobody_is_invited_unless_named(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path
) -> None:
    queue.send(channel, Ledger(), _post(tmp_path, "a"), None)
    [container] = meta.containers.values()
    assert "collaborators" not in container
    assert not any("collaborators" in call for call in meta.calls)


@pytest.mark.parametrize("lost", [True, False])
def test_a_failed_facebook_invitation_never_repeats_the_post(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path, lost: bool
) -> None:
    if lost:
        meta.lost.append("collaborators")
    else:
        meta.refuse["collaborators"] = {"message": "Not a Page", "code": 100}
    ledger = Ledger()
    folder = _post(tmp_path, "a", INVITING)
    outcome = queue.send(channel, ledger, folder, None)[0]
    assert outcome.remote_id and "Page 7001" in (outcome.error or "")
    queue.refresh_platform(channel, ledger, "facebook")
    row = ledger.get(KEY, "a", "facebook")
    assert row and row.state == "published" and "Page 7001" in (row.error or "")
    with pytest.raises(queue.QueueError):
        queue.retry(channel, ledger, "a", "facebook")
    assert len(meta.reels) == 1


def test_a_refused_instagram_post_names_its_collaborators(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path
) -> None:
    meta.refuse[f"{INSTAGRAM}/media"] = {"message": "Invalid parameter", "code": 100}
    outcome = queue.send(channel, Ledger(), _post(tmp_path, "a", INVITING), None)[1]
    assert outcome.error and outcome.error.startswith("Invalid parameter")
    assert "@friend.one, @friend_two" in outcome.error


@pytest.mark.parametrize(
    ("collaborators", "reason"),
    [
        ("instagram: [a, b, c, d]", "Instagram allows 3"),
        ("instagram: [not a name]", "isn't an Instagram username"),
        ("instagram: [Kitchenlab.example]", "the account that posts"),
        ("facebook: [https://facebook.com/x]", "is a number"),
        (f"facebook: ['{PAGE}']", "the one that posts"),
    ],
)
def test_impossible_collaborators_stop_the_post_first(
    meta: FakeMeta, channel: ChannelConfig, tmp_path: Path, collaborators: str, reason: str
) -> None:
    assert channel.meta
    saved = {"page_name": "P", "page_token": PAGE_TOKEN, "instagram_name": "kitchenlab.example"}
    channel.meta.token_file.write_text(json.dumps(saved), encoding="utf-8")
    folder = _post(tmp_path, "a", BOTH + f"collaborators: {{{collaborators}}}\n")
    with pytest.raises(queue.QueueError, match=reason):
        queue.send(channel, Ledger(), folder, None)
    assert meta.calls == []


@pytest.mark.parametrize(
    "extra",
    [
        "platforms: [youtube]\ncollaborators: {instagram: [a]}\n",
        BOTH + "collaborators: {youtube: [a]}\n",
        BOTH + "collaborators: [a]\n",
    ],
)
def test_collaborators_in_the_wrong_place_are_refused(tmp_path: Path, extra: str) -> None:
    with pytest.raises(ManifestError, match="collaborators"):
        load_post(_post(tmp_path, "a", extra))


# --- several channels -------------------------------------------------------------------------


@pytest.fixture
def other(channel: ChannelConfig, tmp_path: Path) -> ChannelConfig:
    token = tmp_path / "secrets" / "meta_other.json"
    token.write_text(json.dumps({"page_name": "O", "page_token": OTHER_TOKEN}), encoding="utf-8")
    return replace(
        channel,
        key="other",
        display_name="Other",
        meta=MetaAccount(OTHER_PAGE, token, OTHER_INSTAGRAM),
    )


def _targets(
    channels: list[ChannelConfig], extra: dict[str, object] | None = None
) -> list[tuple[ChannelConfig, Path]]:
    fields: dict[str, object] = {"video": "v.mp4", "title": "T", **(extra or {})}
    first = uploads.new_folder("T")
    (first / "v.mp4").write_bytes(b"video")
    uploads.write_post(first, fields | {"platforms": ["facebook", "instagram"]})
    copies = [uploads.copy_post(first, "T", fields, ["instagram"]) for _ in channels[1:]]
    return list(zip(channels, [first, *copies], strict=True))


def test_each_channel_posts_to_its_own_accounts_only(
    meta: FakeMeta, channel: ChannelConfig, other: ChannelConfig
) -> None:
    ledger = Ledger()
    extra = {"collaborators": {"instagram": ["friend"]}, "youtube": {"playlist_id": "PL1"}}
    targets = _targets([channel, other], extra)
    copied = load_post(targets[1][1])
    assert copied.collaborators == {} and copied.youtube.playlist_id is None
    queue.send_all(targets, ledger, None)
    assert [(c["account"], c.get("collaborators")) for c in meta.containers.values()] == [
        (INSTAGRAM, '["friend"]'),
        (OTHER_INSTAGRAM, None),
    ]
    assert [r["page"] for r in meta.reels.values()] == [PAGE]
    assert [(r.platform, r.state) for r in ledger.list("other")] == [("instagram", "published")]
    # Each channel's copy of the video goes as soon as that channel is done.
    assert not list(uploads.uploads_dir().glob("*/v.mp4"))


def test_one_channel_failing_does_not_stop_the_other(
    meta: FakeMeta, channel: ChannelConfig, other: ChannelConfig
) -> None:
    meta.refuse[f"{INSTAGRAM}/media"] = {"message": "No", "code": 100}
    ledger = Ledger()
    targets = _targets([channel, other])
    queue.send_all(targets, ledger, None)
    assert _states(ledger) == {"facebook": "uploaded", "instagram": "failed"}
    assert [r.state for r in ledger.list("other")] == ["published"]
    [row] = [r for r in ledger.list(KEY) if r.state == "failed"]
    assert queue.retry(channel, ledger, row.post_key, "instagram").remote_id  # still has its file
    assert [c["account"] for c in meta.containers.values()] == [OTHER_INSTAGRAM, INSTAGRAM]


def test_nothing_is_sent_if_one_channel_would_refuse(
    meta: FakeMeta, channel: ChannelConfig, other: ChannelConfig
) -> None:
    ledger = Ledger()
    with pytest.raises(queue.QueueError, match="Other: Instagram isn't connected"):
        queue.send_all(_targets([channel, replace(other, meta=None)]), ledger, None)
    assert channel.meta
    twin = replace(other, meta=channel.meta)
    with pytest.raises(queue.QueueError, match="same Instagram account"):
        queue.send_all(_targets([channel, twin]), ledger, None)
    with pytest.raises(queue.QueueError, match="listed twice"):
        queue.send_all(_targets([channel, channel]), ledger, None)
    assert meta.calls == [] and ledger.list(KEY) == ledger.list("other") == []

    queue.send(other, ledger, _targets([channel, other])[1][1], None)
    with pytest.raises(queue.RepeatError, match="Other: This video is already"):
        queue.send_all(_targets([channel, other]), ledger, None)
    assert ledger.list(KEY) == []


def test_post_send_on_two_channels(
    meta: FakeMeta,
    channel: ChannelConfig,
    other: ChannelConfig,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli, "get_channel", {KEY: channel, "other": other}.get)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    command = ["post", "send", KEY, str(video), "--to", "instagram", "--title", "T"]
    options = ["--also-on", "other", "--collaborator", "instagram", "friend"]
    asked = CliRunner().invoke(cli.main, command + options, input="n\n")
    assert "for My Channel, Other?" in asked.output and meta.calls == []
    done = CliRunner().invoke(cli.main, [*command, *options, "--yes"])
    assert done.exit_code == 0, done.output
    assert [(c["account"], c.get("collaborators")) for c in meta.containers.values()] == [
        (INSTAGRAM, '["friend"]'),
        (OTHER_INSTAGRAM, None),
    ]
