"""Daily posting slots: the next free publish times for a channel."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

# Platforms need the publish time in the future when the upload finishes (Facebook: at least
# 10 minutes ahead), so a slot closer than this to "now" is skipped.
MIN_LEAD = timedelta(minutes=15)
_MAX_DAYS = 366


def next_free_slots(
    slots: Iterable[str],
    timezone: str,
    taken: Iterable[datetime],
    count: int,
    *,
    now: datetime | None = None,
    start: datetime | None = None,
) -> list[datetime]:
    """The first `count` slot times (UTC) that are free, in order.

    `slots` are "HH:MM" times of day in `timezone`. A slot is free if no time in `taken` falls
    on the same minute. Slots before `start` (if given) or within MIN_LEAD of `now` are skipped.
    """
    times = sorted(time.fromisoformat(s) for s in slots)
    if not times:
        raise ValueError("No posting slots configured for this channel (channels.yaml: slots).")
    tz = ZoneInfo(timezone)
    now = now or datetime.now(UTC)
    earliest = max(now + MIN_LEAD, start or now)
    busy = {t.astimezone(UTC).replace(second=0, microsecond=0) for t in taken}

    found: list[datetime] = []
    day = earliest.astimezone(tz).date()
    for _ in range(_MAX_DAYS):
        for t in times:
            at = datetime.combine(day, t, tzinfo=tz).astimezone(UTC)
            if at >= earliest and at not in busy:
                found.append(at)
                busy.add(at)
                if len(found) == count:
                    return found
        day += timedelta(days=1)
    raise ValueError(f"Could not find {count} free slots within a year.")
