"""End-to-end alert flow: reading crosses levels, notifications fire once.

Drives the real poller against a stubbed MiniMax endpoint so the whole path
(fetch -> parse -> classify -> track -> notify) is exercised, not just the
units.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from mmquota.config import Config, KeyConfig
from mmquota.client import parse_quota_payload
from mmquota.errors import QuotaError
from mmquota.notifier import Notification, NotificationCenter
from mmquota.poller import poll
from mmquota.thresholds import ThresholdTracker

NOW = datetime(2026, 12, 4, 6, 0, tzinfo=timezone.utc)


class FakeSender:
    def __init__(self):
        self.sent: list[Notification] = []

    def send(self, notification):
        self.sent.append(notification)


def _payload(interval_percent, weekly_percent, interval_status=1, weekly_status=1):
    return {
        "model_remains": [
            {
                "model_name": "general",
                "start_time": 1796396400000,
                "end_time": 1796414400000,
                "current_interval_total_count": 0,
                "current_interval_usage_count": 0,
                "current_interval_status": interval_status,
                "current_interval_remaining_percent": interval_percent,
                "current_weekly_total_count": 0,
                "current_weekly_usage_count": 0,
                "current_weekly_status": weekly_status,
                "current_weekly_remaining_percent": weekly_percent,
                "weekly_start_time": 1795996800000,
                "weekly_end_time": 1796601600000,
            }
        ],
        "base_resp": {"status_code": 0, "status_msg": "success"},
    }


@pytest.fixture
def fake_api(monkeypatch):
    """Patch the client so each key returns a scripted payload."""
    state: dict = {}

    def _fake_fetch(api_key, label, base_url="", timeout=15.0):
        payload = state.get(label)
        if payload is None:
            raise AssertionError(f"unexpected key fetch: {label}")
        return __import__(
            "mmquota.client", fromlist=["parse_quota_payload"]
        ).parse_quota_payload(payload, label)

    monkeypatch.setattr("mmquota.poller.fetch_quota", _fake_fetch)
    return state


def _config():
    return Config(
        keys=[KeyConfig(label="bucket-a", api_key="sk-test-a")],
        thresholds=(25, 10, 5, 0),
        interval_seconds=120,
    )


def test_alert_fires_when_a_window_drops_below_25_percent(fake_api):
    fake_api["bucket-a"] = _payload(60, 60)
    tracker = ThresholdTracker((25, 10, 5, 0))
    sender = FakeSender()
    center = NotificationCenter(sender)

    poll(_config(), tracker, center, now=NOW)
    assert sender.sent == []

    fake_api["bucket-a"] = _payload(20, 60)
    result = poll(_config(), tracker, center, now=NOW)

    assert len(sender.sent) == 1
    assert "bucket-a" in sender.sent[0].body
    assert "5h interval" in sender.sent[0].body
    assert "20%" in sender.sent[0].body
    assert len(result.alerts) == 1


def test_alert_does_not_repeat_while_the_level_stays_crossed(fake_api):
    fake_api["bucket-a"] = _payload(60, 60)
    tracker = ThresholdTracker((25, 10, 5, 0))
    sender = FakeSender()
    center = NotificationCenter(sender)

    poll(_config(), tracker, center, now=NOW)
    fake_api["bucket-a"] = _payload(20, 60)
    poll(_config(), tracker, center, now=NOW)

    fake_api["bucket-a"] = _payload(18, 60)
    poll(_config(), tracker, center, now=NOW)

    assert len(sender.sent) == 1


def test_alert_refires_again_after_recovery(fake_api):
    fake_api["bucket-a"] = _payload(60, 60)
    tracker = ThresholdTracker((25, 10, 5, 0))
    sender = FakeSender()
    center = NotificationCenter(sender)

    poll(_config(), tracker, center, now=NOW)
    fake_api["bucket-a"] = _payload(20, 60)
    poll(_config(), tracker, center, now=NOW)

    fake_api["bucket-a"] = _payload(90, 90)
    poll(_config(), tracker, center, now=NOW)

    fake_api["bucket-a"] = _payload(22, 90)
    poll(_config(), tracker, center, now=NOW)

    assert len(sender.sent) == 2


def test_exhaustion_alert_is_marked_clearly(fake_api):
    fake_api["bucket-a"] = _payload(60, 60)
    tracker = ThresholdTracker((25, 10, 5, 0))
    sender = FakeSender()
    center = NotificationCenter(sender)

    poll(_config(), tracker, center, now=NOW)
    fake_api["bucket-a"] = _payload(0, 60, interval_status=2)
    poll(_config(), tracker, center, now=NOW)

    assert "EXHAUSTED" in sender.sent[-1].body


def test_unlimited_weekly_window_never_alerts(fake_api):
    fake_api["bucket-a"] = _payload(60, 100, weekly_status=3)
    tracker = ThresholdTracker((25, 10, 5, 0))
    sender = FakeSender()
    center = NotificationCenter(sender)

    poll(_config(), tracker, center, now=NOW)
    fake_api["bucket-a"] = _payload(60, 100, weekly_status=3)
    poll(_config(), tracker, center, now=NOW)

    assert sender.sent == []


def test_status_reflects_the_worst_key(fake_api):
    fake_api["bucket-a"] = _payload(60, 60)
    tracker = ThresholdTracker((25, 10, 5, 0))

    result = poll(_config(), tracker, None, now=NOW)

    assert result.status.worst_percent == 60
    assert result.status.level == "ok"
    assert result.errors == {}


def test_a_failing_key_is_reported_without_losing_the_good_one(fake_api, monkeypatch):
    fake_api["bucket-a"] = _payload(60, 60)

    def _mixed(api_key, label, base_url="", timeout=15.0):
        if label == "bucket-a":
            return parse_quota_payload(fake_api[label], label)
        raise QuotaError("bucket-b: HTTP 401 from MiniMax.")

    config = Config(
        keys=[
            KeyConfig(label="bucket-a", api_key="sk-test-a"),
            KeyConfig(label="bucket-b", api_key="sk-test-b"),
        ],
        thresholds=(25, 10, 5, 0),
    )
    monkeypatch.setattr("mmquota.poller.fetch_quota", _mixed)

    result = poll(config, ThresholdTracker((25, 10, 5, 0)), None, now=NOW)

    assert len(result.quotas) == 1
    assert "bucket-b" in result.errors
    assert "401" in result.errors["bucket-b"]


def test_auth_failure_from_the_api_is_reported_as_an_auth_error(fake_api):
    fake_api["bucket-a"] = {
        "model_remains": [],
        "base_resp": {
            "status_code": 1004,
            "status_msg": "login fail: Please carry the API secret key",
        },
    }
    config = Config(
        keys=[KeyConfig(label="bucket-a", api_key="sk-test-a")],
        thresholds=(25, 10, 5, 0),
    )

    result = poll(config, ThresholdTracker((25, 10, 5, 0)), None, now=NOW)

    assert result.quotas == []
    assert "1004" in result.errors["bucket-a"]
