"""Shared fixtures for the MiniMax quota menubar test suite."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import pytest

FIXTURE_DIR = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURE_DIR / name).read_text())


def quota_payload(
    interval_percent,
    weekly_percent,
    interval_status=1,
    weekly_status=1,
):
    """A ``coding_plan/remains`` payload for the text-model row."""
    return {
        "model_remains": [
            {
                "model_name": "general",
                "start_time": 1796396400000,
                "end_time": 1796414400000,
                "current_interval_total_count": 0,
                "current_interval_usage_count": 0,
                "current_interval_status": interval_status,
                "current_interval_remaining_percent": interval_percent,
                "current_weekly_total_count": 0,
                "current_weekly_usage_count": 0,
                "current_weekly_status": weekly_status,
                "current_weekly_remaining_percent": weekly_percent,
                "weekly_start_time": 1795996800000,
                "weekly_end_time": 1796601600000,
            }
        ],
        "base_resp": {"status_code": 0, "status_msg": "success"},
    }


class FakeMenuItem:
    def __init__(self, title, callback=None, args=None):
        self.title = title
        self.callback = callback
        self.args = args or ()


class FakeMenu(list):
    """Mimics ``rumps.Menu`` closely enough to catch menu bugs.

    The real ``rumps.Menu`` behaves like a dict that *appends* to the
    underlying ``NSMenu`` on every ``update()``: ``Menu.add`` uses a
    sentinel key, so the "key already present" guard in
    ``Menu.__setitem__`` never fires and each item is appended again.
    ``clear()`` is the only way to empty it.

    A plain list would hide that behaviour, which is exactly how the
    duplicated dropdown rows shipped in the first place.
    """

    def update(self, iterable, **kwargs):
        for item in iterable:
            self.append(item)

    def clear(self):
        super().clear()


class FakeApp:
    def __init__(self, name="", quit_button="Quit"):
        self.name = name
        self.title = ""
        self.quit_button = quit_button
        self._menu = FakeMenu()
        self.ran = False
        # rumps adds its own default quit row when the app starts. The real
        # app disables that (``quit_button=None``) so there is exactly one
        # "Quit MiniMax Quota" row, which this app builds itself.
        self.default_quit_item = (
            None if quit_button is None else FakeMenuItem(quit_button)
        )

    @property
    def menu(self):
        return self._menu

    @menu.setter
    def menu(self, iterable):
        # rumps' ``App.menu`` setter calls ``Menu.update``, which appends.
        self._menu.update(iterable)

    def run(self):
        self.ran = True
        if self.default_quit_item is not None:
            self._menu.update([self.default_quit_item])


class RecordingSender:
    """A notification sender that records instead of posting.

    A unit test must never put a banner on the user's screen. The real
    ``osascript`` fallback would do exactly that -- it is presented
    ``as alert``, attributed to Script Editor -- and it runs on macOS.
    """

    def __init__(self):
        self.sent = []

    def send(self, notification):
        self.sent.append(notification)
        return True

    def is_authorized(self):
        return True


class FakeOperationQueue:
    """A stand-in for ``NSOperationQueue.mainQueue()`` that runs the block now.

    The real queue hands the block to the AppKit main thread
    asynchronously. On a Mac that means every assertion about the rendered
    menu runs before the render has happened -- the title is still empty
    and the menu is still the previous one. Running the block inline keeps
    the tests deterministic and still exercises the ``_on_main_thread``
    path the app actually uses.
    """

    @classmethod
    def mainQueue(cls):
        return cls()

    def addOperationWithBlock_(self, block):
        block()


@pytest.fixture
def fake_rumps(monkeypatch):
    """Install stub frameworks and reload the app module against them.

    Lets the menu bar app be tested on a machine without pyobjc -- and, on
    a machine WITH pyobjc, stops the real frameworks from taking over.
    """
    module = types.ModuleType("rumps")
    module.App = FakeApp
    module.MenuItem = FakeMenuItem
    module.separator = object()
    module.quit_application = lambda: None
    monkeypatch.setitem(sys.modules, "rumps", module)

    # No real notification framework in a unit test. On a Mac the real
    # ``UserNotifications`` framework needs a bundle to talk to and aborts
    # the interpreter without one ("bundleProxyForCurrentProcess is nil"),
    # which would take the whole test run down instead of failing a test.
    monkeypatch.setitem(
        sys.modules, "UserNotifications", types.ModuleType("UserNotifications")
    )

    import importlib

    import mmquota.app as app_module

    importlib.reload(app_module)

    # ``mmquota.app`` draws the menu on the AppKit main thread through
    # ``NSOperationQueue``, which dispatches asynchronously. On a Mac the
    # real Foundation is importable, so the real queue is picked up and
    # every assertion would run before the render has happened. Swap it
    # for one that runs the block inline.
    if app_module.operation_queue is not None:
        app_module.operation_queue = FakeOperationQueue.mainQueue()

    # Nothing in a unit test may post a real notification.
    from mmquota.notifier import NotificationCenter

    app_module.make_center = lambda: NotificationCenter(RecordingSender())

    return module


@pytest.fixture
def stubbed_poll(monkeypatch):
    """Patch the client so each key returns a scripted payload."""
    from mmquota.client import parse_quota_payload

    state = {"interval": 70, "weekly": 45}

    def _fake_fetch(api_key, label, base_url="", timeout=15.0):
        return parse_quota_payload(
            quota_payload(state["interval"], state["weekly"]), label
        )

    monkeypatch.setattr("mmquota.poller.fetch_quota", _fake_fetch)
    return state
