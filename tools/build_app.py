"""macOS app bundle builder.

Wraps the app in a real ``.app`` bundle so it can be double-clicked from
Finder and registered as a login item (via ``launchd``).

The bundle has to be **self-contained and signature-valid**. Both matter for
notifications:

* Notification Center attributes an alert to the bundle that owns the running
  process, so the interpreter has to live inside the bundle.
* macOS only registers a bundle whose code signature verifies. A bundle
  containing a symlink that points outside itself cannot be sealed --
  ``codesign`` reports ``invalid destination for symbolic link in bundle`` --
  and Notification Center then silently drops every alert with
  ``dropping msg 101 app not found``.

So the interpreter, its dylib, the standard library and the dependencies are
copied in as regular files, and the result is ad-hoc signed.

The bundle must also stay **unchanged** after it is signed: macOS verifies
every sealed resource on launch, so a single file that appears or changes
inside the bundle makes the signature fail ("a sealed resource is missing or
invalid") and the alerts stop again. Python writing ``__pycache__`` into the
bundle is exactly that, so the launcher sets ``PYTHONDONTWRITEBYTECODE=1``.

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
#: The bundle identifier. Notification Center attributes a banner to this
#: string, and macOS keeps a per-identifier notification authorisation
#: decision. An identifier that was ever used by a broken bundle stays
#: refused forever -- ``usernotificationsd`` answers every request with
#: ``requestAuthorization not allowed: <bundle id>`` and no prompt ever
#: appears. The first version of this app shipped under
#: ``com.klampatech.minimaxquota`` while its code signature was invalid,
#: and that identifier was burned by those experiments.
BUNDLE_ID = "com.klampatech.mmquota"

#: The launchd agent label. Kept separate from the bundle identifier so
#: that the login agent keeps its name across bundle-identifier changes
#: (and so an already-installed agent is replaced rather than duplicated).
LAUNCH_AGENT_LABEL = "com.klampatech.minimaxquota"

VERSION = "1.0.0"

LAUNCHER = """#!/bin/bash
# MiniMax Quota menu bar app launcher.
#
# The interpreter lives inside this bundle as a regular file so that the
# bundle keeps a valid code signature. macOS only registers a signed bundle
# with Notification Center; an unsigned or broken bundle silently drops
# every alert.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONTENTS="$(cd "$HERE/.." && pwd)"
export PYTHONHOME="$CONTENTS"
export PYTHONPATH="$CONTENTS/Resources:$CONTENTS/Resources/site-packages${PYTHONPATH:+:$PYTHONPATH}"
export PATH="/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:$PATH"

# Never write .pyc files into the bundle. Anything that changes inside a
# signed bundle breaks its seal ("a sealed resource is missing or invalid")
# and macOS then stops trusting the bundle -- which is how the alerts
# disappear again.
export PYTHONDONTWRITEBYTECODE=1

