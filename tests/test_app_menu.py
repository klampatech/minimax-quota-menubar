"""The dropdown must not grow a copy every time the quota is refreshed.

This is the bug that shipped: rumps' ``App.menu`` setter calls
``Menu.update``, which *appends* to the underlying ``NSMenu`` rather than
replacing it, and ``Menu.add`` keys items by a sentinel so the "key already
exists" guard never fires. Every poll therefore left another full copy of
the menu on screen -- four copies after four polls, with the reset
countdown differing between them.

The fix is to clear the menu before rebuilding it. ``FakeMenu`` in
``conftest.py`` reproduces the append behaviour, so this test would have
caught the shipped bug.
"""

from __future__ import annotations

import sys

from mmquota.config import Config, KeyConfig


def _config():
    return Config(
        keys=[KeyConfig(label="bucket-a", api_key="sk-test-a")],
        thresholds=(25, 10, 5, 0),
        interval_seconds=120,
    )


def _titles(app):
    return [getattr(item, "title", "") for item in app.menu]


def test_refreshing_does_not_duplicate_the_menu_rows(fake_rumps, stubbed_poll):
    app_module = sys.modules["mmquota.app"]
    app = app_module.QuotaApp(_config())

    app._refresh()
    first = _titles(app)

    for _ in range(5):
        app._refresh()

    assert _titles(app) == first


def test_refreshing_does_not_duplicate_the_quota_blocks(fake_rumps, stubbed_poll):
    """The same block must not appear twice after a refresh."""
    app_module = sys.modules["mmquota.app"]
    app = app_module.QuotaApp(_config())

    app._refresh()
    app._refresh()
    app._refresh()

    titles = _titles(app)
    bucket_rows = [title for title in titles if "bucket-a" in title]

    assert len(bucket_rows) == len(set(bucket_rows))
    assert len(bucket_rows) == 2  # 5h interval + weekly


def test_there_is_exactly_one_quit_row(fake_rumps, stubbed_poll):
    """rumps adds its own default quit row unless it is disabled.

    With both the rumps default and the app's own row the dropdown showed
    two quit entries.
    """
    app_module = sys.modules["mmquota.app"]
    app = app_module.QuotaApp(_config())

    app._refresh()

    quit_rows = [title for title in _titles(app) if title.lower().startswith("quit")]
    assert len(quit_rows) == 1


def test_the_app_does_not_use_the_rumps_default_quit_button(fake_rumps):
    app_module = sys.modules["mmquota.app"]
    app = app_module.QuotaApp(_config())

    assert app.quit_button is None


def test_the_menu_is_cleared_before_it_is_rebuilt(fake_rumps, stubbed_poll):
    """The clear has to happen on the menu rumps actually shows."""
    app_module = sys.modules["mmquota.app"]
    app = app_module.QuotaApp(_config())

    cleared = []
    original = app._menu.clear

    def _tracking_clear():
        cleared.append(True)
        original()

    app._menu.clear = _tracking_clear
    app._refresh()

    assert cleared, "the menu was never cleared before being rebuilt"


def test_the_app_asks_for_notification_permission_after_launch(fake_rumps, stubbed_poll):
    """The prompt has to be requested once the app is actually up.

    Asking before ``NSApplication`` finishes launching is silently ignored
    by macOS, so the prompt never appears and every alert has to fall back
    to ``osascript`` (attributed to Script Editor).
    """
    app_module = sys.modules["mmquota.app"]
    app = app_module.QuotaApp(_config())

    asked = []

    class _Center:
        def notify(self, notification):
            return True

        def request_authorization(self):
            asked.append(True)

    app.center = _Center()
    timer = app._ask_for_notification_permission(delay=0.0)
    timer.join(timeout=5)

    assert asked, "the app never asked for notification permission"


def test_the_app_asks_for_permission_again_until_it_is_granted(monkeypatch):
    """macOS shows the prompt once per bundle identifier.

    If the user dismisses it, the app has to ask again on the next poll,
    otherwise it stays unauthorised for good and every banner falls back
    to ``osascript``.
    """
    from mmquota import app as app_module

    asked = []

    class _Center:
        def __init__(self, allowed):
            self.allowed = allowed

        def notifications_authorized(self):
            return self.allowed

        def request_authorization(self):
            asked.append(True)

    instance = app_module.QuotaApp.__new__(app_module.QuotaApp)

    instance.center = _Center(False)
    instance._ensure_notification_permission()
    assert len(asked) == 1, "an unauthorised app must ask again"

    instance.center = _Center(True)
    instance._ensure_notification_permission()
    assert len(asked) == 1, "an authorised app must not keep asking"
