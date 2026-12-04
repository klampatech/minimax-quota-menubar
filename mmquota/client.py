"""MiniMax Token Plan quota client.

The only endpoint that answers "how much quota is left" without spending any is
the coding-plan remains endpoint::

    GET https://api.minimax.io/v1/coding_plan/remains
    Authorization: Bearer <token plan / subscription key>

It answers with one row per model category. Only the ``general`` row matters
for text models; ``video`` has its own counters.

Field semantics worth remembering (they are easy to get backwards):

* ``current_interval_remaining_percent`` / ``current_weekly_remaining_percent``
  are **remaining**, not used.
* ``status == 3`` means unlimited for that window.
* ``status == 2`` means the window is spent.
* ``current_interval_usage_count`` is ambiguous — on some keys it is the number
  of calls already made, on others it is the number of calls still available.
  We disambiguate it against ``remaining_percent``.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Optional

from .errors import QuotaAuthError, QuotaError
from .models import KeyQuota, QuotaWindow

#: International (global) endpoint. The CN endpoint is
#: ``https://api.minimaxi.com/v1/coding_plan/remains``.
DEFAULT_BASE_URL = "https://api.minimax.io"
QUOTA_PATH = "/v1/coding_plan/remains"

#: The model row that carries the text-model quota.
GENERAL_MODEL = "general"

#: Status codes MiniMax uses for a quota window.
STATUS_FINITE = 1
STATUS_SPENT = 2
STATUS_UNLIMITED = 3

#: Business status codes that mean "your key is not acceptable".
AUTH_STATUS_CODES = frozenset({1004, 1008, 2013})

#: How far a derived percentage may sit from the reported one and still count
#: as a match when disambiguating ``usage_count``.
PERCENT_TOLERANCE = 2.0


def _to_datetime(value: Any) -> Optional[datetime]:
    """Convert an epoch timestamp (seconds or milliseconds) to aware UTC."""
    if not isinstance(value, (int, float)) or value <= 0:
        return None
    seconds = value / 1000.0 if value > 1_000_000_000_000 else float(value)
    return datetime.fromtimestamp(seconds, tz=timezone.utc)


def _percent(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _count(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def _resolve_remaining_count(
    total: Optional[int],
    usage_count: Optional[int],
    remaining_percent: Optional[float],
) -> Optional[int]:
    """Work out whether ``usage_count`` was consumed or still available.

    The field name lies sometimes. The reported remaining percentage is the
    tie-breaker: whichever reading is consistent with it wins.
    """
    if not total or usage_count is None:
        return None
    if usage_count > total:
        usage_count = total
    if remaining_percent is None:
        return total - usage_count

    as_remaining = usage_count / total * 100.0
    as_used = (total - usage_count) / total * 100.0
    if abs(as_remaining - remaining_percent) <= PERCENT_TOLERANCE:
        return usage_count
    if abs(as_used - remaining_percent) <= PERCENT_TOLERANCE:
        return total - usage_count
    # Neither matched cleanly — trust the "usage" reading, it is the common case.
    return total - usage_count


def _build_window(
    name: str,
    *,
    status: Optional[int],
    remaining_percent: Optional[float],
    total_count: Optional[int],
    usage_count: Optional[int],
    end_time: Any,
) -> QuotaWindow:
    unlimited = status == STATUS_UNLIMITED
    exhausted = (not unlimited) and (
        status == STATUS_SPENT or remaining_percent == 0
    )
    return QuotaWindow(
        name=name,
        remaining_percent=None if unlimited else remaining_percent,
        unlimited=unlimited,
        exhausted=exhausted,
        reset_at=_to_datetime(end_time),
        total_count=total_count or None,
        remaining_count=_resolve_remaining_count(
            total_count, usage_count, remaining_percent
        ),
    )


def parse_quota_payload(payload: dict, label: str) -> KeyQuota:
    """Turn a ``coding_plan/remains`` response into a :class:`KeyQuota`."""
    if not isinstance(payload, dict):
        raise QuotaError(f"{label}: unexpected response type {type(payload).__name__}")

    base_resp = payload.get("base_resp") or {}
    status_code = base_resp.get("status_code")
    status_msg = base_resp.get("status_msg") or ""
    if status_code not in (None, 0):
        # MiniMax answers an invalid key with HTTP 200 and business code 1004
        # ("login fail"), so the transport status alone never tells you.
        if status_code in AUTH_STATUS_CODES:
            raise QuotaAuthError(
                f"{label}: MiniMax rejected the key ({status_code}): {status_msg}"
            )
        raise QuotaError(f"{label}: MiniMax error {status_code}: {status_msg}")

    rows = payload.get("model_remains")
    if not isinstance(rows, list) or not rows:
        raise QuotaError(f"{label}: no model_remains in response")

    general = next(
        (r for r in rows if isinstance(r, dict) and r.get("model_name") == GENERAL_MODEL),
        None,
    )
    if general is None:
        available = ", ".join(
            str(r.get("model_name")) for r in rows if isinstance(r, dict)
        )
        raise QuotaError(
            f"{label}: no 'general' quota row (saw: {available or 'none'})"
        )

    interval = _build_window(
        "5h interval",
        status=_count(general.get("current_interval_status")),
        remaining_percent=_percent(general.get("current_interval_remaining_percent")),
        total_count=_count(general.get("current_interval_total_count")),
        usage_count=_count(general.get("current_interval_usage_count")),
        end_time=general.get("end_time"),
    )
    weekly = _build_window(
        "weekly",
        status=_count(general.get("current_weekly_status")),
        remaining_percent=_percent(general.get("current_weekly_remaining_percent")),
        total_count=_count(general.get("current_weekly_total_count")),
        usage_count=_count(general.get("current_weekly_usage_count")),
        end_time=general.get("weekly_end_time"),
    )

    return KeyQuota(label=label, windows=[interval, weekly])


def quota_url(base_url: str = DEFAULT_BASE_URL) -> str:
    """Normalise a configured base URL into the quota endpoint."""
    base = (base_url or DEFAULT_BASE_URL).rstrip("/")
    if base.endswith("/v1"):
        base = base[: -len("/v1")]
    if base.endswith("/anthropic"):
        base = base[: -len("/anthropic")]
    return f"{base}{QUOTA_PATH}"


def fetch_quota(
    api_key: str,
    label: str,
    base_url: str = DEFAULT_BASE_URL,
    timeout: float = 15.0,
) -> KeyQuota:
    """Fetch and parse the quota for one API key."""
    if not api_key:
        raise QuotaError(f"{label}: no API key configured")
    request = urllib.request.Request(
        quota_url(base_url),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
        except Exception:  # pragma: no cover - body already consumed
            pass
        if exc.code in (401, 403):
            raise QuotaAuthError(
                f"{label}: HTTP {exc.code} — key rejected "
                f"(needs a Token Plan / subscription key). {detail}"
            ) from exc
        raise QuotaError(f"{label}: HTTP {exc.code} from MiniMax. {detail}") from exc
    except urllib.error.URLError as exc:
        raise QuotaError(f"{label}: could not reach MiniMax: {exc.reason}") from exc
    except TimeoutError as exc:
        raise QuotaError(f"{label}: timed out talking to MiniMax") from exc

    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise QuotaError(f"{label}: MiniMax returned non-JSON: {body[:200]}") from exc

    return parse_quota_payload(payload, label)
