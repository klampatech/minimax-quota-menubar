"""The macOS menu bar app.

Uses ``rumps`` (a thin pyobjc wrapper) for the status item and menu. The
quota logic all lives in the platform-independent modules, so this file is
only responsible for drawing the menu and scheduling the poll.

Two rumps API details this file has to respect (rumps 0.4.0):

* ``MenuItem`` takes ``(title, callback, key, icon, dimensions, template)``.
  There is **no** ``args=`` parameter — a callback receives the menu item
  itself, so per-item arguments have to be bound with ``functools.partial``.
* ``rumps.separator`` is a plain ``object()`` sentinel; ``Menu.update``
  turns it into a real separator. Passing it in the menu list is correct.

Threading rule: the poll happens on a background timer thread, but every
touch of AppKit state (the status item title, the menu) is deferred to the
main thread. AppKit is not thread safe and touching it off the main thread
crashes under load.

Run with::

    python3 -m mmquota.app
"""

from __future__ import annotations

import functools
import logging
import sys
import threading
from datetime import datetime, timezone
from typing import Optional

from .config import Config, ConfigError, SOURCE_PROXY
from .menu_model import MenuItemSpec, build_menu, status_title
from .poller import make_center, poll
from .thresholds import ThresholdTracker

log = logging.getLogger("mmquota.app")

#: Seconds to wait before asking macOS for notification permission. The
#: request is ignored if ``NSApplication`` has not finished launching.
PERMISSION_REQUEST_DELAY = 3.0

try:
    import rumps
except ImportError:  # pragma: no cover - only on non-macOS
    # Kept importable so the rendering logic can be unit tested on any OS.
    # ``main()`` refuses to run without it.
    rumps = None

try:
    from Foundation import NSOperationQueue

    operation_queue = NSOperationQueue.mainQueue()
except ImportError:  # pragma: no cover - only on non-macOS
    operation_queue = None


