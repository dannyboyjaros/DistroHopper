"""Application logging for diagnostics and support bundles."""

from __future__ import annotations

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path


def log_file_path() -> Path:
    state = os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local" / "state")
    return Path(state).expanduser() / "distrohopper" / "distrohopper.log"


def setup_logging(*, verbose: bool = False, console: bool = False) -> Path:
    """Configure rotating file logging and return the log path.

    Logs live outside the backup repository so a read-only or portable
    repository never receives diagnostic noise.
    """
    path = log_file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    if getattr(root, "_distrohopper_configured", False):
        return path
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    try:
        handler = RotatingFileHandler(
            path, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        handler.setFormatter(formatter)
        root.addHandler(handler)
    except OSError:
        pass
    if verbose or console:
        stream = logging.StreamHandler(sys.stderr)
        stream.setFormatter(formatter)
        root.addHandler(stream)
    root._distrohopper_configured = True  # type: ignore[attr-defined]
    return path


def install_exception_hook(on_error=None) -> None:
    """Log uncaught exceptions; optionally notify the GUI user."""
    original = sys.excepthook

    def hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            original(exc_type, exc, tb)
            return
        logging.getLogger("distrohopper").exception(
            "Unhandled exception", exc_info=(exc_type, exc, tb)
        )
        if on_error is not None:
            try:
                on_error(exc)
            except Exception:
                pass
        original(exc_type, exc, tb)

    sys.excepthook = hook
