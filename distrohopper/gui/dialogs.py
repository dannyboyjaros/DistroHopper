"""Modal dialogs for checkpoint creation and restore."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
)

from ..core.backup import BackupManager, BackupOptions
from ..core.database import SnapshotRecord
from ..util import human_size, human_time
from .icons import icon
from .theme import COLORS
from .widgets import Banner, Card


class CreateBackupDialog(QDialog):
    def __init__(self, ctx, parent=None, *, rolling_parent: SnapshotRecord | None = None, main=None):
        super().__init__(parent)
        self.ctx = ctx
        self.main = main
        self.rolling_parent = rolling_parent
        self.options = None
        self.setWindowTitle("Rolling update" if rolling_parent else "Create checkpoint")
        self.setMinimumWidth(620)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(12)

        title = QLabel("Update rolling backup" if rolling_parent else "Create a checkpoint")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)
        subtitle = QLabel(
            "Only new and changed files are added to the existing object store."
            if rolling_parent
            else "Capture the current package inventory, selected configuration and home data."
        )
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet(f"color: {COLORS['text_dim']};")
        layout.addWidget(subtitle)

        if rolling_parent:
            banner = Banner(
                f"Parent: {rolling_parent.label} · {human_time(rolling_parent.created_at)} · "
                f"{human_size(rolling_parent.total_bytes)} across {rolling_parent.file_count:,} files",
                "Building on the latest checkpoint",
                "info",
            )
            layout.addWidget(banner)

        form = Card(margins=15, spacing=8)
        label_row = QVBoxLayout()
        label_row.setSpacing(3)
        label_caption = QLabel("LABEL")
        label_caption.setStyleSheet(
            f"color: {COLORS['muted']}; font-size: 7.8pt; font-weight: 700; letter-spacing: 0.7px;"
        )
        label_row.addWidget(label_caption)
        self.label_edit = QLineEdit()
        default_label = (
            f"Rolling update · {datetime.now().strftime('%Y-%m-%d %H:%M')}"
            if rolling_parent
            else f"Checkpoint · {datetime.now().strftime('%Y-%m-%d %H:%M')}"
        )
        self.label_edit.setText(default_label)
        label_row.addWidget(self.label_edit)
        form.add_layout(label_row)
        note_caption = QLabel("NOTE (OPTIONAL)")
        note_caption.setStyleSheet(
            f"color: {COLORS['muted']}; font-size: 7.8pt; font-weight: 700; letter-spacing: 0.7px;"
        )
        form.add(note_caption)
        self.note_edit = QPlainTextEdit()
        self.note_edit.setMaximumHeight(64)
        self.note_edit.setPlaceholderText("Why are you taking this checkpoint?")
        form.add(self.note_edit)
        layout.addWidget(form)

        summary = Card(margins=15, spacing=8)
        heading = QLabel("What will be included")
        heading.setStyleSheet("font-weight: 650;")
        summary.add(heading)
        self.include_packages = QCheckBox("Package inventory and versions")
        self.include_packages.setChecked(True)
        self.include_packages.setEnabled(not rolling_parent)
        self.include_system = QCheckBox("System, desktop and hardware report")
        self.include_system.setChecked(True)
        self.include_system.setEnabled(not rolling_parent)
        self.include_home = QCheckBox("Important home folders")
        self.include_home.setChecked(True)
        for widget in (self.include_packages, self.include_system, self.include_home):
            summary.add(widget)

        self.config_info = QLabel()
        self.config_info.setWordWrap(True)
        self.config_info.setStyleSheet(f"color: {COLORS['text_dim']};")
        self.home_info = QLabel()
        self.home_info.setWordWrap(True)
        self.home_info.setStyleSheet(f"color: {COLORS['text_dim']};")
        summary.add(self.config_info)
        summary.add(self.home_info)
        layout.addWidget(summary)

        self.sensitive_warning = Banner(
            "One or more selected configuration groups contain credentials, keys or private sessions.",
            "Sensitive configuration selected",
            "warning",
        )
        sensitive = self._sensitive_selected()
        home_sensitive = any(item.sensitive for item in self.ctx.selected_home_items())
        self.sensitive_warning.setVisible(bool(sensitive) or home_sensitive)
        layout.addWidget(self.sensitive_warning)

        if self.ctx.bootstrap_error:
            layout.addWidget(Banner(f"Last scan reported: {self.ctx.bootstrap_error}", "Scan warning", "danger"))

        buttons = QDialogButtonBox()
        cancel = QPushButton("Cancel")
        cancel.setProperty("variant", "ghost")
        cancel.clicked.connect(self.reject)
        self.create_button = QPushButton("Update backup" if rolling_parent else "Create checkpoint")
        self.create_button.setProperty("variant", "primary")
        self.create_button.setIcon(icon("refresh" if rolling_parent else "plus", "#ffffff", 16))
        self.create_button.clicked.connect(self._accept)
        buttons.addButton(cancel, QDialogButtonBox.ButtonRole.RejectRole)
        buttons.addButton(self.create_button, QDialogButtonBox.ButtonRole.AcceptRole)
        layout.addWidget(buttons)
        self._update_summary()

    def _sensitive_selected(self) -> list[str]:
        from ..core.configs import load_catalog

        catalog = load_catalog()
        if self.rolling_parent:
            ids = set((self.rolling_parent.options or {}).get("config_ids") or [])
        else:
            ids = self.ctx.config_selection
        return [
            entry.name
            for entry_id in ids
            if (entry := catalog.get(entry_id)) and entry.sensitive
        ]

    def _update_summary(self) -> None:
        if self.rolling_parent:
            config_rows = [
                item for item in self.ctx.manager.snapshot_configs(self.rolling_parent.id) if item.get("present")
            ]
            home_rows = self.ctx.manager.snapshot_home(self.rolling_parent.id)
            self.config_info.setText(
                f"Configuration: {len(config_rows)} groups from the parent checkpoint, "
                f"{sum(int(item['file_count']) for item in config_rows):,} files, "
                f"{human_size(sum(int(item['total_bytes']) for item in config_rows))}."
            )
            self.home_info.setText(
                f"Home data: {len(home_rows)} groups from the parent checkpoint, "
                f"{sum(int(item['file_count']) for item in home_rows):,} files, "
                f"{human_size(sum(int(item['total_bytes']) for item in home_rows))}."
            )
        else:
            configs = self.ctx.selected_config_scans()
            config_bytes = sum(scan.total_bytes for scan in configs)
            self.config_info.setText(
                f"Configuration: {len(self.ctx.config_selection)} groups selected, "
                f"{sum(scan.total_files for scan in configs):,} files, {human_size(config_bytes)}. "
                "Edit the selection on the Configs page."
            )
            home = self.ctx.selected_home_items()
            self.home_info.setText(
                f"Home data: {len(home)} groups, {sum(item.files for item in home):,} files, "
                f"{human_size(sum(item.bytes for item in home))}. Edit the selection on the Home page."
            )
        if self.rolling_parent:
            # Rolling updates inherit package/system inclusion from the parent.
            parent_options = self.rolling_parent.options or {}
            self.include_packages.setChecked(bool(parent_options.get("include_packages", True)))
            self.include_system.setChecked(bool(parent_options.get("include_system", True)))

    def _accept(self) -> None:
        label = self.label_edit.text().strip()
        note = self.note_edit.toPlainText().strip()
        if self.rolling_parent:
            # A rolling update must continue the parent's data selection rather
            # than silently adopting an unrelated current selection.
            options = BackupOptions.from_dict(self.rolling_parent.options or {})
            options.label = label
            options.note = note
            options.include_home = self.include_home.isChecked()
            if not options.include_home:
                options.home_items = []
            options.include_packages = bool((self.rolling_parent.options or {}).get("include_packages", True))
            options.include_system = bool((self.rolling_parent.options or {}).get("include_system", True))
            options.include_language = bool((self.rolling_parent.options or {}).get("include_language", True))
            options.excludes = list(self.ctx.excludes)
            options.home_dir = options.home_dir or str(Path.home())
            options.level = self.ctx.manager.objects.level
        else:
            options = self.ctx.backup_options(
                label=label,
                note=note,
                include_packages=self.include_packages.isChecked(),
                include_system=self.include_system.isChecked(),
                include_home=self.include_home.isChecked(),
            )
        self.options = options
        self.accept()


class RepositoryLocationDialog(QDialog):
    """Choose the folder that stores backups (for example a USB drive)."""

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.result: tuple[Path, bool] | None = None
        self.setWindowTitle("Backup storage location")
        self.setMinimumWidth(640)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(12)

        title = QLabel("Where should backups live?")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)
        subtitle = QLabel(
            "Point DistroHopper at a folder or mounted USB drive. The database, snapshots and "
            "content-addressed objects all live inside that folder."
        )
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet(f"color: {COLORS['text_dim']};")
        layout.addWidget(subtitle)

        current = Card(margins=14, spacing=5)
        current_label = QLabel("CURRENT STORAGE")
        current_label.setStyleSheet(
            f"color: {COLORS['muted']}; font-size: 7.8pt; font-weight: 700; letter-spacing: 0.7px;"
        )
        current.add(current_label)
        current_path = QLabel(str(ctx.repo_root))
        current_path.setWordWrap(True)
        current_path.setStyleSheet("font-family: monospace; font-size: 9pt;")
        current.add(current_path)
        try:
            stats = ctx.manager.stats()
            usage = QLabel(
                f"{stats['snapshots']} checkpoints · {human_size(stats['physical_bytes'])} on disk"
            )
        except Exception:
            usage = QLabel("Repository statistics unavailable")
        usage.setStyleSheet(f"color: {COLORS['muted']}; font-size: 9pt;")
        current.add(usage)
        layout.addWidget(current)

        form = Card(margins=14, spacing=8)
        target_label = QLabel("NEW STORAGE LOCATION")
        target_label.setStyleSheet(
            f"color: {COLORS['muted']}; font-size: 7.8pt; font-weight: 700; letter-spacing: 0.7px;"
        )
        form.add(target_label)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.path_edit = QLineEdit(str(ctx.repo_root))
        self.path_edit.textChanged.connect(self._validate_target)
        row.addWidget(self.path_edit, 1)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row.addWidget(browse)
        form.add_layout(row)
        self.copy_checkbox = QCheckBox("Copy existing checkpoints and backup objects to the new location")
        try:
            has_snapshots = bool(ctx.manager.list_snapshots())
        except Exception:
            has_snapshots = False
        self._has_snapshots = has_snapshots
        self.copy_checkbox.setChecked(has_snapshots)
        self.copy_checkbox.setEnabled(has_snapshots)
        form.add(self.copy_checkbox)
        note = QLabel(
            "Choose a separate folder on the drive, for example /run/media/you/FLASH/DistroHopper. "
            "The folder can be moved to another machine and reopened here."
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {COLORS['muted']}; font-size: 9pt;")
        form.add(note)
        layout.addWidget(form)

        self.warning = Banner("", "Storage note", "warning")
        self.warning.setVisible(False)
        layout.addWidget(self.warning)

        buttons = QDialogButtonBox()
        cancel = QPushButton("Cancel")
        cancel.setProperty("variant", "ghost")
        cancel.clicked.connect(self.reject)
        use = QPushButton("Use this location")
        use.setProperty("variant", "primary")
        use.setIcon(icon("folder", "#ffffff", 16))
        use.clicked.connect(self._accept)
        buttons.addButton(cancel, QDialogButtonBox.ButtonRole.RejectRole)
        buttons.addButton(use, QDialogButtonBox.ButtonRole.AcceptRole)
        layout.addWidget(buttons)

    def _browse(self) -> None:
        directory = QFileDialog.getExistingDirectory(
            self, "Choose backup storage folder", self.path_edit.text()
        )
        if directory:
            self.path_edit.setText(directory)
            self._validate_target()

    def _validate_target(self) -> bool:
        text = self.path_edit.text().strip()
        if not text:
            return False
        target = Path(text).expanduser()
        if target.exists() and any(target.iterdir()):
            if (target / "db.sqlite3").is_file():
                self.copy_checkbox.setChecked(False)
                self.copy_checkbox.setEnabled(False)
                self.warning.setVisible(True)
                self.warning.label.setText(
                    "This folder already contains a DistroHopper repository. Existing snapshots will be available immediately."
                )
            else:
                self.copy_checkbox.setEnabled(True)
                self.warning.setVisible(True)
                self.warning.label.setText(
                    "This folder is not empty. Choose an empty folder or let DistroHopper create its repository inside it."
                )
        else:
            self.warning.setVisible(False)
            self.copy_checkbox.setEnabled(self._has_snapshots)
        return True

    def _accept(self) -> None:
        text = self.path_edit.text().strip()
        if not text:
            QMessageBox.warning(self, "Storage location required", "Choose a folder for backups.")
            return
        target = Path(text).expanduser()
        if not target.is_absolute():
            target = Path.home() / target
        target = target.resolve()
        if target == self.ctx.repo_root:
            self.result = (target, False)
            self.accept()
            return
        if target.exists() and any(target.iterdir()) and not (target / "db.sqlite3").is_file():
            answer = QMessageBox.question(
                self,
                "Folder is not empty",
                f"{target} is not empty and does not contain a DistroHopper repository.\n\n"
                "Create a DistroHopper repository inside it anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.result = (target, self.copy_checkbox.isChecked())
        self.accept()


class MigrateNowDialog(QDialog):
    """Confirm an automated migration run on the current machine."""

    def __init__(self, ctx, plan, parent=None):
        super().__init__(parent)
        from ..core.migrate import MigrationPlan
        from ..util import system_path_exists, which

        self.ctx = ctx
        self.plan: MigrationPlan = plan
        self.options = None
        self.setWindowTitle("Migrate this machine")
        self.setMinimumWidth(680)
        self._manager_ok = bool(
            ctx.system_info
            and ctx.system_info.get("distro", {}).get("package_manager") == plan.target_manager
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(12)

        title = QLabel("Apply this migration now")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)
        current_name = (
            ctx.system_info.get("distro", {}).get("pretty_name", "this machine")
            if ctx.system_info
            else "this machine"
        )
        subtitle = QLabel(
            f"Target: {plan.target_name} ({plan.target_manager})  ·  This machine: {current_name}"
        )
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet(f"color: {COLORS['text_dim']};")
        layout.addWidget(subtitle)

        if not self._manager_ok:
            layout.addWidget(
                Banner(
                    f"The plan targets {plan.target_name}, but this machine does not use {plan.target_manager}. "
                    "Choose this machine as the target and analyze again before running.",
                    "Wrong target",
                    "danger",
                )
            )
        elif not which("pkexec") and not which("sudo"):
            layout.addWidget(
                Banner(
                    "Neither pkexec nor sudo was found. Package installation will fail; "
                    "configuration and home files can still be restored.",
                    "Privilege helper missing",
                    "warning",
                )
            )
        if which("rpm-ostree") and system_path_exists("/run/ostree-booted"):
            layout.addWidget(
                Banner(
                    "This machine is an rpm-ostree system (for example Bazzite/Fedora Silverblue). "
                    "Packages are layered into the next deployment and a reboot is required.",
                    "Immutable system detected",
                    "info",
                )
            )
        counts = plan.install_groups
        native = len(counts.get(plan.target_manager, []))
        flatpak = len(counts.get("flatpak", []))
        snap = len(counts.get("snap", []))
        language = len(plan.language_mappings)
        configs = len([item for item in plan.configs if item.present])
        home = len(plan.home)

        steps = Card(margins=15, spacing=8)
        heading = QLabel("Steps to run")
        heading.setStyleSheet("font-weight: 650;")
        steps.add(heading)
        self.cb_native = QCheckBox(f"Install native packages ({native})")
        self.cb_native.setChecked(native > 0)
        self.cb_native.setEnabled(native > 0)
        self.cb_flatpak = QCheckBox(f"Install Flatpak applications ({flatpak})")
        self.cb_flatpak.setChecked(flatpak > 0)
        self.cb_flatpak.setEnabled(flatpak > 0)
        self.cb_snap = QCheckBox(f"Install Snap applications ({snap})")
        self.cb_snap.setChecked(snap > 0)
        self.cb_snap.setEnabled(snap > 0)
        self.cb_language = QCheckBox(f"Install language packages ({language})")
        self.cb_language.setChecked(language > 0)
        self.cb_language.setEnabled(language > 0)
        self.cb_configs = QCheckBox(f"Restore configuration ({configs} groups)")
        self.cb_configs.setChecked(configs > 0)
        self.cb_configs.setEnabled(configs > 0)
        has_dconf = any(
            Path(file["rel_path"]).name == "dconf.ini"
            for file in ctx.manager.db.files_for(plan.snapshot.id, category="generated")
        )
        self.cb_dconf = QCheckBox("Load dconf desktop settings (GNOME-family target)")
        self.cb_dconf.setChecked(has_dconf)
        self.cb_dconf.setEnabled(has_dconf)
        self.cb_home = QCheckBox(f"Restore home data ({home} groups)")
        self.cb_home.setChecked(home > 0)
        self.cb_home.setEnabled(home > 0)
        for checkbox in (
            self.cb_native,
            self.cb_flatpak,
            self.cb_snap,
            self.cb_language,
            self.cb_configs,
            self.cb_dconf,
            self.cb_home,
        ):
            steps.add(checkbox)
        layout.addWidget(steps)

        warning = Banner(
            "Package installation runs with administrator privileges through PolicyKit. "
            "Existing configuration and home files are overwritten only after a safety copy is stored in the "
            "repository. Close browsers, editors and games before continuing. A logout or reboot is usually "
            "required after restoring desktop settings.",
            "This changes the current system",
            "warning",
        )
        layout.addWidget(warning)
        self.cb_dry_run = QCheckBox("Dry run — list commands and file counts without changing anything")
        layout.addWidget(self.cb_dry_run)
        self.cb_dry_run.stateChanged.connect(self._dry_changed)

        buttons = QDialogButtonBox()
        cancel = QPushButton("Cancel")
        cancel.setProperty("variant", "ghost")
        cancel.clicked.connect(self.reject)
        self.run_button = QPushButton("Migrate this machine")
        self.run_button.setProperty("variant", "primary")
        self.run_button.setIcon(icon("migrate", "#ffffff", 16))
        self.run_button.setEnabled(self._manager_ok)
        self.run_button.clicked.connect(self._accept)
        buttons.addButton(cancel, QDialogButtonBox.ButtonRole.RejectRole)
        buttons.addButton(self.run_button, QDialogButtonBox.ButtonRole.AcceptRole)
        layout.addWidget(buttons)

    def _dry_changed(self, _state: int) -> None:
        dry = self.cb_dry_run.isChecked()
        self.run_button.setText("Dry run" if dry else "Migrate this machine")

    def _accept(self) -> None:
        from ..core.execute import ExecutionOptions

        if not any(
            checkbox.isChecked()
            for checkbox in (
                self.cb_native,
                self.cb_flatpak,
                self.cb_snap,
                self.cb_language,
                self.cb_configs,
                self.cb_home,
            )
        ):
            QMessageBox.warning(self, "Nothing selected", "Select at least one migration step.")
            return
        self.options = ExecutionOptions(
            install_native=self.cb_native.isChecked(),
            install_flatpak=self.cb_flatpak.isChecked(),
            install_snap=self.cb_snap.isChecked(),
            install_language=self.cb_language.isChecked(),
            restore_configs=self.cb_configs.isChecked(),
            restore_home=self.cb_home.isChecked(),
            restore_dconf=self.cb_dconf.isChecked(),
            dry_run=self.cb_dry_run.isChecked(),
        )
        if not self.cb_dry_run.isChecked():
            answer = QMessageBox.warning(
                self,
                "Apply migration?",
                "This will install packages and overwrite configuration/home files on this machine.\n\n"
                "Safety copies of overwritten files are kept in the backup repository. Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.accept()


class RestoreDialog(QDialog):
    def __init__(self, ctx, snapshot: SnapshotRecord, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.snapshot = snapshot
        self.manager: BackupManager = ctx.manager
        self.result: dict[str, Any] | None = None
        self.setWindowTitle("Restore snapshot")
        self.setMinimumWidth(720)
        self.setMinimumHeight(640)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(12)

        title = QLabel("Restore checkpoint")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)
        subtitle = QLabel(
            f"{snapshot.label}  ·  {human_time(snapshot.created_at)}  ·  {snapshot.distro_name or 'unknown source'}"
        )
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet(f"color: {COLORS['text_dim']};")
        layout.addWidget(subtitle)

        files = self.manager.db.files_for(snapshot.id)
        config_files = [f for f in files if f["category"] == "config"]
        home_files = [f for f in files if f["category"] == "home"]
        generated_files = [f for f in files if f["category"] == "generated"]

        categories = Card(margins=14, spacing=8)
        heading = QLabel("What to restore")
        heading.setStyleSheet("font-weight: 650;")
        categories.add(heading)
        self.cat_config = QCheckBox(f"Configuration — {len(config_files):,} files")
        self.cat_home = QCheckBox(f"Home data — {len(home_files):,} files")
        self.cat_generated = QCheckBox(f"Generated metadata — {len(generated_files):,} files")
        for checkbox, available in (
            (self.cat_config, config_files),
            (self.cat_home, home_files),
            (self.cat_generated, generated_files),
        ):
            checkbox.setChecked(bool(available))
            checkbox.setEnabled(bool(available))
            categories.add(checkbox)
        layout.addWidget(categories)

        split = QHBoxLayout()
        split.setSpacing(12)
        config_card = Card(margins=14, spacing=7)
        config_card.with_header("Config groups")
        self.config_list = QListWidget()
        self.config_list.setMaximumHeight(150)
        for item in self.manager.snapshot_configs(snapshot.id):
            if not item.get("present"):
                continue
            text = f"{item['name']}  ·  {item['file_count']} files  ·  {human_size(item['total_bytes'])}"
            if item.get("sensitive"):
                text += "  ·  sensitive"
            list_item = QListWidgetItem(text)
            list_item.setData(Qt.ItemDataRole.UserRole, item["catalog_id"])
            list_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            list_item.setCheckState(Qt.CheckState.Checked)
            self.config_list.addItem(list_item)
        config_card.add(self.config_list)
        split.addWidget(config_card, 1)

        home_card = Card(margins=14, spacing=7)
        home_card.with_header("Home groups")
        self.home_list = QListWidget()
        self.home_list.setMaximumHeight(150)
        for item in self.manager.snapshot_home(snapshot.id):
            text = f"{item['name']}  ·  {item['file_count']} files  ·  {human_size(item['total_bytes'])}"
            list_item = QListWidgetItem(text)
            list_item.setData(Qt.ItemDataRole.UserRole, item["name"])
            list_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            list_item.setCheckState(Qt.CheckState.Checked)
            self.home_list.addItem(list_item)
        home_card.add(self.home_list)
        split.addWidget(home_card, 1)
        layout.addLayout(split)

        target_card = Card(margins=14, spacing=8)
        target_card.with_header("Destination")
        self.staging_radio = QRadioButton("Restore into a staging folder (recommended)")
        self.staging_radio.setChecked(True)
        target_card.add(self.staging_radio)
        row = QHBoxLayout()
        row.setSpacing(8)
        default_dest = Path.home() / f"distrohopper-restore-{snapshot.id}"
        self.dest_edit = QLineEdit(str(default_dest))
        row.addWidget(self.dest_edit, 1)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row.addWidget(browse)
        target_card.add_layout(row)
        self.inplace_radio = QRadioButton("Restore in place (overwrites your current home)")
        target_card.add(self.inplace_radio)
        self.inplace_warning = Banner(
            "In-place restore writes to the original paths. Existing files are skipped unless you enable overwrite; "
            "overwritten files are copied to a safety folder first.",
            "Use with care",
            "danger",
        )
        self.inplace_warning.setVisible(False)
        target_card.add(self.inplace_warning)
        self.overwrite = QCheckBox("Overwrite existing files")
        target_card.add(self.overwrite)
        self.dry_run = QCheckBox("Dry run — show what would happen without writing")
        target_card.add(self.dry_run)
        layout.addWidget(target_card)

        self.sensitive_banner = Banner(
            "This snapshot contains sensitive groups (browser sessions, keys or credentials). Prefer restoring into a staging folder and reviewing them.",
            "Sensitive data",
            "warning",
        )
        sensitive = any(item.get("sensitive") for item in self.manager.snapshot_configs(snapshot.id))
        self.sensitive_banner.setVisible(sensitive)
        layout.addWidget(self.sensitive_banner)
        layout.addStretch(1)

        buttons = QDialogButtonBox()
        cancel = QPushButton("Cancel")
        cancel.setProperty("variant", "ghost")
        cancel.clicked.connect(self.reject)
        restore = QPushButton("Restore")
        restore.setProperty("variant", "primary")
        restore.setIcon(icon("upload", "#ffffff", 16))
        restore.clicked.connect(self._accept)
        buttons.addButton(cancel, QDialogButtonBox.ButtonRole.RejectRole)
        buttons.addButton(restore, QDialogButtonBox.ButtonRole.AcceptRole)
        layout.addWidget(buttons)
        self.inplace_radio.toggled.connect(self._on_inplace)
        self.staging_radio.toggled.connect(self._on_staging)

    def _browse(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "Restore destination", self.dest_edit.text())
        if directory:
            self.dest_edit.setText(directory)

    def _on_inplace(self, checked: bool) -> None:
        self.inplace_warning.setVisible(checked)
        self.dest_edit.setEnabled(not checked)

    def _on_staging(self, checked: bool) -> None:
        if checked:
            self.inplace_warning.setVisible(False)
            self.dest_edit.setEnabled(True)

    def _checked_values(self, widget: QListWidget) -> list[str]:
        values = []
        for index in range(widget.count()):
            item = widget.item(index)
            if item.checkState() == Qt.CheckState.Checked:
                values.append(item.data(Qt.ItemDataRole.UserRole))
        return values

    def _accept(self) -> None:
        categories = []
        if self.cat_config.isChecked():
            categories.append("config")
        if self.cat_home.isChecked():
            categories.append("home")
        if self.cat_generated.isChecked():
            categories.append("generated")
        if not categories:
            QMessageBox.warning(self, "Nothing selected", "Select at least one category to restore.")
            return
        staging = self.staging_radio.isChecked()
        destination = None
        if staging:
            text = self.dest_edit.text().strip()
            if not text:
                QMessageBox.warning(self, "Destination required", "Choose a staging folder.")
                return
            destination = Path(text).expanduser()
            if destination in (Path("/"), Path.home()):
                QMessageBox.warning(
                    self,
                    "Unsafe destination",
                    "Choose a dedicated staging folder rather than your entire home directory or /.",
                )
                return
        if not staging and not self.overwrite.isChecked() and not self.dry_run.isChecked():
            answer = QMessageBox.question(
                self,
                "Restore over existing files?",
                "In-place restore without overwrite will skip every file that already exists. Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        if not staging and self.overwrite.isChecked() and not self.dry_run.isChecked():
            answer = QMessageBox.warning(
                self,
                "Overwrite original files?",
                "This will replace files in your home directory. A safety copy is made first, but you should still "
                "close applications like browsers, editors and terminals. Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        config_ids = self._checked_values(self.config_list) if self.cat_config.isChecked() else []
        home_groups = self._checked_values(self.home_list) if self.cat_home.isChecked() else []
        self.result = {
            "destination": None if destination is None else str(destination),
            "categories": categories,
            "entry_ids": config_ids if self.cat_config.isChecked() and len(config_ids) < self.config_list.count() else None,
            "home_groups": home_groups if self.cat_home.isChecked() and len(home_groups) < self.home_list.count() else None,
            "overwrite": self.overwrite.isChecked(),
            "dry_run": self.dry_run.isChecked(),
        }
        self.accept()
