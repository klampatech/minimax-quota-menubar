"""Data model for quota windows and per-key quota snapshots."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass(frozen=True)
class QuotaWindow:
    """One independently-exhausting quota window (5h rolling or weekly)."""

    name: str
    remaining_percent: Optional[float]
    unlimited: bool
    exhausted: bool
    reset_at: Optional[datetime]
    total_count: Optional[int] = None
    remaining_count: Optional[int] = None

    @property
    def is_constrained(self) -> bool:
        """True when this window can actually run out (i.e. is not unlimited)."""
        return not self.unlimited


@dataclass(frozen=True)
class KeyQuota:
    """Quota snapshot for a single API key."""

    label: str
    windows: list[QuotaWindow]

    @property
    def constrained_windows(self) -> list[QuotaWindow]:
        return [w for w in self.windows if w.is_constrained]
