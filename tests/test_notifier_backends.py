"""Choosing a notification backend.

Measured on a real MacBook (macOS 26.2, arm64):

* The legacy ``NSUserNotification`` API that ``rumps`` wraps **does**
  present a banner attributed to this app -- ``Presenting
  <NotificationRecord app:"com.klampatech.mmquota">`` -- as long as the
  bundle's code signature verifies. The ``dropping msg 101 app not found``
  failures that ruled it out earlier came from an unsealed bundle, not
  from the API being deprecated. It needs no permission prompt, so it is
  the default backend.
* The modern ``UserNotifications`` framework delivers banners attributed to
  this app too -- but only once the user has granted permission. Until
  then every call fails with ``UNErrorDomain Code=1``.
* ``osascript -e 'display notification ...'`` **is** presented
  (``Presenting ... as alert``), attributed to Script Editor. It is the
  last resort in the chain.

The chain is ``rumps`` -> modern -> ``osascript``. ``rumps.notification``
returns as soon as the notification is handed to Notification Center, so
it cannot report whether macOS actually put a banner on screen. The
fallbacks are therefore reached when the post itself fails -- not when
macOS merely declines to banner a repeat of an alert it already showed.

These tests must behave the same on a Mac and on a Linux CI box, so they
control whether ``rumps`` and ``UserNotifications`` are importable
instead of relying on what happens to be installed. Getting that wrong is
how a suite can be green on CI and red on the machine the app actually
runs on.
"""

from __future__ import annotations

import sys
import types

from mmquota.notifier import (
    AdaptiveNotificationSender,
    MacOSNotificationSender,
    Notification,
    RumpsNotificationSender,
    UserNotificationsSender,
    default_sender,
)


def _hide(monkeypatch, name):
    """Make ``import name`` fail, whatever is installed."""
    monkeypatch.setitem(sys.modules, name, None)


def _provide(monkeypatch, name):
    """Make ``import name`` succeed, whatever is installed.

    ``monkeypatch.delitem(sys.modules, name)`` does NOT do this: the
    module is still findable on the import path, so ``import name`` keeps
    working. A test that meant to hide ``rumps`` on a Mac therefore did
    not hide it.
    """
    monkeypatch.setitem(sys.modules, name, types.ModuleType(name))


def test_the_default_chain_is_rumps_then_modern_then_osascript(monkeypatch):
    """The whole chain, in order, with every backend importable.

    The legacy backend is first because it is the only one that needs no
    permission prompt and still carries this app's own attribution.
    """
    _provide(monkeypatch, "rumps")
    _provide(monkeypatch, "UserNotifications")

    sender = default_sender()

    assert isinstance(sender, AdaptiveNotificationSender)
    assert isinstance(sender.primary, RumpsNotificationSender)
    assert isinstance(sender.fallback, AdaptiveNotificationSender)
    assert isinstance(sender.fallback.primary, UserNotificationsSender)
    assert isinstance(sender.fallback.fallback, MacOSNotificationSender)


def test_the_fallback_delivers_when_the_modern_framework_declines():
    """An unauthorised app must still put a banner on screen."""

    class _Declining:
        def send(self, notification):
            return False

    class _Accepting:
        def send(self, notification):
            return True

    sender = AdaptiveNotificationSender(_Declining(), _Accepting())

    assert sender.send(Notification(title="t", body="b")) is True


def test_the_fallback_is_tried_when_the_primary_raises():
    class _Exploding:
        def send(self, notification):
            raise RuntimeError("boom")

    class _Accepting:
        def send(self, notification):
            return True

    sender = AdaptiveNotificationSender(_Exploding(), _Accepting())

    assert sender.send(Notification(title="t", body="b")) is True


def test_the_primary_is_used_when_it_accepts():
    class _Accepting:
        def send(self, notification):
            return True

    class _Recording:
        def __init__(self):
            self.calls = 0

        def send(self, notification):
            self.calls += 1
            return True

    fallback = _Recording()
    sender = AdaptiveNotificationSender(_Accepting(), fallback)

    assert sender.send(Notification(title="t", body="b")) is True
    assert fallback.calls == 0


