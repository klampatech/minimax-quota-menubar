"""Parsing of the MiniMax /v1/token_plan/remains payload."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from mmquota.client import parse_quota_payload
from mmquota.errors import QuotaError
from tests.conftest import load_fixture


def test_general_model_yields_interval_and_weekly_windows():
    quota = parse_quota_payload(load_fixture("quota_general.json"), "bucket-b")

    assert quota.label == "bucket-b"
    assert [w.name for w in quota.windows] == ["5h interval", "weekly"]
    interval, weekly = quota.windows
    assert interval.remaining_percent == 77
    assert weekly.remaining_percent == 47


def test_window_reset_times_are_utc_datetimes():
    quota = parse_quota_payload(load_fixture("quota_general.json"), "bucket-b")

    interval = quota.windows[0]
    assert interval.reset_at == datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc)
    weekly = quota.windows[1]
    assert weekly.reset_at == datetime(2026, 12, 7, 0, 0, tzinfo=timezone.utc)


def test_unlimited_status_is_reported_as_unlimited_not_zero_percent():
    quota = parse_quota_payload(load_fixture("quota_unlimited.json"), "bucket-a")

    interval, weekly = quota.windows
    assert interval.unlimited is False
    assert interval.exhausted is True
    assert interval.remaining_percent == 0
    assert weekly.unlimited is True
    assert weekly.remaining_percent is None


def test_count_quota_reports_remaining_counts():
    quota = parse_quota_payload(load_fixture("quota_counts.json"), "bucket-c")

    interval = quota.windows[0]
    assert interval.total_count == 4500
    assert interval.remaining_count == 3397
    assert interval.remaining_percent == 75


def test_count_quota_detects_usage_count_being_remaining():
    payload = load_fixture("quota_counts.json")
    payload["model_remains"][0]["current_interval_usage_count"] = 3397

    quota = parse_quota_payload(payload, "bucket-c")

    assert quota.windows[0].remaining_count == 3397


def test_non_zero_status_code_raises_quota_error():
    payload = load_fixture("quota_general.json")
    payload["base_resp"] = {"status_code": 1004, "status_msg": "invalid api key"}

    with pytest.raises(QuotaError) as excinfo:
        parse_quota_payload(payload, "bucket-b")

    assert "1004" in str(excinfo.value)
    assert "invalid api key" in str(excinfo.value)


def test_missing_general_row_raises_quota_error():
    payload = load_fixture("quota_general.json")
    payload["model_remains"] = []

    with pytest.raises(QuotaError):
        parse_quota_payload(payload, "bucket-b")
