"""Command line entry point — ``mmquota``.

Useful for scripting and for checking the app's data path without the GUI.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timezone

from .config import Config, ConfigError, SOURCE_PROXY
from .errors import QuotaError
from .format import format_bar, format_percent, format_until
from .poller import poll
from .thresholds import ThresholdTracker


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mmquota",
        description="Report remaining MiniMax Token Plan quota.",
    )
    parser.add_argument(
        "--config",
        help="path to config.json (default ~/.config/minimax-quota/config.json)",
    )
    parser.add_argument(
        "--source",
        choices=("api", "proxy"),
        help="override the quota source (api = poll MiniMax, proxy = read the local proxy)",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON")
    parser.add_argument(
        "--watch",
        type=int,
        metavar="SECONDS",
        help="poll every SECONDS until interrupted",
    )
    parser.add_argument(
        "--notify",
        action="store_true",
        help="fire macOS notifications for threshold crossings",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s %(message)s",
    )

    try:
        config = Config.load(args.config)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.source:
        config.source = args.source

    if not config.keys and config.source != SOURCE_PROXY:
        print(
            "error: no API keys configured. Set MINIMAX_API_KEY / MINIMAX_API_KEY_2, "
            "or write ~/.config/minimax-quota/config.json",
            file=sys.stderr,
        )
        return 2

    tracker = ThresholdTracker(config.thresholds)
    center = None
    if args.notify:
        from .notifier import MacOSNotificationSender, NotificationCenter

        center = NotificationCenter(MacOSNotificationSender())

    if args.watch:
        return _watch(config, tracker, center, args.watch, args.json)

    result = poll(config, tracker, center)
    if args.json:
        print(json.dumps(_as_json(result), indent=2))
    else:
        _print_human(result)
    return 1 if result.errors and not result.quotas else 0


def _watch(config, tracker, center, interval, as_json):
    import time

    try:
        while True:
            result = poll(config, tracker, center)
            if as_json:
                print(json.dumps(_as_json(result), indent=2), flush=True)
            else:
                _print_human(result)
                print("", flush=True)
            time.sleep(interval)
    except KeyboardInterrupt:
        return 0


def _as_json(result) -> dict:
    now = datetime.now(timezone.utc)
    return {
        "status": {
            "level": result.status.level,
            "worst_percent": result.status.worst_percent,
            "worst_key": result.status.worst_label,
            "worst_window": result.status.worst_window_name,
            "exhausted": result.status.exhausted,
            "summary": result.status.summary,
        },
        "keys": [
            {
                "label": quota.label,
                "windows": [
                    {
                        "name": w.name,
                        "remaining_percent": w.remaining_percent,
                        "unlimited": w.unlimited,
                        "exhausted": w.exhausted,
                        "total_count": w.total_count,
                        "remaining_count": w.remaining_count,
                        "reset_at": w.reset_at.isoformat() if w.reset_at else None,
                        "reset_in": format_until(w.reset_at, now),
                    }
                    for w in quota.windows
                ],
            }
            for quota in result.quotas
        ],
        "errors": result.errors,
        "alerts": [a.body for a in result.alerts],
    }


def _print_human(result) -> None:
    now = datetime.now(timezone.utc)
    if result.status.summary != "no quota data":
        print(f"worst: {result.status.summary}  [{result.status.level}]")
    for quota in result.quotas:
        print(f"\n{quota.label}")
        for window in quota.windows:
            bar = format_bar(window.remaining_percent)
            percent = format_percent(window.remaining_percent)
            reset = format_until(window.reset_at, now)
            extra = ""
            if window.remaining_count is not None:
                extra = f" ({window.remaining_count}/{window.total_count})"
            print(f"  {window.name:<12} {bar} {percent:>5}  resets in {reset}{extra}")
    for label, message in result.errors.items():
        print(f"\n{label}: ERROR {message}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
