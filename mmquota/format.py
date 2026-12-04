"""Formatting helpers for the menu bar and the dropdown menu."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

FILLED = "█"
EMPTY = "░"
UNLIMITED = "∞"


def format_bar(percent: Optional[float], width: int = 10) -> str:
    """Render a remaining-quota bar.

    ``percent`` is remaining (100 = full). ``None`` means unlimited.
    """
    if percent is None:
        return UNLIMITED
    clamped = max(0.0, min(100.0, float(percent)))
    filled = int(round(clamped / 100.0 * width))
    return FILLED * filled + EMPTY * (width - filled)


def format_until(target: Optional[datetime], now: Optional[datetime] = None) -> str:
    """Human-readable time until ``target``."""
    if target is None:
        return "—"
    if now is None:
        now = datetime.now(timezone.utc)
    seconds = (target - now).total_seconds()
    if seconds <= 0:
        return "now"
    minutes = int(seconds // 60)
    days, minutes = divmod(minutes, 24 * 60)
    hours, minutes = divmod(minutes, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def format_percent(percent: Optional[float]) -> str:
    if percent is None:
        return UNLIMITED
    if float(percent).is_integer():
        return f"{int(percent)}%"
    return f"{percent:.1f}%"
