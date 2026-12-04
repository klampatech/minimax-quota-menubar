"""Polling loop: fetch all keys, fire threshold alerts, publish a status.

Kept free of any macOS-specific imports so it can be unit tested on any OS.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Optional, Sequence

from .client import fetch_quota
from .config import Config, KeyConfig, SOURCE_PROXY
from .errors import QuotaError
from .models import KeyQuota
from .notifier import (
    MacOSNotificationSender,
    Notification,
    NotificationCenter,
    format_alert,
)
from .proxy_source import fetch_proxy_quota
from .status import CombinedStatus, combined_status
from .thresholds import ThresholdTracker

log = logging.getLogger("mmquota.poller")

StatusCallback = Callable[[CombinedStatus], None]


@dataclass
class PollResult:
    """Outcome of one polling pass."""

    quotas: list[KeyQuota]
    errors: dict[str, str]
    status: CombinedStatus
    alerts: list[Notification]


def poll(
    config: Config,
    tracker: ThresholdTracker,
    center: Optional[NotificationCenter] = None,
    now: Optional[datetime] = None,
) -> PollResult:
    """Fetch every configured key and work out which alert levels were crossed."""
    if now is None:
        now = datetime.now(timezone.utc)

    quotas: list[KeyQuota] = []
    errors: dict[str, str] = {}

    if config.source == SOURCE_PROXY:
        try:
            quotas.extend(
                fetch_proxy_quota(config.proxy_url, config.key_labels)
            )
        except QuotaError as exc:
            errors["proxy"] = str(exc)
            log.warning("proxy quota fetch failed: %s", exc)
    else:
        for key in config.keys:
            api_key = key.resolve()
            if not api_key:
                errors[key.label] = "no API key configured"
                continue
            try:
                quotas.append(
                    fetch_quota(api_key, key.label, base_url=key.base_url)
                )
            except QuotaError as exc:
                errors[key.label] = str(exc)
                log.warning("quota fetch failed for %s: %s", key.label, exc)

    status = combined_status(quotas, now=now)
    alerts = build_alerts(quotas, tracker, center)
    return PollResult(quotas=quotas, errors=errors, status=status, alerts=alerts)


def build_alerts(
    quotas: Sequence[KeyQuota],
    tracker: ThresholdTracker,
    center: Optional[NotificationCenter] = None,
) -> list[Notification]:
    """Compare every window against the tracker and notify on new crossings."""
    alerts: list[Notification] = []
    for quota in quotas:
        for window in quota.windows:
            if window.unlimited:
                tracker.update(quota.label, window.name, None)
                continue
            crossed = tracker.update(quota.label, window.name, window.remaining_percent)
            if not crossed:
                continue
            # One poll can cross several levels at once (a window that
            # was already low when the app started crosses them all in
            # the first reading). Announce the most severe one only —
            # one banner per window per poll, not one per level.
            level = min(crossed)
            notification = Notification(
                title="MiniMax quota alert",
                body=format_alert(
                    quota.label,
                    window.name,
                    window.remaining_percent,
                    f"{level}%",
                    exhausted=window.exhausted,
                ),
                sound="Basso" if window.exhausted else None,
            )
            alerts.append(notification)
            if center is not None:
                center.notify(notification)
    return alerts


def make_center() -> NotificationCenter:
    from .notifier import default_sender

    return NotificationCenter(default_sender())
