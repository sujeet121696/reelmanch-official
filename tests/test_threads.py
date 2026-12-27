import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from reelmanch.config import (
    ChannelConfig,
    ConfigError,
    MetaAccount,
    ThreadsAccount,
    get_channel,
)
from reelmanch.edit.reels import VideoInfo
from reelmanch.meta import accounts, client, threads, threads_account
from reelmanch.meta.limits import threads_length, threads_problems, threads_text_problems
from reelmanch.posts import queue, worker
from reelmanch.posts.ledger import Ledger
from reelmanch.posts.manifest import ManifestError, load_post
from reelmanch.publisher import PlatformError, Sent
from tests.fake_meta import (
    PAGE_TOKEN,
    SHORT_TOKEN,
    THREADS,
    THREADS_SECRET,
    THREADS_TOKEN,
    FakeMeta,
)
from tests.test_meta import (  # noqa: F401 (fixtures)
    KEY,
    _due,
    _post,
    _states,
    channel,
    config_path,
    meta,
)

TWO = "platforms: [threads, instagram]\n"


@pytest.fixture
def fake(meta: FakeMeta, monkeypatch: pytest.MonkeyPatch) -> FakeMeta:  # noqa: F811
    monkeypatch.setattr(client, "THREADS_URL", meta.url)
    monkeypatch.setattr(threads, "read_video", lambda path: VideoInfo(seconds=30))
    return meta


def _save_token(path: Path, days: float) -> None:
    ends = int((datetime.now(UTC) + timedelta(days=days)).timestamp())
    content = {"username": "kitchenlab.threads", "token": THREADS_TOKEN, "expires_at": ends}
    path.write_text(json.dumps(content), encoding="utf-8")


@pytest.fixture
def both(channel: ChannelConfig, tmp_path: Path) -> ChannelConfig:  # noqa: F811
    token = tmp_path / "secrets" / f"threads_{KEY}.json"
    _save_token(token, 60)
    return replace(channel, threads=ThreadsAccount(THREADS, token))


# --- connecting -------------------------------------------------------------------------------


@pytest.mark.parametrize("token", [SHORT_TOKEN, THREADS_TOKEN])
def test_connect_saves_a_lasting_token_and_no_secret(
    fake: FakeMeta, config_path: Path, token: str  # noqa: F811
) -> None:
    before = get_channel(KEY, config_path)
    found = threads_account.connect(before, token, THREADS_SECRET, config_path=config_path)
    assert found == get_channel(KEY, config_path)
    assert found.platforms == ("youtube",)  # Threads needs Instagram
    saved = threads_account.saved_threads(found)
    assert (saved.username, saved.token) == ("kitchenlab.threads", THREADS_TOKEN)
    assert saved.expires_at > (datetime.now(UTC) + timedelta(days=59)).timestamp()
    files = [p.read_text("utf-8") for p in config_path.parent.rglob("*") if p.is_file()]
    assert not any(THREADS_SECRET in text for text in files)
    assert THREADS_TOKEN not in config_path.read_text("utf-8")
    assert threads_account.status(found).works

    gone = threads_account.disconnect(found, config_path=config_path)
    assert gone.threads is None
    assert not list((config_path.parent / "secrets").glob("threads_*"))


def test_connect_says_what_is_wrong(fake: FakeMeta, config_path: Path) -> None:  # noqa: F811
    found = get_channel(KEY, config_path)

    def connect(token: str, secret: str) -> None:
        threads_account.connect(found, token, secret, config_path=config_path)

    with pytest.raises(ConfigError, match="Fill in"):
        connect(SHORT_TOKEN, " ")
    for token, secret in ((SHORT_TOKEN, "wrong"), ("nonsense", THREADS_SECRET)):
        with pytest.raises(PlatformError, match="Threads app secret") as error:
            connect(token, secret)
        assert secret not in str(error.value) and token not in str(error.value)
    fake.threads_scopes.remove("threads_content_publish")
    with pytest.raises(PlatformError, match="missing: threads_content_publish"):
        connect(SHORT_TOKEN, THREADS_SECRET)


def test_the_worker_renews_the_connection_in_time(fake: FakeMeta, both: ChannelConfig) -> None:
    assert both.threads
    for days, renewed in ((50, False), (40, True), (-1, False)):
        fake.calls.clear()
        _save_token(both.threads.token_file, days)
        worker.run_once({KEY: both})
        assert ("GET refresh_access_token" in fake.calls) is renewed
        left = threads_account.saved_threads(both).expires_at - datetime.now(UTC).timestamp()
        assert (left > 59 * 86400) is renewed


