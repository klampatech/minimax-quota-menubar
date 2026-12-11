"""The .app bundle and launchd agent builder."""

from __future__ import annotations

import sys

import plistlib
import stat
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import build_app  # noqa: E402


def _build(tmp_path, **kwargs):
    """Build a bundle quickly (no full Python runtime copy)."""
    return build_app.build(
        tmp_path,
        sys.executable,
        include_stdlib=False,
        include_site_packages=False,
        **kwargs,
    )


def test_build_creates_a_bundle_with_the_package_inside(tmp_path):
    bundle = _build(tmp_path)

    assert bundle.name == "MiniMaxQuota.app"
    assert (bundle / "Contents" / "MacOS" / "MiniMaxQuota").exists()
    assert (bundle / "Contents" / "Resources" / "mmquota" / "app.py").exists()
    assert (bundle / "Contents" / "Info.plist").exists()


def test_the_launcher_is_executable(tmp_path):
    bundle = _build(tmp_path)

    mode = (bundle / "Contents" / "MacOS" / "MiniMaxQuota").stat().st_mode

    assert mode & stat.S_IXUSR
    assert mode & stat.S_IXGRP
    assert mode & stat.S_IXOTH


def test_the_launcher_points_pythonpath_at_the_bundled_package(tmp_path):
    bundle = _build(tmp_path)

    launcher = (bundle / "Contents" / "MacOS" / "MiniMaxQuota").read_text()

    assert "PYTHONPATH" in launcher
    assert "$CONTENTS/Resources" in launcher


def test_the_interpreter_is_a_regular_file_inside_the_bundle(tmp_path):
    """A symlink out of the bundle breaks the code signature.

    ``codesign`` then reports ``invalid destination for symbolic link in
    bundle`` and Notification Center drops every alert with
    ``dropping msg 101 app not found``. The interpreter has to be copied in
    as a regular file.
    """
    bundle = _build(tmp_path)

    py = bundle / "Contents" / "MacOS" / "py"

    assert py.exists()
    assert not py.is_symlink()
    assert py.stat().st_size > 0


def test_no_symlink_in_the_bundle_points_outside_it(tmp_path):
    """The whole bundle must be sealable, so no link may escape it."""
    bundle = _build(tmp_path)

    for path in bundle.rglob("*"):
        if path.is_symlink():
            resolved = path.resolve()
            assert str(resolved).startswith(str(bundle.resolve())), path


def test_the_launcher_runs_the_in_bundle_interpreter(tmp_path):
    bundle = _build(tmp_path)

    launcher = (bundle / "Contents" / "MacOS" / "MiniMaxQuota").read_text()

    assert '"$HERE/py"' in launcher


def test_the_info_plist_marks_the_app_as_a_menu_bar_only_agent(tmp_path):
    bundle = _build(tmp_path)

    info = plistlib.loads(
        (bundle / "Contents" / "Info.plist").read_bytes()
    )

    assert info["LSUIElement"] is True
    assert info["CFBundleIdentifier"] == "com.klampatech.mmquota"
    assert info["CFBundleExecutable"] == "MiniMaxQuota"


def test_rebuilding_replaces_the_old_bundle(tmp_path):
    first = _build(tmp_path)
    (first / "Contents" / "Resources" / "stale.txt").write_text("old")

    _build(tmp_path)

    assert not (first / "Contents" / "Resources" / "stale.txt").exists()


def test_launch_agent_starts_at_login(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    bundle = _build(tmp_path)

    plist_path = build_app.write_launch_agent(bundle)

    data = plistlib.loads(plist_path.read_bytes())
    assert data["RunAtLoad"] is True
    assert data["Label"] == "com.klampatech.minimaxquota"
    assert data["ProgramArguments"][0].endswith("MiniMaxQuota")


def test_the_launch_agent_captures_the_apps_output(tmp_path, monkeypatch):
    """A crash at startup has to leave a trace.

    Without these paths launchd swallows stdout and stderr, so the app
    simply stops showing up in the menu bar and there is nothing at all to
    read to find out why.
    """
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    bundle = _build(tmp_path)

    plist_path = build_app.write_launch_agent(bundle)

    data = plistlib.loads(plist_path.read_bytes())
    assert data["StandardOutPath"].endswith("MiniMaxQuota.out.log")
    assert data["StandardErrorPath"].endswith("MiniMaxQuota.err.log")


def test_the_bundle_is_signed_so_notifications_are_delivered(tmp_path, monkeypatch):
    """The signature is what lets macOS register the app for notifications.

    It has to be part of the build, not a manual step: an unsigned bundle
    silently drops every alert.
    """
    calls = []

    def _fake_run(cmd):
        calls.append(cmd)
        return 0, ""

    monkeypatch.setattr(build_app, "_run", _fake_run)

    assert build_app.sign(tmp_path / "MiniMaxQuota.app") is True
    assert any("codesign" in " ".join(cmd) for cmd in calls)


def test_the_launcher_never_writes_bytecode_into_the_bundle():
    """A changing file inside a signed bundle breaks its seal.

    macOS verifies every sealed resource on launch, so the ``__pycache__``
    that Python writes into the bundle would make the signature fail and
    the alerts would stop again.
    """
    from tools.build_app import LAUNCHER

    assert "PYTHONDONTWRITEBYTECODE=1" in LAUNCHER


def test_the_built_bundle_contains_no_bytecode(tmp_path):
    """Nothing that changes after signing may ship inside the bundle."""
    import tools.build_app as builder

    bundle = builder.build(
        tmp_path,
        sys.executable,
        include_stdlib=False,
        include_site_packages=False,
    )

    caches = list((bundle / "Contents" / "Resources").rglob("__pycache__"))
    assert caches == [], f"bytecode directories shipped inside the bundle: {caches}"


def test_the_bundle_id_and_the_login_agent_label_are_separate():
    """They serve different purposes and must be able to differ.

    macOS stores a per-bundle-identifier notification authorisation
    decision, and an identifier that was used by a broken bundle stays
    refused for good. The login agent label has no such constraint, so
    it is kept stable while the bundle identifier can move.
    """
    from tools.build_app import BUNDLE_ID, LAUNCH_AGENT_LABEL

    assert BUNDLE_ID != LAUNCH_AGENT_LABEL
    assert BUNDLE_ID.startswith("com.klampatech.")
    assert LAUNCH_AGENT_LABEL.startswith("com.klampatech.")
