import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import httplib2
import pytest
from api.main import app
from click.testing import CliRunner
from fastapi.testclient import TestClient
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import HttpMockSequence

import reelmanch.cli as cli_module
from reelmanch.config import ChannelConfig, CredentialProfile
from reelmanch.posts import queue
from reelmanch.posts.ledger import Ledger
from reelmanch.youtube import bulk, captions
from reelmanch.youtube import upload as upload_module
from reelmanch.youtube.bulk import BulkEdit, Change, VideoText, apply_edit, problem_with
from reelmanch.youtube.comments import VideoRef
from reelmanch.youtube.errors import YouTubeAPIError

TEXT = VideoText("Old brand tour", "See Old brand.", ("travel",), "24")


class FakeYouTube:
    """videos().list/update over a dict of videos, recording what was sent."""

    def __init__(self, count: int) -> None:
        self.items = {
            f"v{i}": {
                "id": f"v{i}",
                "snippet": {
                    "title": f"Old title {i}",
                    "description": "About it",
                    "tags": ["travel"],
                    "categoryId": "24",
                    "defaultLanguage": "hi",
                },
                "status": {"privacyStatus": "public"},
            }
            for i in range(count)
        }
        self.sent: list[tuple[str, dict]] = []
        self.list_calls = 0
        self.quota_left = 1000

    def videos(self) -> "FakeYouTube":
        return self

    def list(self, part: str, id: str) -> SimpleNamespace:  # noqa: A002
        ids = id.split(",")
        assert len(ids) <= 50
        self.list_calls += 1
        found = [json.loads(json.dumps(self.items[v])) for v in ids if v in self.items]
        return SimpleNamespace(execute=lambda: {"items": found})

    def update(self, part: str, body: dict) -> SimpleNamespace:
        def execute() -> dict:
            if self.quota_left == 0:
                error = {"error": {"message": "Quota", "errors": [{"reason": "quotaExceeded"}]}}
                raise HttpError(httplib2.Response({"status": 403}), json.dumps(error).encode())
            self.quota_left -= 1
            self.sent.append((part, body))
            self.items[body["id"]].update({k: v for k, v in body.items() if k != "id"})
            return {}

        return SimpleNamespace(execute=execute)


@pytest.fixture
def channel(tmp_path: Path) -> ChannelConfig:
    profile = CredentialProfile("primary", tmp_path / "client.json", tmp_path / "token.json")
    return ChannelConfig(key="my-channel", display_name="Mine", credentials=(profile,))


@pytest.fixture
def youtube(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, channel: ChannelConfig
) -> FakeYouTube:
    import api.main as api_main

    fake = FakeYouTube(3)
    monkeypatch.setenv("REELMANCH_HOME", str(tmp_path))
    monkeypatch.setattr(upload_module, "_with_fallback", lambda ch, call: call(fake))
    monkeypatch.setattr(bulk, "with_fallback", lambda ch, call: call(fake))
    monkeypatch.setattr(
        bulk, "list_channel_videos", lambda ch: [VideoRef(v, "") for v in fake.items]
    )
    monkeypatch.setattr(cli_module, "get_channel", lambda key: channel)
    monkeypatch.setattr(api_main, "get_channel", lambda key: channel)
    return fake


def test_apply_edit_changes_only_what_was_asked() -> None:
    assert apply_edit(TEXT, BulkEdit()) == TEXT
    edit = BulkEdit(
        find="Old brand",
        replace="New brand",
        add_to_description="Follow us",
        add_tags=("Travel", "bags"),
        category_id="19",
    )
    after = apply_edit(TEXT, edit)
    assert after == VideoText(
        "New brand tour", "See New brand.\n\nFollow us", ("travel", "bags"), "19"
    )
    assert apply_edit(after, edit) == after  # doing it twice adds nothing more


def test_apply_edit_on_an_empty_description() -> None:
    text = VideoText("A", "", (), "24")
    assert apply_edit(text, BulkEdit(add_to_description="Hi\n")).description == "Hi"


def test_problem_with_reports_youtube_limits() -> None:
    assert problem_with(TEXT) is None
    assert "101 characters" in (problem_with(VideoText("x" * 101, "", (), "24")) or "")


def test_list_videos_reads_50_at_a_time_in_channel_order(youtube, channel) -> None:
    youtube.items = FakeYouTube(120).items
    videos = bulk.list_videos(channel)
    assert [v.id for v in videos] == [f"v{i}" for i in range(120)]
    assert youtube.list_calls == 3
    with pytest.raises(YouTubeAPIError, match="nope"):
        bulk.list_videos(channel, ["v1", "nope"])


