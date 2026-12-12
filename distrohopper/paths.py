"""Filesystem locations used by DistroHopper.

The application is portable: all mutable state lives in a single repository
directory.  It can be relocated, copied to a USB stick, or pointed at a
mounted home directory from another machine.

Resolution order for the repository root:

1. ``--home`` / ``DISTROHOPPER_HOME``
2. ``portable.flag`` next to the executable (portable mode)
3. ``$XDG_DATA_HOME/distrohopper`` (normally ``~/.local/share/distrohopper``)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR_NAME = "distrohopper"
PORTABLE_FLAG = "portable.flag"


def package_root() -> Path:
    """Directory that contains the ``distrohopper`` package."""
    return Path(__file__).resolve().parent


def project_root() -> Path:
    """Best effort project root (works in source checkouts and PyInstaller)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return package_root().parent


def data_dir() -> Path:
    """Read-only bundled data directory (package maps, catalogs)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "data"
        if candidate.is_dir():
            return candidate
    for candidate in (package_root() / "data", project_root() / "data"):
        if candidate.is_dir():
            return candidate
    return package_root() / "data"


def assets_dir() -> Path:
    """Bundled icons and logo."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "assets"
        if candidate.is_dir():
            return candidate
    for candidate in (package_root() / "assets", project_root() / "assets"):
        if candidate.is_dir():
            return candidate
    return package_root() / "assets"


def data_file(name: str) -> Path:
    path = data_dir() / name
    if not path.is_file():
        raise FileNotFoundError(f"Bundled data file not found: {path}")
    return path


def config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))


def user_home() -> Path:
    return Path(os.environ.get("HOME") or Path.home())


def _portable_marker() -> Path | None:
    bases = [Path(sys.executable).resolve().parent, project_root()]
    appimage = os.environ.get("APPIMAGE")
    if appimage:
        bases.insert(0, Path(appimage).resolve().parent)
    for base in bases:
        marker = base / PORTABLE_FLAG
        if marker.is_file():
            return base
    return None


def _sandboxed() -> bool:
    return bool(
        os.environ.get("FLATPAK_ID")
        or os.environ.get("container") == "flatpak"
        or Path("/run/host/container-manager").is_file()
    )


def _data_home() -> Path:
    # Inside a Flatpak, XDG_DATA_HOME points at the sandbox's private app data.
    # Backups belong with the user's real desktop data instead.
    if _sandboxed():
        return Path.home() / ".local" / "share"
    return Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))


def default_repo_root() -> Path:
    env = os.environ.get("DISTROHOPPER_HOME")
    if env:
        return Path(env).expanduser().resolve()
    marker = _portable_marker()
    if marker is not None:
        return (marker / "DistroHopperData").resolve()
    return _data_home() / APP_DIR_NAME


def settings_path() -> Path:
    return config_home() / APP_DIR_NAME / "settings.json"


def demo_repo_root() -> Path:
    env = os.environ.get("DISTROHOPPER_DEMO_HOME")
    if env:
        return Path(env).expanduser().resolve()
    return _data_home() / f"{APP_DIR_NAME}-demo"
