"""The macOS menu bar app layer, exercised with a stubbed ``rumps``.

The stub in ``conftest.py`` stands in for ``rumps`` so the rendering and
the action wiring can be verified on any platform -- a Linux CI box that
cannot import pyobjc at all, and a Mac where the real frameworks are
installed and would otherwise take over.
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


def test_app_sets_the_menu_bar_title_from_the_worst_window(fake_rumps, stubbed_poll):
    app_module = sys.modules["mmquota.app"]
    app = app_module.QuotaApp(_config())

    app._refresh()

    assert app.title == "MM 45%"


def test_app_builds_a_menu_with_the_windows(fake_rumps, stubbed_poll):
    app_module = sys.modules["mmquota.app"]
    app = app_module.QuotaApp(_config())

    app._refresh()

    titles = [getattr(item, "title", "") for item in app.menu]
    assert any("bucket-a" in title for title in titles)
    assert any("5h interval" in title for title in titles)


def _actions(app):
    """The action names bound to the menu items.

    rumps 0.4.0's ``MenuItem`` has no ``args=`` parameter, so the app binds
    the action with ``functools.partial`` instead.
    """
    found = []
    for item in app.menu:
        callback = getattr(item, "callback", None)
        if callback is None:
            continue
        args = getattr(callback, "args", ())
        if args:
            found.append(args[0])
    return found


def test_app_menu_contains_refresh_and_quit_actions(fake_rumps, stubbed_poll):
    app_module = sys.modules["mmquota.app"]
    app = app_module.QuotaApp(_config())

    app._refresh()

    actions = _actions(app)
    assert "refresh" in actions
    assert "quit" in actions


def test_app_refresh_action_polls_again(fake_rumps, stubbed_poll):
    app_module = sys.modules["mmquota.app"]
    app = app_module.QuotaApp(_config())
    app._refresh()

    stubbed_poll["weekly"] = 12
    refresh_item = next(
        item
        for item in app.menu
        if getattr(item, "callback", None)
        and getattr(item.callback, "args", ())[:1] == ("refresh",)
    )
    refresh_item.callback()

    assert app.title == "MM 12%"


def test_app_quit_action_calls_quit_application(fake_rumps, stubbed_poll, monkeypatch):
    quit_calls = []
    monkeypatch.setattr(fake_rumps, "quit_application", lambda: quit_calls.append(True))
    app_module = sys.modules["mmquota.app"]
    app = app_module.QuotaApp(_config())
    app._refresh()

    quit_item = next(
        item
        for item in app.menu
        if getattr(item, "callback", None)
        and getattr(item.callback, "args", ())[:1] == ("quit",)
    )
    quit_item.callback()

    assert quit_calls == [True]