def test_the_authorization_request_reaches_the_primary():
    """Without this the system prompt never appears."""

    class _Primary:
        def __init__(self):
            self.asked = False

        def send(self, notification):
            return True

        def request_authorization(self):
            self.asked = True

    primary = _Primary()
    AdaptiveNotificationSender(primary, MacOSNotificationSender()).request_authorization()

    assert primary.asked is True


def test_a_failing_notification_never_raises(monkeypatch):
    """A broken notification backend must not take the menu bar app down."""
    import types

    module = types.ModuleType("rumps")

    def boom(*args, **kwargs):
        raise RuntimeError("notification failed")

    module.notification = boom
    monkeypatch.setitem(sys.modules, "rumps", module)

    RumpsNotificationSender().send(Notification(title="t", body="b"))


def test_the_modern_backend_posts_a_real_request(monkeypatch):
    """``UserNotificationsSender`` must actually be able to post a banner.

    Without a ``send`` method the modern backend was dead code: every call
    raised ``AttributeError`` and the adaptive sender silently fell through
    to the ``osascript`` fallback, so the banner was never attributed to
    this app.
    """
    import types

    class _Content:
        def __init__(self):
            self.title = None
            self.body = None
            self.sound = None

        @classmethod
        def alloc(cls):
            return cls()

        def init(self):
            return self

        def setTitle_(self, value):
            self.title = value

        def setBody_(self, value):
            self.body = value

        def setSound_(self, value):
            self.sound = value

    class _Request:
        @staticmethod
        def requestWithIdentifier_content_trigger_(identifier, content, trigger):
            return ("request", identifier, content, trigger)

    class _Center:
        def __init__(self):
            self.added = []

        def getNotificationSettingsWithCompletionHandler_(self, handler):
            settings = types.SimpleNamespace(
                authorizationStatus=lambda: UserNotificationsSender.AUTHORIZED
            )
            handler(settings)

        def addNotificationRequest_withCompletionHandler_(self, request, handler):
            self.added.append(request)
            handler(None)

    center = _Center()
    module = types.ModuleType("UserNotifications")
    module.UNMutableNotificationContent = _Content
    module.UNNotificationRequest = _Request
    module.UNNotificationSound = types.SimpleNamespace(defaultSound=lambda: "sound")
    module.UNUserNotificationCenter = types.SimpleNamespace(
        currentNotificationCenter=lambda: center
    )
    monkeypatch.setitem(sys.modules, "UserNotifications", module)

    sender = UserNotificationsSender()
    assert sender.send(Notification(title="Quota low", body="5% left")) is True
    assert len(center.added) == 1

    kind, identifier, content, trigger = center.added[0]
    assert kind == "request"
    assert identifier.startswith("mmquota-")
    assert content.title == "Quota low"
    assert content.body == "5% left"


def test_the_modern_backend_declines_when_not_authorised(monkeypatch):
    """An unauthorised app must return False so the fallback takes over."""
    import types

    class _Center:
        def getNotificationSettingsWithCompletionHandler_(self, handler):
            settings = types.SimpleNamespace(
                authorizationStatus=lambda: UserNotificationsSender.NOT_DETERMINED
            )
            handler(settings)

    module = types.ModuleType("UserNotifications")
    monkeypatch.setitem(sys.modules, "UserNotifications", module)

    sender = UserNotificationsSender()
    sender._center = lambda: _Center()

    assert sender.send(Notification(title="t", body="b")) is False


def test_requesting_permission_survives_a_framework_that_has_no_enum_class(monkeypatch):
    """pyobjc has no ``UNAuthorizationOption`` class.

    The constants are module-level. An earlier version imported the enum
    class, the ImportError was swallowed, and the app never asked for
    notification permission at all -- so every alert fell back to
    ``osascript`` and was attributed to Script Editor.
    """
    import types

    calls = {}

    class _Center:
        def requestAuthorizationWithOptions_completionHandler_(self, options, handler):
            calls["options"] = options
            calls["handler"] = handler

    fake = types.ModuleType("UserNotifications")
    fake.UNAuthorizationOptionAlert = 4
    fake.UNAuthorizationOptionSound = 2
    fake.UNUserNotificationCenter = types.SimpleNamespace(
        currentNotificationCenter=lambda: _Center()
    )
    monkeypatch.setitem(sys.modules, "UserNotifications", fake)

    sender = UserNotificationsSender()
    sender.request_authorization()

    assert "options" in calls, "the permission request never reached macOS"
    assert calls["options"] == 6, "expected Alert (4) | Sound (2)"


