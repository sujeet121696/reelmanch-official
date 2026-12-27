import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from reelmanch.config import ChannelConfig, CredentialProfile
from reelmanch.posts import ledger as ledger_module
from reelmanch.posts import queue
from reelmanch.posts.ledger import Ledger, default_db_path
from reelmanch.posts.manifest import PLATFORMS, ManifestError, load_post
from reelmanch.posts.slots import next_free_slots
from reelmanch.youtube import upload as youtube
from reelmanch.youtube.errors import (
    PartialUploadError,
    UploadOutcomeUnknownError,
    YouTubeAPIError,
)

NOW = datetime(2030, 1, 1, 0, 0, tzinfo=UTC)  # 05:30 IST


def _channel(tmp_path: Path) -> ChannelConfig:
    return ChannelConfig(
        key="my-channel",
        display_name="My Channel",
        credentials=(
            CredentialProfile("primary", tmp_path / "client_secret.json", tmp_path / "t.json"),
        ),
        media_dir=tmp_path / "media",
        timezone="Asia/Kolkata",
        slots=("07:00", "19:00"),
    )


def _post(tmp_path: Path, name: str, extra: str = "") -> Path:
    folder = tmp_path / "media" / "shorts" / name
    folder.mkdir(parents=True)
    (folder / "v.mp4").write_bytes(name.encode())
    (folder / "post.yaml").write_text(
        f"video: v.mp4\ntitle: {name} title\ndescription: about {name}\ntags: [a, b c]\n{extra}",
        encoding="utf-8",
    )
    return folder


# --- ledger ---------------------------------------------------------------------------------


def test_ledger_records_and_overwrites(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "db.sqlite")
    at = datetime(2030, 1, 1, 13, 30, tzinfo=UTC)
    ledger.record("c", "p", "youtube", "uploading", publish_at=at)
    ledger.record("c", "p", "youtube", "scheduled", remote_id="vid", publish_at=at)
    row = ledger.get("c", "p", "youtube")
    assert row and row.state == "scheduled" and row.remote_id == "vid" and row.publish_at == at
    assert len(ledger.list("c")) == 1
    assert Ledger(tmp_path / "db.sqlite").get("c", "p", "youtube") is not None  # reopen: kept
    assert ledger.forget("c", "p", "youtube") and ledger.get("c", "p", "youtube") is None


