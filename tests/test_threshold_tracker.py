"""The crossing tracker must not repeat a level it has already fired.

Two bugs lived here:

* The tracker recorded which levels had fired but never consulted that set
  when deciding what to return, so a level re-fired every time the reading
  wobbled across it without a real recovery.
* The first sighting of a window was treated as a drop from 100%, which fired
  every level below the current value at once -- a burst of banners the
  moment the app started.
"""

from __future__ import annotations

from mmquota.thresholds import DEFAULT_THRESHOLDS, ThresholdTracker


def test_the_first_sighting_of_a_window_is_a_baseline_not_a_crossing():
    """Starting the app must not fire a banner for every level below.

    We did not see where the window came from, so we cannot claim a level
    was crossed. The menu bar shows the current state instead.
    """
    tracker = ThresholdTracker(DEFAULT_THRESHOLDS)

    assert tracker.update("bucket-b", "5h interval", 3) == []
    assert tracker.update("bucket-a", "5h interval", 40) == []


def test_an_already_spent_window_alerts_on_the_first_sighting():
    """The one exception to the baseline rule.

    A window that reads 0% is failing *right now* -- traffic on that key is
    broken -- so the user has to be told even though we did not watch it
    happen.
    """
    tracker = ThresholdTracker(DEFAULT_THRESHOLDS)

    assert tracker.update("bucket-a", "5h interval", 0) == [0]


def test_a_level_does_not_fire_again_while_it_stays_crossed():
    tracker = ThresholdTracker(DEFAULT_THRESHOLDS)

    tracker.update("bucket-b", "5h interval", 30)
    assert tracker.update("bucket-b", "5h interval", 20) == [25]

    # Wobble back and forth over the same level without a real recovery.
    assert tracker.update("bucket-b", "5h interval", 26) == []
    assert tracker.update("bucket-b", "5h interval", 24) == []


def test_a_level_fires_again_after_a_genuine_recovery():
    tracker = ThresholdTracker(DEFAULT_THRESHOLDS)

    tracker.update("bucket-b", "5h interval", 30)
    assert tracker.update("bucket-b", "5h interval", 20) == [25]

    # Back well above the level, then fall through it again.
    assert tracker.update("bucket-b", "5h interval", 40) == []
    assert tracker.update("bucket-b", "5h interval", 22) == [25]


def test_dropping_through_several_levels_reports_each_of_them_once():
    tracker = ThresholdTracker(DEFAULT_THRESHOLDS)

    tracker.update("bucket-b", "5h interval", 60)

    assert tracker.update("bucket-b", "5h interval", 3) == [25, 10, 5]

    # And they stay quiet afterwards.
    assert tracker.update("bucket-b", "5h interval", 2) == []


def test_the_exhaustion_level_is_reported_too():
    tracker = ThresholdTracker(DEFAULT_THRESHOLDS)

    tracker.update("bucket-a", "5h interval", 60)

    assert tracker.update("bucket-a", "5h interval", 0) == [25, 10, 5, 0]


def test_an_unlimited_window_never_fires():
    tracker = ThresholdTracker(DEFAULT_THRESHOLDS)

    assert tracker.update("bucket-a", "weekly", None) == []
    assert tracker.update("bucket-a", "weekly", None) == []


def test_two_windows_are_tracked_independently():
    tracker = ThresholdTracker(DEFAULT_THRESHOLDS)

    tracker.update("bucket-b", "5h interval", 30)
    assert tracker.update("bucket-b", "weekly", 30) == []

    assert tracker.update("bucket-b", "5h interval", 20) == [25]
    assert tracker.update("bucket-b", "weekly", 20) == [25]