def test_save_sends_changed_fields_and_keeps_the_rest(youtube, channel) -> None:
    before = bulk.text_of(bulk.list_videos(channel, ["v1"])[0])
    after = apply_edit(before, BulkEdit(find="Old", replace="New"))
    youtube.items["v1"]["snippet"]["description"] = "Changed in Studio"  # not part of this change
    bulk.save_change(channel, Change("v1", before, after))
    assert youtube.sent == [
        (
            "snippet",
            {
                "id": "v1",
                "snippet": {
                    "title": "New title 1",
                    "description": "Changed in Studio",
                    "tags": ["travel"],
                    "categoryId": "24",
                    "defaultLanguage": "hi",
                },
            },
        )
    ]


def test_save_refuses_to_overwrite_a_newer_title(youtube, channel) -> None:
    before = bulk.text_of(bulk.list_videos(channel, ["v1"])[0])
    youtube.items["v1"]["snippet"]["title"] = "Changed in Studio"
    after = apply_edit(before, BulkEdit(find="Old", replace="New"))
    with pytest.raises(YouTubeAPIError, match="changed on YouTube"):
        bulk.save_change(channel, Change("v1", before, after))
    assert youtube.sent == []


def test_cli_lists_videos_with_their_visibility(youtube) -> None:
    youtube.items["v1"]["status"] = {
        "privacyStatus": "private", "publishAt": "2099-01-01T00:00:00Z"
    }
    lines = CliRunner().invoke(cli_module.main, ["videos", "list", "my-channel"]).output
    assert "v0  public  Old title 0" in lines and "v1  private until " in lines
    one = CliRunner().invoke(cli_module.main, ["videos", "list", "my-channel", "v2"]).output
    assert one == "v2  public  Old title 2\n"
    assert youtube.sent == []


def test_cli_bulk_edit_asks_first(youtube) -> None:
    args = ["videos", "bulk-edit", "my-channel", "--all", "--find", "Old", "--replace", "New"]
    dry = CliRunner().invoke(cli_module.main, [*args, "--dry-run"])
    assert dry.exit_code == 0 and "new: New title 0" in dry.output
    declined = CliRunner().invoke(cli_module.main, args, input="n\n")
    assert declined.exit_code == 1
    assert youtube.sent == []

    done = CliRunner().invoke(cli_module.main, args, input="y\n")
    assert done.exit_code == 0, done.output
    assert [body["snippet"]["title"] for _, body in youtube.sent] == [
        f"New title {i}" for i in range(3)
    ]


def test_cli_bulk_edit_changes_nothing_if_one_text_is_too_long(youtube) -> None:
    result = CliRunner().invoke(
        cli_module.main,
        ["videos", "bulk-edit", "my-channel", "--all", "--find", "1", "--replace", "x" * 100,
         "--yes"],
    )
    assert result.exit_code == 1 and "v1: Title is" in result.output
    assert youtube.sent == []


def test_cli_bulk_edit_stops_when_quota_runs_out(youtube) -> None:
    youtube.quota_left = 1
    result = CliRunner().invoke(
        cli_module.main, ["videos", "bulk-edit", "my-channel", "--all", "--add-tags", "x", "--yes"]
    )
    assert result.exit_code == 1 and "Changed 1 of 3 videos" in result.output
    assert result.output.count("Not changed") == 1


def test_api_lists_previews_and_saves(youtube) -> None:
    client = TestClient(app, base_url="http://127.0.0.1")
    videos = client.get("/api/videos/my-channel/all").json()
    assert [v["title"] for v in videos] == ["Old title 0", "Old title 1", "Old title 2"]

    fields = ("title", "description", "tags", "category_id")
    old = {f: videos[0][f] for f in fields}
    preview = client.post(
        "/api/videos/preview", json={"videos": [old], "edit": {"add_tags": ["bags"]}}
    ).json()
    assert preview == [{**old, "tags": ["travel", "bags"], "problem": None}]
    assert youtube.sent == []

    body = {"channel_key": "my-channel", "video_id": "v0", "tags": ["bags"], "expected": old}
    assert client.post("/api/videos/update", json=body).json()["tags"] == ["bags"]
    stale = client.post("/api/videos/update", json=body)
    assert stale.status_code == 400 and "changed on YouTube" in stale.json()["detail"]

    youtube.quota_left = 0
    spent = {"channel_key": "my-channel", "video_id": "v1", "title": "New"}
    assert client.post("/api/videos/update", json=spent).status_code == 429


