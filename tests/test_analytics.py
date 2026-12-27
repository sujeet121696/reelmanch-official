"""Tests for youtube/analytics.py — the YouTube Analytics API itself can't be
exercised locally (needs a real channel with real traffic), so these mock
the googleapiclient response shape and focus on our own parsing/error
handling, same approach as comments.py's HttpError-wrapping tests.
"""

from datetime import date, timedelta
from unittest.mock import MagicMock

import httplib2
import pytest
from googleapiclient.errors import HttpError

import reelmanch.youtube.client as client_module
from reelmanch.config import ChannelConfig, CredentialProfile
from reelmanch.youtube.analytics import AnalyticsSummary, get_summary
from reelmanch.youtube.errors import YouTubeAPIError


def _channel() -> ChannelConfig:
    return ChannelConfig(
        key="test",
        display_name="Test",
        credentials=(CredentialProfile(label="primary", client_secret=None, token_file=None),),  # type: ignore[arg-type]
    )


def _fake_api(monkeypatch: pytest.MonkeyPatch, answer: dict | Exception) -> None:
    """Make every Analytics request return `answer`, or raise it."""
    api = MagicMock()
    execute = api.reports.return_value.query.return_value.execute
    if isinstance(answer, Exception):
        execute.side_effect = answer
    else:
        execute.return_value = answer
    monkeypatch.setattr(client_module, "get_credentials_for_profile", lambda profile: object())
    monkeypatch.setattr(client_module, "build", lambda *a, **kw: api)


def test_analytics_summary_net_subscribers() -> None:
    summary = AnalyticsSummary(
        start_date="2026-08-01",
        end_date="2026-08-28",
        views=1000,
        estimated_minutes_watched=5000,
        subscribers_gained=50,
        subscribers_lost=10,
        likes=200,
        comments=30,
    )
    assert summary.net_subscribers == 40


def test_get_summary_parses_a_real_shaped_response(monkeypatch) -> None:
    _fake_api(monkeypatch, {"rows": [[1234, 5678, 90, 12, 345, 67]]})

    summary = get_summary(_channel(), days=28)

    assert summary.views == 1234
    assert summary.estimated_minutes_watched == 5678
    assert summary.subscribers_gained == 90
    assert summary.subscribers_lost == 12
    assert summary.likes == 345
    assert summary.comments == 67
    assert summary.net_subscribers == 78

    expected_end = date.today() - timedelta(days=1)
    expected_start = expected_end - timedelta(days=27)
    assert summary.end_date == expected_end.isoformat()
    assert summary.start_date == expected_start.isoformat()


def test_get_summary_handles_empty_rows(monkeypatch) -> None:
    _fake_api(monkeypatch, {"rows": []})

    summary = get_summary(_channel())

    assert summary.views == 0
    assert summary.net_subscribers == 0


def test_get_summary_wraps_http_error(monkeypatch) -> None:
    resp = httplib2.Response({"status": "403"})
    content = b'{"error": {"message": "The channel has not enabled analytics."}}'
    http_error = HttpError(resp, content)

    _fake_api(monkeypatch, http_error)

    with pytest.raises(YouTubeAPIError, match="not enabled analytics"):
        get_summary(_channel())
