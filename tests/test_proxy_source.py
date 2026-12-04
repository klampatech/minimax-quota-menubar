"""The local proxy as a quota source.

The minimax-key-proxy on m5 already polls both keys and publishes their
quota state at ``/v1/keys``. Pointing the Mac app at that means the API keys
never have to leave the server.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from mmquota.errors import QuotaError
from mmquota.proxy_source import parse_proxy_keys, proxy_url


def _proxy_payload():
    return {
        "keys": [
            {
                "key_id": "key-aaa",
                "quota_interval_remaining_pct": 0,
                "quota_weekly_remaining_pct": 100,
                "quota_interval_resets_at": "2026-12-04T20:00:00+00:00",
                "quota_weekly_resets_at": "2026-12-07T00:00:00+00:00",
            },
            {
                "key_id": "key-bbb",
                "quota_interval_remaining_pct": 69,
                "quota_weekly_remaining_pct": 46,
                "quota_interval_resets_at": "2026-12-04T20:00:00+00:00",
                "quota_weekly_resets_at": "2026-12-07T00:00:00+00:00",
            },
        ],
        "key_strategy": "fill_first",
    }


def test_parse_maps_proxy_keys_to_labelled_quotas():
    quotas = parse_proxy_keys(_proxy_payload(), ["bucket-a", "bucket-b"])

    assert [q.label for q in quotas] == ["bucket-a", "bucket-b"]
    assert quotas[0].windows[0].remaining_percent == 0
    assert quotas[1].windows[0].remaining_percent == 69
    assert quotas[1].windows[1].remaining_percent == 46


def test_parse_reads_reset_times():
    quotas = parse_proxy_keys(_proxy_payload(), ["bucket-a", "bucket-b"])

    reset = quotas[0].windows[0].reset_at
    assert reset == datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc)


def test_parse_marks_a_zero_interval_as_exhausted():
    quotas = parse_proxy_keys(_proxy_payload(), ["bucket-a", "bucket-b"])

    assert quotas[0].windows[0].exhausted is True
    assert quotas[1].windows[0].exhausted is False


def test_parse_uses_fallback_labels_when_none_given():
    quotas = parse_proxy_keys(_proxy_payload(), [])

    assert [q.label for q in quotas] == ["key 1", "key 2"]


def test_parse_rejects_an_empty_key_list():
    with pytest.raises(QuotaError):
        parse_proxy_keys({"keys": []}, ["a"])


def test_proxy_url_joins_the_path():
    assert proxy_url("http://127.0.0.1:8789") == "http://127.0.0.1:8789/v1/keys"
    assert proxy_url("http://127.0.0.1:8789/") == "http://127.0.0.1:8789/v1/keys"
