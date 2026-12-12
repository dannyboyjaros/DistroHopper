"""Home directory data selection page."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...core.homefiles import DEFAULT_EXCLUDES, HomeScan, parse_rules
from ...util import human_size
from ..icons import icon
from ..theme import COLORS
from ..widgets import Banner, Card, Cell, CheckableTable, StatCard
from .base import BasePage


class HomePage(BasePage):
    page_name = "home"

    def __init__(self, ctx, main_window):
        super().__init__(
            ctx,
            main_window,
            "Home data",
            "Back up the files that matter — documents, projects and personal folders — without caches.",
        )
        self._scan: HomeScan | None = None
        self._build()
        ctx.homeUpdated.connect(self._update)

    def _build(self) -> None:
        self.header.add_action(self._button("Recommended", "check", self._select_recommended, ghost=True))
        self.header.add_action(self._button("Measure all", "search", self._measure_all, ghost=True))
        self.header.add_action(self._button("Rescan", "refresh", lambda: self.ctx.refresh_home(self.main.runner)))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll_content = QWidget()
        layout = QVBoxLayout(scroll_content)
        layout.setContentsMargins(0, 0, 5, 10)
        layout.setSpacing(14)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        scroll.setWidget(scroll_content)
        self.content.addWidget(scroll, 1)

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.stat_selected = StatCard("Selected data", "—", "Nothing selected", "folder", "success")
        self.stat_total = StatCard("Visible data", "—", "In home directory", "archive", "cyan")
        self.stat_items = StatCard("Data groups", "—", "Top-level folders", "configs", "accent")
        self.stat_custom = StatCard("Custom paths", "—", "Added manually", "plus", "warning")
        for card in (self.stat_selected, self.stat_total, self.stat_items, self.stat_custom):
            stats.addWidget(card, 1)
        layout.addLayout(stats)

        self.large_banner = Banner(
            "Some selected folders are very large. Consider excluding media, virtual machines or datasets.",
            "Large selection",
            "warning",
        )
        self.large_banner.setVisible(False)
        layout.addWidget(self.large_banner)
        self.sensitive_banner = Banner(
            "Selected hidden folders can contain private keys, browser sessions, cloud credentials or "
            "keyrings. Consider using the curated groups under System configs instead.",
            "Sensitive hidden data selected",
            "warning",
        )
        self.sensitive_banner.setVisible(False)
        layout.addWidget(self.sensitive_banner)

        card = Card()
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.selection_label = QLabel("—")
        self.selection_label.setStyleSheet(f"color: {COLORS['muted']};")
        toolbar.addWidget(self.selection_label)
        toolbar.addStretch(1)
        select_all = QPushButton("Select all")
        select_all.setProperty("variant", "subtle")
        select_all.clicked.connect(lambda: self._set_all(True))
        toolbar.addWidget(select_all)
        clear = QPushButton("Clear")
        clear.setProperty("variant", "subtle")
        clear.clicked.connect(lambda: self._set_all(False))
        toolbar.addWidget(clear)
        card.add_layout(toolbar)

        self.table = CheckableTable(["Data folder", "Category", "Files", "Size", "Status"], stretch_column=1)
        self.table.setMinimumHeight(320)
        self.table.set_column_widths({2: 110, 3: 70, 4: 90, 5: 130})
        self.table.check_changed.connect(self._on_check)
        card.add(self.table)
        note = QLabel(
            "Hidden folders are listed too (except top-level cache entries excluded by the rules). "
            "Configuration groups are still curated under System configs. "
            "Optional and other folders show “—” until you measure them or select them."
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {COLORS['muted']}; font-size: 9pt;")
        card.add(note)
        layout.addWidget(card, 1)

        # Rules -------------------------------------------------------
        rules_card = Card()
        rules_card.with_header("Backup rules", "Exclude patterns and extra folders")
        self.rules_edit = QPlainTextEdit()
        self.rules_edit.setPlaceholderText("One glob per line, e.g. **/node_modules")
        self.rules_edit.setPlainText("\n".join(self.ctx.excludes))
        self.rules_edit.setMaximumHeight(150)
        rules_card.add(self.rules_edit)

        custom_row = QHBoxLayout()
        custom_row.setSpacing(8)
        self.custom_input = QLineEdit()
        self.custom_input.setPlaceholderText("Add a path outside the usual folders, e.g. /mnt/data/notes")
        custom_row.addWidget(self.custom_input, 1)
        add_button = QPushButton("Add path")
        add_button.setIcon(icon("plus", COLORS["text_dim"], 15))
        add_button.clicked.connect(self._add_custom_path)
        custom_row.addWidget(add_button)
        rules_card.add_layout(custom_row)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        save = QPushButton("Save rules and rescan")
        save.setProperty("variant", "primary")
        save.setIcon(icon("refresh", "#ffffff", 15))
        save.clicked.connect(self._save_rules)
        actions.addWidget(save)
        reset = QPushButton("Reset defaults")
        reset.setProperty("variant", "subtle")
        reset.clicked.connect(self._reset_rules)
        actions.addWidget(reset)
        actions.addStretch(1)
        rules_card.add_layout(actions)
        layout.addWidget(rules_card)

    def _button(self, text: str, icon_name: str, callback, ghost: bool = False) -> QPushButton:
        button = QPushButton(text)
        button.setProperty("variant", "ghost" if ghost else "default")
        button.setIcon(icon(icon_name, COLORS["text_dim"], 16))
        button.clicked.connect(callback)
        return button

    # ------------------------------------------------------------------ #
    def activate(self) -> None:
        if not self._scan:
            self._update(self.ctx.home_scan)
        if not self.ctx.home_scan:
            self.ctx.refresh_home(self.main.runner)

    def _update(self, scan: HomeScan | None) -> None:
        self._scan = scan
        if not scan:
            return
        self.ctx.home_selection &= {str(item.path) for item in scan.items}
        if not self.ctx.home_selection_touched and not self.ctx.home_selection:
            self.ctx.home_selection = {str(item.path) for item in scan.items if item.selected_default}
        rows = []
        data = []
        for item in scan.items:
            selected = str(item.path) in self.ctx.home_selection
            custom = item.is_custom
            if item.sensitive and selected:
                status = "sensitive hidden"
            elif not item.measured:
                status = "not measured"
            else:
                status = "custom" if custom else ("included" if selected else "optional")
            rows.append(
                [
                    Cell(checkable=True, checked=selected),
                    item.name,
                    item.category,
                    f"{item.files:,}" if item.measured else "—",
                    human_size(item.bytes) if item.measured else "—",
                    status,
                ]
            )
            data.append(
                {
                    "path": str(item.path),
                    "name": item.name,
                    "bytes": item.bytes,
                    "files": item.files,
                    "selected": selected,
                    "measured": item.measured,
                }
            )
        self.table.set_rows(rows, data)
        self.stat_total.set(
            human_size(scan.total_bytes),
            f"{sum(i.files for i in scan.items if i.measured):,} files measured",
        )
        self.stat_items.set(str(len(scan.items)), f"{sum(1 for i in scan.items if i.selected_default)} recommended")
        self.stat_custom.set(str(sum(1 for i in scan.items if i.is_custom)), "Extra paths")
        self._refresh_selection_stats()

    def _refresh_selection_stats(self) -> None:
        if not self._scan:
            return
        selected = self.ctx.selected_home_items()
        total = sum(item.bytes for item in self._scan.items)
        self.stat_selected.set(human_size(sum(item.bytes for item in selected)), f"{len(selected)} groups selected")
        self.selection_label.setText(
            f"{len(selected)} selected · {human_size(sum(i.bytes for i in selected))} of {human_size(total)}"
        )
        self.large_banner.setVisible(any(item.bytes > 5 * 1024**3 for item in selected))
        self.sensitive_banner.setVisible(any(item.sensitive for item in selected))

    def _on_check(self, row: int, checked: bool) -> None:
        data = self.table.row_data(row)
        path = data.get("path")
        if not path:
            return
        if checked:
            self.ctx.home_selection.add(path)
        else:
            self.ctx.home_selection.discard(path)
        self.ctx.home_selection_touched = True
        self._refresh_selection_stats()
        if checked and not data.get("measured", True):
            self.ctx.refresh_home(self.main.runner, measure_paths=[path])

    def _set_all(self, checked: bool) -> None:
        if not self._scan:
            return
        if checked:
            self.ctx.set_home_selection({str(item.path) for item in self._scan.items})
            if any(not item.measured for item in self._scan.items):
                self.ctx.refresh_home(self.main.runner, measure_all=True)
        else:
            self.ctx.set_home_selection(set())
        self._update(self._scan)

    def _measure_all(self) -> None:
        self.ctx.refresh_home(self.main.runner, measure_all=True)

    def _select_recommended(self) -> None:
        if not self._scan:
            return
        self.ctx.set_home_selection(
            {str(item.path) for item in self._scan.items if item.selected_default}
        )
        self._update(self._scan)

    # ------------------------------------------------------------------ #
    def _save_rules(self) -> None:
        new_excludes = parse_rules(self.rules_edit.toPlainText())
        self.ctx.excludes = new_excludes or list(DEFAULT_EXCLUDES)
        self.ctx.settings["excludes"] = list(self.ctx.excludes)
        self.ctx.save_settings()
        self.ctx.refresh_home(self.main.runner)

    def _reset_rules(self) -> None:
        self.rules_edit.setPlainText("\n".join(DEFAULT_EXCLUDES))
        self._save_rules()

    def _add_custom_path(self) -> None:
        value = self.custom_input.text().strip()
        if not value:
            return
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = Path.home() / path
        if not path.exists():
            self.main.show_toast(f"Path not found: {path}")
            return
        if str(path) not in self.ctx.custom_paths:
            self.ctx.custom_paths.append(str(path))
            self.ctx.settings["custom_paths"] = list(self.ctx.custom_paths)
            self.ctx.save_settings()
        self.ctx.home_selection.add(str(path))
        self.ctx.home_selection_touched = True
        self.custom_input.clear()
        self.ctx.refresh_home(self.main.runner)
        self.main.show_toast("Custom path added; scanning…")
