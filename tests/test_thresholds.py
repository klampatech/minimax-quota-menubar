"""Threshold alerting: which levels have been crossed and when to notify."""

from __future__ import annotations

from mmquota.thresholds import (
    DEFAULT_THRESHOLDS,
    ThresholdTracker,
    classify,
    crossed_thresholds,
    level_name,
)


def test_classify_reports_severity_band():
    assert classify(77) == "ok"
    assert classify(50) == "ok"
    assert classify(49) == "warn"
    assert classify(25) == "warn"
    assert classify(24) == "critical"
    assert classify(1) == "critical"


def test_classify_reports_exhaustion():
    assert classify(0) == "exhausted"


def test_unlimited_is_always_ok():
    assert classify(None) == "ok"


def test_default_thresholds_are_the_alert_levels():
    assert DEFAULT_THRESHOLDS == (25, 10, 5, 0)


def test_crossed_thresholds_reports_every_level_crossed_in_one_step():
    assert crossed_thresholds(previous=60, current=3) == [25, 10, 5]


def test_crossed_thresholds_empty_when_nothing_new():
    assert crossed_thresholds(previous=3, current=4) == []


def test_crossed_thresholds_reports_recovery_is_not_a_crossing():
    assert crossed_thresholds(previous=3, current=80) == []


def test_tracker_fires_a_level_once_only():
    tracker = ThresholdTracker(DEFAULT_THRESHOLDS)

    # The first sighting is a baseline, not a crossing.
    assert tracker.update("bucket-b", "5h interval", 60) == []

    fired = tracker.update("bucket-b", "5h interval", 3)
    assert fired == [25, 10, 5]

    assert tracker.update("bucket-b", "5h interval", 2) == []


def test_tracker_rearms_a_level_after_recovery_above_hysteresis():
    tracker = ThresholdTracker(DEFAULT_THRESHOLDS)

    tracker.update("bucket-b", "5h interval", 60)
    assert tracker.update("bucket-b", "5h interval", 3) == [25, 10, 5]

    assert tracker.update("bucket-b", "5h interval", 30) == []

    assert tracker.update("bucket-b", "5h interval", 20) == [25]


def test_tracker_treats_unlimited_window_as_never_firing():
    tracker = ThresholdTracker(DEFAULT_THRESHOLDS)

    assert tracker.update("bucket-a", "weekly", None) == []


def test_level_name_is_human_readable():
    assert level_name("ok") == "healthy"
    assert level_name("warn") == "low"
    assert level_name("exhausted") == "exhausted"
