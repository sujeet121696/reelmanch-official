"""Sends the posts that wait in the queue when their time comes.

Instagram and Threads can't hold a post for later, and Facebook only takes one up to 29 days
ahead, so something on this computer has to send those. `reelmanch serve` runs the worker while
the app is open; wake_task.py lets Windows run it when the app is closed. Both can run at once: the
ledger hands each post to only one of them.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from reelmanch.config import ChannelConfig, ConfigError, load_channels
from reelmanch.meta import threads_account
from reelmanch.posts.ledger import Ledger, Publication
from reelmanch.posts.queue import (
    PUBLISHERS,
    Outcome,
    is_due,
    is_late,
    refresh_platform,
    run_due,
    waits_for_original,
)
from reelmanch.publisher import PlatformError

_log = logging.getLogger(__name__)
_EVERY = 60  # seconds between two rounds while the app is open
# A run started by Windows waits this long for a post it has already uploaded.
_WAIT_FOR = timedelta(minutes=20)
_ASK_AGAIN_FOR = timedelta(days=1)


def run_once(
    channels: dict[str, ChannelConfig] | None = None,
    report: Callable[[ChannelConfig, Outcome], None] | None = None,
) -> int:
    """One round over every channel. Returns how many posts still have to go out soon, or failed."""
    ledger = Ledger()
    unfinished = 0
    for channel in (load_channels() if channels is None else channels).values():
        _renew(channel)
        for outcome in run_due(channel, ledger):
            if outcome.error:
                unfinished += 1
            if report:
                report(channel, outcome)
        _follow_up(channel, ledger)
    return unfinished


def _renew(channel: ChannelConfig) -> None:
    """Keep the Threads connection alive; it ends for good if nobody does. Meta's needs nothing."""
    if channel.threads is None:
        return
    try:
        threads_account.renew(channel)
    except PlatformError as exc:
        _log.warning("%s: %s", channel.key, exc)


def _follow_up(channel: ChannelConfig, ledger: Ledger) -> None:
    """See whether posts that should be public by now are, for platforms that don't recheck."""
    now = datetime.now(UTC)
    for platform in channel.platforms:
        if PUBLISHERS[platform].rechecks_published:
            continue
        waiting = any(
            r.platform == platform
            and r.state in ("scheduled", "uploaded")
            and r.publish_at
            and timedelta(0) < now - r.publish_at < _ASK_AGAIN_FOR
            for r in ledger.list(channel.key)
        )
        if waiting:
            try:
                refresh_platform(channel, ledger, platform)
            except PlatformError as exc:
                _log.warning("%s: %s", channel.key, exc)


def run_until_done(report: Callable[[ChannelConfig, Outcome], None] | None = None) -> int:
    """run_once(), and again until the posts that are due within minutes are out.

    Keeps the computer awake meanwhile: Windows goes back to sleep two minutes after a task
    woke it, busy or not.
    """
    with _stay_awake():
        deadline = datetime.now(UTC) + _WAIT_FOR
        while True:
            unfinished = run_once(report=report)
            now = datetime.now(UTC)
            soon = [
                r.publish_at
                for r in waiting()
                if r.publish_at and now <= r.publish_at <= deadline
            ]
            if not soon:
                return unfinished
            time.sleep(max(1.0, min((min(soon) - now).total_seconds(), _EVERY)))


def waiting() -> list[Publication]:
    """Every post that waits here for its time, on any channel.

    Without those that go out right after the same post on another platform, in the same round.
    """
    ledger, now = Ledger(), datetime.now(UTC)
    return [
        r
        for key in load_channels()
        for r in ledger.list(key)
        if r.state == "queued" and r.publish_at and not is_late(r, now)
        and not waits_for_original(ledger, r)
    ]


def next_runs() -> list[datetime]:
    """When posts that wait here can be sent, soonest first: the times to be running at."""
    now = datetime.now(UTC)
    times = set()
    for row in waiting():
        assert row.publish_at
        opens = PUBLISHERS[row.platform].hand_over_from(row.publish_at) or row.publish_at
        times.add(now if is_due(row, now) else max(opens, now))
    return sorted(times)


def start_in_background() -> None:
    """Run the worker as long as this process lives. Used by `reelmanch serve`."""
    threading.Thread(target=_forever, name="worker", daemon=True).start()


def _forever() -> None:
    while True:
        try:
            run_once()
        except ConfigError:
            pass  # no channels yet, or channels.yaml is being edited: the screens say so
        except Exception:  # the worker must outlive any single problem
            _log.exception("The worker had a problem. It goes on.")
        time.sleep(_EVERY)


@contextmanager
def _stay_awake() -> Iterator[None]:
    if sys.platform != "win32":
        yield
        return
    # learn.microsoft.com/windows/win32/api/winbase/nf-winbase-setthreadexecutionstate
    continuous, system_required = 0x80000000, 0x00000001
    ctypes.windll.kernel32.SetThreadExecutionState(continuous | system_required)
    try:
        yield
    finally:
        ctypes.windll.kernel32.SetThreadExecutionState(continuous)
