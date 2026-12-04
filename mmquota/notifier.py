"""Notifications: formatting, de-duplication and the macOS delivery backends.

Three backends, in order of preference on macOS 26.2:

1. :class:`RumpsNotificationSender` — ``NSUserNotification`` via rumps.
   Deprecated by Apple, but it is the only backend that actually delivers
   on macOS 26.2: Notification Center records the alert under the app's
   bundle identifier. It needs no extra dependency beyond rumps itself.
2. :class:`UserNotificationsSender` — ``UNUserNotificationCenter``, Apple's
   current API. Broken on macOS 26.2 for an unsigned app (every call fails
   with ``UNErrorDomain Code=1``), so it is only used when rumps is missing.
3. :class:`MacOSNotificationSender` — ``terminal-notifier`` or ``osascript``.
   Last resort: these are attributed to another app and macOS privacy
   settings can block them.
"""

from __future__ import annotations

import subprocess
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
    def send(self, notification: Notification) -> None: ...


class UserNotificationsSender:
    """Delivers notifications through ``UNUserNotificationCenter``.

    Apple's current Notification Center API. **Broken on macOS 26.2 for an
    unsigned app**: every ``requestAuthorization`` and ``addNotificationRequest``
    call fails with ``UNErrorDomain Code=1`` and the authorization status
    stays ``NotDetermined``, so nothing is ever shown. Verified against
    macOS 26.2 under bundle launch, ad-hoc codesign and launchd.

    Kept for reference and for future macOS versions where the modern
    framework works again, but it is not the default backend.
    """

    def __init__(self, app_name: str = "MiniMax Quota") -> None:
        self.app_name = app_name
        self._counter = 0

    def send(self, notification: Notification) -> None:
        try:
            from UserNotifications import (
                UNAuthorizationOption,
                UNAuthorizationStatus,
                UNMutableNotificationContent,
                UNNotificationRequest,
                UNNotificationSound,
                UNUserNotificationCenter,
            )
        except ImportError:
            return

        try:
            center = UNUserNotificationCenter.currentNotificationCenter()
        except Exception:
            # No bundle identifier — not running as a real app.
            return

        def _status(settings, error=None):
            status = settings.authorizationStatus() if settings else 0
            if status != UNAuthorizationStatus.UNAUTHORizationStatusAuthorized:
                return
            content = UNMutableNotificationContent.alloc().init()
            content.setTitle_(notification.title)
            content.setBody_(notification.body)
            if notification.sound:
                content.setSound_(UNNotificationSound.defaultSound())
            self._counter += 1
            identifier = f"{self.app_name}-{self._counter}"
            request = UNNotificationRequest.requestWithIdentifier_content_trigger_(
                identifier, content, None
            )
            center.addNotificationRequest_withCompletionHandler_(request, None)

        center.getNotificationSettingsWithCompletionHandler_(_status)


class RumpsNotificationSender:
    """Delivers notifications through ``rumps``' native NSUserNotification API.

    Apple deprecated ``NSUserNotification`` but it is still delivered, and
    it needs no extra dependency beyond rumps itself.
    """

    def __init__(self, app_name: str = "MiniMax Quota") -> None:
        self.app_name = app_name

    def send(self, notification: Notification) -> None:
        import rumps

        try:
            rumps.notification(
                notification.title,
                "",
                notification.body,
                sound=bool(notification.sound),
            )
        except Exception:  # pragma: no cover - macOS only
            # A failed notification must never take the app down.
            pass


class MacOSNotificationSender:
    """Fallback delivery: ``terminal-notifier`` if present, else ``osascript``.

    ``osascript`` notifications are attributed to Script Editor and can be
    silently blocked by macOS privacy settings, so this is the fallback, not
    the first choice.
    """

    def __init__(self, app_name: str = "MiniMax Quota") -> None:
        self.app_name = app_name

    def send(self, notification: Notification) -> None:
        if self._send_terminal_notifier(notification):
            return
        self._send_osascript(notification)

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
            subprocess.run(cmd, check=False, capture_output=True, timeout=10)
            return True
        except (OSError, subprocess.SubprocessError):
            return False

    def _send_osascript(self, notification: Notification) -> None:
        body = notification.body.replace("\\", "\\\\").replace('"', '\\"')
        title = notification.title.replace("\\", "\\\\").replace('"', '\\"')
        script = (
            f'display notification "{body}" with title "{title}"'
        )
        try:
            subprocess.run(
                ["osascript", "-e", script],
                check=False,
                capture_output=True,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            pass


def _which(program: str) -> Optional[str]:
    from shutil import which

    return which(program)


def default_sender() -> NotificationSender:
    """Pick the best available notification backend for this machine.

    ``rumps`` comes first: its ``NSUserNotification`` API is deprecated by
    Apple but it is the only backend that actually delivers on macOS 26.2,
    and it needs no extra dependency beyond rumps itself. The modern
    ``UserNotifications`` framework is only used when rumps is unavailable.
    """
    try:
        import rumps  # noqa: F401

        return RumpsNotificationSender()
    except ImportError:
        pass

    try:
        import UserNotifications  # noqa: F401

        return UserNotificationsSender()
    except ImportError:
        return MacOSNotificationSender()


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
