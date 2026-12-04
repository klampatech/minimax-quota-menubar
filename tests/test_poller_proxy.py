"""The poller against the proxy source."""

from __future__ import annotations

import pytest

from mmquota.config import Config
from mmquota.errors import QuotaError
from mmquota.poller import poll
from mmquota.thresholds import ThresholdTracker


def _config():
    return Config(
        source="proxy",
        proxy_url="http://127.0.0.1:8789",
        key_labels=("bucket-a", "bucket-b"),
        thresholds=(25, 10, 5, 0),
    )


def test_polling_the_proxy_reads_quota_for_every_key(monkeypatch):
    from mmquota.proxy_source import parse_proxy_keys

    payload = {
        "keys": [
            {
                "quota_interval_remaining_pct": 0,
                "quota_weekly_remaining_pct": 100,
                "quota_interval_resets_at": "2026-12-04T20:00:00+00:00",
            },
            {
                "quota_interval_remaining_pct": 69,
                "quota_weekly_remaining_pct": 46,
                "quota_interval_resets_at": "2026-12-04T20:00:00+00:00",
            },
        ]
    }
    monkeypatch.setattr(
        "mmquota.poller.fetch_proxy_quota",
        lambda base_url, labels=(), timeout=15.0: parse_proxy_keys(payload, labels),
    )

    result = poll(_config(), ThresholdTracker((25, 10, 5, 0)))

    assert [q.label for q in result.quotas] == ["bucket-a", "bucket-b"]
    # bucket-a's interval is spent, so it is the worst position even though
    # bucket-b still has 46% on its weekly window.
    assert result.status.worst_percent == 0
    assert result.status.worst_label == "bucket-a"
    assert result.status.exhausted is True
    assert result.errors == {}


def test_polling_the_proxy_reports_an_unreachable_proxy(monkeypatch):
    def _boom(base_url, labels=(), timeout=15.0):
        raise QuotaError(f"could not reach the proxy at {base_url}: refused")

    monkeypatch.setattr("mmquota.poller.fetch_proxy_quota", _boom)

    result = poll(_config(), ThresholdTracker((25, 10, 5, 0)))

    assert result.quotas == []
    assert "proxy" in result.errors["proxy"]


def test_the_proxy_source_alerts_on_crossings(monkeypatch):
    from mmquota.notifier import Notification, NotificationCenter
    from mmquota.proxy_source import parse_proxy_keys

    class Capture:
        def __init__(self):
            self.sent = []

        def send(self, notification):
            self.sent.append(notification)

    state = {"pct": 80}

    def _fake_fetch(base_url, labels=(), timeout=15.0):
        payload = {
            "keys": [
                {
                    "quota_interval_remaining_pct": state["pct"],
                    "quota_weekly_remaining_pct": 100,
                }
            ]
        }
        return parse_proxy_keys(payload, labels)

    monkeypatch.setattr("mmquota.poller.fetch_proxy_quota", _fake_fetch)

    capture = Capture()
    center = NotificationCenter(capture)
    config = Config(
        source="proxy",
        key_labels=("bucket-a",),
        thresholds=(25, 10, 5, 0),
    )
    tracker = ThresholdTracker((25, 10, 5, 0))

    poll(config, tracker, center)
    assert capture.sent == []

    state["pct"] = 15
    poll(config, tracker, center)

    assert len(capture.sent) == 1
    assert "bucket-a" in capture.sent[0].body
