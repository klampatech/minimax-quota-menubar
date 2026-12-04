"""The menu content, as plain data.

Kept separate from the pyobjc renderer so the menu can be tested on any
platform (the CI box here is Linux) and so the rendering layer stays thin.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional, Sequence

from .format import format_bar, format_percent, format_until
from .models import KeyQuota
from .status import CombinedStatus


@dataclass(frozen=True)
class MenuItemSpec:
    """One row of the dropdown menu."""

    title: str
    subtitle: str = ""
    kind: str = "text"
    action: Optional[str] = None

    @property
    def is_separator(self) -> bool:
        return self.kind == "separator"


def status_title(status: CombinedStatus) -> str:
    """The short string shown in the menu bar itself."""
    if status.worst_label is None:
        return "MM —"
    if status.exhausted:
        return "MM !"
    if status.worst_percent is None:
        return "MM ∞"
    return f"MM {int(round(status.worst_percent))}%"


def status_detail(status: CombinedStatus) -> str:
    """A one-line explanation of what the menu bar number means."""
    if status.worst_label is None:
        return "no quota data"
    if status.exhausted:
        return f"{status.worst_label} {status.worst_window_name} exhausted"
    if status.worst_percent is None:
        return f"{status.worst_label} unlimited"
    return (
        f"{status.worst_label} {status.worst_window_name} "
        f"{int(round(status.worst_percent))}% left"
    )


def build_menu(
    status: CombinedStatus,
    quotas: Sequence[KeyQuota],
    errors: Optional[dict[str, str]] = None,
    now: Optional[datetime] = None,
) -> list[MenuItemSpec]:
    """Build the full dropdown menu for the current poll results."""
    if now is None:
        now = datetime.now(timezone.utc)

    items: list[MenuItemSpec] = []
    items.append(MenuItemSpec(status_detail(status), kind="header"))
    items.append(MenuItemSpec("", kind="separator"))

    for quota in quotas:
        items.append(MenuItemSpec(quota.label, kind="section"))
        for window in quota.windows:
            items.append(
                MenuItemSpec(
                    f"{window.name}  {format_bar(window.remaining_percent)}  "
                    f"{format_percent(window.remaining_percent)}",
                    subtitle=(
                        "unlimited"
                        if window.unlimited
                        else (
                            f"resets in {format_until(window.reset_at, now)}"
                            + (
                                f"  ·  {window.remaining_count}/{window.total_count} calls left"
                                if window.remaining_count is not None
                                else ""
                            )
                        )
                    ),
                    kind="window",
                )
            )
        items.append(MenuItemSpec("", kind="separator"))

    if errors:
        for label, message in errors.items():
            items.append(MenuItemSpec(f"{label}: {message}", kind="error"))
        items.append(MenuItemSpec("", kind="separator"))

    items.append(MenuItemSpec("Refresh now", kind="action", action="refresh"))
    items.append(MenuItemSpec("Quit MiniMax Quota", kind="action", action="quit"))
    return items
