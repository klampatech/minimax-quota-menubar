"""Choosing a notification backend.

The rumps backend has to win on macOS: Apple's ``NSUserNotificationCenter``
is the modern API, but it is the only one that actually delivers on
macOS 26.2 — wait, the other way round. The rumps backend
(``NSUserNotification``) is the one that delivers on macOS 26.2, where the
modern framework fails with ``UNErrorDomain Code=1``.
"""

from __future__ import annotations

import sys

from mmquota.notifier import (
    MacOSNotificationSender,
    Notification,
    RumpsNotificationSender,
    UserNotificationsSender,
    default_sender,
)


def _hide(monkeypatch, name):
    """Make ``import name`` fail, whatever is installed."""
    monkeypatch.setitem(sys.modules, name, None)


def test_rumps_is_preferred_over_the_modern_framework(monkeypatch):
    monkeypatch.setitem(sys.modules, "rumps", object())

    assert isinstance(default_sender(), RumpsNotificationSender)


def test_the_modern_framework_is_used_when_rumps_is_missing(monkeypatch):
    _hide(monkeypatch, "rumps")
    monkeypatch.setitem(sys.modules, "UserNotifications", object())

    assert isinstance(default_sender(), UserNotificationsSender)


def test_the_fallback_is_used_when_nothing_is_available(monkeypatch):
    _hide(monkeypatch, "rumps")
    _hide(monkeypatch, "UserNotifications")

    assert isinstance(default_sender(), MacOSNotificationSender)


def test_a_failing_notification_never_raises(monkeypatch):
    """A broken notification backend must not take the menu bar app down."""
    import types

    module = types.ModuleType("rumps")

    def boom(*args, **kwargs):
        raise RuntimeError("notification failed")

    module.notification = boom
    monkeypatch.setitem(sys.modules, "rumps", module)

    RumpsNotificationSender().send(Notification(title="t", body="b"))
