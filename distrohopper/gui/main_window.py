"""Main window: sidebar navigation, status bar and cross-page actions."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QElapsedTimer, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import __app_name__, __version__, paths
from ..util import human_time
from .icons import icon
from .pages.backups import BackupsPage
from .pages.configs import ConfigsPage
from .pages.dashboard import DashboardPage
from .pages.home import HomePage
from .pages.migrate import MigratePage
from .pages.packages import PackagesPage
from .pages.settings import SettingsPage
from .pages.software import SoftwareConfigsPage
from .pages.system import SystemPage
from .theme import COLORS
from .workers import TaskRunner

NAV_ITEMS = [
    ("workspace", "Dashboard", "dashboard", "dashboard"),
    ("workspace", "System scan", "system", "system"),
    ("workspace", "Packages", "package", "packages"),
    ("workspace", "System configs", "configs", "configs"),
    ("workspace", "Software configs", "settings", "software"),
    ("workspace", "Home data", "folder", "home"),
    ("migration", "Backups", "backup", "backups"),
    ("migration", "Migration", "migrate", "migrate"),
]


class MainWindow(QMainWindow):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.runner = TaskRunner(self)
        self._scan_clock = QElapsedTimer()
        self._scan_tick = QTimer(self)
        self._scan_tick.setInterval(500)
        self._scan_tick.timeout.connect(self._update_elapsed)
        self._hide_progress_timer = QTimer(self)
        self._hide_progress_timer.setSingleShot(True)
        self._hide_progress_timer.timeout.connect(self._hide_progress)
        self.pages: dict[str, QWidget] = {}
        self.nav_buttons: dict[str, QToolButton] = {}
        self.setWindowTitle(f"{__app_name__} — {ctx.repo_root.name or ctx.repo_root}")
        self.resize(1440, 920)
        self.setMinimumSize(1120, 720)
        self._build()
        self._build_menu()
        self._wire()
        self._restore_geometry()
        QTimer.singleShot(250, self._startup)

    # ------------------------------------------------------------------ #
    def _build(self) -> None:
        self.setAutoFillBackground(True)
        root = QWidget()
        root.setObjectName("root")
        root.setAutoFillBackground(True)
        self.setCentralWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Sidebar ------------------------------------------------------
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(236)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(14, 20, 14, 16)
        side.setSpacing(2)

        brand = QHBoxLayout()
        brand.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(icon("migrate", COLORS["accent"], 30).pixmap(30, 30))
        brand.addWidget(logo)
        brand_column = QVBoxLayout()
        brand_column.setSpacing(0)
        name = QLabel("DistroHopper")
        name.setObjectName("brandName")
        sub = QLabel("DESKTOP MIGRATION")
        sub.setObjectName("brandSub")
        brand_column.addWidget(name)
        brand_column.addWidget(sub)
        brand.addLayout(brand_column)
        brand.addStretch(1)
        side.addLayout(brand)
        side.addSpacing(14)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        last_section = ""
        for section, label, icon_name, page_name in NAV_ITEMS:
            if section != last_section:
                section_label = QLabel("WORKSPACE" if section == "workspace" else "ARCHIVE & MOVE")
                section_label.setObjectName("navSection")
                side.addWidget(section_label)
                last_section = section
            button = QToolButton()
            button.setObjectName("navButton")
            button.setText(label)
            button.setIcon(icon(icon_name, COLORS["text_dim"], 19))
            button.setIconSize(QSize(19, 19))
            button.setCheckable(True)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, name=page_name: self.navigate(name))
            self.nav_group.addButton(button)
            self.nav_buttons[page_name] = button
            side.addWidget(button)
        side.addStretch(1)

        settings_button = QToolButton()
        settings_button.setObjectName("navButton")
        settings_button.setText("Settings")
        settings_button.setIcon(icon("settings", COLORS["text_dim"], 19))
        settings_button.setIconSize(QSize(19, 19))
        settings_button.setCheckable(True)
        settings_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        settings_button.setCursor(Qt.CursorShape.PointingHandCursor)
        settings_button.clicked.connect(lambda: self.navigate("settings"))
        self.nav_group.addButton(settings_button)
        self.nav_buttons["settings"] = settings_button
        side.addWidget(settings_button)
        side.addSpacing(10)

        repo_chip = QFrame()
        repo_chip.setObjectName("repoChip")
        chip_layout = QVBoxLayout(repo_chip)
        chip_layout.setContentsMargins(10, 8, 10, 8)
        chip_layout.setSpacing(2)
        chip_title = QLabel("REPOSITORY")
        chip_title.setObjectName("repoChipTitle")
        self.repo_path_label = QLabel(str(self.ctx.repo_root))
        self.repo_path_label.setObjectName("repoChipPath")
        self.repo_path_label.setWordWrap(True)
        chip_layout.addWidget(chip_title)
        chip_layout.addWidget(self.repo_path_label)
        side.addWidget(repo_chip)
        side.addSpacing(6)
        version = QLabel(f"v{__version__} · local only")
        version.setStyleSheet(f"color: {COLORS['muted']}; font-size: 8pt;")
        version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        side.addWidget(version)
        layout.addWidget(sidebar)

        # Pages --------------------------------------------------------
        self.stack = QStackedWidget()
        self.stack.setAutoFillBackground(True)
        layout.addWidget(self.stack, 1)
        constructors = {
            "dashboard": DashboardPage,
            "system": SystemPage,
            "packages": PackagesPage,
            "configs": ConfigsPage,
            "software": SoftwareConfigsPage,
            "home": HomePage,
            "backups": BackupsPage,
            "migrate": MigratePage,
            "settings": SettingsPage,
        }
        for name, cls in constructors.items():
            page = cls(self.ctx, self)
            self.pages[name] = page
            self.stack.addWidget(page)
        self.backups_page: BackupsPage = self.pages["backups"]  # type: ignore[assignment]
        self.migrate_page: MigratePage = self.pages["migrate"]  # type: ignore[assignment]
        self.dashboard_page: DashboardPage = self.pages["dashboard"]  # type: ignore[assignment]

        # Status bar ---------------------------------------------------
        self.status_label = QLabel("Starting…")
        self.statusBar().addWidget(self.status_label, 1)
        self.elapsed_label = QLabel("0:00")
        self.elapsed_label.setStyleSheet(
            f"color: {COLORS['muted']}; font-family: monospace; font-size: 9pt; padding-left: 8px;"
        )
        self.elapsed_label.setToolTip("Elapsed time of the current scan")
        self.elapsed_label.setVisible(False)
        self.statusBar().addPermanentWidget(self.elapsed_label)
        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedWidth(260)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setVisible(False)
        self.statusBar().addPermanentWidget(self.progress_bar)
        self.repo_status = QLabel(str(self.ctx.repo_root))
        self.repo_status.setStyleSheet(f"color: {COLORS['muted']}; padding-right: 6px;")
        self.statusBar().addPermanentWidget(self.repo_status)
        self.statusBar().setSizeGripEnabled(False)

    def _build_menu(self) -> None:
        menu = self.menuBar()
        file_menu = menu.addMenu("File")
        new_action = QAction("New checkpoint…", self)
        new_action.setShortcut(QKeySequence("Ctrl+N"))
        new_action.triggered.connect(self.create_checkpoint)
        file_menu.addAction(new_action)
        update_action = QAction("Rolling update…", self)
        update_action.setShortcut(QKeySequence("Ctrl+U"))
        update_action.triggered.connect(self.quick_update)
        file_menu.addAction(update_action)
        restore_action = QAction("Restore latest checkpoint…", self)
        restore_action.triggered.connect(self.restore_latest)
        file_menu.addAction(restore_action)
        file_menu.addSeparator()
        export_action = QAction("Export latest snapshot…", self)
        export_action.triggered.connect(self.export_latest)
        file_menu.addAction(export_action)
        file_menu.addSeparator()
        quit_action = QAction("Quit", self)
        quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        tools_menu = menu.addMenu("Tools")
        rescan = QAction("Rescan this machine", self)
        rescan.setShortcut(QKeySequence("Ctrl+R"))
        rescan.triggered.connect(self.rescan_all)
        tools_menu.addAction(rescan)
        verify = QAction("Verify repository…", self)
        verify.triggered.connect(self.backups_page._verify)
        tools_menu.addAction(verify)
        gc = QAction("Garbage collect…", self)
        gc.triggered.connect(self.backups_page._gc)
        tools_menu.addAction(gc)
        tools_menu.addSeparator()
        open_repo = QAction("Open repository folder", self)
        open_repo.triggered.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.ctx.repo_root)))
        )
        tools_menu.addAction(open_repo)

        view_menu = menu.addMenu("View")
        for index, (_, label, _, page_name) in enumerate(NAV_ITEMS, start=1):
            action = QAction(label, self)
            action.setShortcut(QKeySequence(f"Ctrl+{index}"))
            action.triggered.connect(lambda _checked=False, name=page_name: self.navigate(name))
            view_menu.addAction(action)
        settings_action = QAction("Settings", self)
        settings_action.setShortcut(QKeySequence("Ctrl+,"))
        settings_action.triggered.connect(lambda: self.navigate("settings"))
        view_menu.addAction(settings_action)

        help_menu = menu.addMenu("Help")
        github_action = QAction("Open GitHub repository", self)
        github_action.triggered.connect(
            lambda: QDesktopServices.openUrl(
                QUrl("https://github.com/dannyboyjaros/DistroHopper")
            )
        )
        help_menu.addAction(github_action)
        help_menu.addSeparator()
        about_action = QAction("About DistroHopper", self)
        about_action.triggered.connect(self._about)
        help_menu.addAction(about_action)
        keys = QAction("Keyboard shortcuts", self)
        keys.triggered.connect(self._shortcuts)
        help_menu.addAction(keys)

    def _wire(self) -> None:
        self.ctx.status.connect(self._set_status)
        self.ctx.progress.connect(self._on_progress)
        self.ctx.repoChanged.connect(self._on_repo_changed)
        self.ctx.busyChanged.connect(self._on_busy)
        self.ctx.snapshotsUpdated.connect(self._on_snapshots)

    def _restore_geometry(self) -> None:
        window = self.ctx.settings.get("window") or {}
        try:
            if window.get("width") and window.get("height"):
                self.resize(int(window["width"]), int(window["height"]))
            if window.get("x") is not None and window.get("y") is not None:
                self.move(int(window["x"]), int(window["y"]))
            if window.get("maximized"):
                self.showMaximized()
        except (TypeError, ValueError):
            pass

    # ------------------------------------------------------------------ #
    def _startup(self) -> None:
        self.navigate("dashboard")
        self.ctx.bootstrap(self.runner)

    def navigate(self, name: str) -> None:
        page = self.pages.get(name)
        if not page:
            return
        self.stack.setCurrentWidget(page)
        button = self.nav_buttons.get(name)
        if button:
            button.setChecked(True)
        try:
            page.activate()
        except Exception as exc:  # noqa: BLE001 - page activation should never crash the app
            self._set_status(f"Could not open page: {exc}")

    def start_migration(self, target_id: str) -> None:
        self.navigate("migrate")
        QTimer.singleShot(50, lambda: self.migrate_page.select_target(target_id))

    # ------------------------------------------------------------------ #
    def create_checkpoint(self) -> None:
        self.backups_page.create_checkpoint()

    def quick_update(self) -> None:
        self.backups_page.rolling_update()

    def restore_latest(self) -> None:
        self.backups_page.restore_latest()

    def export_latest(self) -> None:
        self.backups_page.export_latest()

    def rescan_all(self) -> None:
        self.ctx.bootstrap(self.runner, force=True)

    # ------------------------------------------------------------------ #
    def _set_status(self, text: str) -> None:
        self.status_label.setText(text)

    def show_toast(self, text: str) -> None:
        self.statusBar().showMessage(text, 6000)
        self.status_label.setText(text)

    def _on_progress(self, stage: str, current: int, total: int, detail: str) -> None:
        finished = stage in ("done", "restore", "export", "verify") and (
            total == 0 or current >= total
        )
        self.progress_bar.setVisible(True)
        if total > 0:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(min(current, total))
        else:
            self.progress_bar.setRange(0, 0)
        if detail:
            if finished:
                elapsed = self._elapsed_text()
                self.status_label.setText(f"{detail} · {elapsed}")
            else:
                self.status_label.setText(detail)
        if finished:
            self._scan_tick.stop()
            self.elapsed_label.setText(self._elapsed_text())
            self.elapsed_label.setVisible(True)
            self._hide_progress_timer.start(10000)
        else:
            if not self._scan_tick.isActive():
                self._scan_clock.restart()
                self._scan_tick.start()
                self.elapsed_label.setVisible(True)
            self._hide_progress_timer.stop()
            self._update_elapsed()

    def _elapsed_text(self) -> str:
        if not self._scan_clock.isValid():
            return "0:00"
        seconds = max(0, int(self._scan_clock.elapsed() / 1000))
        return f"{seconds // 60}:{seconds % 60:02d}"

    def _update_elapsed(self) -> None:
        if self._scan_clock.isValid():
            self.elapsed_label.setText(self._elapsed_text())

    def _hide_progress(self) -> None:
        self.progress_bar.setVisible(False)
        self.elapsed_label.setVisible(False)

    def _on_busy(self, busy: bool) -> None:
        # The scan pipeline owns the progress bar; stage transitions briefly
        # drop the busy counter and must not make the bar flicker.
        if busy:
            self._hide_progress_timer.stop()

    def _on_repo_changed(self, root: str) -> None:
        self.repo_path_label.setText(root)
        self.repo_status.setText(root)
        self.setWindowTitle(f"{__app_name__} — {Path(root).name or root}")
        self.dashboard_page._readiness_cache.clear()

    def _on_snapshots(self, snapshots: list) -> None:
        if snapshots:
            latest = snapshots[0]
            self.repo_status.setText(f"{len(snapshots)} checkpoints · latest {human_time(latest.created_at)}")
        else:
            self.repo_status.setText(str(self.ctx.repo_root))

    def _about(self) -> None:
        QMessageBox.about(
            self,
            f"About {__app_name__}",
            f"<h3>{__app_name__} {__version__}</h3>"
            "<p>Portable Linux desktop migration and rolling configuration backup.</p>"
            "<p>Everything is stored locally in a content-addressed repository. "
            "Package names are mapped across apt, pacman, dnf, zypper, Portage, XBPS, apk and Nix.</p>"
            f"<p><b>Repository:</b><br>{self.ctx.repo_root}<br>"
            f"<b>Settings:</b><br>{paths.settings_path()}</p>"
            '<p><a href="https://github.com/dannyboyjaros/DistroHopper">'
            "github.com/dannyboyjaros/DistroHopper</a></p>"
            "<p>MIT licensed. Review generated migration scripts before running them.</p>",
        )

    def _shortcuts(self) -> None:
        QMessageBox.information(
            self,
            "Keyboard shortcuts",
            "Ctrl+N  New checkpoint\n"
            "Ctrl+U  Rolling update\n"
            "Ctrl+R  Rescan this machine\n"
            "Ctrl+1…7  Switch pages\n"
            "Ctrl+,  Settings\n"
            "Ctrl+Q  Quit",
        )

    # ------------------------------------------------------------------ #
    def closeEvent(self, event):  # noqa: N802
        window = {
            "width": self.width(),
            "height": self.height(),
            "x": self.x(),
            "y": self.y(),
            "maximized": self.isMaximized(),
        }
        self.ctx.settings["window"] = window
        self.ctx.save_settings()
        self.ctx.close()
        super().closeEvent(event)
