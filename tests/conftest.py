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


@pytest.fixture
def fake_rumps(monkeypatch):
    """Install a stub ``rumps`` module and reload the app module against it.

    Lets the menu bar app be tested on a machine without pyobjc.
    """
    module = types.ModuleType("rumps")
    module.App = FakeApp
    module.MenuItem = FakeMenuItem
    module.separator = object()
    module.quit_application = lambda: None
    monkeypatch.setitem(sys.modules, "rumps", module)

    import importlib

    import mmquota.app as app_module

    importlib.reload(app_module)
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
