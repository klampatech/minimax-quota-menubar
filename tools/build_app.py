"""macOS app bundle builder.

Wraps the app in a real ``.app`` bundle so it can be double-clicked from
Finder and registered as a login item (via ``launchd``).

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
set -euo pipefail

# The package is bundled next to this launcher.
HERE="$(cd "$(dirname "${{BASH_SOURCE[0]}}")" && pwd)"
RESOURCES="$(cd "$HERE/../Resources" && pwd)"
export PYTHONPATH="$RESOURCES${{PYTHONPATH:+:$PYTHONPATH}}"

export PATH="/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:$PATH"
exec "{python}" -m mmquota.app "$@"
"""


def build(output_dir: Path, python: str) -> Path:
    bundle = output_dir / f"{APP_NAME}.app"
    if bundle.exists():
        shutil.rmtree(bundle)
    macos_dir = bundle / "Contents" / "MacOS"
    resources_dir = bundle / "Contents" / "Resources"
    macos_dir.mkdir(parents=True)
    resources_dir.mkdir(parents=True)

    launcher = macos_dir / APP_NAME
    launcher.write_text(LAUNCHER.format(python=python))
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


def write_launch_agent(bundle: Path, label: str = "com.klampatech.minimaxquota") -> Path:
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