def test_schedule_uses_free_times_and_the_same_rules_as_the_queue(youtube, monkeypatch) -> None:
    now = datetime(2098, 12, 31, 12, 0, tzinfo=UTC)
    slotted = ChannelConfig(
        key="my-channel", display_name="Mine", credentials=(), timezone="UTC",
        slots=("07:00", "19:00"),
    )
    ledger = Ledger()
    ledger.record("my-channel", "a", "youtube", "scheduled", remote_id="q1",
                  publish_at=datetime(2098, 12, 31, 19, 0, tzinfo=UTC))
    on_channel = {"v0": datetime(2099, 1, 1, 7, 0, tzinfo=UTC)}
    monkeypatch.setattr(
        queue.PUBLISHERS["youtube"], "scheduled_times",
        lambda ch, exclude=(): [t for v, t in on_channel.items() if v not in exclude],
    )
    evening = datetime(2099, 1, 1, 19, 0, tzinfo=UTC)
    assert queue.free_times(slotted, ledger, ["v1"], now=now) == [evening]
    # its own old time is free again, and a time given to another draft is not
    assert queue.free_times(slotted, ledger, ["v0"], now=now) == [on_channel["v0"]]
    assert queue.free_times(slotted, ledger, ["v1"], now=now, also_taken=[evening]) == [
        datetime(2099, 1, 2, 7, 0, tzinfo=UTC)
    ]
    problems = queue.time_problems(
        slotted, ledger,
        {"v1": now, "v2": on_channel["v0"], "v3": evening, "v4": evening},
        now=now,
    )
    assert set(problems) == {"v1", "v2", "v4"}
    assert "15 minutes" in problems["v1"] and "already" in problems["v4"]


def test_schedule_sends_time_and_label_only_for_private_videos(
    youtube, monkeypatch, channel
) -> None:
    import api.main as api_main

    slotted = replace(channel, timezone="UTC", slots=("07:00",))
    monkeypatch.setattr(cli_module, "get_channel", lambda key: slotted)
    monkeypatch.setattr(api_main, "get_channel", lambda key: slotted)
    monkeypatch.setattr(queue.PUBLISHERS["youtube"], "scheduled_times", lambda ch, exclude=(): [])
    youtube.items["v1"]["status"] = {"privacyStatus": "private", "embeddable": True}
    args = ["videos", "schedule", "my-channel", "v1", "--synthetic-media"]

    refused = CliRunner().invoke(cli_module.main, [*args, "v0", "--yes"])
    assert refused.exit_code == 1 and "Not private: v0" in refused.output
    assert CliRunner().invoke(cli_module.main, [*args, "--dry-run"]).exit_code == 0
    assert youtube.sent == []

    done = CliRunner().invoke(cli_module.main, [*args, "--yes"])
    assert done.exit_code == 0, done.output
    [(part, body)] = youtube.sent
    assert part == "status"
    assert body["status"].pop("publishAt").endswith("T07:00:00Z")
    assert body["status"] == {
        "privacyStatus": "private", "embeddable": True, "containsSyntheticMedia": True
    }

    client = TestClient(app, base_url="http://127.0.0.1")
    [free] = client.post("/api/videos/my-channel/free-times", json={"video_ids": ["v1"]}).json()
    checked = client.post("/api/videos/my-channel/check-times", json={"times": {"v1": free}})
    assert checked.json() == {}


def track(track_id: str, language: str, kind: str = "standard", status: str = "serving") -> dict:
    return {"id": track_id, "snippet": {"language": language, "trackKind": kind, "status": status}}


@pytest.mark.parametrize(
    ("tracks", "language", "wanted"),
    [
        ([track("en", "en"), track("auto", "hi", "ASR")], None, "auto"),
        ([track("en", "en"), track("auto", "hi", "ASR"), track("hi", "hi")], None, "hi"),
        ([track("en", "en-GB"), track("auto", "hi", "asr")], "en", "en"),
        ([track("busy", "en", status="syncing")], None, None),
        ([], None, None),
    ],
)
def test_captions_in_the_spoken_language_are_preferred(tracks, language, wanted) -> None:
    assert captions._best_track(tracks, language) == wanted


def test_captions_are_downloaded_once(channel, monkeypatch) -> None:
    srt = b"1\n00:00:00,000 --> 00:00:02,000\nHello\n"
    listed = json.dumps({"items": [track("t1", "en")]}).encode()
    ok = {"status": "200"}
    http = HttpMockSequence([(ok, listed), (ok, srt)])
    service = build("youtube", "v3", http=http, static_discovery=True)
    monkeypatch.setattr(captions, "with_fallback", lambda ch, call: call(service))
    monkeypatch.setattr(captions, "_read", {})
    assert "Hello" in captions.read_captions(channel, "v1")
    assert "Hello" in captions.read_captions(channel, "v1")  # a third request would fail


def test_api_suggestion_says_when_a_video_has_too_little(youtube, monkeypatch) -> None:
    import api.main as api_main

    monkeypatch.setattr(api_main, "read_captions", lambda *a: "")
    client = TestClient(app, base_url="http://127.0.0.1")
    body = {"video_id": "v0", "title": "VID_1", "description": "", "tags": []}
    refused = client.post("/api/videos/my-channel/suggest", json=body)
    assert refused.status_code == 422 and "notes" in refused.json()["detail"]
    assert youtube.sent == []
