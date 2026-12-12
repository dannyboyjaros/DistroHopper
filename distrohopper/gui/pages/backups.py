"""Rolling backup repository: checkpoints, restore, verify, export."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ...core.backup import BackupResult, RestoreResult
from ...core.database import SnapshotRecord
from ...core.packages import scan_packages
from ...core.system_info import detect_system
from ...util import human_size, human_time
from ..dialogs import CreateBackupDialog, RepositoryLocationDialog, RestoreDialog
from ..icons import icon
from ..theme import COLORS
from ..widgets import (
    Badge,
    Banner,
    Card,
    Cell,
    EmptyState,
    KeyValueGrid,
    SearchBox,
    StatCard,
    Table,
    discard,
)
from ..workers import run_with_progress
from .base import BasePage


class BackupsPage(BasePage):
    page_name = "backups"

    def __init__(self, ctx, main_window):
        super().__init__(
            ctx,
            main_window,
            "Backups",
            "One repository, many rolling checkpoints. Only changed data is added each time.",
        )
        self._snapshots: list[SnapshotRecord] = []
        self._build()
        ctx.snapshotsUpdated.connect(self._update)

    def _build(self) -> None:
        self.header.add_action(self._button("New checkpoint", "plus", lambda: self._create(), primary=True))
        self.header.add_action(self._button("Update", "refresh", self._rolling, ghost=True))
        self.header.add_action(self._button("Storage…", "archive", self._change_storage, ghost=True))
        self.header.add_action(self._button("Open folder", "external", self._open_repo, ghost=True))

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.stat_snapshots = StatCard("Checkpoints", "—", "—", "backup", "accent")
        self.stat_disk = StatCard("Repository size", "—", "Compressed objects + database", "archive", "cyan")
        self.stat_dedupe = StatCard("Dedupe ratio", "—", "Logical data per stored byte", "sparkle", "success")
        self.stat_packages = StatCard("Package records", "—", "Across all checkpoints", "package", "warning")
        for card in (self.stat_snapshots, self.stat_disk, self.stat_dedupe, self.stat_packages):
            stats.addWidget(card, 1)
        self.content.addLayout(stats)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        table_card = Card(margins=14)
        table_toolbar = QHBoxLayout()
        table_toolbar.setSpacing(7)
        self.table_hint = QLabel("Select a checkpoint to inspect it")
        self.table_hint.setStyleSheet(f"color: {COLORS['muted']};")
        table_toolbar.addWidget(self.table_hint)
        table_toolbar.addStretch(1)
        self.table = Table(
            ["Label", "Created", "Kind", "Files", "Data", "New", "Packages"],
            stretch_column=0,
        )
        self.table.setMinimumHeight(320)
        self.table.set_column_widths({1: 108, 2: 72, 3: 58, 4: 74, 5: 70, 6: 82})
        self.table.row_clicked.connect(lambda _row: self._show_details())
        self.table.double_clicked.connect(lambda _row: self._restore())
        table_card.add_layout(table_toolbar)
        table_card.add(self.table, 1)

        action_row = QHBoxLayout()
        action_row.setSpacing(7)
        restore = QPushButton("Restore…")
        restore.setProperty("variant", "primary")
        restore.setIcon(icon("upload", "#ffffff", 15))
        restore.clicked.connect(self._restore)
        action_row.addWidget(restore)
        export = QPushButton("Export…")
        export.setIcon(icon("download", COLORS["text_dim"], 15))
        export.clicked.connect(self._export)
        action_row.addWidget(export)
        verify = QPushButton("Verify")
        verify.setIcon(icon("shield", COLORS["text_dim"], 15))
        verify.clicked.connect(self._verify)
        action_row.addWidget(verify)
        delete = QPushButton("Delete")
        delete.setProperty("variant", "danger")
        delete.setIcon(icon("trash", COLORS["red"], 15))
        delete.clicked.connect(self._delete)
        action_row.addWidget(delete)
        action_row.addStretch(1)
        gc = QPushButton("Garbage collect")
        gc.setProperty("variant", "subtle")
        gc.setIcon(icon("archive", COLORS["text_dim"], 15))
        gc.clicked.connect(self._gc)
        action_row.addWidget(gc)
        table_card.add_layout(action_row)
        splitter.addWidget(table_card)

        self.details_card = Card(margins=8)
        details_scroll = QScrollArea()
        details_scroll.setWidgetResizable(True)
        details_scroll.setFrameShape(QFrame.Shape.NoFrame)
        details_content = QWidget()
        self.details_layout = QVBoxLayout(details_content)
        self.details_layout.setContentsMargins(8, 8, 8, 8)
        self.details_layout.setSpacing(10)
        self.details_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        details_scroll.setWidget(details_content)
        self.details_card.add(details_scroll)
        self._details_placeholder()
        splitter.addWidget(self.details_card)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([800, 420])
        self.content.addWidget(splitter, 1)

        self.empty_banner = Banner(
            "No checkpoints yet. Create one here, or open a repository from a USB drive to migrate from it.",
            "Repository is empty",
            "info",
        )
        open_storage = QPushButton("Open backup location…")
        open_storage.setProperty("variant", "ghost")
        open_storage.setIcon(icon("folder", COLORS["text_dim"], 15))
        open_storage.clicked.connect(self._change_storage)
        self.empty_banner.add_action(open_storage)
        self.content.addWidget(self.empty_banner)

    # ------------------------------------------------------------------ #
    # Public entry points used by the dashboard and menu bar
    # ------------------------------------------------------------------ #
    def create_checkpoint(self) -> None:
        self._create()

    def rolling_update(self) -> None:
        self._rolling()

    def restore_latest(self) -> None:
        snapshots = self.ctx.manager.list_snapshots()
        if not snapshots:
            QMessageBox.information(self, "No checkpoint", "Create a checkpoint first.")
            return
        self._update(snapshots)
        self.table.selectRow(0)
        self._restore()

    def export_latest(self) -> None:
        snapshots = self.ctx.manager.list_snapshots()
        if not snapshots:
            QMessageBox.information(self, "No checkpoint", "Create a checkpoint first.")
            return
        self._update(snapshots)
        self.table.selectRow(0)
        self._export()

    def _button(self, text: str, icon_name: str, callback, *, primary: bool = False, ghost: bool = False) -> QPushButton:
        button = QPushButton(text)
        if primary:
            button.setProperty("variant", "primary")
            icon_color = "#ffffff"
        else:
            button.setProperty("variant", "ghost" if ghost else "default")
            icon_color = COLORS["text_dim"]
        button.setIcon(icon(icon_name, icon_color, 16))
        button.clicked.connect(callback)
        return button

    # ------------------------------------------------------------------ #
    def activate(self) -> None:
        self._update(self.ctx.manager.list_snapshots())

    def _update(self, snapshots: list[SnapshotRecord]) -> None:
        self._snapshots = list(snapshots)
        selected_id = None
        data = self.table.selected_data()
        if data:
            selected_id = data.get("id")
        rows = []
        row_data = []
        for snapshot in snapshots:
            rows.append(
                [
                    Cell(text=snapshot.label, tooltip=snapshot.label),
                    human_time(snapshot.created_at),
                    snapshot.kind,
                    f"{snapshot.file_count:,}",
                    human_size(snapshot.total_bytes),
                    human_size(snapshot.new_bytes) if snapshot.kind == "rolling" else "—",
                    f"{snapshot.package_count:,}",
                ]
            )
            row_data.append({"id": snapshot.id})
        self.table.set_rows(rows, row_data)
        self._refresh_stats()
        self.empty_banner.setVisible(not snapshots)
        if snapshots:
            index = next((i for i, s in enumerate(snapshots) if s.id == selected_id), 0)
            self.table.selectRow(index)
            self._show_details()
        else:
            self._details_placeholder()

    def _refresh_stats(self) -> None:
        stats = self.ctx.manager.stats()
        self.stat_snapshots.set(str(stats["snapshots"]), f"{len(self._snapshots)} visible")
        self.stat_disk.set(human_size(stats["physical_bytes"]), f"{stats['objects']} objects")
        self.stat_dedupe.set(f"{stats['dedupe_ratio']:.2f}×", f"{human_size(stats['logical_bytes'])} logical")
        self.stat_packages.set(f"{stats['packages']:,}", "Versioned package rows")

    def _selected_snapshot(self) -> SnapshotRecord | None:
        data = self.table.selected_data()
        if not data:
            return self._snapshots[0] if self._snapshots else None
        snapshot_id = data.get("id")
        for snapshot in self._snapshots:
            if snapshot.id == snapshot_id:
                return snapshot
        return None

    def _details_placeholder(self) -> None:
        while self.details_layout.count():
            item = self.details_layout.takeAt(0)
            if item.widget():
                discard(item.widget())
            elif item.layout():
                _clear_layout(item.layout())
        self.details_layout.addWidget(
            EmptyState("No checkpoint selected", "Create a checkpoint or select one from the list.", "backup")
        )

    def _show_details(self) -> None:
        snapshot = self._selected_snapshot()
        while self.details_layout.count():
            item = self.details_layout.takeAt(0)
            if item.widget():
                discard(item.widget())
            elif item.layout():
                _clear_layout(item.layout())
        if not snapshot:
            self._details_placeholder()
            return
        title = QLabel(snapshot.label)
        title.setWordWrap(True)
        title.setStyleSheet("font-size: 13pt; font-weight: 700;")
        self.details_layout.addWidget(title)
        chips = QHBoxLayout()
        chips.setContentsMargins(0, 0, 0, 0)
        chips.setSpacing(6)
        chips.addWidget(Badge(snapshot.kind.upper(), "success" if snapshot.kind == "rolling" else "accent"))
        distro_label = snapshot.distro_name or "unknown"
        if len(distro_label) > 26:
            distro_label = distro_label[:25] + "…"
        chips.addWidget(Badge(distro_label, "neutral"))
        chips.addStretch(1)
        self.details_layout.addLayout(chips)

        meta_text = human_time(snapshot.created_at)
        if snapshot.desktop_name:
            meta_text += f"  ·  {snapshot.desktop_name}"
        meta = QLabel(meta_text)
        meta.setStyleSheet(f"color: {COLORS['muted']}; font-size: 9pt;")
        meta.setWordWrap(True)
        self.details_layout.addWidget(meta)

        grid = KeyValueGrid(columns=2)
        grid.add("Files", f"{snapshot.file_count:,}")
        grid.add("Data", human_size(snapshot.total_bytes))
        grid.add("New data", human_size(snapshot.new_bytes))
        grid.add("Packages", f"{snapshot.package_count:,}")
        grid.add("Configs", f"{snapshot.config_count} groups")
        self.details_layout.addWidget(grid)
        if snapshot.parent_id:
            parent = QLabel(f"Parent: {snapshot.parent_id}")
            parent.setWordWrap(True)
            parent.setStyleSheet(f"color: {COLORS['muted']}; font-size: 8.6pt;")
            self.details_layout.addWidget(parent)
        snapshot_id_label = QLabel(f"Snapshot: {snapshot.id}")
        snapshot_id_label.setWordWrap(True)
        snapshot_id_label.setStyleSheet(f"color: {COLORS['muted']}; font-size: 8.6pt;")
        self.details_layout.addWidget(snapshot_id_label)

        if snapshot.note:
            note = QLabel(snapshot.note)
            note.setWordWrap(True)
            note.setStyleSheet(f"color: {COLORS['text_dim']};")
            self.details_layout.addWidget(note)

        configs = [c for c in self.ctx.manager.snapshot_configs(snapshot.id) if c.get("present")]
        if configs:
            label = QLabel(f"CONFIGURATION GROUPS ({len(configs)})")
            label.setStyleSheet(
                f"color: {COLORS['muted']}; font-size: 7.8pt; font-weight: 700; letter-spacing: 0.7px;"
            )
            self.details_layout.addWidget(label)
            for config in configs[:12]:
                count = int(config["file_count"])
                text = f"{config['name']}  ·  {count} file{'s' if count != 1 else ''}"
                if config.get("sensitive"):
                    text += "  ·  sensitive"
                row = QLabel(text)
                row.setWordWrap(True)
                row.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 9pt;")
                self.details_layout.addWidget(row)
            if len(configs) > 12:
                more = QLabel(f"… and {len(configs) - 12} more groups")
                more.setStyleSheet(f"color: {COLORS['muted']}; font-size: 9pt;")
                self.details_layout.addWidget(more)
        home = self.ctx.manager.snapshot_home(snapshot.id)
        if home:
            label = QLabel(f"HOME GROUPS ({len(home)})")
            label.setStyleSheet(
                f"color: {COLORS['muted']}; font-size: 7.8pt; font-weight: 700; letter-spacing: 0.7px;"
            )
            self.details_layout.addWidget(label)
            for item in home[:8]:
                row = QLabel(f"{item['name']}  ·  {human_size(item['total_bytes'])}")
                row.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 9pt;")
                self.details_layout.addWidget(row)
        view = QPushButton("View package inventory")
        view.setProperty("variant", "ghost")
        view.setIcon(icon("package", COLORS["text_dim"], 15))
        view.clicked.connect(lambda: self._show_package_inventory(snapshot))
        self.details_layout.addWidget(view)
        self.details_layout.addStretch(1)

    def _show_package_inventory(self, snapshot: SnapshotRecord) -> None:
        packages = self.ctx.manager.snapshot_packages(snapshot.id)
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Packages · {snapshot.label}")
        dialog.resize(860, 640)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)
        heading = QLabel(f"{len(packages):,} package records captured on {snapshot.created_at[:10]}")
        heading.setStyleSheet("font-size: 12pt; font-weight: 650;")
        layout.addWidget(heading)
        search = SearchBox("Filter the captured package inventory…")
        layout.addWidget(search)
        table = Table(["Package", "Version", "Manager", "Source", "Explicit", "Description"], stretch_column=5)
        table.set_column_widths({0: 190, 1: 140, 2: 90, 3: 85, 4: 75})
        rows = [
            [
                package["name"],
                package["version"],
                package["manager"],
                package["source"],
                "yes" if package.get("explicit") else "",
                package.get("description", ""),
            ]
            for package in packages
        ]
        table.set_rows(rows)
        search.textChanged.connect(table.set_filter)
        layout.addWidget(table, 1)
        close = QPushButton("Close")
        close.clicked.connect(dialog.accept)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(close)
        layout.addLayout(row)
        dialog.exec()

    # ------------------------------------------------------------------ #
    def _open_repo(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.ctx.repo_root)))

    def _change_storage(self) -> None:
        dialog = RepositoryLocationDialog(self.ctx, self)
        if not (dialog.exec() and dialog.result):
            return
        target, copy_existing = dialog.result

        def work(progress):
            return self.ctx.relocate_repository(
                target, copy_existing=copy_existing, progress=progress
            )

        def done(path) -> None:
            self.main.show_toast(f"Backups now stored in {path}")
            self._update(self.ctx.manager.list_snapshots())
            self._refresh_stats()

        def failed(message: str, details: str) -> None:
            QMessageBox.critical(self, "Could not change storage", f"{message}\n\n{details[-1200:]}")

        run_with_progress(
            self,
            "Changing backup storage",
            "Preparing the new repository location…",
            work,
            on_done=done,
            on_error=failed,
            task_runner=self.main.runner,
        )

    def _create(self) -> None:
        dialog = CreateBackupDialog(self.ctx, self, main=self.main)
        if dialog.exec() and dialog.options:
            self._run_backup(dialog.options, None)

    def _rolling(self) -> None:
        parent = self._selected_snapshot() or self.ctx.manager.latest_snapshot()
        if not parent:
            QMessageBox.information(self, "No checkpoint", "Create a checkpoint first, then update it.")
            return
        dialog = CreateBackupDialog(self.ctx, self, rolling_parent=parent, main=self.main)
        if dialog.exec() and dialog.options:
            self._run_backup(dialog.options, parent)

    def _run_backup(self, options, parent: SnapshotRecord | None) -> None:
        manager = self.ctx.manager

        def work(progress):
            system = detect_system()
            packages = scan_packages(include_language=options.include_language)
            if parent:
                return manager.update_snapshot(
                    parent.id,
                    options=options,
                    system_info=system,
                    package_scan=packages,
                    progress=progress,
                )
            return manager.create_snapshot(
                options,
                system_info=system,
                package_scan=packages,
                progress=progress,
            )

        def done(result: BackupResult) -> None:
            if result.snapshot:
                self.main.show_toast(
                    f"Checkpoint created · {result.snapshot.file_count:,} files · "
                    f"+{human_size(result.new_bytes)} new data"
                )
            self.ctx.refresh_snapshots()
            self._update(self.ctx.manager.list_snapshots())
            if result.errors:
                QMessageBox.warning(
                    self,
                    "Checkpoint completed with warnings",
                    "\n".join(result.errors[:12]) + ("\n…" if len(result.errors) > 12 else ""),
                )

        def failed(message: str, details: str) -> None:
            QMessageBox.critical(self, "Backup failed", f"{message}\n\n{details[-1500:]}")

        run_with_progress(
            self,
            "Rolling update" if parent else "Creating checkpoint",
            "Scanning packages and storing configuration…",
            work,
            on_done=done,
            on_error=failed,
        )

    def _restore(self) -> None:
        snapshot = self._selected_snapshot()
        if not snapshot:
            QMessageBox.information(self, "No checkpoint", "There is nothing to restore yet.")
            return
        dialog = RestoreDialog(self.ctx, snapshot, self)
        if not (dialog.exec() and dialog.result):
            return
        params = dialog.result

        def work(progress):
            return self.ctx.manager.restore(
                snapshot.id,
                destination=params["destination"],
                categories=params["categories"],
                entry_ids=params["entry_ids"],
                home_groups=params["home_groups"],
                overwrite=params["overwrite"],
                dry_run=params["dry_run"],
                progress=progress,
            )

        def done(result: RestoreResult) -> None:
            if result.dry_run:
                QMessageBox.information(
                    self,
                    "Dry run complete",
                    f"{result.restored:,} files ({human_size(result.bytes)}) would be restored to "
                    f"{result.destination}.\n{result.skipped:,} existing files would be skipped.",
                )
                return
            lines = [
                f"Restored {result.restored:,} files ({human_size(result.bytes)}) to {result.destination}.",
            ]
            if result.skipped:
                lines.append(f"Skipped {result.skipped:,} existing files (overwrite disabled).")
            if result.safety_dir:
                lines.append(f"Overwritten originals were saved to:\n{result.safety_dir}")
            if result.errors:
                lines.append(f"\n{len(result.errors)} errors:")
                lines.extend(result.errors[:8])
            QMessageBox.information(self, "Restore complete", "\n".join(lines))
            self.main.show_toast(f"Restored {result.restored:,} files")

        def failed(message: str, details: str) -> None:
            QMessageBox.critical(self, "Restore failed", f"{message}\n\n{details[-1500:]}")

        run_with_progress(
            self,
            "Restoring checkpoint",
            "Extracting files from the content-addressed store…",
            work,
            on_done=done,
            on_error=failed,
        )

    def _export(self) -> None:
        snapshot = self._selected_snapshot()
        if not snapshot:
            return
        default = self.ctx.repo_root / "exports" / f"distrohopper-{snapshot.id}.tar.zst"
        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Export snapshot archive",
            str(default),
            "Zstandard tarball (*.tar.zst);;Gzip tarball (*.tar.gz);;Tarball (*.tar)",
        )
        if not filename:
            return

        def work(progress):
            return self.ctx.manager.export_archive(snapshot.id, filename, progress=progress)

        def done(path) -> None:
            self.main.show_toast(f"Exported {Path(path).name} · {human_size(Path(path).stat().st_size)}")

        def failed(message: str, details: str) -> None:
            QMessageBox.critical(self, "Export failed", f"{message}\n\n{details[-1200:]}")

        run_with_progress(
            self,
            "Exporting archive",
            "Packing configuration and home files into a portable archive…",
            work,
            on_done=done,
            on_error=failed,
        )

    def _verify(self) -> None:
        snapshot = self._selected_snapshot()
        snapshot_id = snapshot.id if snapshot else None

        def work(progress):
            return self.ctx.manager.verify(snapshot_id, progress=progress)

        def done(report: dict) -> None:
            if report.get("corrupt") or report.get("missing"):
                QMessageBox.warning(
                    self,
                    "Verification found problems",
                    f"Checked {report.get('checked', 0):,} objects.\n"
                    f"Missing: {report.get('missing', 0)}\nCorrupt: {report.get('corrupt', 0)}\n\n"
                    + "\n".join(f"{item['hash']}: {item['reason']}" for item in report.get("errors", [])[:10]),
                )
            else:
                QMessageBox.information(
                    self,
                    "Repository verified",
                    f"All {report.get('checked', 0):,} objects are present and their SHA-256 hashes match.",
                )

        def failed(message: str, details: str) -> None:
            QMessageBox.critical(self, "Verification failed", f"{message}\n\n{details[-1200:]}")

        run_with_progress(
            self,
            "Verifying repository",
            "Decompressing every object and checking its SHA-256 hash…",
            work,
            on_done=done,
            on_error=failed,
        )

    def _delete(self) -> None:
        snapshot = self._selected_snapshot()
        if not snapshot:
            return
        answer = QMessageBox.question(
            self,
            "Delete checkpoint",
            f"Delete '{snapshot.label}' ({snapshot.id})?\n\n"
            "Objects shared with other checkpoints are kept. Use Garbage collect to reclaim unreferenced data.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.ctx.manager.delete_snapshot(snapshot.id, collect=False)
        self.ctx.refresh_snapshots()
        self._update(self.ctx.manager.list_snapshots())
        self.main.show_toast("Checkpoint deleted")

    def _gc(self) -> None:
        answer = QMessageBox.question(
            self,
            "Garbage collect",
            "Remove objects that are not referenced by any checkpoint?\n\nThis cannot be undone, but it only deletes data no checkpoint needs.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        def work(progress):
            return self.ctx.manager.garbage_collect(dry_run=False)

        def done(result: dict) -> None:
            self.ctx.refresh_snapshots()
            self._refresh_stats()
            self.main.show_toast(f"Removed {result['objects']} objects · freed {human_size(result['bytes'])}")

        run_with_progress(
            self,
            "Garbage collecting",
            "Finding objects that are no longer referenced…",
            work,
            on_done=done,
        )


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            discard(item.widget())
        elif item.layout():
            _clear_layout(item.layout())
