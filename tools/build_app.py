"""macOS app bundle builder.

Wraps the app in a real ``.app`` bundle so it can be double-clicked from
Finder and registered as a login item (via ``launchd``).

The bundle has to own the running interpreter, not merely sit next to it:
Notification Center attributes an alert to the bundle that owns the process,
so an interpreter launched from outside the bundle produces unattributed
notifications. To keep the bundle identity the interpreter is symlinked into
``Contents/MacOS`` as ``py`` and launched from there.

Usage::

    python3 tools/build_app.py [--output-dir ~/Applications]
"""

from __future__ import annotations

import argparse
import os
import plistlib
import shutil
import stat
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
APP_NAME = "MiniMaxQuota"
BUNDLE_ID = "com.klampatech.minimaxquota"
VERSION = "1.0.0"


LAUNCHER = """#!/bin/bash
# MiniMax Quota menu bar app launcher.
#
# interpreter: __PYTHON__
#
# `py` is a symlink to that interpreter, living inside this bundle. It is
# launched from here on purpose: Notification Center attributes alerts to
# the bundle that owns the running process, and an interpreter started from
# outside the bundle loses that identity.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RESOURCES="$(cd "$HERE/../Resources" && pwd)"
export PYTHONPATH="$RESOURCES__SITE_PACKAGES__${PYTHONPATH:+:$PYTHONPATH}"

export PATH="/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:$PATH"
exec "$HERE/py" -m mmquota.app "$@"
"""


def _site_packages(python: str) -> str:
    """Return the site-packages directory of ``python``, or "" if unknown."""
    code = "import sysconfig; print(sysconfig.get_paths()['purelib'])"
    try:
        result = subprocess.run(
            [python, "-c", code],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if result.returncode != 0:
        return ""
    return result.stdout.strip()


def build(output_dir: Path, python: str) -> Path:
    bundle = output_dir / f"{APP_NAME}.app"
    if bundle.exists():
        shutil.rmtree(bundle)
    macos_dir = bundle / "Contents" / "MacOS"
    resources_dir = bundle / "Contents" / "Resources"
    macos_dir.mkdir(parents=True)
    resources_dir.mkdir(parents=True)

    # abspath, not resolve(): the target is usually a venv symlink and we
    # want to keep the venv, not the base interpreter behind it.
    python = os.path.abspath(os.path.expanduser(python))

    # The interpreter lives inside the bundle so the app keeps its identity.
    (macos_dir / "py").symlink_to(python)

    site_packages = _site_packages(python)
    launcher = macos_dir / APP_NAME
    launcher.write_text(
        LAUNCHER
        .replace("__PYTHON__", python)
        .replace("__SITE_PACKAGES__", f":{site_packages}" if site_packages else "")
    )
    launcher.chmod(launcher.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)

    # Copy the package next to the launcher so the app is self-contained.
    package_dst = resources_dir / "mmquota"
    shutil.copytree(
        REPO_ROOT / "mmquota",
        package_dst,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )

    info = {
        "CFBundleName": APP_NAME,
        "CFBundleDisplayName": "MiniMax Quota",
        "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleVersion": VERSION,
        "CFBundleShortVersionString": VERSION,
        "CFBundleExecutable": APP_NAME,
        "CFBundlePackageType": "APPL",
        "LSUIElement": True,  # menu bar only, no Dock icon
        "NSHighResolutionCapable": True,
        "LSMinimumSystemVersion": "12.0",
    }
    with (bundle / "Contents" / "Info.plist").open("wb") as handle:
        plistlib.dump(info, handle)

    return bundle


def write_launch_agent(bundle: Path, label: str = BUNDLE_ID) -> Path:
    """Write a launchd plist that starts the app at login."""
    agents = Path.home() / "Library" / "LaunchAgents"
    agents.mkdir(parents=True, exist_ok=True)
    plist_path = agents / f"{label}.plist"
    plist = {
        "Label": label,
        "ProgramArguments": [str(bundle / "Contents" / "MacOS" / APP_NAME)],
        "RunAtLoad": True,
        "KeepAlive": False,
        "ProcessType": "Interactive",
    }
    with plist_path.open("wb") as handle:
        plistlib.dump(plist, handle)
    return plist_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the MiniMax Quota .app bundle")
    parser.add_argument(
        "--output-dir",
        default=str(Path.home() / "Applications"),
        help="where to write the .app bundle (default ~/Applications)",
    )
    parser.add_argument(
        "--python",
        default=sys.executable,
        help="python interpreter to bake into the launcher",
    )
    parser.add_argument(
        "--launch-agent",
        action="store_true",
        help="also write a launchd agent so it starts at login",
    )
    args = parser.parse_args(argv)

    output_dir = Path(args.output_dir).expanduser()
    output_dir.mkdir(parents=True, exist_ok=True)

    bundle = build(output_dir, args.python)
    print(f"built {bundle}")

    if args.launch_agent:
        plist_path = write_launch_agent(bundle)
        print(f"wrote {plist_path}")
        print("load it with: launchctl bootstrap gui/$(id -u) "
              f"{plist_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
