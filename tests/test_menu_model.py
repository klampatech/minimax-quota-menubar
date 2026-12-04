"""Menu content tests (platform independent)."""

from __future__ import annotations

from datetime import datetime, timezone

from mmquota.menu_model import build_menu, status_detail, status_title
from mmquota.models import KeyQuota, QuotaWindow
from mmquota.status import combined_status

NOW = datetime(2026, 12, 4, 6, 0, tzinfo=timezone.utc)


def _quota(label, percent, *, window="weekly", unlimited=False):
    return KeyQuota(
        label=label,
        windows=[
            QuotaWindow(
                name=window,
                remaining_percent=percent,
                unlimited=unlimited,
                exhausted=False,
                reset_at=NOW.replace(hour=11),
            )
        ],
    )


def test_menu_bar_title_shows_the_worst_percent():
    quotas = [_quota("a", 90), _quota("b", 47)]

    assert status_title(combined_status(quotas, now=NOW)) == "MM 47%"


def test_menu_bar_title_shows_unlimited():
    quotas = [_quota("a", None, unlimited=True)]

    assert status_title(combined_status(quotas, now=NOW)) == "MM ∞"


def test_menu_bar_title_shows_exhaustion():
    quota = KeyQuota(
        label="a",
        windows=[
            QuotaWindow(
                name="weekly",
                remaining_percent=0,
                unlimited=False,
                exhausted=True,
                reset_at=NOW,
            )
        ],
    )

    assert status_title(combined_status([quota], now=NOW)) == "MM !"


def test_menu_detail_explains_the_number():
    quotas = [_quota("b", 47)]

    assert status_detail(combined_status(quotas, now=NOW)) == "b weekly 47% left"


def test_menu_lists_every_key_and_window():
    quotas = [
        KeyQuota(
            label="bucket-a",
            windows=[
                QuotaWindow("5h interval", 100, False, False, NOW),
                QuotaWindow("weekly", None, True, False, None),
            ],
        ),
        KeyQuota(
            label="bucket-b",
            windows=[QuotaWindow("weekly", 47, False, False, NOW)],
        ),
    ]

    menu = build_menu(combined_status(quotas, now=NOW), quotas, now=NOW)

    titles = [item.title for item in menu]
    assert "bucket-a" in titles
    assert "bucket-b" in titles
    assert any("5h interval" in title for title in titles)
    assert any("weekly" in title for title in titles)


def test_menu_shows_unlimited_window_as_infinity():
    quota = KeyQuota(
        label="bucket-a",
        windows=[QuotaWindow("weekly", None, True, False, None)],
    )

    menu = build_menu(combined_status([quota], now=NOW), [quota], now=NOW)

    window_items = [item for item in menu if item.kind == "window"]
    assert "∞" in window_items[0].title
    assert window_items[0].subtitle == "unlimited"


def test_menu_shows_reset_countdown():
    quota = KeyQuota(
        label="bucket-a",
        windows=[
            QuotaWindow("weekly", 47, False, False, NOW.replace(hour=10, minute=26))
        ],
    )

    menu = build_menu(combined_status([quota], now=NOW), [quota], now=NOW)

    window_items = [item for item in menu if item.kind == "window"]
    assert "4h 26m" in window_items[0].subtitle


def test_menu_shows_errors():
    quotas = [_quota("a", 90)]

    menu = build_menu(
        combined_status(quotas, now=NOW), quotas, {"bucket-b": "HTTP 401"}, now=NOW
    )

    errors = [item for item in menu if item.kind == "error"]
    assert len(errors) == 1
    assert "bucket-b" in errors[0].title
    assert "401" in errors[0].title


def test_menu_ends_with_refresh_and_quit_actions():
    quotas = [_quota("a", 90)]

    menu = build_menu(combined_status(quotas, now=NOW), quotas, now=NOW)

    actions = [item.action for item in menu if item.kind == "action"]
    assert actions == ["refresh", "quit"]


def test_menu_starts_with_a_header():
    quotas = [_quota("a", 90)]

    menu = build_menu(combined_status(quotas, now=NOW), quotas, now=NOW)

    assert menu[0].kind == "header"
    assert menu[0].title == "a weekly 90% left"
