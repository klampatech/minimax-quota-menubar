"""The .app bundle and launchd agent builder."""

from __future__ import annotations

import plistlib
import stat
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import build_app  # noqa: E402


def test_build_creates_a_bundle_with_the_package_inside(tmp_path):
    bundle = build_app.build(tmp_path, "/usr/bin/python3")

    assert bundle.name == "MiniMaxQuota.app"
    assert (bundle / "Contents" / "MacOS" / "MiniMaxQuota").exists()
    assert (bundle / "Contents" / "Resources" / "mmquota" / "app.py").exists()
    assert (bundle / "Contents" / "Info.plist").exists()


def test_the_launcher_is_executable(tmp_path):
    bundle = build_app.build(tmp_path, "/usr/bin/python3")

    mode = (bundle / "Contents" / "MacOS" / "MiniMaxQuota").stat().st_mode

    assert mode & stat.S_IXUSR
    assert mode & stat.S_IXGRP
    assert mode & stat.S_IXOTH


def test_the_launcher_points_pythonpath_at_the_bundled_package(tmp_path):
    bundle = build_app.build(tmp_path, "/usr/bin/python3")

    launcher = (bundle / "Contents" / "MacOS" / "MiniMaxQuota").read_text()

    assert "PYTHONPATH" in launcher
    assert "/usr/bin/python3" in launcher


def test_the_interpreter_lives_inside_the_bundle(tmp_path):
    """Notification Center attributes alerts to the bundle owning the process.

    If the interpreter is launched from outside the bundle the app loses its
    bundle identifier and the notification is dropped, so the interpreter has
    to be symlinked into Contents/MacOS.
    """
    bundle = build_app.build(tmp_path, "/usr/bin/python3")

    py_link = bundle / "Contents" / "MacOS" / "py"

    assert py_link.is_symlink()
    assert py_link.resolve() == Path("/usr/bin/python3").resolve()


def test_the_launcher_runs_the_in_bundle_interpreter(tmp_path):
    bundle = build_app.build(tmp_path, "/usr/bin/python3")

    launcher = (bundle / "Contents" / "MacOS" / "MiniMaxQuota").read_text()

    assert '"$HERE/py"' in launcher


def test_the_info_plist_marks_the_app_as_a_menu_bar_only_agent(tmp_path):
    bundle = build_app.build(tmp_path, "/usr/bin/python3")

    info = plistlib.loads(
        (bundle / "Contents" / "Info.plist").read_bytes()
    )

    assert info["LSUIElement"] is True
    assert info["CFBundleIdentifier"] == "com.klampatech.minimaxquota"
    assert info["CFBundleExecutable"] == "MiniMaxQuota"


def test_rebuilding_replaces_the_old_bundle(tmp_path):
    first = build_app.build(tmp_path, "/usr/bin/python3")
    (first / "Contents" / "Resources" / "stale.txt").write_text("old")

    build_app.build(tmp_path, "/usr/bin/python3")

    assert not (first / "Contents" / "Resources" / "stale.txt").exists()


def test_launch_agent_starts_at_login(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    bundle = build_app.build(tmp_path, "/usr/bin/python3")

    plist_path = build_app.write_launch_agent(bundle)

    data = plistlib.loads(plist_path.read_bytes())
    assert data["RunAtLoad"] is True
    assert data["Label"] == "com.klampatech.minimaxquota"
    assert data["ProgramArguments"][0].endswith("MiniMaxQuota")
