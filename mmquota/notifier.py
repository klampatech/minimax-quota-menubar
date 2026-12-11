"""Notifications: formatting, de-duplication and the macOS delivery backends.

What was measured on a real MacBook (macOS 26.2, build 25C56, arm64):

* The legacy ``NSUserNotification`` API that ``rumps`` wraps **presents a
  banner attributed to this app** -- ``Presenting <NotificationRecord
  app:"com.klampatech.mmquota">`` -- as long as the app bundle's code
  signature verifies. Apple deprecated the API, but on this macOS it still
  puts a banner on screen.
* ``UNUserNotificationCenter`` (the modern API) also works, but only once
  the user has granted permission. Until then every call fails with
  ``UNErrorDomain Code=1`` and ``usernotificationsd`` logs
  ``getNotificationSettings not allowed: <bundle id>``. A *provisional*
  grant is accepted but delivers notifications quietly -- no banner, no
  sound -- so it is not enough on its own.
* ``osascript -e 'display notification ...'`` is presented as a banner too
  (``Delivering ... to [ .alert ]`` / ``Presenting ... as alert``), but it is
  attributed to **Script Editor** rather than to this app.

The default backend is therefore *adaptive*: the legacy ``rumps`` path
first (it needs no permission and carries this app's own name), then the
modern API, then ``osascript`` behind that, so a banner shows up either way.

The thing that has to be true on the Mac side, and was the real reason no
banner ever appeared: **the app bundle's code signature must verify.** A
bundle that contains a symlink pointing outside itself cannot be sealed
(``invalid destination for symbolic link in bundle``), and Notification
Center then drops every alert with ``dropping msg 101 app not found``.
That failure looks like a broken notification backend, but it is a broken
signature. ``tools/build_app.py`` copies the interpreter in as a regular
file and ad-hoc signs the result.
"""

from __future__ import annotations

import subprocess
import threading
from dataclasses import dataclass
from typing import Optional, Protocol


@dataclass(frozen=True)
class Notification:
    title: str
    body: str
    sound: Optional[str] = None


def format_alert(
    label: str,
    window: str,
    percent: Optional[float],
    level: str,
    *,
    exhausted: bool = False,
) -> str:
    """Build the body text for a quota alert."""
    if exhausted:
        return (
            f"EXHAUSTED — {label} {window} quota is spent. "
            f"Traffic on this key will fail until the window resets."
        )
    shown = "unlimited" if percent is None else f"{int(round(percent))}%"
    return f"{label} {window} quota down to {shown} (level {level})."


class NotificationSender(Protocol):
    def send(self, notification: Notification) -> bool: ...


