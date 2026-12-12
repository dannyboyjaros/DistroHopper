"""Application settings, repository management and demo workspace."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ... import __version__, paths
from ...core.homefiles import DEFAULT_EXCLUDES, parse_rules
from ...demo import seed_demo
from ...logging_setup import log_file_path
from ...util import human_size
from ..icons import icon
from ..theme import COLORS
from ..widgets import Card, KeyValueGrid
from ..workers import run_with_progress
from .base import BasePage


class SettingsPage(BasePage):
    page_name = "settings"

    def __init__(self, ctx, main_window):
        super().__init__(
            ctx,
            main_window,
            "Settings",
            "Repository location, backup defaults, exclusions and the demo workspace.",
        )
        self._build()
        self.ctx.repoChanged.connect(lambda _root: self._refresh_repo_info())

    def _build(self) -> None:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 5, 10)
        layout.setSpacing(14)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        scroll.setWidget(content)
        self.content.addWidget(scroll, 1)

        # Repository ---------------------------------------------------
        repo_card = Card()
        repo_card.with_header("Repository", "Portable folder containing the database, snapshots and objects")
        row = QHBoxLayout()
        row.setSpacing(8)
        self.repo_edit = QLineEdit(str(self.ctx.repo_root))
        row.addWidget(self.repo_edit, 1)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse_repo)
        row.addWidget(browse)
        apply_button = QPushButton("Switch repository")
        apply_button.setProperty("variant", "primary")
        apply_button.clicked.connect(self._switch_repo)
        row.addWidget(apply_button)
        repo_card.add_layout(row)
        self.repo_info = QLabel("")
        self.repo_info.setWordWrap(True)
        self.repo_info.setStyleSheet(f"color: {COLORS['text_dim']}; font-family: monospace; font-size: 9pt;")
        repo_card.add(self.repo_info)
        actions = QHBoxLayout()
        actions.setSpacing(7)
        open_repo = QPushButton("Open folder")
        open_repo.setProperty("variant", "ghost")
        open_repo.setIcon(icon("external", COLORS["text_dim"], 15))
        open_repo.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.ctx.repo_root))))
        actions.addWidget(open_repo)
        init = QPushButton("Initialize here")
        init.setProperty("variant", "ghost")
        init.setIcon(icon("plus", COLORS["text_dim"], 15))
        init.clicked.connect(self._initialize_repo)
        actions.addWidget(init)
        actions.addStretch(1)
        repo_card.add_layout(actions)
        layout.addWidget(repo_card)

        # Defaults -----------------------------------------------------
        defaults = Card()
        defaults.with_header("Backup defaults", "Applied to new checkpoints")
        comp_row = QHBoxLayout()
        comp_row.setSpacing(10)
        comp_label = QLabel("Compression level")
        comp_label.setMinimumWidth(150)
        comp_row.addWidget(comp_label)
        self.level_slider = QSlider(Qt.Orientation.Horizontal)
        self.level_slider.setRange(1, 19)
        self.level_slider.setValue(self.ctx.manager.objects.level)
        self.level_slider.valueChanged.connect(lambda value: self.level_value.setText(str(value)))
        comp_row.addWidget(self.level_slider, 1)
        self.level_value = QLabel(str(self.ctx.manager.objects.level))
        self.level_value.setMinimumWidth(28)
        self.level_value.setAlignment(Qt.AlignmentFlag.AlignRight)
        comp_row.addWidget(self.level_value)
        defaults.add_layout(comp_row)
        comp_note = QLabel(
            "Zstandard level. 3 is fast and portable; higher levels save space on large home directories but slow "
            "down checkpoints."
        )
        comp_note.setWordWrap(True)
        comp_note.setStyleSheet(f"color: {COLORS['muted']}; font-size: 9pt;")
        defaults.add(comp_note)

        self.include_language = QCheckBox("Include pip, npm, cargo and gem packages in the inventory")
        self.include_language.setChecked(bool(self.ctx.settings.get("include_language", True)))
        defaults.add(self.include_language)
        self.include_sensitive = QCheckBox("Preselect sensitive configuration groups (keys, sessions, credentials)")
        self.include_sensitive.setChecked(bool(self.ctx.settings.get("include_sensitive_defaults", False)))
        defaults.add(self.include_sensitive)
        save_defaults = QPushButton("Save defaults")
        save_defaults.setProperty("variant", "primary")
        save_defaults.setIcon(icon("check", "#ffffff", 15))
        save_defaults.clicked.connect(self._save_defaults)
        save_row = QHBoxLayout()
        save_row.addWidget(save_defaults)
        save_row.addStretch(1)
        defaults.add_layout(save_row)
        layout.addWidget(defaults)

        # Exclusions ---------------------------------------------------
        excludes_card = Card()
        excludes_card.with_header("Exclusion rules", "Glob patterns ignored when scanning home data")
        self.excludes_edit = QPlainTextEdit()
        self.excludes_edit.setPlainText("\n".join(self.ctx.excludes))
        self.excludes_edit.setMaximumHeight(190)
        excludes_card.add(self.excludes_edit)
        ex_actions = QHBoxLayout()
        save_excludes = QPushButton("Save and rescan")
        save_excludes.setIcon(icon("refresh", COLORS["text_dim"], 15))
        save_excludes.clicked.connect(self._save_excludes)
        ex_actions.addWidget(save_excludes)
        reset = QPushButton("Reset defaults")
        reset.setProperty("variant", "subtle")
        reset.clicked.connect(self._reset_excludes)
        ex_actions.addWidget(reset)
        ex_actions.addStretch(1)
        excludes_card.add_layout(ex_actions)
        layout.addWidget(excludes_card)

        # Demo ---------------------------------------------------------
        demo = Card()
        demo.with_header("Demo workspace", "Explore DistroHopper with a realistic sample Debian + KDE checkpoint")
        demo_note = QLabel(
            "Creates a self-contained repository with two checkpoints, 65 packages, desktop configuration and "
            "sample documents. It can be reset at any time without touching your real backups."
        )
        demo_note.setWordWrap(True)
        demo_note.setStyleSheet(f"color: {COLORS['text_dim']};")
        demo.add(demo_note)
        demo_row = QHBoxLayout()
        demo_row.setSpacing(7)
        create_demo = QPushButton("Create / reset demo")
        create_demo.setProperty("variant", "primary")
        create_demo.setIcon(icon("sparkle", "#ffffff", 15))
        create_demo.clicked.connect(self._create_demo)
        demo_row.addWidget(create_demo)
        use_demo = QPushButton("Switch to demo")
        use_demo.setIcon(icon("migrate", COLORS["text_dim"], 15))
        use_demo.clicked.connect(self._switch_demo)
        demo_row.addWidget(use_demo)
        open_demo = QPushButton("Open demo folder")
        open_demo.setProperty("variant", "subtle")
        open_demo.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.demo_repo_root()))))
        demo_row.addWidget(open_demo)
        demo_row.addStretch(1)
        demo.add_layout(demo_row)
        self.demo_path = QLabel(str(paths.demo_repo_root()))
        self.demo_path.setStyleSheet(f"color: {COLORS['muted']}; font-family: monospace; font-size: 9pt;")
        self.demo_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        demo.add(self.demo_path)
        layout.addWidget(demo)

        # About --------------------------------------------------------
        about = Card()
        about.with_header("About DistroHopper", f"Version {__version__} · MIT licensed")
        about_text = QLabel(
            "A portable desktop migration tool for Linux. It scans the running system, maintains a rolling "
            "content-addressed backup of configuration and important files, and maps installed software onto "
            "another distribution's package manager. Everything is stored locally; nothing is uploaded."
        )
        about_text.setWordWrap(True)
        about_text.setStyleSheet(f"color: {COLORS['text_dim']};")
        about.add(about_text)
        self.github_link = QLabel(
            '<a href="https://github.com/dannyboyjaros/DistroHopper" '
            'style="color: #4cc9f0; text-decoration: none;">'
            "github.com/dannyboyjaros/DistroHopper</a>"
        )
        self.github_link.setOpenExternalLinks(True)
        self.github_link.setTextFormat(Qt.TextFormat.RichText)
        self.github_link.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.github_link.setToolTip("Open the DistroHopper repository on GitHub")
        about.add(self.github_link)
        grid = KeyValueGrid(columns=2)
        grid.add("Repository", str(self.ctx.repo_root), mono=True)
        grid.add("Settings file", str(paths.settings_path()), mono=True)
        grid.add("Bundled data", str(paths.data_dir()), mono=True)
        grid.add("Diagnostics log", str(log_file_path()), mono=True)
        grid.add("Compression", self.ctx.manager.objects.compression, mono=True)
        about.add(grid)
        layout.addWidget(about)
        layout.addStretch(1)
        self._refresh_repo_info()

    # ------------------------------------------------------------------ #
    def activate(self) -> None:
        self.repo_edit.setText(str(self.ctx.repo_root))
        self._refresh_repo_info()

    def _refresh_repo_info(self) -> None:
        try:
            stats = self.ctx.manager.stats()
        except Exception as exc:
            self.repo_info.setText(f"Repository unavailable: {exc}")
            return
        self.repo_info.setText(
            f"{stats['repo_root']}\n"
            f"{stats['snapshots']} checkpoints · {stats['objects']} objects · "
            f"{human_size(stats['physical_bytes'])} on disk · {stats['dedupe_ratio']:.2f}× dedupe · "
            f"{stats['compression']} compression"
        )

    def _browse_repo(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "Choose repository folder", self.repo_edit.text())
        if directory:
            self.repo_edit.setText(directory)

    def _switch_repo(self) -> None:
        new_root = Path(self.repo_edit.text()).expanduser()
        if new_root.resolve() == self.ctx.repo_root:
            return
        if not new_root.is_absolute():
            new_root = Path.home() / new_root
        try:
            self.ctx.relocate_repository(new_root)
        except Exception as exc:
            QMessageBox.critical(self, "Cannot open repository", str(exc))
            return
        self.main.show_toast(f"Backup storage set to {new_root.name or new_root}")
        self._refresh_repo_info()

    def _initialize_repo(self) -> None:
        from ...core.backup import BackupManager

        directory = Path(self.repo_edit.text()).expanduser()
        try:
            BackupManager(directory)
        except Exception as exc:
            QMessageBox.critical(self, "Initialization failed", str(exc))
            return
        self.ctx.relocate_repository(directory)
        self.main.show_toast("Repository initialized")
        self._refresh_repo_info()

    def _save_defaults(self) -> None:
        level = self.level_slider.value()
        self.ctx.manager.objects.level = level
        self.ctx.manager.objects.compression = self.ctx.manager.objects.compression
        self.ctx.settings["level"] = level
        self.ctx.settings["include_language"] = self.include_language.isChecked()
        self.ctx.settings["include_sensitive_defaults"] = self.include_sensitive.isChecked()
        if self.include_sensitive.isChecked():
            self.ctx.set_config_selection(
                self.ctx.config_selection | self.ctx.catalog.sensitive_ids()
            )
        self.ctx.save_settings()
        self.main.show_toast("Backup defaults saved")
        self._refresh_repo_info()

    def _save_excludes(self) -> None:
        excludes = parse_rules(self.excludes_edit.toPlainText())
        self.ctx.excludes = excludes or list(DEFAULT_EXCLUDES)
        self.ctx.settings["excludes"] = list(self.ctx.excludes)
        self.ctx.save_settings()
        self.ctx.refresh_home(self.main.runner)
        self.main.show_toast("Exclusion rules saved; rescanning home data")

    def _reset_excludes(self) -> None:
        self.excludes_edit.setPlainText("\n".join(DEFAULT_EXCLUDES))
        self._save_excludes()

    # ------------------------------------------------------------------ #
    def _create_demo(self) -> None:
        root = paths.demo_repo_root()
        if root.exists() and any(root.iterdir()):
            answer = QMessageBox.question(
                self,
                "Reset demo workspace?",
                f"The demo repository at {root} will be deleted and recreated. Your real repository is not affected.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

        def work(progress):
            return seed_demo(root, force=True, progress=progress)

        def done(path) -> None:
            self.ctx.set_repo(path, force=True)
            self.ctx.bootstrap_done = False
            self.main.rescan_all()
            self._refresh_repo_info()
            self.main.show_toast("Demo workspace created")

        def failed(message: str, details: str) -> None:
            QMessageBox.critical(self, "Demo creation failed", f"{message}\n\n{details[-1200:]}")

        run_with_progress(
            self,
            "Building demo workspace",
            "Writing sample configuration and creating two checkpoints…",
            work,
            on_done=done,
            on_error=failed,
            task_runner=self.main.runner,
        )

    def _switch_demo(self) -> None:
        root = paths.demo_repo_root()
        if not (root / "db.sqlite3").is_file():
            QMessageBox.information(self, "Demo not found", "Create the demo workspace first.")
            return
        self.ctx.set_repo(root)
        self.ctx.bootstrap_done = False
        self.main.rescan_all()
        self._refresh_repo_info()
        self.main.show_toast("Switched to demo workspace")
