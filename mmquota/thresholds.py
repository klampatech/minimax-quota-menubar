"""Threshold levels, severity classification and the crossing tracker.

Two related but distinct concepts live here:

* **Severity bands** (``classify``) describe where a window currently stands:
  ``ok`` / ``warn`` / ``critical`` / ``exhausted``.
* **Alert levels** (``DEFAULT_THRESHOLDS``) are the percentages at which the
  user wants to be told: 25%, 10%, 5% and 0% (spent).

They are deliberately separate — a window at 47% is still ``ok`` even though
the next alert level down is 25%.
"""

from __future__ import annotations

from typing import Iterable, Optional

#: Alert levels. Crossing one of these (going down) fires a notification.
DEFAULT_THRESHOLDS: tuple[int, ...] = (25, 10, 5, 0)

#: Upper bound of each severity band, as remaining percent.
SEVERITY_BANDS: tuple[tuple[float, str], ...] = (
    (50, "ok"),
    (25, "warn"),
    (0, "critical"),
)

#: A window that recovers must clear this many points above the level before
#: the level re-arms, so a window hovering on a boundary does not re-fire.
HYSTERESIS_POINTS = 5


def classify(percent: Optional[float]) -> str:
    """Return the severity band for a remaining-percent value.

    ``None`` means unlimited, which is always ``ok``. Zero remaining is
    ``exhausted``.
    """
    if percent is None:
        return "ok"
    if percent <= 0:
        return "exhausted"
    for bound, label in SEVERITY_BANDS:
        if percent >= bound:
            return label
    return "critical"


def crossed_thresholds(
    previous: Optional[float],
    current: Optional[float],
    thresholds: Iterable[int] = DEFAULT_THRESHOLDS,
) -> list[int]:
    """Levels crossed by a drop from ``previous`` to ``current``.

    A level ``t`` is crossed when the value moved from above ``t`` to at or
    below ``t``. Recovery (going up) never counts as a crossing.
    """
    if current is None:
        return []
    if previous is None:
        previous = 100.0
    return sorted(
        (t for t in thresholds if previous > t >= current),
        reverse=True,
    )


def level_name(level: str) -> str:
    """Human-readable name for a severity label."""
    return {
        "ok": "healthy",
        "warn": "low",
        "critical": "critical",
        "exhausted": "exhausted",
    }.get(level, level)


class ThresholdTracker:
    """Fires each threshold level once per window, and re-arms after recovery."""

    def __init__(
        self,
        thresholds: Iterable[int] = DEFAULT_THRESHOLDS,
        hysteresis: int = HYSTERESIS_POINTS,
    ) -> None:
        self.thresholds = tuple(sorted(thresholds, reverse=True))
        self.hysteresis = hysteresis
        self._previous: dict[tuple[str, str], Optional[float]] = {}
        self._fired: dict[tuple[str, str], set[int]] = {}

    def update(
        self,
        label: str,
        window: str,
        percent: Optional[float],
    ) -> list[int]:
        """Feed a new reading and return the levels newly crossed."""
        key = (label, window)
        previous = self._previous.get(key)
        fired = self._fired.setdefault(key, set())

        crossed = crossed_thresholds(previous, percent, self.thresholds)
        for level in crossed:
            if level not in fired:
                fired.add(level)

        if percent is not None:
            # Re-arm any level we have climbed clearly back above.
            for level in list(fired):
                if percent >= level + self.hysteresis:
                    fired.discard(level)

        self._previous[key] = percent
        return crossed

    def previous(self, label: str, window: str) -> Optional[float]:
        return self._previous.get((label, window))
