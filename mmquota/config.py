"""Configuration for the quota menubar app.

Two ways to get the quota data:

``source: "api"`` (default)
    Poll MiniMax directly with one or more Token Plan keys. Keys come from
    ``~/.config/minimax-quota/config.json`` (``api_keys``), the macOS login
    keychain, or ``MINIMAX_API_KEY`` / ``MINIMAX_API_KEY_2`` in the
    environment.

``source: "proxy"``
    Read the quota from a running ``minimax-key-proxy`` (``/v1/keys``). The
    proxy already polls every key in its pool, so this way the API keys never
    have to leave the machine that runs the proxy.

Keys are read from, in order of precedence:

1. ``~/.config/minimax-quota/config.json`` (``api_keys`` list)
2. ``MINIMAX_API_KEY`` / ``MINIMAX_API_KEY_2`` environment variables
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .thresholds import DEFAULT_THRESHOLDS

CONFIG_DIR = Path.home() / ".config" / "minimax-quota"
CONFIG_PATH = CONFIG_DIR / "config.json"

DEFAULT_BASE_URL = "https://api.minimax.io"
DEFAULT_PROXY_URL = "http://127.0.0.1:8789"
DEFAULT_INTERVAL_SECONDS = 120
DEFAULT_KEYCHAIN_SERVICE = "minimax-quota"

SOURCE_API = "api"
SOURCE_PROXY = "proxy"


@dataclass
class KeyConfig:
    """One API key to poll."""

    label: str
    api_key: Optional[str] = None
    keychain_service: Optional[str] = None
    keychain_account: Optional[str] = None
    base_url: str = DEFAULT_BASE_URL

    def resolve(self) -> Optional[str]:
        """Return the API key, pulling it from the keychain if configured."""
        if self.api_key:
            return self.api_key
        if self.keychain_service:
            return keychain_read(self.keychain_service, self.keychain_account or self.label)
        return None


@dataclass
class Config:
    """Everything the app needs to run."""

    keys: list[KeyConfig] = field(default_factory=list)
    thresholds: tuple[int, ...] = DEFAULT_THRESHOLDS
    interval_seconds: int = DEFAULT_INTERVAL_SECONDS
    base_url: str = DEFAULT_BASE_URL
    source: str = SOURCE_API
    proxy_url: str = DEFAULT_PROXY_URL
    key_labels: tuple[str, ...] = ()

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "Config":
        """Load config from disk, falling back to environment variables."""
        path = Path(path) if path else CONFIG_PATH
        raw: dict = {}
        if path.exists():
            try:
                raw = json.loads(path.read_text())
            except (OSError, json.JSONDecodeError) as exc:
                raise ConfigError(f"could not read {path}: {exc}") from exc

        source = str(raw.get("source") or SOURCE_API).strip().lower()
        if source not in (SOURCE_API, SOURCE_PROXY):
            source = SOURCE_API

        keys = [
            KeyConfig(
                label=entry.get("label") or entry.get("name") or f"key-{index + 1}",
                api_key=entry.get("api_key"),
                keychain_service=entry.get("keychain_service"),
                keychain_account=entry.get("keychain_account"),
                base_url=entry.get("base_url") or raw.get("base_url") or DEFAULT_BASE_URL,
            )
            for index, entry in enumerate(raw.get("api_keys") or [])
            if isinstance(entry, dict)
        ]

        if source == SOURCE_API and not keys:
            keys = _keys_from_env()

        thresholds = raw.get("thresholds")
        if not isinstance(thresholds, list) or not thresholds:
            thresholds = list(DEFAULT_THRESHOLDS)
        resolved_thresholds = tuple(
            sorted({int(t) for t in thresholds}, reverse=True)
        )

        interval = raw.get("interval_seconds") or raw.get("poll_seconds")
        try:
            interval_seconds = int(interval) if interval else DEFAULT_INTERVAL_SECONDS
        except (TypeError, ValueError):
            interval_seconds = DEFAULT_INTERVAL_SECONDS

        labels = raw.get("key_labels")
        resolved_labels = tuple(
            str(label) for label in labels if isinstance(label, str) and label.strip()
        ) if isinstance(labels, list) else ()

        return cls(
            keys=keys,
            thresholds=resolved_thresholds,
            interval_seconds=max(15, interval_seconds),
            base_url=raw.get("base_url") or DEFAULT_BASE_URL,
            source=source,
            proxy_url=raw.get("proxy_url") or DEFAULT_PROXY_URL,
            key_labels=resolved_labels,
        )


class ConfigError(Exception):
    """The configuration file exists but is unusable."""


def _keys_from_env() -> list[KeyConfig]:
    """Build key configs from the environment.

    ``MINIMAX_API_KEY`` becomes ``bucket-a`` and ``MINIMAX_API_KEY_2`` becomes
    ``bucket-b`` — the two-account setup this app was built for.
    """
    keys: list[KeyConfig] = []
    for env_name, label in (
        ("MINIMAX_API_KEY", "bucket-a"),
        ("MINIMAX_API_KEY_2", "bucket-b"),
    ):
        value = (os.environ.get(env_name) or "").strip()
        if value:
            keys.append(KeyConfig(label=label, api_key=value))
    return keys


def keychain_read(service: str, account: str) -> Optional[str]:
    """Read a password from the macOS login keychain (``security`` CLI)."""
    try:
        result = subprocess.run(
            ["security", "find-generic-password", "-s", service, "-a", account, "-w"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    value = result.stdout.strip()
    return value or None