class UserNotificationsSender:
    """Delivers notifications through ``UNUserNotificationCenter``.

    Apple's current Notification Center API. It gives the best result — the
    banner is attributed to this app — but only once the user has granted
    permission. Before that, macOS refuses every call with
    ``UNErrorDomain Code=1``.

    The permission status is cached. :meth:`authorization_status` asks macOS
    and waits briefly for the answer; :meth:`request_authorization` shows
    the system prompt.
    """

    #: ``UNAuthorizationStatus`` values.
    NOT_DETERMINED = 0
    DENIED = 1
    AUTHORIZED = 2
    PROVISIONAL = 3

    def __init__(self, app_name: str = "MiniMax Quota") -> None:
        self.app_name = app_name
        self._counter = 0
        self._status: Optional[int] = None

    # ── authorisation ───────────────────────────────────────────────────

    @property
    def authorized(self) -> bool:
        """True when macOS says this app may post notifications."""
        return self._status in (self.AUTHORIZED, self.PROVISIONAL)

    def _center(self):
        from UserNotifications import UNUserNotificationCenter

        return UNUserNotificationCenter.currentNotificationCenter()

    def authorization_status(self, timeout: float = 2.0) -> Optional[int]:
        """Ask macOS for the permission status and wait for the answer.

        Returns the ``UNAuthorizationStatus`` value, or ``None`` when macOS
        refused to answer (which it does for an unregistered bundle).
        """
        try:
            center = self._center()
        except Exception:
            return self._status

        done = threading.Event()
        answer: dict[str, Optional[int]] = {"status": None}

        def _handler(settings, error=None):
            if settings is not None:
                try:
                    answer["status"] = int(settings.authorizationStatus())
                except Exception:
                    answer["status"] = None
            done.set()

        try:
            center.getNotificationSettingsWithCompletionHandler_(_handler)
        except Exception:
            return self._status

        done.wait(timeout)
        if answer["status"] is not None:
            self._status = answer["status"]
        return self._status

    def is_authorized(self) -> bool:
        """True when macOS says this app may post notifications."""
        self.authorization_status()
        return self.authorized

    def is_provisional(self) -> bool:
        """True when macOS granted access only provisionally.

        Provisionally authorised apps may post notifications, but macOS
        delivers them *quietly* -- no banner, no sound. A quota alert the
        user never sees is useless, so the caller pairs these with the
        visible fallback until the user grants full authorisation.
        """
        self.authorization_status()
        return self._status == self.PROVISIONAL

    def send(self, notification: Notification) -> bool:
        """Post a banner through the modern Notification Center API.

        Returns ``False`` when macOS will not take the request -- which
        happens when the app is not authorised yet. The caller then falls
        back to ``osascript`` so a banner still appears.
        """
        if not self.authorized:
            # Refresh once: the status may have been decided since we last
            # asked (the permission prompt is answered asynchronously).
            self.authorization_status()
        if not self.authorized:
            return False

        try:
            from UserNotifications import (
                UNMutableNotificationContent,
                UNNotificationRequest,
                UNNotificationSound,
            )
        except ImportError:
            return False

        try:
            content = UNMutableNotificationContent.alloc().init()
            content.setTitle_(notification.title)
            content.setBody_(notification.body)
            if notification.sound:
                content.setSound_(UNNotificationSound.defaultSound())

            self._counter += 1
            identifier = f"mmquota-{self._counter}"
            request = UNNotificationRequest.requestWithIdentifier_content_trigger_(
                identifier, content, None
            )
        except Exception:
            return False

        delivered = {"ok": False}
        done = threading.Event()

        def _handler(error=None):
            delivered["ok"] = error is None
            done.set()

        try:
            self._center().addNotificationRequest_withCompletionHandler_(
                request, _handler
            )
        except Exception:
            return False

        done.wait(2.0)
        return bool(delivered["ok"])

    def request_authorization(self) -> None:
        """Show the system prompt asking the user to allow notifications.

        The prompt is asynchronous: macOS calls the handler once the user
        has answered, which may be minutes later. The handler updates the
        cached status so later polls use the modern API.
        """
        try:
            import UserNotifications as UN

            center = self._center()
        except Exception:
            return

        # pyobjc exposes these as plain module-level constants, not as
        # members of an ``UNAuthorizationOption`` enum class. Importing
        # ``UNAuthorizationOption`` raises ImportError, which used to be
        # swallowed here -- so the permission request never happened at all
        # and the app stayed unauthorised forever.
        #
        # ``Provisional`` is the important one: macOS grants it silently,
        # with no prompt and no user action. Without it the app is stuck
        # until somebody notices the prompt and clicks "Allow", and a
        # bundle identifier whose prompt was ever dismissed is refused
        # outright ("requestAuthorization not allowed").
        options = (
            getattr(UN, "UNAuthorizationOptionAlert", 0)
            | getattr(UN, "UNAuthorizationOptionSound", 0)
            | getattr(UN, "UNAuthorizationOptionProvisional", 0)
        )
        if not options:
            return

        def _handler(granted, error=None):
            if granted:
                self._status = self.AUTHORIZED

        try:
            center.requestAuthorizationWithOptions_completionHandler_(
                options, _handler
            )
        except Exception:
            return


class RumpsNotificationSender:
    """Delivers notifications through ``rumps``' native NSUserNotification API.

    Apple deprecated ``NSUserNotification``, but on macOS 26.2 it still
    *presents* a banner attributed to this app -- ``Presenting
    <NotificationRecord app:"com.klampatech.mmquota">`` -- provided the
    bundle's signature verifies. The ``dropping msg 101 app not found``
    failures that ruled this backend out came from an unsealed bundle, not
    from the API being deprecated.

    It needs no user permission, which is what makes it the primary
    backend in the default chain.
    """

    def __init__(self, app_name: str = "MiniMax Quota") -> None:
        self.app_name = app_name

    def send(self, notification: Notification) -> bool:
        import rumps

        try:
            rumps.notification(
                notification.title,
                "",
                notification.body,
                sound=bool(notification.sound),
            )
            return True
        except Exception:  # pragma: no cover - macOS only
            # A failed notification must never take the app down.
            return False


class MacOSNotificationSender:
    """Fallback delivery: ``terminal-notifier`` if present, else ``osascript``.

    ``osascript`` notifications are attributed to Script Editor, but macOS
    actually presents them — verified on macOS 26.2 with
    ``Presenting ... as alert``.
    """

    def __init__(self, app_name: str = "MiniMax Quota") -> None:
        self.app_name = app_name

    def send(self, notification: Notification) -> bool:
        if self._send_terminal_notifier(notification):
            return True
        return self._send_osascript(notification)

    def is_authorized(self) -> bool:
        """The ``osascript`` fallback always works, so it is always allowed."""
        return True

    def _send_terminal_notifier(self, notification: Notification) -> bool:
        script = _which("terminal-notifier")
        if not script:
            return False
        cmd = [
            script,
            "-title",
            notification.title,
            "-message",
            notification.body,
        ]
        if notification.sound:
            cmd += ["-sound", notification.sound]
        try:
            result = subprocess.run(cmd, check=False, capture_output=True, timeout=10)
            return result.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def _send_osascript(self, notification: Notification) -> bool:
        body = notification.body.replace("\\", "\\\\").replace('"', '\\"')
        title = notification.title.replace("\\", "\\\\").replace('"', '\\"')
        script = f'display notification "{body}" with title "{title}"'
        if notification.sound:
            script += f' sound name "{notification.sound}"'
        try:
            result = subprocess.run(
                ["osascript", "-e", script],
                check=False,
                capture_output=True,
                timeout=10,
            )
            return result.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False


