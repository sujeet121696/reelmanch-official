"""Channel-level analytics via the YouTube Analytics API.

Read-only — needs the yt-analytics.readonly scope (see youtube/auth.py's
SCOPES). Reuses the same per-channel OAuth token as everything else, no
separate credential.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from googleapiclient.discovery import Resource
from googleapiclient.errors import HttpError

from reelmanch.config import ChannelConfig
from reelmanch.youtube.client import with_fallback
from reelmanch.youtube.errors import YouTubeAPIError, clean_message

_METRICS = [
    "views",
    "estimatedMinutesWatched",
    "subscribersGained",
    "subscribersLost",
    "likes",
    "comments",
]


@dataclass(frozen=True)
class AnalyticsSummary:
    start_date: str
    end_date: str
    views: int
    estimated_minutes_watched: int
    subscribers_gained: int
    subscribers_lost: int
    likes: int
    comments: int

    @property
    def net_subscribers(self) -> int:
        return self.subscribers_gained - self.subscribers_lost


def get_summary(channel: ChannelConfig, days: int = 28) -> AnalyticsSummary:
    """Return channel-level totals for a rolling window ending yesterday.

    Ends yesterday, not today: YouTube Analytics data typically lags by a
    day or two, so "today" is usually incomplete or missing.
    """
    end = date.today() - timedelta(days=1)
    start = end - timedelta(days=days - 1)

    def _do_query(yt_analytics: Resource) -> dict:
        return (  # type: ignore[no-any-return]
            yt_analytics.reports()
            .query(
                ids="channel==MINE",
                startDate=start.isoformat(),
                endDate=end.isoformat(),
                metrics=",".join(_METRICS),
            )
            .execute()
        )

    try:
        response = with_fallback(channel, _do_query, service="youtubeAnalytics", version="v2")
    except HttpError as exc:
        raise YouTubeAPIError(
            f"YouTube Analytics rejected the request: {clean_message(exc)}"
        ) from exc

    rows = response.get("rows") or [[0] * len(_METRICS)]
    values_by_metric = dict(zip(_METRICS, rows[0], strict=True))

    return AnalyticsSummary(
        start_date=start.isoformat(),
        end_date=end.isoformat(),
        views=int(values_by_metric["views"]),
        estimated_minutes_watched=int(values_by_metric["estimatedMinutesWatched"]),
        subscribers_gained=int(values_by_metric["subscribersGained"]),
        subscribers_lost=int(values_by_metric["subscribersLost"]),
        likes=int(values_by_metric["likes"]),
        comments=int(values_by_metric["comments"]),
    )
