"""The ledger: one row per (channel, post, platform), so nothing is ever uploaded twice.

Stored in SQLite in the user's data dir (REELMANCH_HOME, default ~/.reelmanch), never in
the repo: one file, no server, safe to share between the CLI and the local web server.

A row is written *before* an upload starts (state "uploading") and updated as soon as the
platform answers. If the process dies mid-upload the row stays "uploading", and the queue
refuses to retry it until a human checks the channel - a crash can then never turn into a
duplicate video.
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

# "queued": nothing is on the platform yet; ReelManch sends it when its time comes (worker.py).
# "needs_check": the upload broke off and may or may not have created the video. Like
# "uploading", it is never retried until a human or the platform has said that it isn't there.
# "uploaded": on the platform without a publish time and not visible: a private YouTube video, or
# a Facebook Reel that is still being processed.
STATES = (
    "queued",
    "uploading",
    "needs_check",
    "scheduled",
    "uploaded",
    "published",
    "failed",
    "cancelled",
)

# Each entry upgrades the schema by one version (PRAGMA user_version). Append, never edit.
_MIGRATIONS = (
    """
    CREATE TABLE publications (
        id          INTEGER PRIMARY KEY,
        channel     TEXT NOT NULL,
        post_key    TEXT NOT NULL,
        platform    TEXT NOT NULL,
        state       TEXT NOT NULL,
        remote_id   TEXT,
        publish_at  TEXT,
        error       TEXT,
        created_at  TEXT NOT NULL,
        updated_at  TEXT NOT NULL,
        UNIQUE (channel, post_key, platform)
    );
    """,
    """
    ALTER TABLE publications ADD COLUMN title TEXT;
    """,
    # SHA-256 of the uploaded video file, so a renamed or copied folder is still recognised.
    """
    ALTER TABLE publications ADD COLUMN video_hash TEXT;
    """,
    # upload_id: what a platform calls an upload that isn't published yet. Saved before it is
    # published, so the platform can be asked later what became of it.
    # published_at: when ReelManch itself published it, to tell a late post from one on time.
    """
    ALTER TABLE publications ADD COLUMN upload_id TEXT;
    ALTER TABLE publications ADD COLUMN permalink TEXT;
    ALTER TABLE publications ADD COLUMN published_at TEXT;
    """,
)


def data_dir() -> Path:
    """Where ReelManch keeps its own state: REELMANCH_HOME, else ~/.reelmanch.

    ReelManch used to be called creator-ops. A setup from then keeps using its old folder in
    place: starting with an empty ledger could upload every post a second time.
    """
    chosen = os.environ.get("REELMANCH_HOME") or os.environ.get("CREATOR_OPS_HOME")
    if chosen:
        return Path(chosen)
    current, old = Path.home() / ".reelmanch", Path.home() / ".creator-ops"
    return old if old.exists() and not current.exists() else current


def default_db_path() -> Path:
    current, old = data_dir() / "reelmanch.db", data_dir() / "creator-ops.db"
    return old if old.exists() and not current.exists() else current


@dataclass(frozen=True)
class Publication:
    channel: str
    post_key: str
    platform: str
    state: str
    remote_id: str | None
    publish_at: datetime | None
    error: str | None
    updated_at: datetime
    title: str | None = None
    video_hash: str | None = None
    upload_id: str | None = None
    permalink: str | None = None
    published_at: datetime | None = None


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat() if value else None


def _row(row: sqlite3.Row) -> Publication:
    return Publication(
        channel=row["channel"],
        post_key=row["post_key"],
        platform=row["platform"],
        state=row["state"],
        remote_id=row["remote_id"],
        publish_at=datetime.fromisoformat(row["publish_at"]) if row["publish_at"] else None,
        error=row["error"],
        updated_at=datetime.fromisoformat(row["updated_at"]),
        title=row["title"],
        video_hash=row["video_hash"],
        upload_id=row["upload_id"],
        permalink=row["permalink"],
        published_at=datetime.fromisoformat(row["published_at"]) if row["published_at"] else None,
    )


class Ledger:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            for i, sql in enumerate(_MIGRATIONS[version:], start=version + 1):
                db.executescript(sql)
                db.execute(f"PRAGMA user_version = {i}")

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:  # commits on success, rolls back on error
                yield db
        finally:
            db.close()

    def get(self, channel: str, post_key: str, platform: str) -> Publication | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM publications WHERE channel=? AND post_key=? AND platform=?",
                (channel, post_key, platform),
            ).fetchone()
        return _row(row) if row else None

    def list(self, channel: str) -> list[Publication]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM publications WHERE channel=? "
                "ORDER BY publish_at IS NULL, publish_at, post_key",
                (channel,),
            ).fetchall()
        return [_row(r) for r in rows]

    def record(
        self,
        channel: str,
        post_key: str,
        platform: str,
        state: str,
        *,
        remote_id: str | None = None,
        publish_at: datetime | None = None,
        error: str | None = None,
        title: str | None = None,
        video_hash: str | None = None,
        permalink: str | None = None,
        published_at: datetime | None = None,
    ) -> None:
        """Insert or overwrite the row for (channel, post_key, platform).

        A title, video_hash, permalink or published_at left out keeps the recorded one.
        """
        if state not in STATES:
            raise ValueError(f"Unknown publication state {state!r}.")
        now = _now()
        with self._connect() as db:
            db.execute(
                """
                INSERT INTO publications
                    (channel, post_key, platform, state, remote_id, publish_at, error,
                     title, video_hash, permalink, published_at, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (channel, post_key, platform) DO UPDATE SET
                    state=excluded.state, remote_id=excluded.remote_id,
                    publish_at=excluded.publish_at, error=excluded.error,
                    title=COALESCE(excluded.title, publications.title),
                    video_hash=COALESCE(excluded.video_hash, publications.video_hash),
                    permalink=COALESCE(excluded.permalink, publications.permalink),
                    published_at=COALESCE(excluded.published_at, publications.published_at),
                    updated_at=excluded.updated_at
                """,
                (
                    channel,
                    post_key,
                    platform,
                    state,
                    remote_id,
                    _iso(publish_at),
                    error,
                    title,
                    video_hash,
                    permalink,
                    _iso(published_at),
                    now,
                    now,
                ),
            )

    def claim(
        self,
        channel: str,
        post_key: str,
        platform: str,
        publish_at: datetime | None,
        video_hash: str | None = None,
        *,
        title: str | None = None,
        state: str = "uploading",
        from_states: Sequence[str] = ("failed",),
    ) -> bool:
        """Atomically mark (channel, post, platform) `state`, unless it is already held.

        Returns False if another run has it (any state but `from_states`), so two runs at the
        same time can never both upload the same post. An upload that was already prepared for a
        "queued" post stays with it.
        """
        now = _now()
        with self._connect() as db:
            cur = db.execute(
                """
                INSERT INTO publications
                    (channel, post_key, platform, state, publish_at, video_hash, title,
                     created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (channel, post_key, platform) DO UPDATE SET
                    upload_id=CASE WHEN publications.state='queued' THEN upload_id END,
                    state=excluded.state, remote_id=NULL, publish_at=excluded.publish_at,
                    error=NULL, video_hash=excluded.video_hash,
                    title=COALESCE(excluded.title, publications.title),
                    updated_at=excluded.updated_at
                WHERE publications.state IN (SELECT value FROM json_each(?))
                """,
                (
                    channel,
                    post_key,
                    platform,
                    state,
                    _iso(publish_at),
                    video_hash,
                    title,
                    now,
                    now,
                    json.dumps(list(from_states)),
                ),
            )
        return cur.rowcount > 0

    def set_upload_id(
        self, channel: str, post_key: str, platform: str, upload_id: str | None
    ) -> None:
        with self._connect() as db:
            db.execute(
                "UPDATE publications SET upload_id=?, updated_at=? "
                "WHERE channel=? AND post_key=? AND platform=?",
                (upload_id, _now(), channel, post_key, platform),
            )

    def update_by_remote_id(
        self,
        channel: str,
        platform: str,
        remote_id: str,
        *,
        title: str | None = None,
        publish_at: datetime | None = None,
    ) -> bool:
        """Update title/publish_at on an existing row matching remote_id, if recorded."""
        sets: list[str] = []
        params: list[object] = []
        if title is not None:
            sets.append("title=?")
            params.append(title)
        if publish_at is not None:
            sets.append("publish_at=?")
            params.append(_iso(publish_at))
        if not sets:
            return False
        sets.append("updated_at=?")
        params.extend((_now(), channel, platform, remote_id))
        with self._connect() as db:
            cur = db.execute(
                f"UPDATE publications SET {', '.join(sets)} "
                "WHERE channel=? AND platform=? AND remote_id=?",
                params,
            )
        return cur.rowcount > 0

    def set_video_hash(self, post: Publication, video_hash: str) -> None:
        """Add the hash to a row recorded before the ledger kept one."""
        with self._connect() as db:
            db.execute(
                "UPDATE publications SET video_hash=? "
                "WHERE channel=? AND post_key=? AND platform=? AND video_hash IS NULL",
                (video_hash, post.channel, post.post_key, post.platform),
            )

    def move(self, channel: str, old_key: str, new_key: str, platform: str) -> None:
        """Give a post's row a new key (its folder was renamed), replacing any row there."""
        with self._connect() as db:
            db.execute(
                "DELETE FROM publications WHERE channel=? AND post_key=? AND platform=?",
                (channel, new_key, platform),
            )
            db.execute(
                "UPDATE publications SET post_key=?, updated_at=? "
                "WHERE channel=? AND post_key=? AND platform=?",
                (new_key, _now(), channel, old_key, platform),
            )

    def forget(self, channel: str, post_key: str, platform: str) -> bool:
        """Drop a row (e.g. a stuck "uploading" one after a human checked the channel)."""
        with self._connect() as db:
            cur = db.execute(
                "DELETE FROM publications WHERE channel=? AND post_key=? AND platform=?",
                (channel, post_key, platform),
            )
        return cur.rowcount > 0
