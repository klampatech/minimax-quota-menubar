"""The macOS app's run loop and main-thread UI discipline.

Exercised against a stubbed ``rumps`` so it runs on any OS.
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


class FakeOperationQueue:
    """Stands in for ``NSOperationQueue.mainQueue()``."""

    def __init__(self):
        self.blocks = []

    @staticmethod
    def mainQueue():
        return FakeOperationQueue()

    def addOperationWithBlock_(self, block):
        self.blocks.append(block)


def test_run_starts_the_app_and_schedules_the_next_poll(fake_rumps, monkeypatch):
    app_module = sys.modules["mmquota.app"]
    scheduled = []
    monkeypatch.setattr(app_module.QuotaApp, "_refresh", lambda self: None)
    monkeypatch.setattr(
        app_module.QuotaApp, "_schedule", lambda self: scheduled.append(True)
    )

    app = app_module.QuotaApp(_config())
    app.run()

    assert app.ran is True
    assert scheduled == [True]


def test_refresh_renders_on_the_main_thread(fake_rumps, stubbed_poll, monkeypatch):
    """AppKit forbids touching UI off the main thread."""
    app_module = sys.modules["mmquota.app"]
    app = app_module.QuotaApp(_config())

    queue = FakeOperationQueue()
    monkeypatch.setattr(app_module, "operation_queue", queue, raising=False)

    app._refresh()

    # The title must not have been set inline; it must be deferred.
    assert app.title == ""
    assert len(queue.blocks) == 1


def test_the_deferred_update_sets_the_title(fake_rumps, stubbed_poll, monkeypatch):
    app_module = sys.modules["mmquota.app"]
    app = app_module.QuotaApp(_config())

    queue = FakeOperationQueue()
    monkeypatch.setattr(app_module, "operation_queue", queue, raising=False)

    app._refresh()
    queue.blocks[0]()

    assert app.title == "MM 45%"


def test_refresh_polls_before_rendering(fake_rumps, stubbed_poll, monkeypatch):
    app_module = sys.modules["mmquota.app"]
    app = app_module.QuotaApp(_config())

    stubbed_poll["weekly"] = 12
    app._refresh()

    assert app.title == "MM 12%"


def test_tick_schedules_itself_again_even_after_a_failure(fake_rumps, stubbed_poll, monkeypatch):
    app_module = sys.modules["mmquota.app"]
    app = app_module.QuotaApp(_config())

    calls = []
    monkeypatch.setattr(app_module.QuotaApp, "_schedule", lambda self: calls.append(True))

    def _boom(self):
        raise RuntimeError("network down")

    monkeypatch.setattr(app_module.QuotaApp, "_refresh", _boom)
    app._tick()

    assert calls == [True]
