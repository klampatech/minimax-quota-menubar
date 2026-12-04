"""Read quota from the local minimax-key-proxy instead of MiniMax directly.

The proxy (``/home/kyle/.hermes/scripts/minimax-key-proxy.py``) already polls
every key in the pool and publishes their quota state at ``/v1/keys``::

    GET http://<proxy-host>:8789/v1/keys

Pointing the menu bar app at that means the API keys never have to be copied
onto the machine running the GUI — the proxy talks to MiniMax, the app talks
to the proxy.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Optional, Sequence

from .errors import QuotaError
from .models import KeyQuota, QuotaWindow


def proxy_url(base_url: str) -> str:
    """Normalise a proxy base URL into the keys endpoint."""
    base = (base_url or "").rstrip("/")
    return f"{base}/v1/keys"


def _parse_iso(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    text = value.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def parse_proxy_keys(payload: dict, labels: Sequence[str]) -> list[KeyQuota]:
    """Turn the proxy's ``/v1/keys`` payload into labelled quotas."""
    if not isinstance(payload, dict):
        raise QuotaError(f"proxy returned {type(payload).__name__}, expected JSON object")

    keys = payload.get("keys")
    if not isinstance(keys, list) or not keys:
        raise QuotaError("proxy returned no keys")

    quotas: list[KeyQuota] = []
    for index, entry in enumerate(keys):
        if not isinstance(entry, dict):
            continue
        if index < len(labels):
            label = labels[index]
        else:
            label = f"key {index + 1}"

        interval_percent = entry.get("quota_interval_remaining_pct")
        weekly_percent = entry.get("quota_weekly_remaining_pct")

        interval = QuotaWindow(
            name="5h interval",
            remaining_percent=(
                float(interval_percent) if isinstance(interval_percent, (int, float)) else None
            ),
            unlimited=False,
            exhausted=interval_percent == 0,
            reset_at=_parse_iso(entry.get("quota_interval_resets_at")),
        )
        weekly = QuotaWindow(
            name="weekly",
            remaining_percent=(
                float(weekly_percent) if isinstance(weekly_percent, (int, float)) else None
            ),
            unlimited=False,
            exhausted=weekly_percent == 0,
            reset_at=_parse_iso(entry.get("quota_weekly_resets_at")),
        )
        quotas.append(KeyQuota(label=label, windows=[interval, weekly]))

    if not quotas:
        raise QuotaError("proxy returned no usable key entries")
    return quotas


def fetch_proxy_quota(
    base_url: str,
    labels: Sequence[str] = (),
    timeout: float = 15.0,
) -> list[KeyQuota]:
    """Fetch the quota state for every key the proxy manages."""
    request = urllib.request.Request(
        proxy_url(base_url),
        headers={"Accept": "application/json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise QuotaError(f"proxy returned HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise QuotaError(f"could not reach the proxy at {base_url}: {exc.reason}") from exc
    except TimeoutError as exc:
        raise QuotaError(f"timed out talking to the proxy at {base_url}") from exc

    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise QuotaError(f"proxy returned non-JSON: {body[:200]}") from exc

    return parse_proxy_keys(payload, labels)
