"""Aggregation across keys into a single worst-case status."""

from __future__ import annotations

from datetime import datetime, timezone

from mmquota.models import KeyQuota, QuotaWindow
from mmquota.status import combined_status, worst_window

NOW = datetime(2026, 12, 4, 6, 0, tzinfo=timezone.utc)


def _window(name, percent, *, unlimited=False, exhausted=False, reset_at=None):
    return QuotaWindow(
        name=name,
        remaining_percent=percent,
        unlimited=unlimited,
        exhausted=exhausted,
        reset_at=reset_at or datetime(2026, 12, 4, 11, 0, tzinfo=timezone.utc),
        total_count=None,
        remaining_count=None,
    )


def _quota(label, *windows):
    return KeyQuota(label=label, windows=list(windows))


def test_worst_window_picks_lowest_remaining_percent():
    quota = _quota("b", _window("5h interval", 77), _window("weekly", 47))

    assert worst_window(quota).name == "weekly"


def test_worst_window_skips_unlimited_windows():
    quota = _quota("a", _window("5h interval", 0), _window("weekly", None, unlimited=True))

    assert worst_window(quota).name == "5h interval"


def test_worst_window_prefers_exhausted_window():
    quota = _quota(
        "a",
        _window("5h interval", 12),
        _window("weekly", 0, exhausted=True),
    )

    assert worst_window(quota).exhausted is True


def test_combined_status_uses_the_worst_window_across_all_keys():
    quotas = [
        _quota("a", _window("5h interval", 90), _window("weekly", None, unlimited=True)),
        _quota("b", _window("5h interval", 77), _window("weekly", 47)),
    ]

    status = combined_status(quotas, now=NOW)

    assert status.worst_percent == 47
    assert status.worst_label == "b"
    assert status.worst_window_name == "weekly"
    assert status.level == "warn"


def test_combined_status_reports_exhaustion():
    quotas = [_quota("a", _window("5h interval", 0, exhausted=True))]

    status = combined_status(quotas, now=NOW)

    assert status.exhausted is True
    assert status.level == "exhausted"


def test_combined_status_of_only_unlimited_keys_is_ok():
    quotas = [_quota("a", _window("weekly", None, unlimited=True))]

    status = combined_status(quotas, now=NOW)

    assert status.level == "ok"
    assert status.worst_percent is None


def test_status_excludes_unlimited_windows_from_worst_choice():
    quotas = [
        _quota(
            "a",
            _window("5h interval", 60),
            _window("weekly", None, unlimited=True),
        )
    ]

    status = combined_status(quotas, now=NOW)

    assert status.worst_window_name == "5h interval"


def test_status_text_mentions_the_key_and_percent():
    quotas = [_quota("bucket-b", _window("weekly", 47))]

    status = combined_status(quotas, now=NOW)

    assert "bucket-b" in status.summary
    assert "47%" in status.summary