def test_ledger_rejects_unknown_state(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        Ledger(tmp_path / "db.sqlite").record("c", "p", "youtube", "done")


# --- post.yaml ------------------------------------------------------------------------------


def test_load_post_reads_fields(tmp_path: Path) -> None:
    folder = _post(tmp_path, "one", 'ai_label: true\nyoutube: {category_id: "26", language: en}\n')
    post = load_post(folder)
    assert post.title == "one title" and post.tags == ("a", "b c") and post.ai_label
    assert post.youtube.category_id == "26" and post.youtube.language == "en"
    assert post.file_for("youtube") == folder / "v.mp4"


def test_load_post_reports_every_problem_at_once(tmp_path: Path) -> None:
    folder = tmp_path / "bad"
    folder.mkdir()
    (folder / "post.yaml").write_text(
        "video: missing.mp4\ntitle: a <b>\ncolour: red\nplatforms: [youtube, tiktok]\n",
        encoding="utf-8",
    )
    with pytest.raises(ManifestError) as err:
        load_post(folder)
    text = str(err.value)
    for expected in ("not found", "'<' or '>'", "unknown field 'colour'", "'tiktok'"):
        assert expected in text


def test_tag_limit_counts_quotes_for_spaces(tmp_path: Path) -> None:
    # 99 tags of 4 chars + commas = 494; one more "a b" counts as 5 (quotes) + comma = 500.
    tags = ", ".join(["abcd"] * 99 + ["a b"])
    folder = _post(tmp_path, "ok")
    (folder / "post.yaml").write_text(f"video: v.mp4\ntitle: t\ntags: [{tags}]\n", "utf-8")
    load_post(folder)
    (folder / "post.yaml").write_text(f"video: v.mp4\ntitle: t\ntags: [{tags}, x]\n", "utf-8")
    with pytest.raises(ManifestError, match="500"):
        load_post(folder)


# --- slots ----------------------------------------------------------------------------------


def test_next_free_slots_skips_taken_and_lead_time() -> None:
    taken = [datetime(2030, 1, 1, 13, 30, tzinfo=UTC)]  # 19:00 IST on Jan 1
    got = next_free_slots(["19:00", "07:00"], "Asia/Kolkata", taken, 3, now=NOW)
    # 07:00 IST Jan 1 = 01:30 UTC (more than 15 min after NOW); 19:00 Jan 1 taken.
    assert got == [
        datetime(2030, 1, 1, 1, 30, tzinfo=UTC),
        datetime(2030, 1, 2, 1, 30, tzinfo=UTC),
        datetime(2030, 1, 2, 13, 30, tzinfo=UTC),
    ]


def test_next_free_slots_respects_lead_and_start() -> None:
    almost = datetime(2030, 1, 1, 1, 20, tzinfo=UTC)  # 10 min before the 07:00 IST slot
    got = next_free_slots(["07:00"], "Asia/Kolkata", [], 1, now=almost)
    assert got == [datetime(2030, 1, 2, 1, 30, tzinfo=UTC)]
    start = datetime(2030, 3, 1, tzinfo=UTC)
    assert next_free_slots(["07:00"], "Asia/Kolkata", [], 1, now=NOW, start=start) == [
        datetime(2030, 3, 1, 1, 30, tzinfo=UTC)
    ]


def test_next_free_slots_needs_slots() -> None:
    with pytest.raises(ValueError, match="slots"):
        next_free_slots([], "Asia/Kolkata", [], 1, now=NOW)


# --- queue ----------------------------------------------------------------------------------


@pytest.fixture
def fake_youtube(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """Stub every YouTube call the queue makes; returns the list of uploads made."""
    uploads: list[dict] = []
    monkeypatch.setattr(youtube, "scheduled_times", lambda channel, exclude=(): [])

    def _upload(**kwargs: object) -> str:
        uploads.append(kwargs)
        return f"vid{len(uploads)}"

    monkeypatch.setattr(youtube, "upload_video", _upload)
    return uploads


def test_schedule_fills_slots_and_never_uploads_twice(
    tmp_path: Path, fake_youtube: list[dict], monkeypatch: pytest.MonkeyPatch
) -> None:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    a, b = _post(tmp_path, "a", "ai_label: true\n"), _post(tmp_path, "b")
    monkeypatch.setattr(queue, "plan", _plan_at(NOW))

    outcomes = queue.schedule(channel, [a, b], ledger)

    assert [o.remote_id for o in outcomes] == ["vid1", "vid2"]
    assert fake_youtube[0]["contains_synthetic_media"] is True
    assert fake_youtube[0]["publish_at"] < fake_youtube[1]["publish_at"]
    assert {r.post_key: r.state for r in ledger.list(channel.key)} == {
        "shorts/a": "scheduled",
        "shorts/b": "scheduled",
    }
    again = queue.schedule(channel, [a, b], ledger)  # second run: nothing uploaded
    assert len(fake_youtube) == 2
    assert all(o.item.skip_reason for o in again)


def test_schedule_stops_at_failure_and_retries_it_later(
    tmp_path: Path, fake_youtube: list[dict], monkeypatch: pytest.MonkeyPatch
) -> None:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    a, b = _post(tmp_path, "a"), _post(tmp_path, "b")
    monkeypatch.setattr(queue, "plan", _plan_at(NOW))

    def _fail(**kwargs: object) -> str:
        raise YouTubeAPIError("quota exceeded")

    monkeypatch.setattr(youtube, "upload_video", _fail)
    outcomes = queue.schedule(channel, [a, b], ledger)
    assert len(outcomes) == 1 and outcomes[0].error == "quota exceeded"
    assert ledger.get(channel.key, "shorts/a", "youtube").state == "failed"  # type: ignore[union-attr]
    assert ledger.get(channel.key, "shorts/b", "youtube") is None

    monkeypatch.setattr(youtube, "upload_video", lambda **kw: "vid9")
    assert [o.remote_id for o in queue.schedule(channel, [a, b], ledger)][0] == "vid9"


def test_an_unknown_outcome_is_never_retried_until_someone_checks(
    tmp_path: Path, fake_youtube: list[dict], monkeypatch: pytest.MonkeyPatch
) -> None:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    a, b = _post(tmp_path, "a"), _post(tmp_path, "b")
    monkeypatch.setattr(queue, "plan", _plan_at(NOW))
    upload = youtube.upload_video

    def _broke_off(**kwargs: object) -> str:
        raise UploadOutcomeUnknownError("may be on the channel.")

    monkeypatch.setattr(youtube, "upload_video", _broke_off)
    (outcome,) = queue.schedule(channel, [a, b], ledger)  # stops before b
    row = ledger.get(channel.key, "shorts/a", "youtube")
    assert row and row.state == "needs_check" and row.error == outcome.error
    assert "post adopt" in (row.error or "")

    monkeypatch.setattr(youtube, "upload_video", upload)
    again = queue.schedule(channel, [a, b], ledger)
    assert again[0].item.skip_reason == "already needs_check"
    assert [u["title"] for u in fake_youtube] == ["b title"]

    ledger.forget(channel.key, "shorts/a", "youtube")  # checked: it is not on the channel
    queue.schedule(channel, [a], ledger)
    assert [u["title"] for u in fake_youtube] == ["b title", "a title"]


def test_every_platform_post_yaml_accepts_has_a_publisher() -> None:
    assert set(queue.PUBLISHERS) == set(PLATFORMS)


def test_partial_upload_is_recorded_so_it_is_not_repeated(
    tmp_path: Path, fake_youtube: list[dict], monkeypatch: pytest.MonkeyPatch
) -> None:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    a = _post(tmp_path, "a")
    monkeypatch.setattr(queue, "plan", _plan_at(NOW))

    def _partial(**kwargs: object) -> str:
        raise PartialUploadError("vidP", "thumbnail", "thumbnail failed")

    monkeypatch.setattr(youtube, "upload_video", _partial)
    queue.schedule(channel, [a], ledger)
    row = ledger.get(channel.key, "shorts/a", "youtube")
    assert row and row.state == "scheduled" and row.remote_id == "vidP"


def test_plan_avoids_times_already_scheduled_on_the_channel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    a = _post(tmp_path, "a")
    busy = datetime(2030, 1, 1, 1, 30, tzinfo=UTC)  # the first free 07:00 IST slot
    monkeypatch.setattr(youtube, "scheduled_times", lambda channel, exclude=(): [busy])
    items = queue.plan(channel, [a], ledger, now=NOW)
    assert items[0].publish_at == datetime(2030, 1, 1, 13, 30, tzinfo=UTC)


def test_status_refresh_marks_published(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    at = NOW + timedelta(hours=1)
    ledger.record(channel.key, "shorts/a", "youtube", "scheduled", remote_id="v1", publish_at=at)
    ledger.record(channel.key, "shorts/b", "youtube", "scheduled", remote_id="v2", publish_at=at)
    monkeypatch.setattr(
        youtube,
        "get_video_states",
        lambda channel, ids: {"v1": youtube.VideoState("v1", "public", None)},
    )
    rows = {r.post_key: r for r in queue.status(channel, ledger)}
    assert rows["shorts/a"].state == "published"
    assert rows["shorts/b"].error == "not found on the channel"


def test_adopt_records_existing_upload(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    a = _post(tmp_path, "a")
    at = NOW + timedelta(days=1)
    monkeypatch.setattr(
        youtube,
        "get_video_states",
        lambda channel, ids: {"abcdefghijk": youtube.VideoState("abcdefghijk", "private", at, "")},
    )
    row = queue.adopt(channel, ledger, a, "https://youtu.be/abcdefghijk")
    assert row.state == "scheduled" and row.remote_id == "abcdefghijk" and row.publish_at == at


def _plan_at(now: datetime):  # type: ignore[no-untyped-def]
    """queue.plan with a fixed clock, so tests don't depend on today's date."""
    real = queue.plan

    def _plan(channel, folders, ledger, *, start=None, now=now):  # type: ignore[no-untyped-def]
        return real(channel, folders, ledger, start=start, now=now)

    return _plan


# --- review fixes ---------------------------------------------------------------------------


def test_claim_is_exclusive_but_retries_failed(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "db.sqlite")
    assert ledger.claim("c", "p", "youtube", NOW)  # first run takes it
    assert not ledger.claim("c", "p", "youtube", NOW)  # a second run can't
    ledger.record("c", "p", "youtube", "failed", error="quota")
    assert ledger.claim("c", "p", "youtube", NOW)  # a failed one can be taken again
    row = ledger.get("c", "p", "youtube")
    assert row and row.state == "uploading" and row.error is None


def test_schedule_uploads_the_approved_plan_and_skips_posts_another_run_took(
    tmp_path: Path, fake_youtube: list[dict], monkeypatch: pytest.MonkeyPatch
) -> None:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    a, b = _post(tmp_path, "a"), _post(tmp_path, "b")
    approved = _plan_at(NOW)(channel, [a, b], ledger)
    monkeypatch.setattr(queue, "plan", lambda *a, **k: pytest.fail("must not re-plan"))
    ledger.claim(channel.key, "shorts/b", "youtube", NOW)  # another run grabbed b meanwhile

    outcomes = queue.schedule(channel, [a, b], ledger, planned=approved)

    assert [u["publish_at"] for u in fake_youtube] == [approved[0].publish_at]
    assert outcomes[1].item.skip_reason == "taken by another run (uploading)"


def test_status_flags_a_video_unscheduled_in_studio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    ledger.record(channel.key, "shorts/a", "youtube", "scheduled", remote_id="v1", publish_at=NOW)
    monkeypatch.setattr(
        youtube,
        "get_video_states",
        lambda channel, ids: {"v1": youtube.VideoState("v1", "private", None)},
    )
    (row,) = queue.status(channel, ledger)
    assert row.error and "no publish time" in row.error


def test_adopt_refuses_private_unscheduled_and_accepts_urls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    a = _post(tmp_path, "a")
    states = {"abcdefghijk": youtube.VideoState("abcdefghijk", "private", None, "")}
    monkeypatch.setattr(youtube, "get_video_states", lambda channel, ids: states)
    with pytest.raises(queue.QueueError, match="no publish time"):
        queue.adopt(channel, ledger, a, "abcdefghijk")

    states["abcdefghijk"] = youtube.VideoState("abcdefghijk", "public", None, "")
    queue.adopt(channel, ledger, a, "abcdefghijk")
    row = queue.adopt(channel, ledger, a, "https://youtu.be/abcdefghijk")  # same video, as a URL
    assert row.state == "published" and row.remote_id == "abcdefghijk"


def test_platforms_may_be_a_single_name(tmp_path: Path) -> None:
    folder = _post(tmp_path, "one", "platforms: youtube\n")
    assert load_post(folder).platforms == ("youtube",)


def test_schedule_marks_posts_another_run_took(
    tmp_path: Path, fake_youtube: list[dict]
) -> None:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    a = _post(tmp_path, "a")
    approved = _plan_at(NOW)(channel, [a], ledger)
    ledger.claim(channel.key, "shorts/a", "youtube", NOW)
    (outcome,) = queue.schedule(channel, [a], ledger, planned=approved)
    assert outcome.taken_by_other_run and not fake_youtube


# --- reschedule -----------------------------------------------------------------------------


@pytest.fixture
def scheduled_a(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[ChannelConfig, Ledger]:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    _post(tmp_path, "a")
    ledger.record(channel.key, "shorts/a", "youtube", "scheduled", remote_id="v1",
                  publish_at=NOW + timedelta(days=1))
    monkeypatch.setattr(youtube, "scheduled_times", lambda channel, exclude=(): [])
    monkeypatch.setattr(youtube, "reschedule_video", lambda *a, **k: None)
    return channel, ledger


def test_reschedule_refuses_a_time_too_close_to_now(
    scheduled_a: tuple[ChannelConfig, Ledger],
) -> None:
    channel, ledger = scheduled_a
    with pytest.raises(queue.QueueError, match="at least 15 minutes"):
        queue.reschedule(channel, ledger, "shorts/a", NOW + timedelta(minutes=5), now=NOW)


def test_reschedule_refuses_a_time_another_post_has(
    scheduled_a: tuple[ChannelConfig, Ledger],
) -> None:
    channel, ledger = scheduled_a
    busy = NOW + timedelta(days=2)
    ledger.record(channel.key, "shorts/b", "youtube", "scheduled", remote_id="v2", publish_at=busy)
    with pytest.raises(queue.QueueError, match="taken by shorts/b"):
        queue.reschedule(channel, ledger, "shorts/a", busy + timedelta(seconds=30), now=NOW)


def test_reschedule_refuses_a_time_taken_on_the_channel_but_ignores_its_own_video(
    scheduled_a: tuple[ChannelConfig, Ledger], monkeypatch: pytest.MonkeyPatch
) -> None:
    channel, ledger = scheduled_a
    busy = NOW + timedelta(days=3)
    seen: list[tuple[str, ...]] = []

    def _times(channel: ChannelConfig, exclude: tuple[str, ...] = ()) -> list[datetime]:
        seen.append(tuple(exclude))
        return [busy]

    monkeypatch.setattr(youtube, "scheduled_times", _times)
    with pytest.raises(queue.QueueError, match="already scheduled"):
        queue.reschedule(channel, ledger, "shorts/a", busy, now=NOW)
    assert seen == [("v1",)]


def test_reschedule_moves_a_post_to_a_free_time(
    scheduled_a: tuple[ChannelConfig, Ledger],
) -> None:
    channel, ledger = scheduled_a
    when = NOW + timedelta(days=4)
    row = queue.reschedule(channel, ledger, "shorts/a", when, now=NOW)
    assert row.publish_at == when and row.state == "scheduled"


def test_reschedule_works_after_local_video_is_removed(
    scheduled_a: tuple[ChannelConfig, Ledger],
) -> None:
    channel, ledger = scheduled_a
    (queue.folder_for(channel, "shorts/a") / "v.mp4").unlink()
    when = NOW + timedelta(days=4)
    row = queue.reschedule(channel, ledger, "shorts/a", when, now=NOW)
    assert row.publish_at == when and row.state == "scheduled"


def test_status_refresh_preserves_partial_upload_warning_and_skips_noop_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    at = NOW + timedelta(hours=1)
    ledger.record(
        channel.key,
        "shorts/a",
        "youtube",
        "scheduled",
        remote_id="v1",
        publish_at=at,
        error="Video uploaded (v1), but thumbnail failed",
    )
    before = ledger.get(channel.key, "shorts/a", "youtube")
    assert before is not None
    monkeypatch.setattr(
        youtube,
        "get_video_states",
        lambda channel, ids: {"v1": youtube.VideoState("v1", "private", at)},
    )
    (row,) = queue.status(channel, ledger)
    assert row.error == "Video uploaded (v1), but thumbnail failed"
    assert row.updated_at == before.updated_at


def test_status_refresh_clears_resolved_refresh_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    at = NOW + timedelta(hours=1)
    ledger.record(
        channel.key,
        "shorts/a",
        "youtube",
        "scheduled",
        remote_id="v1",
        publish_at=at,
        error="private with no publish time (unscheduled?)",
    )
    monkeypatch.setattr(
        youtube,
        "get_video_states",
        lambda channel, ids: {"v1": youtube.VideoState("v1", "private", at)},
    )
    (row,) = queue.status(channel, ledger)
    assert row.error is None


def test_cancelled_post_does_not_block_a_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    a = _post(tmp_path, "a")
    first_slot = datetime(2030, 1, 1, 1, 30, tzinfo=UTC)  # 07:00 IST on Jan 1
    ledger.record(
        channel.key, "shorts/old", "youtube", "cancelled", remote_id="v0", publish_at=first_slot
    )
    monkeypatch.setattr(youtube, "scheduled_times", lambda channel, exclude=(): [])
    items = queue.plan(channel, [a], ledger, now=NOW)
    assert items[0].publish_at == first_slot


def test_ledger_migrates_v1_to_v2_with_title(tmp_path: Path) -> None:
    import sqlite3

    db_path = tmp_path / "legacy.sqlite"
    db = sqlite3.connect(db_path)
    db.execute(
        """
        CREATE TABLE publications (
            id INTEGER PRIMARY KEY, channel TEXT NOT NULL, post_key TEXT NOT NULL,
            platform TEXT NOT NULL, state TEXT NOT NULL, remote_id TEXT,
            publish_at TEXT, error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            UNIQUE (channel, post_key, platform)
        )
        """
    )
    db.execute(
        "INSERT INTO publications "
        "(channel, post_key, platform, state, remote_id, created_at, updated_at) "
        "VALUES ('c', 'shorts/a', 'youtube', 'scheduled', 'vid1', "
        "'2030-01-01T00:00:00+00:00', '2030-01-01T00:00:00+00:00')"
    )
    db.execute("PRAGMA user_version = 1")
    db.commit()
    db.close()

    ledger = Ledger(db_path)
    row = ledger.get("c", "shorts/a", "youtube")
    assert row and row.title is None and row.remote_id == "vid1"
    assert ledger.update_by_remote_id("c", "youtube", "vid1", title="Nice title")
    updated = ledger.get("c", "shorts/a", "youtube")
    assert updated and updated.title == "Nice title"
    # A record() without title keeps the saved title.
    ledger.record("c", "shorts/a", "youtube", "published", remote_id="vid1")
    kept = ledger.get("c", "shorts/a", "youtube")
    assert kept and kept.title == "Nice title"


def test_status_falls_back_to_local_post_yaml_title(tmp_path: Path) -> None:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    _post(tmp_path, "a")
    ledger.record(channel.key, "shorts/a", "youtube", "scheduled", remote_id="v1", publish_at=NOW)
    (row,) = queue.status(channel, ledger, refresh=False)
    assert row.title == "a title"


def test_status_refresh_saves_remote_title(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    ledger.record(channel.key, "shorts/a", "youtube", "scheduled", remote_id="v1", publish_at=NOW)
    monkeypatch.setattr(
        youtube,
        "get_video_states",
        lambda channel, ids: {
            "v1": youtube.VideoState("v1", "public", None, title="Live YT Title")
        },
    )
    (row,) = queue.status(channel, ledger)
    assert row.title == "Live YT Title" and row.state == "published"


def test_update_post_pushes_metadata_and_updates_ledger_title(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    _post(tmp_path, "a")
    ledger.record(
        channel.key,
        "shorts/a",
        "youtube",
        "scheduled",
        remote_id="v1",
        publish_at=NOW,
        title="Old title",
    )
    calls: list[dict] = []
    monkeypatch.setattr(youtube, "update_video", lambda *a, **kw: calls.append(kw))
    row = queue.update(channel, ledger, "shorts/a")
    assert row.title == "a title"
    assert calls[0]["title"] == "a title"


# --- the same video under another folder -----------------------------------------------------


def test_a_renamed_folder_is_not_uploaded_again_and_adopt_moves_its_row(
    tmp_path: Path, fake_youtube: list[dict], monkeypatch: pytest.MonkeyPatch
) -> None:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    monkeypatch.setattr(queue, "plan", _plan_at(NOW))
    old = _post(tmp_path, "old")
    (outcome,) = queue.schedule(channel, [old], ledger)
    new = old.rename(old.with_name("new"))

    (again,) = queue.schedule(channel, [new], ledger)
    assert len(fake_youtube) == 1
    assert "same video as shorts/old (vid1)" in (again.item.skip_reason or "")

    at = outcome.item.publish_at
    monkeypatch.setattr(
        youtube,
        "get_video_states",
        lambda channel, ids: {"vid1": youtube.VideoState("vid1", "private", at, "")},
    )
    queue.adopt(channel, ledger, new, "vid1")
    assert [(r.post_key, r.remote_id) for r in ledger.list(channel.key)] == [("shorts/new", "vid1")]


def test_two_folders_with_the_same_video_upload_once(
    tmp_path: Path, fake_youtube: list[dict]
) -> None:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    a, b = _post(tmp_path, "a"), _post(tmp_path, "b")
    (b / "v.mp4").write_bytes((a / "v.mp4").read_bytes())
    items = queue.plan(channel, [a, b], ledger, now=NOW)
    assert [i.skip_reason for i in items] == [None, "same video as shorts/a"]


def test_a_ledger_from_an_older_version_is_upgraded(tmp_path: Path) -> None:
    path = tmp_path / "db.sqlite"
    db = sqlite3.connect(path)
    for sql in ledger_module._MIGRATIONS[:2]:
        db.executescript(sql)
    db.execute(
        "INSERT INTO publications (channel, post_key, platform, state, created_at, updated_at) "
        "VALUES ('c', 'p', 'youtube', 'scheduled', ?, ?)",
        (NOW.isoformat(), NOW.isoformat()),
    )
    db.execute("PRAGMA user_version = 2")
    db.commit()
    db.close()
    row = Ledger(path).get("c", "p", "youtube")
    assert row and row.state == "scheduled" and row.video_hash is None

    channel = replace(_channel(tmp_path), key="c", media_dir=tmp_path / "media" / "shorts")
    folder = _post(tmp_path, "p")
    queue.plan(channel, [folder], Ledger(path), now=NOW)  # fills in the hash
    (item,) = queue.plan(channel, [folder.rename(folder.with_name("q"))], Ledger(path), now=NOW)
    assert item.skip_reason == "same video as p"


def test_kids_and_paid_promotion_come_from_post_yaml(
    tmp_path: Path, fake_youtube: list[dict], monkeypatch: pytest.MonkeyPatch
) -> None:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    monkeypatch.setattr(queue, "plan", _plan_at(NOW))
    a = _post(tmp_path, "a", "youtube: {made_for_kids: true}\n")
    queue.schedule(channel, [a], ledger)
    assert fake_youtube[0]["made_for_kids"] is True
    assert fake_youtube[0]["has_paid_promotion"] is False
    with pytest.raises(ManifestError, match="made_for_kids"):
        load_post(_post(tmp_path, "b", "youtube: {made_for_kids: 'yes'}\n"))


def test_new_posts_lists_what_can_be_queued(tmp_path: Path) -> None:
    channel, ledger = _channel(tmp_path), Ledger(tmp_path / "db.sqlite")
    for name in ("part-10", "part-2", "done", "failed"):
        _post(tmp_path, name)
    (_post(tmp_path, "broken") / "v.mp4").unlink()
    ledger.record("my-channel", "shorts/done", "youtube", "scheduled", remote_id="vid")
    ledger.record("my-channel", "shorts/failed", "youtube", "failed")

    found = queue.new_posts(channel, ledger)

    assert [p.post_key.removeprefix("shorts/") for p in found] == [
        "broken", "failed", "part-2", "part-10",
    ]
    assert found[0].problem and "not found" in found[0].problem
    assert found[2].title == "part-2 title" and found[2].problem is None
    assert queue.new_posts(replace(channel, media_dir=None), ledger) == []


def test_a_setup_from_before_the_rename_keeps_its_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("REELMANCH_HOME", raising=False)
    monkeypatch.delenv("CREATOR_OPS_HOME", raising=False)
    assert default_db_path() == tmp_path / ".reelmanch" / "reelmanch.db"  # a new setup

    old = tmp_path / ".creator-ops" / "creator-ops.db"
    Ledger(old).record("c", "shorts/a", "youtube", "scheduled", remote_id="vid1")
    assert Ledger().get("c", "shorts/a", "youtube").remote_id == "vid1"  # type: ignore[union-attr]
    assert not (tmp_path / ".reelmanch").exists()

    monkeypatch.setenv("CREATOR_OPS_HOME", str(old.parent))
    assert default_db_path() == old
    monkeypatch.setenv("REELMANCH_HOME", str(tmp_path / "new"))
    assert default_db_path() == tmp_path / "new" / "reelmanch.db"