def test_requesting_permission_survives_a_missing_framework(monkeypatch):
    """A missing framework must not raise."""
    monkeypatch.setitem(sys.modules, "UserNotifications", None)

    sender = UserNotificationsSender()
    sender.request_authorization()  # must not raise


def test_the_center_reports_whether_notifications_are_allowed():
    """The app uses this to decide whether to ask again."""
    from mmquota.notifier import NotificationCenter

    class _Stub:
        def __init__(self, allowed):
            self.allowed = allowed

        def is_authorized(self):
            return self.allowed

        def send(self, notification):
            return True

    assert NotificationCenter(_Stub(True)).notifications_authorized() is True
    assert NotificationCenter(_Stub(False)).notifications_authorized() is False


def test_a_sender_without_the_concept_counts_as_allowed():
    """Otherwise the app would ask for permission forever."""
    from mmquota.notifier import NotificationCenter

    class _Bare:
        def send(self, notification):
            return True

    assert NotificationCenter(_Bare()).notifications_authorized() is True


def test_the_adaptive_sender_delegates_the_authorisation_check():
    from mmquota.notifier import AdaptiveNotificationSender

    class _Primary:
        def __init__(self, allowed):
            self.allowed = allowed

        def is_authorized(self):
            return self.allowed

        def send(self, notification):
            return True

    class _Fallback:
        def send(self, notification):
            return True

    assert AdaptiveNotificationSender(_Primary(True), _Fallback()).is_authorized() is True
    assert AdaptiveNotificationSender(_Primary(False), _Fallback()).is_authorized() is False


def test_the_osascript_fallback_always_counts_as_allowed():
    from mmquota.notifier import MacOSNotificationSender

    assert MacOSNotificationSender().is_authorized() is True


def test_a_provisional_primary_also_uses_the_visible_fallback():
    """Provisional notifications are delivered quietly -- no banner.

    So the visible fallback has to fire too, otherwise a quota alert
    never reaches the user.
    """
    from mmquota.notifier import AdaptiveNotificationSender, Notification

    sent = []

    class _Provisional:
        def is_authorized(self):
            return True

        def is_provisional(self):
            return True

        def send(self, notification):
            sent.append("primary")
            return True

    class _Fallback:
        def send(self, notification):
            sent.append("fallback")
            return True

    sender = AdaptiveNotificationSender(_Provisional(), _Fallback())
    assert sender.send(Notification(title="t", body="b")) is True
    assert sent == ["primary", "fallback"]


def test_a_fully_authorised_primary_does_not_use_the_fallback():
    """Otherwise every alert would show up twice."""
    from mmquota.notifier import AdaptiveNotificationSender, Notification

    sent = []

    class _Authorized:
        def is_authorized(self):
            return True

        def is_provisional(self):
            return False

        def send(self, notification):
            sent.append("primary")
            return True

    class _Fallback:
        def send(self, notification):
            sent.append("fallback")
            return True

    sender = AdaptiveNotificationSender(_Authorized(), _Fallback())
    assert sender.send(Notification(title="t", body="b")) is True
    assert sent == ["primary"]


def test_the_modern_request_asks_for_provisional_access():
    """Provisional access is granted silently, with no prompt to click.

    Without it the app waits for a prompt that may never be answered.
    """
    import types

    calls = {}

    class _Center:
        def requestAuthorizationWithOptions_completionHandler_(self, options, handler):
            calls["options"] = options

    fake = types.ModuleType("UserNotifications")
    fake.UNAuthorizationOptionAlert = 4
    fake.UNAuthorizationOptionSound = 2
    fake.UNAuthorizationOptionProvisional = 64
    fake.UNUserNotificationCenter = types.SimpleNamespace(
        currentNotificationCenter=lambda: _Center()
    )
    import sys

    sys.modules["UserNotifications"] = fake

    UserNotificationsSender().request_authorization()
    assert calls["options"] == 4 | 2 | 64


