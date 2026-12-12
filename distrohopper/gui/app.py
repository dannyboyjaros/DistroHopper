"""Application bootstrap for the PySide6 GUI."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPalette
from PySide6.QtWidgets import QApplication, QMessageBox

from .. import __app_id__, __app_name__, __version__, paths
from ..logging_setup import install_exception_hook, setup_logging
from .context import AppContext
from .main_window import MainWindow
from .theme import COLORS, STYLESHEET


def _application_icon() -> QIcon:
    candidate = paths.assets_dir() / "icon.svg"
    return QIcon(str(candidate)) if candidate.is_file() else QIcon()


def _choose_font(app: QApplication) -> None:
    families = set(QFontDatabase.families())
    for family in ("Inter", "Noto Sans", "Cantarell", "DejaVu Sans"):
        if family in families:
            font = QFont(family, 10)
            font.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
            app.setFont(font)
            return


def _dark_palette() -> QPalette:
    """Ensure unstyled containers never fall back to a light system palette."""
    palette = QPalette()
    window = QColor(COLORS["bg"])
    surface = QColor(COLORS["surface"])
    card = QColor(COLORS["card_alt"])
    text = QColor(COLORS["text"])
    dim = QColor(COLORS["muted"])
    accent = QColor(COLORS["accent_strong"])
    palette.setColor(QPalette.ColorRole.Window, window)
    palette.setColor(QPalette.ColorRole.WindowText, text)
    palette.setColor(QPalette.ColorRole.Base, surface)
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#191d28"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, card)
    palette.setColor(QPalette.ColorRole.ToolTipText, text)
    palette.setColor(QPalette.ColorRole.Text, text)
    palette.setColor(QPalette.ColorRole.Button, card)
    palette.setColor(QPalette.ColorRole.ButtonText, text)
    palette.setColor(QPalette.ColorRole.BrightText, QColor(COLORS["red"]))
    palette.setColor(QPalette.ColorRole.Link, QColor(COLORS["cyan"]))
    palette.setColor(QPalette.ColorRole.Highlight, accent)
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.PlaceholderText, dim)
    palette.setColor(QPalette.ColorRole.Light, QColor(COLORS["border"]))
    palette.setColor(QPalette.ColorRole.Midlight, QColor(COLORS["border_soft"]))
    palette.setColor(QPalette.ColorRole.Mid, QColor(COLORS["border"]))
    palette.setColor(QPalette.ColorRole.Dark, QColor("#090b10"))
    palette.setColor(QPalette.ColorRole.Shadow, QColor("#06070a"))
    for role in (
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.Text,
        QPalette.ColorRole.ButtonText,
        QPalette.ColorRole.PlaceholderText,
    ):
        palette.setColor(QPalette.ColorGroup.Disabled, role, dim)
    return palette


def apply_theme(app: QApplication) -> None:
    """Apply the full dark theme: palette, stylesheet and icon tokens."""
    _choose_font(app)
    app.setPalette(_dark_palette())
    assets = paths.assets_dir()
    check_icon = (assets / "check.svg").as_posix()
    radio_icon = (assets / "radio.svg").as_posix()
    chevron_icon = (assets / "chevron-down.svg").as_posix()
    style = (
        STYLESHEET.replace("__CHECK_ICON__", f'url("{check_icon}")')
        .replace("__RADIO_ICON__", f'url("{radio_icon}")')
        .replace("__CHEVRON_ICON__", f'url("{chevron_icon}")')
    )
    app.setStyleSheet(style)
    app.setWindowIcon(_application_icon())


def run_gui(repo_root: Path | None = None, *, demo: bool = False) -> int:
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName(__app_name__)
    app.setApplicationDisplayName(__app_name__)
    app.setApplicationVersion(__version__)
    app.setOrganizationName("DistroHopper")
    app.setDesktopFileName(__app_id__)
    app.setStyle("Fusion")
    apply_theme(app)
    log_path = setup_logging()
    install_exception_hook(
        lambda exc: QMessageBox.critical(
            None,
            "DistroHopper error",
            f"An unexpected error occurred:\n\n{exc}\n\nDiagnostics: {log_path}",
        )
    )

    if demo:
        try:
            from ..demo import seed_demo

            repo_root = seed_demo(paths.demo_repo_root(), force=False)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(None, "Demo workspace", f"Could not prepare the demo workspace:\n{exc}")

    try:
        context = AppContext(repo_root)
    except Exception as exc:  # noqa: BLE001
        QMessageBox.critical(
            None,
            "DistroHopper could not start",
            f"The repository at {repo_root or paths.default_repo_root()} could not be opened:\n\n{exc}",
        )
        return 1

    window = MainWindow(context)
    window.show()
    return app.exec()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="distrohopper-gui", description="DistroHopper graphical interface")
    parser.add_argument("--repo", "-r", help="Repository directory")
    parser.add_argument("--demo", action="store_true", help="Open the demo workspace")
    args = parser.parse_args(argv)
    if args.repo:
        os.environ["DISTROHOPPER_HOME"] = str(Path(args.repo).expanduser().resolve())
    return run_gui(Path(args.repo).expanduser() if args.repo else None, demo=args.demo)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