class AdaptiveNotificationSender:
    """Tries the primary sender, then the fallback if the primary declines.

    The primary is whatever the caller chose -- in the default chain that
    is the legacy ``rumps`` backend, which needs no permission and carries
    this app's name. A primary that declines (returns ``False``), or that
    only holds provisional access, hands the notification to the fallback.
    The fallback always works.
    """

    def __init__(self, primary: NotificationSender, fallback: NotificationSender) -> None:
        self.primary = primary
        self.fallback = fallback

    def send(self, notification: Notification) -> bool:
        """Deliver through the primary backend, and through the fallback too
        when the primary only has provisional access.

        A provisionally authorised app may post notifications, but macOS
        delivers them *quietly*: no banner, no sound. A quota alert the
        user never sees is no alert at all, so in that case the visible
        fallback is used as well. The two notifications are attributed
        differently -- one to this app, one to the fallback -- but both
        reach Notification Center and only the fallback actually pops up.

        Once the user grants full authorisation the primary delivers a real
        banner itself and the fallback is skipped.
        """
        delivered = False
        try:
            delivered = bool(self.primary.send(notification))
        except Exception:
            delivered = False

        try:
            provisional = self.is_provisional()
        except Exception:
            provisional = False

        if delivered and not provisional:
            return True

        try:
            if self.fallback.send(notification):
                delivered = True
        except Exception:
            pass
        return delivered

    def request_authorization(self) -> None:
        """Ask the primary backend for permission.

        Without this the system prompt never appears, the modern API stays
        unauthorised forever and every alert has to fall back to
        ``osascript`` (visible, but attributed to Script Editor).
        """
        request = getattr(self.primary, "request_authorization", None)
        if request is None:
            return
        try:
            request()
        except Exception:
            pass

    def is_authorized(self) -> bool:
        """True when the primary backend may post notifications."""
        check = getattr(self.primary, "is_authorized", None)
        if check is None:
            return True
        try:
            return bool(check())
        except Exception:
            return False

    def is_provisional(self) -> bool:
        """True when the primary backend only has provisional access."""
        check = getattr(self.primary, "is_provisional", None)
        if check is None:
            return False
        try:
            return bool(check())
        except Exception:
            return False


def _which(program: str) -> Optional[str]:
    from shutil import which

    return which(program)


def default_sender() -> NotificationSender:
    """Pick the best available notification backend for this machine.

    The legacy ``NSUserNotification`` path (what ``rumps.notification``
    wraps) is preferred. It needs no user permission and -- once the app
    bundle has a valid code signature -- Notification Center actually
    *presents* the banner and attributes it to this app:

        Presenting <NotificationRecord app:"com.klampatech.mmquota">

    That was the real reason no banner ever appeared: with an invalid
    signature Notification Center dropped every alert with
    ``dropping msg 101 app not found``.

    The modern ``UserNotifications`` framework is kept as the fallback
    because it gives the best attribution on properly authorised installs,
    and ``osascript`` sits behind that as the last resort so a banner
    always gets out.
    """
    fallback = MacOSNotificationSender()

    try:
        import rumps  # noqa: F401

        primary = RumpsNotificationSender()
    except ImportError:
        primary = None

    try:
        import UserNotifications  # noqa: F401

        modern = UserNotificationsSender()
    except ImportError:
        modern = None

    if primary is not None:
        if modern is not None:
            return AdaptiveNotificationSender(primary, AdaptiveNotificationSender(modern, fallback))
        return AdaptiveNotificationSender(primary, fallback)

    if modern is not None:
        return AdaptiveNotificationSender(modern, fallback)

    return fallback


class NotificationCenter:
    """Sends notifications, skipping an immediate repeat of the same one."""

    def __init__(self, sender: NotificationSender) -> None:
        self.sender = sender
        self._last: Optional[Notification] = None

    def notify(self, notification: Notification) -> bool:
        """Deliver ``notification`` unless it is identical to the last one."""
        if notification == self._last:
            return False
        self.sender.send(notification)
        self._last = notification
        return True

    def request_authorization(self) -> None:
        """Ask macOS to let this app post notifications, if it can.

        Best effort: a failure here must not stop the app from running.
        """
        request = getattr(self.sender, "request_authorization", None)
        if request is None:
            return
        try:
            request()
        except Exception:
            pass

    def notifications_authorized(self) -> bool:
        """True when macOS lets this app post notifications.

        A sender without the concept (a bare stub, say) is treated as
        allowed so the app does not ask for permission forever.
        """
        check = getattr(self.sender, "is_authorized", None)
        if check is None:
            return True
        try:
            return bool(check())
        except Exception:
            return True
