"""Configuration catalog: browse, select and inspect application settings."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from ...core.configs import ConfigScan, load_catalog
from ...util import human_size
from ..icons import icon
from ..theme import COLORS
from ..widgets import Banner, Card, Chip, SearchBox, discard
from .base import BasePage


class ConfigsPage(BasePage):
    page_name = "configs"

    def __init__(self, ctx, main_window):
        super().__init__(
            ctx,
            main_window,
            "System configs",
            "Curated desktop and application settings, plus discovered Flatpak, AppImage and user configs.",
        )
        self._updating = False
        self._scans: dict[str, ConfigScan] = {}
        self._items: dict[str, QTreeWidgetItem] = {}
        self._build()
        ctx.configsUpdated.connect(self._update)
        ctx.configSelectionChanged.connect(self._on_external_selection)

    def _build(self) -> None:
        self.header.add_action(self._button("Recommended", "check", self._select_recommended, ghost=True))
        self.header.add_action(self._button("Rescan", "refresh", lambda: self.ctx.refresh_configs(self.main.runner)))

        toolbar = QHBoxLayout()
        toolbar.setSpacing(9)
        self.search = SearchBox("Filter configuration groups…")
        self.search.textChanged.connect(self._filter_tree)
        toolbar.addWidget(self.search, 1)
        self.only_present = QCheckBox("Only present")
        self.only_present.setChecked(True)
        self.only_present.stateChanged.connect(lambda _: self._update_tree())
        toolbar.addWidget(self.only_present)
        select_all = QPushButton("Select all")
        select_all.setProperty("variant", "subtle")
        select_all.clicked.connect(self._select_all)
        toolbar.addWidget(select_all)
        clear = QPushButton("Clear")
        clear.setProperty("variant", "subtle")
        clear.clicked.connect(self._select_none)
        toolbar.addWidget(clear)
        self.summary_label = QLabel("—")
        self.summary_label.setStyleSheet(f"color: {COLORS['muted']};")
        toolbar.addWidget(self.summary_label)
        self.content.addLayout(toolbar)

        self.sensitive_banner = Banner(
            "Sensitive groups are selected. Credentials, private keys or browser sessions may be included.",
            "Sensitive data selected",
            "warning",
        )
        self.sensitive_banner.setVisible(False)
        self.content.addWidget(self.sensitive_banner)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        tree_card = Card(margins=12)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Configuration group", "Files", "Size"])
        self.tree.setColumnWidth(0, 280)
        self.tree.setColumnWidth(1, 60)
        self.tree.setColumnWidth(2, 80)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.itemSelectionChanged.connect(self._on_selection)
        tree_card.add(self.tree)
        splitter.addWidget(tree_card)

        self.detail_card = Card(margins=18)
        self.detail_layout = QVBoxLayout()
        self.detail_layout.setSpacing(9)
        self.detail_card.add_layout(self.detail_layout)
        self._show_placeholder()
        splitter.addWidget(self.detail_card)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([680, 400])
        self.content.addWidget(splitter, 1)

    def select_entry(self, entry_id: str) -> None:
        """Select and reveal a catalog entry (used by Software configs)."""
        item = self._items.get(entry_id)
        if item is None:
            self.only_present.setChecked(False)
            self._update_tree()
            item = self._items.get(entry_id)
        if item is not None:
            self.tree.setCurrentItem(item)
            self.tree.scrollToItem(item)
            self._update_details(item)

    def _button(self, text: str, icon_name: str, callback, ghost: bool = False) -> QPushButton:
        button = QPushButton(text)
        button.setProperty("variant", "ghost" if ghost else "default")
        button.setIcon(icon(icon_name, COLORS["text_dim"], 16))
        button.clicked.connect(callback)
        return button

    # ------------------------------------------------------------------ #
    def activate(self) -> None:
        if not self._scans:
            self._update(self.ctx.config_scans)
        elif self._items:
            self._on_external_selection()
        if not self.ctx.config_scans:
            self.ctx.refresh_configs(self.main.runner)

    def _on_external_selection(self) -> None:
        if self._items:
            self._sync_checks()

    def _update(self, scans: list[ConfigScan]) -> None:
        self._scans = {scan.id: scan for scan in scans}
        self._update_tree()

    def _update_tree(self) -> None:
        self._updating = True
        selected = set(self.ctx.config_selection)
        current = self.tree.currentItem()
        current_id = current.data(0, Qt.ItemDataRole.UserRole) if current else None
        self.tree.clear()
        self._items.clear()
        catalog = load_catalog()
        only_present = self.only_present.isChecked()
        grouped: dict[str, list[ConfigScan]] = {}
        for entry in catalog.entries:
            scan = self._scans.get(entry.id)
            present = bool(scan and scan.present)
            if only_present and not present:
                continue
            grouped.setdefault(entry.category, []).append(scan or ConfigScan(entry=entry))
        for category in catalog.categories:
            items = grouped.get(category)
            if not items:
                continue
            parent = QTreeWidgetItem([category, "", ""])
            parent.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsUserCheckable
            )
            parent.setForeground(0, QBrush(self.palette().placeholderText()))
            self.tree.addTopLevelItem(parent)
            for scan in items:
                entry = scan.entry
                files = str(scan.total_files) if scan.present else "—"
                size = human_size(scan.total_bytes) if scan.present else "not found"
                item = QTreeWidgetItem([entry.name, files, size])
                item.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsUserCheckable
                )
                item.setData(0, Qt.ItemDataRole.UserRole, entry.id)
                item.setCheckState(0, Qt.CheckState.Checked if entry.id in selected else Qt.CheckState.Unchecked)
                if entry.sensitive:
                    item.setIcon(0, icon("shield", COLORS["amber"], 15))
                elif scan.present:
                    item.setIcon(0, icon("check", COLORS["green"], 15))
                else:
                    item.setIcon(0, icon("minus", COLORS["muted"], 15))
                if not scan.present:
                    item.setForeground(1, QBrush(self.palette().placeholderText()))
                    item.setForeground(2, QBrush(self.palette().placeholderText()))
                item.setToolTip(0, entry.notes or entry.id)
                parent.addChild(item)
                self._items[entry.id] = item
            self._sync_parent(parent)
            parent.setExpanded(True)
        self._updating = False
        self._filter_tree(self.search.text())
        if current_id and current_id in self._items:
            self.tree.setCurrentItem(self._items[current_id])
        else:
            self._show_placeholder()
        self._update_summary()

    def _sync_parent(self, parent: QTreeWidgetItem) -> None:
        checked = 0
        total = parent.childCount()
        for index in range(total):
            if parent.child(index).checkState(0) == Qt.CheckState.Checked:
                checked += 1
        self._updating = True
        if checked == 0:
            parent.setCheckState(0, Qt.CheckState.Unchecked)
        elif checked == total:
            parent.setCheckState(0, Qt.CheckState.Checked)
        else:
            parent.setCheckState(0, Qt.CheckState.PartiallyChecked)
        self._updating = False

    def _on_item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if self._updating or column != 0:
            return
        if item.parent() is None:
            state = item.checkState(0)
            self._updating = True
            for index in range(item.childCount()):
                child = item.child(index)
                child.setCheckState(0, Qt.CheckState.Checked if state == Qt.CheckState.Checked else Qt.CheckState.Unchecked)
            self._updating = False
        else:
            self._sync_parent(item.parent())
        self._collect_selection()
        self._update_details(item)

    def _collect_selection(self) -> None:
        selected = {
            entry_id
            for entry_id, item in self._items.items()
            if item.checkState(0) == Qt.CheckState.Checked
        }
        self.ctx.set_config_selection(selected)
        self._update_summary()
        self._update_sensitive_banner()

    def _update_summary(self) -> None:
        scans = [self._scans.get(entry_id) for entry_id in self.ctx.config_selection]
        present = [scan for scan in scans if scan]
        files = sum(scan.total_files for scan in present)
        size = sum(scan.total_bytes for scan in present)
        self.summary_label.setText(
            f"{len(self.ctx.config_selection)} groups · {files:,} file{'s' if files != 1 else ''} · {human_size(size)}"
        )
        if self.tree.currentItem() is None:
            self._show_placeholder()

    def _update_sensitive_banner(self) -> None:
        sensitive = {entry.id for entry in load_catalog().entries if entry.sensitive}
        self.sensitive_banner.setVisible(bool(self.ctx.config_selection & sensitive))

    # ------------------------------------------------------------------ #
    def _select_recommended(self) -> None:
        self.ctx.set_config_selection(load_catalog().recommended_ids())
        self._sync_checks()

    def _select_all(self) -> None:
        self.ctx.set_config_selection(set(load_catalog().by_id))
        self._sync_checks()

    def _select_none(self) -> None:
        self.ctx.set_config_selection(set())
        self._sync_checks()

    def _sync_checks(self) -> None:
        self._updating = True
        for entry_id, item in self._items.items():
            item.setCheckState(
                0,
                Qt.CheckState.Checked if entry_id in self.ctx.config_selection else Qt.CheckState.Unchecked,
            )
        self._updating = False
        for index in range(self.tree.topLevelItemCount()):
            self._sync_parent(self.tree.topLevelItem(index))
        self._update_summary()
        self._update_sensitive_banner()

    def _filter_tree(self, text: str) -> None:
        needle = text.strip().lower()
        for index in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(index)
            visible_children = 0
            for child_index in range(parent.childCount()):
                child = parent.child(child_index)
                entry_id = child.data(0, Qt.ItemDataRole.UserRole) or ""
                haystack = " ".join([child.text(0), entry_id, child.toolTip(0)]).lower()
                match = not needle or needle in haystack
                child.setHidden(not match)
                if match:
                    visible_children += 1
            parent.setHidden(visible_children == 0)
            if needle:
                parent.setExpanded(True)

    # ------------------------------------------------------------------ #
    def _show_placeholder(self) -> None:
        while self.detail_layout.count():
            item = self.detail_layout.takeAt(0)
            if item.widget():
                discard(item.widget())
            elif item.layout():
                self._clear_layout(item.layout())
        placeholder = QLabel("Select a configuration group to inspect its paths and files.")
        placeholder.setWordWrap(True)
        placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        placeholder.setStyleSheet(f"color: {COLORS['muted']}; padding: 40px;")
        self.detail_layout.addStretch(1)
        self.detail_layout.addWidget(placeholder)
        self.detail_layout.addStretch(1)

    def _clear_layout(self, layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                discard(item.widget())
            elif item.layout():
                self._clear_layout(item.layout())

    def _on_selection(self) -> None:
        item = self.tree.currentItem()
        if item is None:
            self._show_placeholder()
        elif item.parent() is not None:
            self._update_details(item)

    def _update_details(self, item: QTreeWidgetItem) -> None:
        entry_id = item.data(0, Qt.ItemDataRole.UserRole)
        if not entry_id:
            return
        if self.tree.currentItem() is not item:
            self.tree.blockSignals(True)
            self.tree.setCurrentItem(item)
            self.tree.blockSignals(False)
        entry = load_catalog().get(entry_id)
        if not entry:
            return
        scan = self._scans.get(entry_id)
        while self.detail_layout.count():
            child = self.detail_layout.takeAt(0)
            if child.widget():
                discard(child.widget())
            elif child.layout():
                self._clear_layout(child.layout())

        title_row = QHBoxLayout()
        title = QLabel(entry.name)
        title.setStyleSheet("font-size: 14pt; font-weight: 700;")
        title.setWordWrap(True)
        title_row.addWidget(title, 1)
        if scan and scan.present:
            title_row.addWidget(Chip("PRESENT", "success"))
        else:
            title_row.addWidget(Chip("NOT FOUND", "neutral"))
        if entry.sensitive:
            title_row.addWidget(Chip("SENSITIVE", "warning"))
        self.detail_layout.addLayout(title_row)

        subtitle = QLabel(f"{entry.category}  ·  {entry.id}")
        subtitle.setStyleSheet(f"color: {COLORS['muted']};")
        self.detail_layout.addWidget(subtitle)

        if entry.notes:
            note = QLabel(entry.notes)
            note.setWordWrap(True)
            note.setStyleSheet(f"color: {COLORS['text_dim']};")
            self.detail_layout.addWidget(note)

        stats = QHBoxLayout()
        stats.setSpacing(8)
        stats.addWidget(Chip(f"{scan.total_files if scan else 0:,} files", "neutral"))
        stats.addWidget(Chip(human_size(scan.total_bytes if scan else 0), "neutral"))
        if entry.packages:
            for package in entry.packages[:4]:
                stats.addWidget(Chip(package, "accent"))
        stats.addStretch(1)
        self.detail_layout.addLayout(stats)

        paths_label = QLabel("PATHS")
        paths_label.setStyleSheet(
            f"color: {COLORS['muted']}; font-size: 7.8pt; font-weight: 700; letter-spacing: 0.8px;"
        )
        self.detail_layout.addWidget(paths_label)
        for path in entry.display_paths:
            row = QLabel(path)
            row.setWordWrap(True)
            row.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            row.setStyleSheet(f"color: {COLORS['text_dim']}; font-family: monospace; font-size: 9pt;")
            self.detail_layout.addWidget(row)

        if scan and scan.files:
            files_label = QLabel(f"FILES ({scan.total_files:,})")
            files_label.setStyleSheet(
                f"color: {COLORS['muted']}; font-size: 7.8pt; font-weight: 700; letter-spacing: 0.8px;"
            )
            self.detail_layout.addWidget(files_label)
            file_list = QListWidget()
            file_list.setMaximumHeight(190)
            for file in scan.files[:400]:
                list_item = QListWidgetItem(f"{file.rel_path}    {human_size(file.size)}")
                list_item.setToolTip(str(file.path))
                file_list.addItem(list_item)
            if scan.total_files > 400:
                file_list.addItem(QListWidgetItem(f"… and {scan.total_files - 400:,} more files"))
            self.detail_layout.addWidget(file_list)
        else:
            empty = QLabel("No files found at these paths on this system.")
            empty.setStyleSheet(f"color: {COLORS['muted']};")
            self.detail_layout.addWidget(empty)
        self.detail_layout.addStretch(1)