def test_the_legacy_backend_is_preferred_when_rumps_is_available(monkeypatch):
    """The legacy path presents banners without needing any permission.

    Once the bundle has a valid code signature Notification Center
    presents the banner and attributes it to this app, which is exactly
    what we want -- and it needs no prompt and no user action.
    """
    _provide(monkeypatch, "rumps")
    _provide(monkeypatch, "UserNotifications")

    sender = default_sender()

    assert type(sender.primary).__name__ == "RumpsNotificationSender"


def test_the_modern_backend_is_the_fallback_when_rumps_is_missing(monkeypatch):
    _hide(monkeypatch, "rumps")
    _provide(monkeypatch, "UserNotifications")

    sender = default_sender()

    assert type(sender.primary).__name__ == "UserNotificationsSender"
    assert type(sender.fallback).__name__ == "MacOSNotificationSender"


def test_osascript_is_the_last_resort(monkeypatch):
    _hide(monkeypatch, "rumps")
    _hide(monkeypatch, "UserNotifications")

    sender = default_sender()

    assert type(sender).__name__ == "MacOSNotificationSender"


def _provisional_notifications(monkeypatch):
    """A ``UserNotifications`` stub that answers PROVISIONAL, like a Mac does.

    The real app is granted provisional access silently, so the modern
    backend posts but macOS delivers it quietly -- no banner, no sound.
    That is why the visible fallback has to fire alongside it.
    """
    settings = types.SimpleNamespace(
        authorizationStatus=lambda: UserNotificationsSender.PROVISIONAL
    )

    class _Center:
        def getNotificationSettingsWithCompletionHandler_(self, handler):
            handler(settings, None)

    module = types.ModuleType("UserNotifications")
    module.UNUserNotificationCenter = types.SimpleNamespace(
        currentNotificationCenter=lambda: _Center()
    )
    monkeypatch.setitem(sys.modules, "UserNotifications", module)
    return module


def _record_posts(monkeypatch, posted):
    """Make every backend record that it was asked to post."""
    monkeypatch.setattr(
        RumpsNotificationSender,
        "send",
        lambda self, notification: posted.append("rumps") or True,
    )
    monkeypatch.setattr(
        UserNotificationsSender,
        "send",
        lambda self, notification: posted.append("modern") or True,
    )
    monkeypatch.setattr(
        MacOSNotificationSender,
        "send",
        lambda self, notification: posted.append("osascript") or True,
    )


def test_one_alert_is_delivered_once_and_never_twice(monkeypatch):
    """A double post would show the same alert twice.

    The legacy backend and the ``osascript`` fallback are attributed to
    different apps, so the user would see a "MiniMax Quota" banner and a
    "Script Editor" banner for one exhausted quota window.
    """
    _provide(monkeypatch, "rumps")
    _provide(monkeypatch, "UserNotifications")

    posted = []
    _record_posts(monkeypatch, posted)

    default_sender().send(Notification(title="t", body="b"))

    assert posted == ["rumps"]


def test_the_chain_falls_through_when_the_legacy_post_fails(monkeypatch):
    """The fallbacks are the safety net for a post that does not go out.

    When the legacy backend fails, the modern one posts -- and because a
    provisional grant is delivered quietly, the visible fallback fires
    with it.
    """
    _provide(monkeypatch, "rumps")
    _provisional_notifications(monkeypatch)

    posted = []
    _record_posts(monkeypatch, posted)
    monkeypatch.setattr(
        RumpsNotificationSender,
        "send",
        lambda self, notification: posted.append("rumps") or False,
    )

    default_sender().send(Notification(title="t", body="b"))

    assert posted == ["rumps", "modern", "osascript"]
