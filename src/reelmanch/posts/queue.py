"""Schedule batches of posts into a channel's daily slots, and track them in the ledger.

    new_posts()   the post folders under the channel's video folder that aren't queued yet
    plan()        what `schedule` would do: which posts get which slot, which are skipped
    schedule()    the same, then uploads each one scheduled for its slot, recording as it goes
    send()        one post on its own, now or at a set time (the Upload screen)
    send_all()    the same for a post on each of several channels
    retry()       a post that failed, or that is too late to go out by itself
    run_due()     what waits here and is due now; posts/worker.py calls it
    status()      the ledger, refreshed from the platforms
    check()       ask the platform what became of an upload that was never confirmed
    reschedule()  move one post that isn't public yet to another time
    free_times()  the next free times for videos that are already uploaded
    adopt()       record a post that was uploaded before the queue existed

Platforms are reached only through PUBLISHERS, so adding one doesn't change the flow. All
platforms of a post share one time. Most take the file right away and publish it themselves at
that time; a post a platform can't take yet stays "queued" here until it can. One that copies its
video from another platform (`Publisher.copies`) always goes after that one.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from reelmanch.config import ChannelConfig
from reelmanch.meta import facebook, instagram, threads
from reelmanch.posts import uploads
from reelmanch.posts.ledger import Ledger, Publication
from reelmanch.posts.manifest import ManifestError, Post, load_post
from reelmanch.posts.slots import MIN_LEAD, next_free_slots
from reelmanch.publisher import (
    PLATFORM_NAMES,
    OutcomeUnknownError,
    PartialPublishError,
    PlatformError,
    Publisher,
    RemoteState,
    Sent,
    TryLaterError,
    Upload,
)
from reelmanch.youtube import publisher as youtube

PUBLISHERS: dict[str, Publisher] = {
    "youtube": youtube,
    "facebook": facebook,
    "instagram": instagram,
    "threads": threads,
}

# A row in one of these states means the post is (or may be) on the platform: never upload it
# again. "failed" rows are retried; nothing was created on the platform for them.
_HOLD = (
    "queued",
    "uploading",
    "needs_check",
    "scheduled",
    "uploaded",
    "published",
    "cancelled",
)
# Cancelled posts block automatic re-upload, but must not hold a future publish slot.
_OCCUPIES_SLOT = ("queued", "uploading", "needs_check", "scheduled", "published")

# A queued post that is later than this waits for the user, so that a week of missed posts never
# goes out all at once.
MAX_LATE = timedelta(days=1)
# How long to leave a queued post alone after a temporary problem.
_RETRY_AFTER = timedelta(minutes=5)
# An "uploading" row this old belongs to a run that was cut off.
_CUT_OFF_AFTER = timedelta(hours=2)
# How long after an unconfirmed answer "not posted" can be believed.
_SETTLED_AFTER = timedelta(minutes=10)

# Errors set by _refresh() itself (cleared automatically once the platform looks healthy).
# Other errors (e.g. a PartialPublishError warning that a thumbnail failed) are kept across
# refreshes so they aren't silently wiped before a human sees them.
_ERR_NOT_FOUND = "not found on the channel"
_ERR_UNSCHEDULED = "private with no publish time (unscheduled?)"
_REFRESH_ERRORS = (_ERR_NOT_FOUND, _ERR_UNSCHEDULED)

# Added to the error of a "needs_check" row.
CHECK_HINT = "If it is there, `post adopt` the video; if not, `post forget` the post."

# Shown next to an "uploading" row: fine while a run is going, stuck if no run is.
UPLOADING_HINT = (
    "uploading - if no `post schedule` is running, check the channel, then `post adopt` "
    "the video or `post forget` the post"
)


class QueueError(RuntimeError):
    """Something about the request or the ledger stops the queue from acting."""


class RepeatError(QueueError):
    """The platform already has this video. Sending it again is the user's call."""


@dataclass(frozen=True)
class NewPost:
    post_key: str
    title: str | None
    problem: str | None  # what is wrong with its post.yaml; it can't be queued until fixed


@dataclass(frozen=True)
class PlanItem:
    post_key: str
    platform: str
    title: str
    publish_at: datetime | None  # the slot it gets; None when skipped
    skip_reason: str | None = None
    video_hash: str | None = None
    refused: bool = False  # skipped because the platform wouldn't take it


