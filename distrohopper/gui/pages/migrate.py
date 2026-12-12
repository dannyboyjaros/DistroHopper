"""Cross-distribution migration planner page."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ...core.execute import MigrationExecutor, current_target_id
from ...core.migrate import (
    MigrationPlan,
    build_plan,
    export_plan_bundle,
    plan_markdown,
    plan_script,
)
from ...core.pkgmap import (
    CONFIDENCE_LABEL,
    distro_by_id,
    distro_list,
    search_command,
)
from ...util import human_size, human_time
from ..dialogs import MigrateNowDialog
from ..icons import icon
from ..theme import COLORS, MONO_STACK
from ..widgets import (
    Banner,
    Card,
    Cell,
    Chip,
    EmptyState,
    SearchBox,
    Table,
    discard,
)
from .base import BasePage

ISSUE_CONFIDENCE = {"same-name", "fuzzy", "unknown", "skipped"}


class MigratePage(BasePage):
    page_name = "migrate"

    def __init__(self, ctx, main_window):
        super().__init__(
            ctx,
            main_window,
            "Migration",
            "Map this checkpoint's software and settings onto another Linux distribution.",
        )
        self.plan: MigrationPlan | None = None
        self._analyzing = False
        self._build()
        ctx.snapshotsUpdated.connect(lambda _snapshots: self._populate_snapshots())

    # ------------------------------------------------------------------ #
    def _build(self) -> None:
        self.migrate_now_button = QPushButton("Migrate now…")
        self.migrate_now_button.setProperty("variant", "primary")
        self.migrate_now_button.setIcon(icon("migrate", "#ffffff", 16))
        self.migrate_now_button.setToolTip(
            "Install packages and restore configuration/home files on this machine. "
            "Select this machine as the target first."
        )
        self.migrate_now_button.setEnabled(False)
        self.migrate_now_button.clicked.connect(self._migrate_now)
        self.header.add_action(self.migrate_now_button)
        self.this_machine_button = QPushButton("This machine")
        self.this_machine_button.setProperty("variant", "ghost")
        self.this_machine_button.setIcon(icon("system", COLORS["text_dim"], 16))
        self.this_machine_button.setToolTip("Plan and apply this migration for the current machine")
        self.this_machine_button.clicked.connect(self._use_this_machine)
        self.header.add_action(self.this_machine_button)

        self._analysis_timer = QTimer(self)
        self._analysis_timer.setSingleShot(True)
        self._analysis_timer.setInterval(300)
        self._analysis_timer.timeout.connect(self._analyze)
        controls = Card(margins=16, spacing=12)
        row = QHBoxLayout()
        row.setSpacing(10)
        snapshot_box = QVBoxLayout()
        snapshot_box.setSpacing(3)
        snapshot_label = QLabel("SOURCE CHECKPOINT")
        snapshot_label.setStyleSheet(
            f"color: {COLORS['muted']}; font-size: 7.8pt; font-weight: 700; letter-spacing: 0.7px;"
        )
        snapshot_box.addWidget(snapshot_label)
        self.snapshot_combo = QComboBox()
        self.snapshot_combo.setMinimumWidth(340)
        self.snapshot_combo.currentIndexChanged.connect(lambda _: self._schedule_analysis())
        snapshot_box.addWidget(self.snapshot_combo)
        row.addLayout(snapshot_box, 2)

        target_box = QVBoxLayout()
        target_box.setSpacing(3)
        target_label = QLabel("TARGET DISTRIBUTION")
        target_label.setStyleSheet(
            f"color: {COLORS['muted']}; font-size: 7.8pt; font-weight: 700; letter-spacing: 0.7px;"
        )
        target_box.addWidget(target_label)
        self.target_combo = QComboBox()
        self.target_combo.setMinimumWidth(260)
        last_target = self.ctx.settings.get("last_target", "arch")
        this_machine = current_target_id(self.ctx.system_info)
        for distro in distro_list():
            suffix = "  ·  this machine" if distro["id"] == this_machine else ""
            self.target_combo.addItem(
                f"{distro['name']}  ·  {distro.get('manager', '')}{suffix}", distro["id"]
            )
        index = self.target_combo.findData(last_target)
        self.target_combo.setCurrentIndex(max(0, index))
        self.target_combo.currentIndexChanged.connect(lambda _: self._schedule_analysis())
        target_box.addWidget(self.target_combo)
        row.addLayout(target_box, 1)

        options_box = QVBoxLayout()
        options_box.setSpacing(5)
        options_label = QLabel("OPTIONS")
        options_label.setStyleSheet(
            f"color: {COLORS['muted']}; font-size: 7.8pt; font-weight: 700; letter-spacing: 0.7px;"
        )
        options_box.addWidget(options_label)
        checks = QHBoxLayout()
        checks.setSpacing(10)
        self.include_flatpak = QCheckBox("Flatpak")
        self.include_flatpak.setChecked(True)
        self.include_snap = QCheckBox("Snap")
        self.include_snap.setChecked(True)
        self.include_language = QCheckBox("Lang")
        self.include_language.setChecked(True)
        self.include_language.setToolTip("Migrate pip, npm, cargo and gem packages")
        self.include_dev = QCheckBox("Dev")
        self.include_dev.setToolTip("Include -dev, -dbg and -doc packages")
        self.include_dependencies = QCheckBox("Deps")
        self.include_dependencies.setToolTip(
            "Include automatically installed dependencies. Off by default; the target package manager resolves them."
        )
        for checkbox in (
            self.include_flatpak,
            self.include_snap,
            self.include_language,
            self.include_dev,
            self.include_dependencies,
        ):
            checkbox.stateChanged.connect(lambda _: self._schedule_analysis())
            checks.addWidget(checkbox)
        checks.addStretch(1)
        options_box.addLayout(checks)
        row.addLayout(options_box, 3)

        self.analyze_button = QPushButton("Analyze")
        self.analyze_button.setProperty("variant", "primary")
        self.analyze_button.setIcon(icon("migrate", "#ffffff", 16))
        self.analyze_button.clicked.connect(self._analyze)
        row.addWidget(self.analyze_button, 0, Qt.AlignmentFlag.AlignBottom)
        controls.add_layout(row)
        self.content.addWidget(controls)

        self.summary_row = QHBoxLayout()
        self.summary_row.setSpacing(8)
        self.summary_widget = QWidget()
        self.summary_widget.setLayout(self.summary_row)
        self.content.addWidget(self.summary_widget)

        self.target_banner = Banner("", "Target notes", "info")
        self.target_banner.setVisible(False)
        self.content.addWidget(self.target_banner)

        self.warning_banner = Banner("", "Migration warnings", "warning")
        self.warning_banner.setVisible(False)
        self.content.addWidget(self.warning_banner)

        self.automation_banner = Banner("", "Apply on this machine", "info")
        self.automation_banner.setVisible(False)
        self.content.addWidget(self.automation_banner)

        self.tabs = QTabWidget()
        self.content.addWidget(self.tabs, 1)

        # Packages tab
        packages_widget = QWidget()
        packages_layout = QVBoxLayout(packages_widget)
        packages_layout.setContentsMargins(12, 12, 12, 12)
        packages_layout.setSpacing(8)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.package_search = SearchBox("Filter mapped packages…")
        self.package_search.textChanged.connect(self._filter_packages)
        toolbar.addWidget(self.package_search, 1)
        self.issues_only = QCheckBox("Only packages needing attention")
        self.issues_only.stateChanged.connect(self._toggle_issues_filter)
        toolbar.addWidget(self.issues_only)
        self.package_count = QLabel("—")
        self.package_count.setMinimumWidth(120)
        self.package_count.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.package_count.setStyleSheet(f"color: {COLORS['muted']};")
        toolbar.addWidget(self.package_count)
        packages_layout.addLayout(toolbar)
        self.package_table = Table(
            ["Source package", "Version", "Source", "Target package", "Target", "Confidence", "Method / note"],
            stretch_column=6,
        )
        self.package_table.set_column_widths({0: 190, 1: 110, 2: 85, 3: 190, 4: 85, 5: 105})
        self.package_table.double_clicked.connect(self._package_details)
        packages_layout.addWidget(self.package_table, 1)
        self.issues_hint = QLabel(
            "Double-click a package for details. Confidence 'Same name?' means the name was not in the knowledge "
            "base and should be verified in the target repositories."
        )
        self.issues_hint.setWordWrap(True)
        self.issues_hint.setStyleSheet(f"color: {COLORS['muted']}; font-size: 9pt;")
        packages_layout.addWidget(self.issues_hint)
        self.tabs.addTab(packages_widget, "Packages")

        # Configs tab
        configs_widget = QWidget()
        configs_layout = QVBoxLayout(configs_widget)
        configs_layout.setContentsMargins(12, 12, 12, 12)
        configs_layout.setSpacing(8)
        config_hint = QLabel(
            "Configuration groups are restored from the backup repository. Install the desktop environment first, "
            "then restore its configuration."
        )
        config_hint.setWordWrap(True)
        config_hint.setStyleSheet(f"color: {COLORS['muted']};")
        configs_layout.addWidget(config_hint)
        self.config_table = Table(
            ["Group", "Category", "Files", "Size", "Sensitive", "Action", "Note"],
            stretch_column=6,
        )
        self.config_table.set_column_widths({0: 220, 1: 130, 2: 60, 3: 80, 4: 80, 5: 220})
        configs_layout.addWidget(self.config_table, 1)
        self.tabs.addTab(configs_widget, "Configuration")

        # Home tab
        home_widget = QWidget()
        home_layout = QVBoxLayout(home_widget)
        home_layout.setContentsMargins(12, 12, 12, 12)
        home_layout.setSpacing(8)
        home_hint = QLabel(
            "Home groups are stored in the rolling archive. Restore them to $HOME or to a staging folder after the "
            "target system is installed."
        )
        home_hint.setWordWrap(True)
        home_hint.setStyleSheet(f"color: {COLORS['muted']};")
        home_layout.addWidget(home_hint)
        self.home_table = Table(["Group", "Category", "Files", "Size"], stretch_column=3)
        self.home_table.set_column_widths({0: 260, 1: 180, 2: 90})
        home_layout.addWidget(self.home_table, 1)
        self.tabs.addTab(home_widget, "Home data")

        # Script tab
        script_widget = QWidget()
        script_layout = QVBoxLayout(script_widget)
        script_layout.setContentsMargins(12, 12, 12, 12)
        script_layout.setSpacing(8)
        script_toolbar = QHBoxLayout()
        script_toolbar.setSpacing(8)
        copy_button = QPushButton("Copy script")
        copy_button.setIcon(icon("copy", COLORS["text_dim"], 15))
        copy_button.clicked.connect(self._copy_script)
        script_toolbar.addWidget(copy_button)
        save_button = QPushButton("Save script…")
        save_button.setIcon(icon("download", COLORS["text_dim"], 15))
        save_button.clicked.connect(self._save_script)
        script_toolbar.addWidget(save_button)
        bundle_button = QPushButton("Export full bundle")
        bundle_button.setProperty("variant", "primary")
        bundle_button.setIcon(icon("archive", "#ffffff", 15))
        bundle_button.clicked.connect(self._export_bundle)
        script_toolbar.addWidget(bundle_button)
        script_toolbar.addStretch(1)
        self.bundle_path_label = QLabel("")
        self.bundle_path_label.setStyleSheet(f"color: {COLORS['muted']}; font-size: 9pt;")
        script_toolbar.addWidget(self.bundle_path_label)
        script_layout.addLayout(script_toolbar)
        self.script_view = QPlainTextEdit()
        self.script_view.setReadOnly(True)
        self.script_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.script_view.setStyleSheet(f"font-family: {MONO_STACK};")
        script_layout.addWidget(self.script_view, 1)
        self.tabs.addTab(script_widget, "Install script")

        # Report tab
        report_widget = QWidget()
        report_layout = QVBoxLayout(report_widget)
        report_layout.setContentsMargins(12, 12, 12, 12)
        self.report_view = QTextBrowser()
        self.report_view.setOpenExternalLinks(False)
        report_layout.addWidget(self.report_view, 1)
        self.tabs.addTab(report_widget, "Report")

        self.tabs.addTab(EmptyState("Nothing analyzed", "Choose a checkpoint and target, then press Analyze.", "migrate"), "Warnings")

        self._populate_snapshots()
        self._clear_summary()

    # ------------------------------------------------------------------ #
    def activate(self) -> None:
        self._populate_snapshots()
        # On a fresh machine, automatically target the running distribution if
        # the checkpoint came from a different family.
        if not self.plan and self.ctx.system_info:
            snapshots = self.ctx.manager.list_snapshots()
            current_id = current_target_id(self.ctx.system_info)
            current_family = self.ctx.system_info.get("distro", {}).get("family")
            source_distro = (
                snapshots[0].system.get("distro", {}) if snapshots else {}
            )
            source_family = source_distro.get("family")
            source_id = (source_distro.get("id") or "").lower()
            from_another_system = bool(
                source_id and current_id and source_id != current_id
            ) or bool(
                not source_id
                and current_id
                and source_family
                and source_family != current_family
            )
            if current_id and from_another_system:
                index = self.target_combo.findData(current_id)
                if index >= 0:
                    self.target_combo.blockSignals(True)
                    self.target_combo.setCurrentIndex(index)
                    self.target_combo.blockSignals(False)
                    self.main.show_toast(
                        f"Detected a checkpoint from {source_family}; target set to this machine"
                    )
        if not self.plan and self.snapshot_combo.count() and self.target_combo.count():
            self._analyze()

    def _populate_snapshots(self) -> None:
        snapshots = self.ctx.manager.list_snapshots()
        current = self.snapshot_combo.currentData()
        self.snapshot_combo.blockSignals(True)
        self.snapshot_combo.clear()
        for snapshot in snapshots:
            self.snapshot_combo.addItem(
                f"{snapshot.label}  ·  {human_time(snapshot.created_at)}",
                snapshot.id,
            )
            self.snapshot_combo.setItemData(
                self.snapshot_combo.count() - 1,
                f"{snapshot.label} · {snapshot.package_count:,} packages · {snapshot.id}",
                Qt.ItemDataRole.ToolTipRole,
            )
        if current:
            index = self.snapshot_combo.findData(current)
            self.snapshot_combo.setCurrentIndex(max(0, index))
        self.snapshot_combo.blockSignals(False)
        if not snapshots:
            self.plan = None
            self._clear_summary("Create a checkpoint before planning a migration.")
            self.analyze_button.setEnabled(False)
        else:
            self.analyze_button.setEnabled(not self._analyzing)
            if self.plan and self.plan.snapshot.id not in [s.id for s in snapshots]:
                self.plan = None

    def select_target(self, target_id: str) -> None:
        index = self.target_combo.findData(target_id)
        if index >= 0:
            self.target_combo.blockSignals(True)
            self.target_combo.setCurrentIndex(index)
            self.target_combo.blockSignals(False)
            self._analyze()

    def _use_this_machine(self) -> None:
        target = current_target_id(self.ctx.system_info)
        if not target:
            QMessageBox.information(
                self,
                "Current distribution not mapped",
                "DistroHopper could not match this distribution to a migration target. "
                "Choose a compatible target manually.",
            )
            return
        self.select_target(target)
        self.main.show_toast("Migration target set to this machine — analyze, then Migrate now")

    def _schedule_analysis(self) -> None:
        if self.snapshot_combo.currentData() and self.target_combo.currentData():
            self._analysis_timer.start()

    def _migrate_now(self) -> None:
        if not self.plan:
            QMessageBox.information(
                self, "No migration plan", "Analyze a checkpoint for this machine first."
            )
            return
        current_manager = (
            self.ctx.system_info.get("distro", {}).get("package_manager")
            if self.ctx.system_info
            else ""
        )
        if current_manager != self.plan.target_manager:
            QMessageBox.information(
                self,
                "Target does not match this machine",
                f"This plan targets {self.plan.target_name} ({self.plan.target_manager}), but this "
                f"machine uses {current_manager or 'an unknown package manager'}.\n\n"
                "Click 'This machine' to rebuild the plan for this system, then run the migration.",
            )
            return
        dialog = MigrateNowDialog(self.ctx, self.plan, self)
        if not (dialog.exec() and dialog.options):
            return

        def work(progress):
            executor = MigrationExecutor(
                self.plan,
                self.ctx.manager,
                dialog.options,
                progress=progress,
            )
            return executor.run()

        def done(result) -> None:
            if result.dry_run:
                commands = "\n".join(f"  {line.splitlines()[0]}" for line in result.commands[:15])
                QMessageBox.information(
                    self,
                    "Dry run complete",
                    f"Nothing was changed.\n\n"
                    f"Native packages: {result.native_installed}\n"
                    f"Flatpak: {result.flatpak_installed} · Snap: {result.snap_installed} · "
                    f"Language: {result.language_installed}\n"
                    f"Config files: {result.config_files:,} · Home files: {result.home_files:,}\n\n"
                    f"Commands that would run:\n{commands}",
                )
                return
            lines = [
                f"Installed native packages: {result.native_installed}",
                f"Installed Flatpak apps: {result.flatpak_installed} · Snap apps: {result.snap_installed}",
                f"Language packages processed: {result.language_installed}",
                f"Restored config files: {result.config_files:,}",
                f"Restored home files: {result.home_files:,}",
                f"Elapsed: {result.duration:.1f}s",
            ]
            if result.errors:
                lines.append(f"\n{len(result.errors)} error(s):")
                lines.extend(result.errors[:8])
                QMessageBox.warning(self, "Migration finished with errors", "\n".join(lines))
            else:
                QMessageBox.information(
                    self,
                    "Migration complete",
                    "\n".join(lines)
                    + "\n\nLog out or reboot to apply desktop changes. "
                    "Safety copies of overwritten files are in the repository's restore-safety folder.",
                )
            self.main.show_toast(
                f"Migration applied · {result.native_installed} packages · "
                f"{result.config_files + result.home_files:,} files restored"
            )

        def failed(message: str, details: str) -> None:
            QMessageBox.critical(self, "Migration failed", f"{message}\n\n{details[-1500:]}")

        from ..workers import run_with_progress

        run_with_progress(
            self,
            "Migrating this machine",
            "Installing packages and restoring configuration…",
            work,
            on_done=done,
            on_error=failed,
            task_runner=self.main.runner,
        )

    def _clear_summary(self, message: str = "Choose a checkpoint and a target distribution.") -> None:
        while self.summary_row.count():
            item = self.summary_row.takeAt(0)
            if item.widget():
                discard(item.widget())
            elif item.layout():
                _clear_layout(item.layout())
        self.summary_widget.show()
        label = QLabel(message)
        label.setStyleSheet(f"color: {COLORS['muted']};")
        self.summary_row.addWidget(label)
        self.summary_row.addStretch(1)

    # ------------------------------------------------------------------ #
    def _analyze(self) -> None:
        if self._analyzing:
            return
        snapshot_id = self.snapshot_combo.currentData()
        target_id = self.target_combo.currentData()
        if not snapshot_id or not target_id:
            return
        snapshot = self.ctx.manager.get_snapshot(snapshot_id)
        if not snapshot:
            return
        manager = self.ctx.manager
        include_flatpak = self.include_flatpak.isChecked()
        include_snap = self.include_snap.isChecked()
        include_language = self.include_language.isChecked()
        include_dev = self.include_dev.isChecked()
        include_dependencies = self.include_dependencies.isChecked()
        self._analyzing = True
        self.analyze_button.setEnabled(False)
        self.analyze_button.setText("Analyzing…")
        self.ctx.status.emit(f"Mapping packages to {distro_by_id(target_id)['name']}…")

        def work():
            packages = manager.snapshot_packages(snapshot_id)
            configs = manager.snapshot_configs(snapshot_id)
            home = manager.snapshot_home(snapshot_id)
            return build_plan(
                snapshot,
                target_id,
                packages=packages,
                configs=configs,
                home=home,
                include_flatpak=include_flatpak,
                include_snap=include_snap,
                include_language=include_language,
                include_dev=include_dev,
                include_dependencies=include_dependencies,
            )

        def done(plan: MigrationPlan) -> None:
            self._analyzing = False
            self.analyze_button.setEnabled(True)
            self.analyze_button.setText("Analyze")
            self.plan = plan
            self.ctx.settings["last_target"] = plan.target_id
            self.ctx.status.emit(
                f"Migration analyzed · {plan.mapped_count} mapped · {len(plan.unknown)} unknown"
            )
            self._render()

        def failed(message: str, details: str) -> None:
            self._analyzing = False
            self.analyze_button.setEnabled(True)
            self.analyze_button.setText("Analyze")
            self.ctx.status.emit(f"Migration analysis failed: {message}")
            QMessageBox.critical(self, "Migration analysis failed", f"{message}\n\n{details[-1200:]}")

        self.main.runner.submit(work, on_done=done, on_error=failed)

    # ------------------------------------------------------------------ #
    def _render(self) -> None:
        plan = self.plan
        if not plan:
            return
        while self.summary_row.count():
            item = self.summary_row.takeAt(0)
            if item.widget():
                discard(item.widget())
            elif item.layout():
                _clear_layout(item.layout())
        chips = [
            (f"{plan.mapped_count} mapped", "success"),
            (f"{len(plan.unknown)} unknown", "danger" if plan.unknown else "neutral"),
            (f"{len(plan.unverified)} unverified", "warning" if plan.unverified else "neutral"),
            (f"{len(plan.skipped)} skipped", "neutral"),
            (f"{plan.omitted_dependencies} deps omitted", "neutral") if plan.omitted_dependencies else None,
            (f"{len(plan.flatpak_mappings)} Flatpak", "info"),
            (f"{len(plan.snap_mappings)} Snap", "info"),
            (f"{len(plan.language_mappings)} language", "accent"),
            (f"{len(plan.configs)} config groups", "accent"),
        ]
        for chip in chips:
            if not chip:
                continue
            text, tone = chip
            self.summary_row.addWidget(Chip(text, tone))
        self.summary_row.addStretch(1)
        self.summary_widget.show()
        target = distro_by_id(plan.target_id) or {}
        notes = " ".join(filter(None, [target.get("notes", ""), target.get("desktop_notes", "")]))
        self.target_banner.setVisible(bool(notes))
        self.target_banner.label.setText(
            f"<b>{plan.target_name}</b> uses <b>{plan.target_manager}</b>. {notes}"
        )
        warnings = plan.warnings
        self.warning_banner.setVisible(bool(warnings))
        if warnings:
            preview = warnings[0]
            if len(warnings) > 1:
                preview += f"  (+{len(warnings) - 1} more)"
            self.warning_banner.label.setText(preview)
            while self.warning_banner.action_layout.count():
                item = self.warning_banner.action_layout.takeAt(0)
                if item.widget():
                    discard(item.widget())
            show = QPushButton("Show all")
            show.setProperty("variant", "subtle")
            show.clicked.connect(self._show_warnings)
            self.warning_banner.add_action(show)

        self._render_package_rows()
        self._filter_packages(self.package_search.text())

        self.config_table.set_rows(
            [
                [
                    item.name,
                    item.category,
                    str(item.file_count),
                    human_size(item.total_bytes),
                    "yes" if item.sensitive else "",
                    item.action,
                    item.note,
                ]
                for item in plan.configs
            ]
        )
        self.home_table.set_rows(
            [
                [
                    item.get("name", ""),
                    item.get("category", ""),
                    f"{int(item.get('file_count', 0) or 0):,}",
                    human_size(int(item.get("total_bytes", 0) or 0)),
                ]
                for item in plan.home
            ]
        )

        script = plan_script(plan)
        self.script_view.setPlainText(script)
        self.report_view.setMarkdown(plan_markdown(plan))
        self._rebuild_warnings_tab()
        current_manager = (
            self.ctx.system_info.get("distro", {}).get("package_manager")
            if self.ctx.system_info
            else ""
        )
        compatible = bool(current_manager) and current_manager == plan.target_manager
        self.migrate_now_button.setEnabled(compatible)
        while self.automation_banner.action_layout.count():
            item = self.automation_banner.action_layout.takeAt(0)
            if item.widget():
                discard(item.widget())
        if compatible:
            self.automation_banner.setVisible(True)
            self.automation_banner.label.setText(
                "This plan matches the current machine. Migrate now installs packages and restores "
                "your configuration and home data automatically, with safety copies."
            )
            self.migrate_now_button.setToolTip(
                "Install the planned packages and restore configuration/home files on this machine."
            )
        else:
            self.automation_banner.setVisible(bool(current_manager))
            self.automation_banner.label.setText(
                f"This plan targets {plan.target_name} ({plan.target_manager}), but this machine uses "
                f"{current_manager or 'an unknown package manager'}. Switch the target to this machine "
                "to apply the migration here."
            )
            use = QPushButton("Use this machine")
            use.setProperty("variant", "ghost")
            use.setIcon(icon("system", COLORS["text_dim"], 15))
            use.clicked.connect(self._use_this_machine)
            self.automation_banner.add_action(use)
            self.migrate_now_button.setToolTip(
                f"This plan targets {plan.target_manager}, but this machine uses "
                f"{current_manager or 'an unknown manager'}. Click 'This machine' first."
            )

    def _render_package_rows(self) -> None:
        if not self.plan:
            return
        issues_only = self.issues_only.isChecked()
        mappings = [
            mapping
            for mapping in self.plan.packages
            if not issues_only or mapping.confidence in ISSUE_CONFIDENCE
        ]
        self.package_table.set_rows(
            [
                [
                    Cell(text=mapping.source_name, mono=mapping.source_manager == "emerge"),
                    mapping.source_version,
                    mapping.source_manager,
                    Cell(
                        text=" ".join([mapping.target_name or "—", *mapping.alternatives]),
                        mono=mapping.target_manager == "emerge",
                    ),
                    mapping.target_manager,
                    Cell(text=CONFIDENCE_LABEL.get(mapping.confidence, mapping.confidence)),
                    (mapping.method + (f" · {mapping.note}" if mapping.note else "")).strip(),
                ]
                for mapping in mappings
            ],
            [
                {
                    "source_name": mapping.source_name,
                    "source_version": mapping.source_version,
                    "source_manager": mapping.source_manager,
                    "target_name": mapping.target_name,
                    "target_manager": mapping.target_manager,
                    "confidence": mapping.confidence,
                    "method": mapping.method,
                    "note": mapping.note,
                    "canonical": mapping.canonical,
                    "alternatives": list(mapping.alternatives),
                }
                for mapping in mappings
            ],
        )

    def _toggle_issues_filter(self) -> None:
        self._render_package_rows()
        self._filter_packages(self.package_search.text())

    def _filter_packages(self, text: str) -> None:
        self.package_table.set_filter(text.strip().lower())
        total = self.package_table.model.rowCount()
        visible = self.package_table.proxy.rowCount()
        self.package_count.setText(f"{visible:,} of {total:,} shown")

    def _package_details(self, source_row: int) -> None:
        data = self.package_table.row_data(source_row)
        if not data:
            return
        lines = [
            f"<b>{data.get('source_name', '')}</b> — {data.get('source_manager', '')} {data.get('source_version', '')}",
            "",
            f"Target manager: <b>{data.get('target_manager', '')}</b>",
            f"Target package: <b>{' '.join([data.get('target_name') or 'not mapped', *data.get('alternatives', [])])}</b>",
            f"Confidence: <b>{CONFIDENCE_LABEL.get(data.get('confidence', ''), data.get('confidence', ''))}</b>",
            f"Method: {data.get('method', '')}",
        ]
        if data.get("note"):
            lines.append(f"Note: {data['note']}")
        target = self.target_combo.currentData()
        if data.get("confidence") in ("unknown", "same-name", "fuzzy"):
            lines.append("")
            lines.append(f"Search on target: <code>{search_command(target, data.get('source_name', ''))}</code>")
        QMessageBox.information(self, "Package mapping", "<br>".join(lines))

    def _rebuild_warnings_tab(self) -> None:
        if not self.plan:
            return
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)
        if self.plan.warnings:
            for warning in self.plan.warnings:
                banner = Banner(warning, tone="warning")
                layout.addWidget(banner)
        else:
            layout.addWidget(EmptyState("No warnings", "This plan looks clean. Still review the install script.", "check"))
        if self.plan.unknown:
            heading = QLabel("Packages with no confident mapping")
            heading.setStyleSheet("font-weight: 650;")
            layout.addWidget(heading)
            table = Table(["Source", "Version", "Manager", "Search command"], stretch_column=3)
            table.set_rows(
                [
                    [
                        mapping.source_name,
                        mapping.source_version,
                        mapping.source_manager,
                        search_command(self.plan.target_id, mapping.source_name),
                    ]
                    for mapping in self.plan.unknown
                ]
            )
            table.setMinimumHeight(220)
            layout.addWidget(table)
        layout.addStretch(1)
        self.tabs.removeTab(self.tabs.count() - 1)
        self.tabs.addTab(widget, f"Warnings ({len(self.plan.warnings)})")

    def _show_warnings(self) -> None:
        self.tabs.setCurrentIndex(self.tabs.count() - 1)

    # ------------------------------------------------------------------ #
    def _copy_script(self) -> None:
        if not self.plan:
            return
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(plan_script(self.plan))
        self.main.show_toast("Install script copied to the clipboard")

    def _default_bundle_dir(self) -> Path:
        if not self.plan:
            return self.ctx.repo_root / "exports"
        return self.ctx.repo_root / "exports" / f"{self.plan.snapshot.id}-migration-{self.plan.target_id}"

    def _export_bundle(self) -> None:
        if not self.plan:
            return
        output = self._default_bundle_dir()
        try:
            paths = export_plan_bundle(self.plan, self.ctx.manager, output)
        except OSError as exc:
            QMessageBox.critical(self, "Export failed", str(exc))
            return
        self.bundle_path_label.setText(f"Exported to {paths['directory'].name}")
        self.main.show_toast("Migration bundle exported")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths["directory"])))

    def _save_script(self) -> None:
        if not self.plan:
            return
        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Save install script",
            str(self._default_bundle_dir() / f"install-{self.plan.target_id}.sh"),
            "Shell script (*.sh);;All files (*)",
        )
        if not filename:
            return
        path = Path(filename)
        path.write_text(plan_script(self.plan), encoding="utf-8")
        try:
            path.chmod(0o755)
        except OSError:
            pass
        self.main.show_toast(f"Saved {path.name}")


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            discard(item.widget())
        elif item.layout():
            _clear_layout(item.layout())