def test_a_channel_only_ever_posts_with_its_own_accounts(
    fake: FakeMeta, both: ChannelConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two channels with the same folder names and the same Meta app never mix."""
    assert both.meta and both.threads and both.media_dir
    page = tmp_path / "secrets" / "meta_other.json"
    page.write_text(json.dumps({"page_name": "O", "page_token": "other"}), encoding="utf-8")
    other = replace(
        both, key="other", media_dir=tmp_path / "other",
        meta=MetaAccount("1002", page, "2002"),
    )
    used = []

    def publish(where):  # type: ignore[no-untyped-def]
        def record(to, post, at, upload):  # type: ignore[no-untyped-def]
            used.append((to.key, post.title, *where(to)))
            return Sent("1", "published")
        return record

    monkeypatch.setattr(queue.facebook, "publish", publish(accounts.page_access))
    monkeypatch.setattr(queue.instagram, "publish", publish(accounts.instagram_access))
    monkeypatch.setattr(queue.instagram, "prepare", lambda *args: None)
    ledger, now = Ledger(), datetime.now(UTC)
    for each, title in ((both, "mine"), (other, "theirs")):
        folder = each.media_dir / "a"  # type: ignore[operator]
        folder.mkdir(parents=True)
        (folder / "v.mp4").write_bytes(title.encode())
        (folder / "post.yaml").write_text(
            f"video: v.mp4\ntitle: {title}\nplatforms: [facebook, instagram]\n", "utf-8"
        )
        for platform in ("facebook", "instagram"):
            ledger.claim(each.key, "a", platform, now, None, state="queued")
    worker.run_once({both.key: both, other.key: other})
    assert sorted(used) == sorted([
        (KEY, "mine", both.meta.page_id, PAGE_TOKEN),
        (KEY, "mine", both.meta.instagram_id, PAGE_TOKEN),
        ("other", "theirs", "1002", "other"),
        ("other", "theirs", "2002", "other"),
    ])


# --- limits -----------------------------------------------------------------------------------


def test_text_and_length_limits(tmp_path: Path) -> None:
    assert threads_length("Dal \U0001f35b") == 4 + 4
    assert threads_length("दाल") == 3
    assert threads_text_problems("a" * 500) == []
    assert "501" in threads_text_problems("a" * 501)[0]
    links = " ".join(f"https://example.com/{n}" for n in range(6))
    assert "6 links" in threads_text_problems(links)[0]
    assert threads_problems(VideoInfo(seconds=300)) == []
    assert "5 minutes" in threads_problems(VideoInfo(seconds=301))[0]

    assert load_post(_post(tmp_path, "a", TWO)).threads_text == "about a"
    long = _post(tmp_path, "b", TWO + f"caption: {'x' * 600}\n")
    assert load_post(long).threads_text == "b title"
    assert load_post(_post(tmp_path, "c", TWO + "threads_text: own\n")).threads_text == "own"
    with pytest.raises(ManifestError, match="also post it to Instagram"):
        load_post(_post(tmp_path, "d", "platforms: [threads]\n"))


# --- posting ----------------------------------------------------------------------------------


def test_threads_goes_right_after_instagram_with_its_copy(
    fake: FakeMeta, both: ChannelConfig, tmp_path: Path
) -> None:
    ledger = Ledger()
    outcomes = queue.send(both, ledger, _post(tmp_path, "a", TWO), None)
    assert [o.item.platform for o in outcomes] == ["instagram", "threads"]
    [reel], [container] = fake.media.values(), fake.threads.values()
    assert container["video_url"] == reel["media_url"] and container["text"] == "about a"
    assert outcomes[1].permalink == next(iter(fake.threads_media.values()))["permalink"]
    assert _states(ledger) == {"instagram": "published", "threads": "published"}


def test_a_scheduled_one_goes_out_in_the_same_round(
    fake: FakeMeta, both: ChannelConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(worker, "load_channels", lambda: {KEY: both})
    ledger, folder = Ledger(), _post(tmp_path, "a", TWO)
    queue.send(both, ledger, folder, datetime.now(UTC) + timedelta(hours=1))
    assert _states(ledger) == {"instagram": "queued", "threads": "queued"}
    now = datetime.now(UTC)
    for platform in ("threads", "instagram"):
        ledger.forget(KEY, "a", platform)
        _due(ledger, "a", platform, now, folder)
    assert [r.platform for r in worker.waiting()] == ["instagram"]
    sent = queue.run_due(both, ledger)
    assert [(o.item.platform, o.error) for o in sent] == [("instagram", None), ("threads", None)]


def test_it_waits_while_instagram_has_a_problem_then_follows(
    fake: FakeMeta, both: ChannelConfig, tmp_path: Path
) -> None:
    ledger, now, folder = Ledger(), datetime.now(UTC), _post(tmp_path, "a", TWO)
    for platform in ("threads", "instagram"):
        _due(ledger, "a", platform, now, folder)
    fake.refuse["media_publish"] = {"message": "Not allowed", "code": 200}
    assert [o.item.platform for o in queue.run_due(both, ledger)] == ["instagram"]
    assert _states(ledger) == {"instagram": "failed", "threads": "queued"}
    with pytest.raises(queue.QueueError, match="Post it there first"):
        queue.retry(both, ledger, "a", "threads")
    assert queue.retry(both, ledger, "a", "instagram").remote_id
    assert queue.run_due(both, ledger)[0].remote_id
    assert _states(ledger) == {"instagram": "published", "threads": "published"}


def test_without_the_instagram_post_it_fails_clearly(
    fake: FakeMeta, both: ChannelConfig, tmp_path: Path
) -> None:
    ledger, folder = Ledger(), _post(tmp_path, "a", TWO)
    _due(ledger, "a", "threads", datetime.now(UTC), folder)
    [outcome] = queue.run_due(both, ledger)
    assert "from Instagram, and it isn't there" in str(outcome.error)
    ledger.forget(KEY, "a", "threads")

    fake.refuse["media_publish"] = {"message": "Not allowed", "code": 200}
    sent = queue.send(both, ledger, folder, None)
    assert [bool(o.error) for o in sent] == [True, True] and fake.threads == {}
    assert _states(ledger) == {"instagram": "failed", "threads": "failed"}


def test_what_instagram_or_threads_refuse_is_told(
    fake: FakeMeta, both: ChannelConfig, tmp_path: Path
) -> None:
    ledger, folder = Ledger(), _post(tmp_path, "a", TWO)
    fake.threads_error = "FAILED_DOWNLOADING_VIDEO"
    sent = queue.send(both, ledger, folder, None)[1]
    assert "FAILED_DOWNLOADING_VIDEO" in str(sent.error)
    del next(iter(fake.media.values()))["media_url"]
    assert "copyrighted" in str(queue.retry(both, ledger, "a", "threads").error)
    assert len(fake.media) == 1


def test_the_plan_refuses_threads_when_instagram_wont_have_it(
    fake: FakeMeta, both: ChannelConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(queue.instagram, "read_video", lambda path: VideoInfo(seconds=1))
    items = queue.plan(both, [_post(tmp_path, "a", TWO)], Ledger())
    assert [(i.platform, i.refused) for i in items] == [("threads", True), ("instagram", True)]
    assert "from Instagram" in str(items[0].skip_reason)


def test_a_lost_answer_is_looked_up(fake: FakeMeta, both: ChannelConfig, tmp_path: Path) -> None:
    ledger = Ledger()
    real = client.threads_post

    def lose(path, token, fields):  # type: ignore[no-untyped-def]
        answer = real(path, token, fields)
        if path.endswith("threads_publish"):
            raise client.MetaError("no answer", uncertain=True)
        return answer

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(threads, "_containers", replace(threads._containers, post=lose))
        queue.send(both, ledger, _post(tmp_path, "a", TWO), None)
    assert _states(ledger) == {"instagram": "published", "threads": "needs_check"}
    assert queue.check(both, ledger, "a", "threads").state == "published"
    assert len(fake.threads_media) == 1


def test_adopt_takes_a_link(fake: FakeMeta, both: ChannelConfig, tmp_path: Path) -> None:
    link = "https://www.threads.com/@kitchenlab.threads/post/Tabc"
    fake.threads_media["900"] = {"id": "900", "permalink": link}
    row = queue.adopt(both, Ledger(), _post(tmp_path, "a", TWO), link + "?x=1", platform="threads")
    assert (row.remote_id, row.permalink) == ("900", link)
    with pytest.raises(ValueError, match="address"):
        threads.normalize_id("https://example.com/x")
