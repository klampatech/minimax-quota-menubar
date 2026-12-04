"""Bar rendering and time-until-reset formatting."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from mmquota.format import format_bar, format_until

NOW = datetime(2026, 12, 4, 6, 0, tzinfo=timezone.utc)


def test_bar_is_full_at_100_percent():
    bar = format_bar(100, width=10)

    assert bar == "█" * 10


def test_bar_is_empty_at_zero_percent():
    assert format_bar(0, width=10) == "░" * 10


def test_bar_is_half_full_at_50_percent():
    assert format_bar(50, width=10) == "█" * 5 + "░" * 5


def test_bar_handles_unlimited():
    assert format_bar(None, width=10) == "∞"


def test_format_until_reports_hours_and_minutes():
    until = format_until(NOW + timedelta(hours=4, minutes=26), now=NOW)

    assert until == "4h 26m"


def test_format_until_reports_minutes_only():
    assert format_until(NOW + timedelta(minutes=42), now=NOW) == "42m"


def test_format_until_handles_overdue():
    assert format_until(NOW - timedelta(minutes=5), now=NOW) == "now"


def test_format_until_handles_days():
    assert format_until(NOW + timedelta(days=2, hours=3), now=NOW) == "2d 3h"