@dataclass(frozen=True)
class Outcome:
    item: PlanItem
    remote_id: str | None
    error: str | None
    queued: bool = False  # it waits here until the platform can take it
    permalink: str | None = None
    taken_by_other_run: bool = False  # skipped because another run claimed it after the plan


def post_key(channel: ChannelConfig, folder: Path) -> str:
    """A stable name for a post: its folder relative to the channel's media_dir, else absolute."""
    if key := uploads.key_of(folder):
        return key
    folder = folder.resolve()
    if channel.media_dir:
        try:
            return folder.relative_to(channel.media_dir.resolve()).as_posix()
        except ValueError:
            pass
    return folder.as_posix()


def folder_for(channel: ChannelConfig, key: str) -> Path:
    if upload := uploads.folder_of(key):
        return upload
    path = Path(key)
    return path if path.is_absolute() or not channel.media_dir else channel.media_dir / path


def _video_hash(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _copies_last(platforms: Iterable[str]) -> list[str]:
    return sorted(platforms, key=lambda p: PUBLISHERS[p].copies is not None)


def _original(ledger: Ledger, channel_key: str, key: str, platform: str) -> Publication | None:
    """The post that `platform` copies its video from. None if it isn't in the ledger."""
    copies = PUBLISHERS[platform].copies
    return ledger.get(channel_key, key, copies) if copies else None


def waits_for_original(ledger: Ledger, row: Publication) -> bool:
    """Whether the post that this one copies its video from isn't out yet. That includes one that
    failed: it may be sent again, and then this one follows by itself."""
    original = _original(ledger, row.channel, row.post_key, row.platform)
    return original is not None and original.state not in ("published", "cancelled")


def _will_be_there(row: Publication | None) -> bool:
    return row is not None and row.state in _HOLD and row.state != "cancelled"


def _no_original(platform: str) -> str:
    copied = PLATFORM_NAMES[PUBLISHERS[platform].copies or ""]
    return f"{PLATFORM_NAMES[platform]} gets this video from {copied}, and it isn't there."


def _load_all(folders: Sequence[Path]) -> list[Post]:
    posts, problems = [], []
    for folder in folders:
        try:
            posts.append(load_post(folder))
        except ManifestError as exc:
            problems.append(str(exc))
    if problems:
        raise ManifestError("\n".join(problems))
    return posts


def new_posts(channel: ChannelConfig, ledger: Ledger) -> list[NewPost]:
    """The folders with a post.yaml, up to three levels under media_dir, that can be queued."""
    if not channel.media_dir:
        return []
    found = []
    for pattern in ("*/post.yaml", "*/*/post.yaml", "*/*/*/post.yaml"):
        for path in channel.media_dir.glob(pattern):
            key = post_key(channel, path.parent)
            rows = {r.platform: r.state for r in ledger.list(channel.key) if r.post_key == key}
            try:
                post = load_post(path.parent)
            except ManifestError as exc:
                if not rows:
                    found.append(NewPost(key, None, exc.reasons))
                continue
            if any(rows.get(p) not in _HOLD for p in post.platforms):
                found.append(NewPost(key, post.title, None))
    # part-2 before part-10
    return sorted(found, key=lambda p: [t.zfill(9) for t in re.split(r"(\d+)", p.post_key)])


def plan(
    channel: ChannelConfig,
    folders: Sequence[Path],
    ledger: Ledger,
    *,
    start: datetime | None = None,
    now: datetime | None = None,
) -> list[PlanItem]:
    """Assign the next free slots to the posts in `folders`, in the order given.

    A post is skipped if the ledger already has it, or already has the same video file under
    another folder (e.g. the folder was renamed), or if the platform wouldn't take it. All
    platforms of a post get one time: that of a platform still waiting for it, else the next free
    one.
    """
    posts = _load_all(folders)
    keys = [post_key(channel, p.folder) for p in posts]
    if len(set(keys)) != len(keys):
        raise QueueError("The same folder is listed twice.")

    held = [r for r in ledger.list(channel.key) if r.state in _HOLD]
    # (platform, video hash) -> why that video must not be uploaded again
    seen = {
        (r.platform, r.video_hash): f"same video as {r.post_key}"
        + (f" ({r.remote_id}); renamed? `post adopt` it" if r.remote_id else "")
        for r in held
        if r.video_hash
    }

    pending: list[tuple[str, Post, str, str]] = []
    items: dict[tuple[str, str], PlanItem] = {}
    for key, post in zip(keys, posts, strict=True):
        for platform in _copies_last(post.platforms):
            row = ledger.get(channel.key, key, platform)
            if row and row.state in _HOLD:
                if not row.video_hash:
                    ledger.set_video_hash(row, _video_hash(post.file_for(platform)))
                items[key, platform] = PlanItem(
                    key,
                    platform,
                    post.title,
                    row.publish_at,
                    skip_reason=f"already {row.state}"
                    + (f" ({row.remote_id})" if row.remote_id else ""),
                )
                continue
            if platform not in channel.platforms:
                items[key, platform] = PlanItem(
                    key, platform, post.title, None, refused=True,
                    skip_reason=f"{PLATFORM_NAMES[platform]} isn't connected. See Admin.",
                )
                continue
            original = items.get((key, PUBLISHERS[platform].copies or ""))
            held_original = _original(ledger, channel.key, key, platform)
            if original and original.skip_reason and not _will_be_there(held_original):
                items[key, platform] = PlanItem(
                    key, platform, post.title, None, refused=True,
                    skip_reason=_no_original(platform),
                )
                continue
            video_hash = _video_hash(post.file_for(platform))
            if reason := seen.get((platform, video_hash)):
                items[key, platform] = PlanItem(
                    key, platform, post.title, None, skip_reason=reason
                )
                continue
            if problems := PUBLISHERS[platform].problems(channel, post):
                items[key, platform] = PlanItem(
                    key, platform, post.title, None, refused=True, skip_reason=" ".join(problems)
                )
                continue
            seen[platform, video_hash] = f"same video as {key}"
            pending.append((key, post, platform, video_hash))

    if pending:
        earliest = (now or datetime.now(UTC)) + MIN_LEAD
        # A post that still waits for its time on one platform goes out on the others with it.
        times = {
            r.post_key: r.publish_at
            for r in held
            if r.publish_at and r.publish_at >= earliest and r.state in ("queued", "scheduled")
        }
        without = list(dict.fromkeys(key for key, *_ in pending if key not in times))
        taken = [r.publish_at for r in held if r.publish_at and r.state in _OCCUPIES_SLOT]
        for platform in {p for _, _, p, _ in pending}:
            taken += PUBLISHERS[platform].scheduled_times(channel)
        if without:
            free = next_free_slots(
                channel.slots, channel.timezone, taken, len(without), now=now, start=start
            )
            times |= dict(zip(without, free, strict=True))
        for key, post, platform, video_hash in pending:
            items[key, platform] = PlanItem(
                key, platform, post.title, times[key], video_hash=video_hash
            )

    return [items[k, p] for k, post in zip(keys, posts, strict=True) for p in post.platforms]


def check_plan(items: Sequence[PlanItem], approved: dict[tuple[str, str], datetime]) -> None:
    """Refuse a plan that isn't the one a human approved: {(post_key, platform): publish_at}."""
    now = {(i.post_key, i.platform): i.publish_at for i in items if not i.skip_reason}
    if now != approved:
        raise QueueError("The plan changed in the meantime. Look at the new one and confirm again.")


def schedule(
    channel: ChannelConfig,
    folders: Sequence[Path],
    ledger: Ledger,
    *,
    start: datetime | None = None,
    planned: Sequence[PlanItem] | None = None,
) -> list[Outcome]:
    """Upload every planned post scheduled for its slot, or queue it if it is too early for that.

    A failure stops the rest of that platform's posts, but not the other platforms.

    Pass `planned` (from plan()) to upload exactly the plan a human approved; without it a
    fresh plan is made.
    """
    if planned is None:
        planned = plan(channel, folders, ledger, start=start)
    posts = {post_key(channel, p.folder): p for p in _load_all(folders)}
    outcomes: list[Outcome] = []
    stopped: set[str] = set()
    for item in planned:
        if item.skip_reason or item.publish_at is None:
            outcomes.append(Outcome(item, None, None))
            continue
        if item.platform in stopped:
            continue
        outcome = _start(channel, ledger, posts[item.post_key], item)
        outcomes.append(outcome)
        if outcome.error and not outcome.remote_id:
            stopped.add(item.platform)
    return outcomes


def _start(
    channel: ChannelConfig,
    ledger: Ledger,
    post: Post,
    item: PlanItem,
    from_states: Sequence[str] = ("failed",),
) -> Outcome:
    """Take the post for this run, then send it, or queue it if it is too early for that."""
    at = item.publish_at
    opens = PUBLISHERS[item.platform].hand_over_from(at) if at else None
    early = opens is not None and opens > datetime.now(UTC)
    # Atomic: if another run took this post since the plan was made, leave it to that run.
    if not ledger.claim(
        channel.key,
        item.post_key,
        item.platform,
        at,
        item.video_hash,
        title=post.title,
        state="queued" if early else "uploading",
        from_states=from_states,
    ):
        held = ledger.get(channel.key, item.post_key, item.platform)
        reason = f"taken by another run ({held.state})" if held else "taken by another run"
        skipped = replace(item, skip_reason=reason)
        return Outcome(skipped, None, None, taken_by_other_run=True)
    return Outcome(item, None, None, queued=True) if early else _send(channel, ledger, post, item)


def _send(
    channel: ChannelConfig, ledger: Ledger, post: Post, item: PlanItem, *, unattended: bool = False
) -> Outcome:
    """Send a post this run has claimed, and record what came of it.

    `unattended`: nobody is there to press "Try again", so a temporary problem puts the post back
    in the queue.
    """
    key, platform, at = item.post_key, item.platform, item.publish_at
    publisher = PUBLISHERS[platform]
    row = ledger.get(channel.key, key, platform)
    original = _original(ledger, channel.key, key, platform)
    upload = Upload(
        row.upload_id if row else None,
        lambda upload_id: ledger.set_upload_id(channel.key, key, platform, upload_id),
        copy_of=original.remote_id if original and original.state == "published" else None,
    )

    def record(state: str, sent: Sent | None = None, error: str | None = None) -> None:
        ledger.record(
            channel.key,
            key,
            platform,
            state,
            remote_id=sent.remote_id if sent else None,
            publish_at=at or datetime.now(UTC),
            error=error,
            title=post.title,
            permalink=sent.permalink if sent else None,
            published_at=datetime.now(UTC) if state == "published" else None,
        )

    try:
        if publisher.copies and not (upload.id or upload.copy_of):
            raise PlatformError(_no_original(platform))
        if at and not publisher.schedules:
            if upload.id is None:
                publisher.prepare(channel, post, upload)
            if at > datetime.now(UTC):
                record("queued")
                return Outcome(item, None, None, queued=True)
        sent = publisher.publish(channel, post, at, upload)
        error = None
    except PartialPublishError as exc:
        # The post exists; record it so it is never uploaded again.
        sent, error = exc.sent, str(exc)
    except (PlatformError, OSError, ValueError) as exc:
        if isinstance(exc, OutcomeUnknownError):
            error = f"{exc} {CHECK_HINT}"
            record("needs_check", error=error)
        elif isinstance(exc, TryLaterError) and unattended:
            error = str(exc)
            record("queued", error=error)
        else:
            error = str(exc)
            record("failed", error=error)
        return Outcome(item, None, error)
    record(sent.state, sent, error)
    return Outcome(item, sent.remote_id, error, permalink=sent.permalink)


def send(
    channel: ChannelConfig,
    ledger: Ledger,
    folder: Path,
    at: datetime | None,
    *,
    again: bool = False,
) -> list[Outcome]:
    """Send one post to all its platforms, now or to go live at `at`. See send_all()."""
    return send_all([(channel, folder)], ledger, at, again=again)[0]


def send_all(
    targets: Sequence[tuple[ChannelConfig, Path]],
    ledger: Ledger,
    at: datetime | None,
    *,
    again: bool = False,
) -> list[list[Outcome]]:
    """Send one post on each channel in `targets` to all its platforms, now or to go live at `at`.

    Refuses them as a whole, before anything is sent, if one platform wouldn't take it or, unless
    `again`, already has this video. After that, a failure on one channel doesn't stop the others.
    """
    _check_accounts(targets)
    several = len(targets) > 1
    ready, refused, repeated = [], [], []
    for channel, folder in targets:
        prefix = f"{channel.display_name}: " if several else ""
        try:
            ready.append(_ready(channel, ledger, folder, at, again=again))
        except RepeatError as exc:
            repeated.append(f"{prefix}{exc}")
        except (QueueError, PlatformError) as exc:
            refused.append(f"{prefix}{exc}")
    if refused:
        raise QueueError("\n".join(refused))
    if repeated:
        raise RepeatError("\n".join(repeated))
    results = []
    for (channel, _), (post, items) in zip(targets, ready, strict=True):
        results.append([_start(channel, ledger, post, item) for item in items])
        # not before the last platform is recorded
        uploads.clean_up(ledger, channel.key, items[0].post_key)
    return results


def _check_accounts(targets: Sequence[tuple[ChannelConfig, Path]]) -> None:
    """Refuse to post the same video twice to one account that two channels share."""
    if len({channel.key for channel, _ in targets}) != len(targets):
        raise QueueError("The same channel is listed twice.")
    if len(targets) < 2:
        return
    users: dict[tuple[str, str], ChannelConfig] = {}
    for channel, folder in targets:
        for platform in load_post(folder).platforms:
            account = PUBLISHERS[platform].account(channel)
            if account is None:
                continue
            other = users.setdefault((platform, account), channel)
            if other is not channel:
                raise QueueError(
                    f"{other.display_name} and {channel.display_name} are connected to the same "
                    f"{PLATFORM_NAMES[platform]} account, so it would get this video twice. "
                    "Check both in Admin."
                )


def _ready(
    channel: ChannelConfig, ledger: Ledger, folder: Path, at: datetime | None, *, again: bool
) -> tuple[Post, list[PlanItem]]:
    """The post in `folder` and what to send of it. Raises if a platform wouldn't take it."""
    post = load_post(folder)
    key = post_key(channel, folder)
    if at is not None:
        _check_time(channel, ledger, key, at)
    held = [r for r in ledger.list(channel.key) if r.state in _HOLD and r.video_hash]
    items, problems = [], []
    for platform in _copies_last(post.platforms):
        name = PLATFORM_NAMES[platform]
        if platform not in channel.platforms:
            problems.append(f"{name} isn't connected. See Admin.")
            continue
        problems += [p for p in PUBLISHERS[platform].problems(channel, post)]
        video_hash = _video_hash(post.file_for(platform))
        twin = next(
            (r for r in held if (r.platform, r.video_hash) == (platform, video_hash)), None
        )
        if twin and not again:
            raise RepeatError(
                f"This video is already in the queue for {name}, as "
                f"\"{twin.title or twin.post_key}\"."
            )
        items.append(PlanItem(key, platform, post.title, at, video_hash=video_hash))
    if problems:
        raise QueueError("\n".join(problems))
    return post, items


def retry(channel: ChannelConfig, ledger: Ledger, key: str, platform: str) -> Outcome:
    """Send a failed or waiting post again: at its own time if that is still ahead, else now."""
    row = ledger.get(channel.key, key, platform)
    if not row or row.state not in ("failed", "queued"):
        raise QueueError(f"{key} has nothing to send again on {platform}.")
    post = load_post(folder_for(channel, key))
    if platform not in post.platforms:
        raise QueueError(f"{key} no longer lists {platform} in its post.yaml.")
    if problems := PUBLISHERS[platform].problems(channel, post):
        raise QueueError(" ".join(problems))
    at = row.publish_at
    if at and at < datetime.now(UTC) + MIN_LEAD:
        at = None
    if at is None and PUBLISHERS[platform].copies:
        original = _original(ledger, channel.key, key, platform)
        if original is None or original.state != "published":
            raise QueueError(f"{_no_original(platform)} Post it there first.")
    item = PlanItem(
        key, platform, post.title, at, video_hash=_video_hash(post.file_for(platform))
    )
    outcome = _start(channel, ledger, post, item, from_states=("failed", "queued"))
    uploads.clean_up(ledger, channel.key, key)
    return outcome


def run_due(
    channel: ChannelConfig, ledger: Ledger, *, now: datetime | None = None
) -> list[Outcome]:
    """Settle what was cut off, then send the queued posts whose time has come."""
    now = now or datetime.now(UTC)
    for row in ledger.list(channel.key):
        cut_off = row.state == "uploading" and now - row.updated_at > _CUT_OFF_AFTER
        unconfirmed = row.state == "needs_check" and now - row.updated_at > _SETTLED_AFTER
        if (cut_off or unconfirmed) and not (unconfirmed and now - row.updated_at > MAX_LATE):
            try:
                _settle(channel, ledger, row, now)
            except PlatformError:
                pass  # still not known: the row stays as it is, and Queue shows it
    outcomes = []
    due = [r for r in ledger.list(channel.key) if is_due(r, now)]
    for row in sorted(due, key=lambda r: PUBLISHERS[r.platform].copies is not None):
        if waits_for_original(ledger, row):
            continue
        item = PlanItem(
            row.post_key, row.platform, row.title or "", row.publish_at, video_hash=row.video_hash
        )
        # Atomic, so the app and a scheduled task can both be running.
        if not ledger.claim(
            channel.key,
            row.post_key,
            row.platform,
            row.publish_at,
            row.video_hash,
            from_states=("queued",),
        ):
            continue
        try:
            post = load_post(folder_for(channel, row.post_key))
            if row.platform not in post.platforms:
                raise QueueError("Its post.yaml no longer lists this platform.")
            if row.video_hash and _video_hash(post.file_for(row.platform)) != row.video_hash:
                raise QueueError("The video file was changed after you approved it. Not posted.")
        except (ManifestError, QueueError, OSError, ValueError) as exc:
            error = str(exc)
            ledger.record(
                channel.key, row.post_key, row.platform, "failed",
                publish_at=row.publish_at, error=error,
            )
            outcomes.append(Outcome(item, None, error))
            continue
        outcomes.append(_send(channel, ledger, post, item, unattended=True))
        uploads.clean_up(ledger, channel.key, row.post_key)
    return outcomes


def is_late(row: Publication, now: datetime) -> bool:
    """Whether a queued post is so late that it waits for the user."""
    return row.state == "queued" and bool(row.publish_at) and now - row.publish_at > MAX_LATE  # type: ignore[operator]


def is_due(row: Publication, now: datetime) -> bool:
    if row.state != "queued" or row.publish_at is None or is_late(row, now):
        return False
    if row.error and now - row.updated_at < _RETRY_AFTER:
        return False
    if row.upload_id and not PUBLISHERS[row.platform].schedules:
        return now >= row.publish_at  # uploaded already, so only publishing is left
    opens = PUBLISHERS[row.platform].hand_over_from(row.publish_at)
    return opens is None or now >= opens


def _settle(channel: ChannelConfig, ledger: Ledger, row: Publication, now: datetime) -> None:
    """Record what the platform says became of an upload that was cut off or never confirmed.

    One that certainly wasn't posted goes back in the queue. Raises PlatformError, and changes
    nothing, as long as the platform can't tell.
    """
    publisher = PUBLISHERS[row.platform]
    if not publisher.traceable:
        raise OutcomeUnknownError("Only a look at the channel can tell.")
    # Without an ID the upload never got as far as being published.
    remote = (
        publisher.look_up(channel, row.upload_id)
        if row.upload_id
        else RemoteState(live=False, publish_at=None, failed="The upload was cut off.")
    )
    if remote.failed and now - row.updated_at < _SETTLED_AFTER:
        raise OutcomeUnknownError("It isn't posted so far. Check again in a few minutes.")
    ledger.record(
        channel.key,
        row.post_key,
        row.platform,
        "queued" if remote.failed else "published" if remote.live else "scheduled",
        remote_id=remote.remote_id,
        publish_at=remote.publish_at or row.publish_at,
        permalink=remote.permalink,
    )
    if not remote.failed:
        uploads.clean_up(ledger, channel.key, row.post_key)


def check(
    channel: ChannelConfig, ledger: Ledger, key: str, platform: str, *, now: datetime | None = None
) -> Publication:
    """Ask the platform what became of an upload that was never confirmed."""
    row = ledger.get(channel.key, key, platform)
    if not row or row.state not in ("uploading", "needs_check"):
        raise QueueError(f"{key} has nothing to check on {platform}.")
    _settle(channel, ledger, row, now or datetime.now(UTC))
    return ledger.get(channel.key, key, platform)  # type: ignore[return-value]


def _local_title(channel: ChannelConfig, key: str) -> str | None:
    try:
        return load_post(folder_for(channel, key), check_files=False).title or None
    except ManifestError:
        return None


def status(channel: ChannelConfig, ledger: Ledger, *, refresh: bool = True) -> list[Publication]:
    """The channel's ledger; with `refresh`, first updated from what each platform reports.

    Every connected platform is asked, even if one of them can't be reached; the first problem
    is raised after that.
    """
    if refresh:
        failure: PlatformError | None = None
        for platform in channel.platforms:
            try:
                refresh_platform(channel, ledger, platform)
            except PlatformError as exc:
                failure = failure or exc
        if failure:
            raise failure
    rows = ledger.list(channel.key)
    return [
        replace(r, title=t)
        if not r.title and (t := _local_title(channel, r.post_key))
        else r
        for r in rows
    ]


def refresh_platform(channel: ChannelConfig, ledger: Ledger, platform: str) -> None:
    publisher = PUBLISHERS[platform]
    asked = ["scheduled", "uploaded", *(["published"] if publisher.rechecks_published else [])]
    rows = [
        r
        for r in ledger.list(channel.key)
        if r.platform == platform and r.remote_id and r.state in asked
    ]
    live = publisher.states(channel, [r.remote_id for r in rows if r.remote_id])
    for r in rows:
        remote = live.get(r.remote_id or "")
        state, publish_at, title = r.state, r.publish_at, r.title
        error = None if r.error in _REFRESH_ERRORS else r.error
        if remote is None:
            error = _ERR_NOT_FOUND
        elif remote.failed:
            state, error = "failed", remote.failed
        elif remote.live:
            state = "published"
            title = remote.title or title
        elif remote.publish_at:
            state, publish_at = "scheduled", remote.publish_at
            title = remote.title or title
        elif state == "uploaded":
            title = remote.title or title
        else:
            error = _ERR_UNSCHEDULED
            title = remote.title or title
        if (state, publish_at, error, title) != (r.state, r.publish_at, r.error, r.title):
            ledger.record(
                channel.key,
                r.post_key,
                platform,
                state,
                remote_id=r.remote_id,
                publish_at=publish_at,
                error=error,
                title=title,
                permalink=remote.permalink if remote else None,
            )


def _minute(at: datetime) -> datetime:
    return at.astimezone(UTC).replace(second=0, microsecond=0)


def _taken(
    channel: ChannelConfig, ledger: Ledger, platform: str, exclude: Collection[str]
) -> list[datetime]:
    """Publish times in use, in the ledger and on the platform, except by the IDs in `exclude`
    and by the same posts on other platforms."""
    rows = ledger.list(channel.key)
    own = {r.post_key for r in rows if r.platform == platform and r.remote_id in exclude}
    times = [
        r.publish_at
        for r in rows
        if r.publish_at and r.state in _OCCUPIES_SLOT and r.post_key not in own
    ]
    return times + PUBLISHERS[platform].scheduled_times(channel, list(exclude))


def free_times(
    channel: ChannelConfig,
    ledger: Ledger,
    remote_ids: Collection[str],
    *,
    also_taken: Sequence[datetime] = (),
    start: datetime | None = None,
    now: datetime | None = None,
    platform: str = "youtube",
) -> list[datetime]:
    """The next free posting times for uploads that are already on the platform, one for each."""
    if not remote_ids:
        return []
    taken = [*_taken(channel, ledger, platform, remote_ids), *also_taken]
    return next_free_slots(
        channel.slots, channel.timezone, taken, len(remote_ids), now=now, start=start
    )


def time_problems(
    channel: ChannelConfig,
    ledger: Ledger,
    wanted: Mapping[str, datetime],
    *,
    now: datetime | None = None,
    platform: str = "youtube",
) -> dict[str, str]:
    """Why each upload in `wanted` (remote ID -> time) can't get its time. Fine ones are left out.

    The same rules as plan() and reschedule(): MIN_LEAD ahead, and no minute used twice.
    """
    if not wanted:
        return {}
    earliest = (now or datetime.now(UTC)) + MIN_LEAD
    taken = {_minute(t) for t in _taken(channel, ledger, platform, wanted)}
    problems: dict[str, str] = {}
    for remote_id, at in wanted.items():
        if at < earliest:
            minutes = int(MIN_LEAD.total_seconds() // 60)
            problems[remote_id] = f"Pick a time at least {minutes} minutes from now."
        elif _minute(at) in taken:
            problems[remote_id] = "Another video already has this publish time."
        taken.add(_minute(at))
    return problems


def _check_time(
    channel: ChannelConfig,
    ledger: Ledger,
    key: str,
    when: datetime,
    *,
    now: datetime | None = None,
) -> None:
    """Refuse a time too close to now, or one that another post in the ledger has."""
    if when < (now or datetime.now(UTC)) + MIN_LEAD:
        minutes = int(MIN_LEAD.total_seconds() // 60)
        raise QueueError(f"Pick a time at least {minutes} minutes from now.")
    for other in ledger.list(channel.key):
        if (
            other.post_key != key
            and other.state in _OCCUPIES_SLOT
            and other.publish_at
            and _minute(other.publish_at) == _minute(when)
        ):
            raise QueueError(f"That time is already taken by {other.title or other.post_key}.")


def reschedule(
    channel: ChannelConfig,
    ledger: Ledger,
    key: str,
    when: datetime,
    *,
    platform: str = "youtube",
    now: datetime | None = None,
) -> Publication:
    """Move a post that isn't public yet to `when`.

    Refuses the same times plan() would: less than MIN_LEAD from now, or a minute already
    taken by another post in the ledger or another scheduled video on the channel.
    """
    publisher = PUBLISHERS[platform]
    row = ledger.get(channel.key, key, platform)
    if not row or not (row.state == "queued" or (row.state == "scheduled" and row.remote_id)):
        raise QueueError(f"{key} has no scheduled {platform} upload in the ledger.")
    _check_time(channel, ledger, key, when, now=now)
    if row.state == "queued":
        # Nothing is on the platform yet. The claim makes sure that no run is sending it now.
        if not ledger.claim(
            channel.key, key, platform, when, row.video_hash,
            state="queued", from_states=("queued",),
        ):
            raise QueueError(f"{key} is being sent right now.")
        return ledger.get(channel.key, key, platform)  # type: ignore[return-value]
    assert row.remote_id
    if any(
        _minute(t) == _minute(when) for t in publisher.scheduled_times(channel, [row.remote_id])
    ):
        raise QueueError("Another post on the channel is already scheduled for that time.")
    publisher.reschedule(
        channel, load_post(folder_for(channel, key), check_files=False), row.remote_id, when
    )
    ledger.record(
        channel.key,
        key,
        platform,
        "scheduled",
        remote_id=row.remote_id,
        publish_at=when,
        error=None if row.error in _REFRESH_ERRORS else row.error,
    )
    return ledger.get(channel.key, key, platform)  # type: ignore[return-value]


def update(
    channel: ChannelConfig,
    ledger: Ledger,
    key: str,
    *,
    platform: str = "youtube",
) -> Publication:
    """Push post.yaml metadata (title, description, tags, thumbnail, playlist) to an upload."""
    publisher = PUBLISHERS[platform]
    row = ledger.get(channel.key, key, platform)
    if not row or not row.remote_id or row.state not in ("scheduled", "uploaded", "published"):
        raise QueueError(f"{key} has no uploaded {platform} video in the ledger.")
    post = load_post(folder_for(channel, key), check_files=False)
    publisher.update(channel, post, row.remote_id)
    ledger.record(
        channel.key,
        key,
        platform,
        row.state,
        remote_id=row.remote_id,
        publish_at=row.publish_at,
        error=row.error,
        title=post.title,
    )
    return ledger.get(channel.key, key, platform)  # type: ignore[return-value]


def adopt(
    channel: ChannelConfig,
    ledger: Ledger,
    folder: Path,
    remote_id: str,
    *,
    platform: str = "youtube",
) -> Publication:
    """Record an existing upload for the post in `folder` (no upload happens).

    If the ledger has the same upload under another folder, that row moves to this one, so
    adopting is also how to tell the ledger that a folder was renamed.
    """
    publisher = PUBLISHERS[platform]
    # The folder must hold a valid post. An upload's video may be gone already.
    post = load_post(folder)
    key = post_key(channel, folder)
    remote_id = publisher.normalize_id(remote_id)
    existing = ledger.get(channel.key, key, platform)
    if existing and existing.state in _HOLD and existing.remote_id not in (None, remote_id):
        raise QueueError(f"{key} is already recorded as {existing.remote_id}.")
    remote = publisher.states(channel, [remote_id]).get(remote_id)
    if remote and remote.remote_id:
        remote_id = remote.remote_id
    if remote is None:
        raise QueueError(f"Video {remote_id} was not found on this channel.")
    if not remote.live and not remote.publish_at:
        raise QueueError(
            f"Video {remote_id} is private with no publish time; schedule it (or make it public) "
            "first, so the ledger doesn't call it published."
        )
    for row in ledger.list(channel.key):
        if row.platform == platform and row.remote_id == remote_id and row.post_key != key:
            ledger.move(channel.key, row.post_key, key, platform)
    ledger.record(
        channel.key,
        key,
        platform,
        "published" if remote.live else "scheduled",
        remote_id=remote_id,
        publish_at=remote.publish_at,
        title=remote.title or post.title,
        video_hash=_video_hash(post.file_for(platform)),
        permalink=remote.permalink,
    )
    uploads.clean_up(ledger, channel.key, key)
    return ledger.get(channel.key, key, platform)  # type: ignore[return-value]
