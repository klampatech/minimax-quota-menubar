"""Notifications: formatting, de-duplication and the macOS delivery backends."""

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


class RumpsNotificationSender:
    """Delivers notifications through ``rumps``' native NSUserNotification API.

    This is the best backend on macOS: the notification is attributed to this
    app (not to Script Editor) and does not need Terminal's automation
    permission.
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
    """Pick the best available notification backend for this machine."""
    try:
        import rumps  # noqa: F401

        return RumpsNotificationSender()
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