class QuotaApp(rumps.App if rumps else object):
    """Status item that shows the worst remaining quota and alerts on levels."""

    def __init__(self, config: Optional[Config] = None) -> None:
        if rumps is not None:
            # ``quit_button=None`` disables rumps' own "Quit" row: this app
            # ships its own "Quit MiniMax Quota" item, and rumps adds its
            # default one *after* the first render, which would leave two
            # quit rows in the dropdown.
            super().__init__("MiniMax Quota", quit_button=None)
        self.config = config or Config.load()
        self.tracker = ThresholdTracker(self.config.thresholds)
        self.center = make_center()
        self._timer: Optional[threading.Timer] = None
        self._last_error: Optional[str] = None
        self.menu = []

    # ── lifecycle ────────────────────────────────────────────────────────

    def run(self) -> None:  # pragma: no cover - macOS only
        self._refresh()
        self._schedule()
        self._ask_for_notification_permission()
        super().run()

    def _ask_for_notification_permission(
        self, delay: float = PERMISSION_REQUEST_DELAY
    ) -> threading.Timer:  # pragma: no cover
        """Ask macOS for notification permission, once the app is up.

        Without this the system prompt never appears, the modern
        UserNotifications API stays unauthorised and every alert has to fall
        back to ``osascript`` -- visible, but attributed to Script Editor
        rather than to this app.

        The request is deferred: asking before ``NSApplication`` has
        finished launching is silently ignored by macOS, so the prompt never
        shows up. A short timer lets the run loop come up first.

        Returns the timer so callers (and tests) can wait for it.
        """
        timer = threading.Timer(delay, self._request_permission)
        timer.daemon = True
        timer.start()
        return timer

    def _request_permission(self) -> None:  # pragma: no cover - macOS only
        try:
            self.center.request_authorization()
        except Exception:
            log.warning("could not request notification permission")

    def _ensure_notification_permission(self) -> None:  # pragma: no cover
        """Keep asking until macOS says the app is allowed to post.

        macOS shows the permission prompt once per bundle identifier. If
        the user dismisses it, or never notices it, the app stays
        unauthorised for good and every banner falls back to ``osascript``.
        Asking again on every poll brings the prompt back until it is
        answered.

        The request is cheap and macOS ignores a repeat while a prompt is
        still on screen, so this is safe to do on every tick.
        """
        try:
            if self.center.notifications_authorized():
                return
            self.center.request_authorization()
        except Exception:
            log.warning("could not request notification permission")

    def _schedule(self) -> None:  # pragma: no cover - macOS only
        self._timer = threading.Timer(self.config.interval_seconds, self._tick)
        self._timer.daemon = True
        self._timer.start()

    def _tick(self) -> None:  # pragma: no cover - macOS only
        try:
            self._refresh()
        except Exception:
            log.exception("refresh failed")
        try:
            self._ensure_notification_permission()
        except Exception:
            log.warning("could not check notification permission")
        finally:
            self._schedule()

    # ── data ─────────────────────────────────────────────────────────────

    def _refresh(self) -> None:  # pragma: no cover - macOS only
        """Poll on the calling thread, then render on the main thread."""
        result = poll(self.config, self.tracker, self.center)
        self._render(result)

    def _render(self, result) -> None:  # pragma: no cover - macOS only
        """Apply poll results to the status item — main thread only."""
        title = status_title(result.status)
        menu = self._build_menu(result)
        if result.errors:
            self._last_error = "; ".join(
                f"{label}: {message}" for label, message in result.errors.items()
            )
        else:
            self._last_error = None

        def _apply() -> None:
            self.title = title
            # rumps' ``App.menu`` setter *appends* to the underlying NSMenu
            # rather than replacing it, and ``Menu.add`` keys items by a
            # sentinel so the "key already exists" guard never fires. Every
            # poll would therefore leave another full copy of the menu on
            # screen. Clear the menu first, then rebuild it.
            existing = getattr(self, "_menu", None)
            if existing is not None:
                existing.clear()
            self.menu = menu

        self._on_main_thread(_apply)

    def _on_main_thread(self, block) -> None:  # pragma: no cover - macOS only
        """Run ``block`` on the main thread."""
        if operation_queue is not None:
            operation_queue.addOperationWithBlock_(block)
            return
        block()

    def _build_menu(self, result) -> list:  # pragma: no cover - macOS only
        specs = build_menu(
            result.status,
            result.quotas,
            result.errors,
            now=datetime.now(timezone.utc),
        )
        items = []
        for spec in specs:
            items.append(self._to_item(spec))
        return items

    def _to_item(self, spec: MenuItemSpec):  # pragma: no cover - macOS only
        if spec.is_separator:
            return rumps.separator
        if spec.kind == "action":
            # rumps has no args= on MenuItem, so bind the action now.
            return rumps.MenuItem(
                spec.title,
                callback=functools.partial(self._on_action, spec.action),
            )
        return rumps.MenuItem(self._item_text(spec), callback=None)

    @staticmethod
    def _item_text(spec: MenuItemSpec) -> str:  # pragma: no cover - macOS only
        if spec.subtitle:
            return f"{spec.title}   ({spec.subtitle})"
        return spec.title

    # ── actions ──────────────────────────────────────────────────────────

    def _on_action(self, action: str, sender=None) -> None:  # pragma: no cover
        if action == "refresh":
            self._refresh()
        elif action == "quit":
            rumps.quit_application()


def main(argv: Optional[list[str]] = None) -> int:  # pragma: no cover - macOS only
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if rumps is None:
        print(
            "error: rumps is required for the menu bar app.\n"
            "       install it with: pip3 install rumps",
            file=sys.stderr,
        )
        return 2
    argv = list(sys.argv[1:] if argv is None else argv)
    config_path = None
    if "--config" in argv:
        index = argv.index("--config")
        if index + 1 < len(argv):
            config_path = argv[index + 1]

    try:
        config = Config.load(config_path)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if not config.keys and config.source != SOURCE_PROXY:
        print(
            "error: no API keys configured. Set MINIMAX_API_KEY / MINIMAX_API_KEY_2, "
            "or write ~/.config/minimax-quota/config.json",
            file=sys.stderr,
        )
        return 2

    QuotaApp(config).run()
    return 0


if __name__ == "__main__":  # pragma: no cover - macOS only
    raise SystemExit(main())