exec "$HERE/py" -m mmquota.app "$@"
"""


def _run(cmd: list[str]) -> tuple[int, str]:
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)
    return result.returncode, (result.stdout + result.stderr).strip()


def _query(python: str, code: str) -> str:
    try:
        result = subprocess.run(
            [python, "-c", code], capture_output=True, text=True, timeout=30
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if result.returncode != 0:
        return ""
    return result.stdout.strip()


def _site_packages(python: str) -> str:
    """Return the site-packages directory of ``python``, or "" if unknown."""
    return _query(python, "import sysconfig; print(sysconfig.get_paths()['purelib'])")


def _python_prefix(python: str) -> Path:
    """Return the installation prefix of ``python`` (where ``lib`` lives).

    For a virtualenv this is the *base* interpreter's prefix, which is where
    ``libpython3.12.dylib`` and the standard library really are.
    """
    base = _query(python, "import sys; print(sys.base_prefix)")
    if base:
        return Path(base)
    return Path(python).resolve().parent.parent


def _copy_tree(src: Path, dst: Path) -> None:
    """Copy ``src`` into ``dst`` keeping the bundle signature-safe.

    A symlink that stays inside the tree is recreated as a symlink (macOS
    framework bundles rely on them). A symlink that points outside is
    replaced by a copy of its target, because a bundle may not contain a
    link that escapes it -- codesign refuses to seal such a bundle.
    """
    dst.mkdir(parents=True, exist_ok=True)
    src_root = src.resolve()
    for item in src.iterdir():
        target = dst / item.name
        if item.is_symlink():
            resolved = item.resolve()
            try:
                resolved.relative_to(src_root)
            except ValueError:
                if resolved.is_dir():
                    _copy_tree(resolved, target)
                elif resolved.exists():
                    shutil.copy2(resolved, target)
                continue
            target.symlink_to(os.readlink(item))
        elif item.is_dir():
            _copy_tree(item, target)
        else:
            shutil.copy2(item, target)


def build(
    output_dir: Path,
    python: str,
    *,
    include_stdlib: bool = True,
    include_site_packages: bool = True,
) -> Path:
    """Build the bundle.

    ``include_stdlib`` / ``include_site_packages`` exist so the test suite
    can build a bundle quickly without copying a whole Python runtime.
    """
    bundle = output_dir / f"{APP_NAME}.app"
    if bundle.exists():
        shutil.rmtree(bundle)
    macos_dir = bundle / "Contents" / "MacOS"
    resources_dir = bundle / "Contents" / "Resources"
    lib_dir = bundle / "Contents" / "lib"
    macos_dir.mkdir(parents=True)
    resources_dir.mkdir(parents=True)

    # abspath, not resolve(): the target is usually a venv symlink and we
    # want to keep the venv, not the base interpreter behind it.
    python = os.path.abspath(os.path.expanduser(python))

    # 1. The interpreter itself, as a regular file. A symlink here breaks
    #    the bundle signature and Notification Center then drops every
    #    alert with "app not found".
    shutil.copy2(python, macos_dir / "py")
    (macos_dir / "py").chmod(0o755)

    prefix = _python_prefix(python)

    # 2. The shared library it links against (@executable_path/../lib).
    dylib = prefix / "lib" / "libpython3.12.dylib"
    if include_stdlib and dylib.exists():
        lib_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(dylib, lib_dir / dylib.name)

    # 3. The standard library, so PYTHONHOME=<bundle>/Contents resolves.
    stdlib = prefix / "lib" / "python3.12"
    if include_stdlib and stdlib.is_dir():
        _copy_tree(stdlib, lib_dir / "python3.12")

    # 4. The dependencies (rumps + pyobjc) and the app package.
    site_packages = _site_packages(python)
    if include_site_packages and site_packages and Path(site_packages).is_dir():
        _copy_tree(Path(site_packages), resources_dir / "site-packages")

    _copy_tree(REPO_ROOT / "mmquota", resources_dir / "mmquota")

    # Stale bytecode would be a mismatch with the sources it was compiled
    # from, and writing fresh bytecode into the bundle would break the
    # signature. Ship without any.
    for cache in resources_dir.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)

    launcher = macos_dir / APP_NAME
    launcher.write_text(LAUNCHER)
    launcher.chmod(launcher.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)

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


def sign(bundle: Path) -> bool:
    """Ad-hoc sign the bundle and verify the signature.

    Notification Center only registers a bundle whose signature verifies.
    A broken signature is silently ignored, so this step is not optional.
    """
    code, out = _run(["codesign", "--force", "--deep", "--sign", "-", str(bundle)])
    if code != 0:
        print(f"warning: codesign failed: {out}", file=sys.stderr)
        return False
    code, out = _run(["codesign", "--verify", "--deep", "--strict", str(bundle)])
    if code != 0:
        print(f"warning: signature does not verify: {out}", file=sys.stderr)
        return False
    return True


def write_launch_agent(bundle: Path, label: str = LAUNCH_AGENT_LABEL) -> Path:
    """Write a launchd plist that starts the app at login.

    The app's stdout and stderr are captured under ``~/Library/Logs``.
    Without them launchd swallows both, so an app that dies at startup
    leaves no trace anywhere -- it simply stops appearing in the menu bar,
    and there is nothing to read to find out why.
    """
    agents = Path.home() / "Library" / "LaunchAgents"
    agents.mkdir(parents=True, exist_ok=True)
    logs = Path.home() / "Library" / "Logs"
    logs.mkdir(parents=True, exist_ok=True)
    plist_path = agents / f"{label}.plist"
    plist = {
        "Label": label,
        "ProgramArguments": [str(bundle / "Contents" / "MacOS" / APP_NAME)],
        "RunAtLoad": True,
        "KeepAlive": False,
        "ProcessType": "Interactive",
        "StandardOutPath": str(logs / "MiniMaxQuota.out.log"),
        "StandardErrorPath": str(logs / "MiniMaxQuota.err.log"),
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
    parser.add_argument(
        "--no-sign",
        action="store_true",
        help="skip the ad-hoc code signature (not recommended)",
    )
    args = parser.parse_args(argv)

    output_dir = Path(args.output_dir).expanduser()
    output_dir.mkdir(parents=True, exist_ok=True)

    bundle = build(output_dir, args.python)
    print(f"built {bundle}")

    if not args.no_sign and sys.platform == "darwin":
        if sign(bundle):
            print("signed (ad-hoc) and verified")
        else:
            print(
                "warning: the bundle signature is broken -- Notification Center "
                "will drop every alert until this is fixed",
                file=sys.stderr,
            )

    if args.launch_agent:
        plist_path = write_launch_agent(bundle)
        print(f"wrote {plist_path}")
        print("load it with: launchctl bootstrap gui/$(id -u) "
              f"{plist_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
