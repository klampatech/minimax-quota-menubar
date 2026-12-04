"""Cross-key status aggregation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional, Sequence

from .models import KeyQuota, QuotaWindow
from .thresholds import classify


@dataclass(frozen=True)
class CombinedStatus:
    """The worst quota position across every configured key."""

    worst_percent: Optional[float]
    worst_label: Optional[str]
    worst_window_name: Optional[str]
    level: str
    exhausted: bool
    reset_at: Optional[datetime]
    quotas: Sequence[KeyQuota]

    @property
    def summary(self) -> str:
        if self.worst_label is None:
            return "no quota data"
        if self.exhausted:
            return f"{self.worst_label} {self.worst_window_name} exhausted"
        if self.worst_percent is None:
            return f"{self.worst_label} unlimited"
        return f"{self.worst_label} {self.worst_window_name} {int(round(self.worst_percent))}%"


def _window_rank(window: QuotaWindow) -> tuple:
    """Sort key for "which window is closest to running out".

    Exhausted first, then lowest remaining percent, then unlimited last.
    """
    if window.exhausted:
        return (0, 0.0, 0)
    if window.unlimited:
        return (2, 100.0, 0)
    return (1, window.remaining_percent if window.remaining_percent is not None else 0.0, 0)


def worst_window(quota: KeyQuota) -> Optional[QuotaWindow]:
    """The window of one key that is closest to exhaustion."""
    candidates = quota.constrained_windows
    if not candidates:
        return None
    return min(candidates, key=_window_rank)


def combined_status(
    quotas: Sequence[KeyQuota],
    now: Optional[datetime] = None,
) -> CombinedStatus:
    """Fold every key's quota into a single worst-case view."""
    if now is None:
        now = datetime.now(timezone.utc)

    worst: Optional[QuotaWindow] = None
    worst_label: Optional[str] = None

    for quota in quotas:
        candidate = worst_window(quota)
        if candidate is None:
            continue
        if worst is None or _window_rank(candidate) < _window_rank(worst):
            worst = candidate
            worst_label = quota.label

    if worst is None:
        # No constrained window anywhere. If we saw keys at all they are all
        # unlimited; only a completely empty result set is "no data".
        if quotas:
            return CombinedStatus(
                worst_percent=None,
                worst_label=quotas[0].label,
                worst_window_name=None,
                level="ok",
                exhausted=False,
                reset_at=None,
                quotas=list(quotas),
            )
        return CombinedStatus(
            worst_percent=None,
            worst_label=None,
            worst_window_name=None,
            level="ok",
            exhausted=False,
            reset_at=None,
            quotas=list(quotas),
        )

    percent = worst.remaining_percent
    return CombinedStatus(
        worst_percent=percent,
        worst_label=worst_label,
        worst_window_name=worst.name,
        level=classify(percent),
        exhausted=worst.exhausted,
        reset_at=worst.reset_at,
        quotas=list(quotas),
    )
