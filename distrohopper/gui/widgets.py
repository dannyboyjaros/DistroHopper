"""Reusable Qt widgets that give DistroHopper its look and feel."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from PySide6.QtCore import QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QSpacerItem,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from .icons import icon
from .theme import COLORS, MONO_STACK

TONE_COLORS = {
    "neutral": (COLORS["card_alt"], COLORS["text_dim"], COLORS["border"]),
    "accent": ("#2a2547", "#c7beff", "#403a6b"),
    "success": (COLORS["green_soft"], "#8ef0c9", "#245746"),
    "warning": (COLORS["amber_soft"], "#f7d68d", "#5a4516"),
    "danger": (COLORS["red_soft"], "#ffb3bc", "#5a2830"),
    "info": (COLORS["blue_soft"], "#9edcf5", "#244457"),
    "cyan": ("#12303b", "#9edcf5", "#1f4a5a"),
}


# --------------------------------------------------------------------------- #
# Layout helpers
# --------------------------------------------------------------------------- #
def vbox(*, spacing: int = 12, margins: tuple[int, int, int, int] = (0, 0, 0, 0)) -> QVBoxLayout:
    layout = QVBoxLayout()
    layout.setSpacing(spacing)
    layout.setContentsMargins(*margins)
    return layout


def hbox(*, spacing: int = 10, margins: tuple[int, int, int, int] = (0, 0, 0, 0)) -> QHBoxLayout:
    layout = QHBoxLayout()
    layout.setSpacing(spacing)
    layout.setContentsMargins(*margins)
    return layout


def spacer() -> QSpacerItem:
    return QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)


def separator() -> QFrame:
    line = QFrame()
    line.setObjectName("divider")
    line.setFrameShape(QFrame.Shape.HLine)
    return line


def discard(widget: QWidget | None) -> None:
    """Remove a widget immediately so rebuilt panels never overlap old ones."""
    if widget is None:
        return
    widget.hide()
    widget.setParent(None)
    widget.deleteLater()


def clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            discard(widget)
        elif item.layout() is not None:
            clear_layout(item.layout())


# --------------------------------------------------------------------------- #
# Basic building blocks
# --------------------------------------------------------------------------- #
class Card(QFrame):
    def __init__(self, parent: QWidget | None = None, *, alt: bool = False, margins: int = 18, spacing: int = 10):
        super().__init__(parent)
        self.setObjectName("cardAlt" if alt else "card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(margins, margins, margins, margins)
        self.body.setSpacing(spacing)
        self.header_layout: QHBoxLayout | None = None
        self.title_label: QLabel | None = None
        self.subtitle_label: QLabel | None = None

    def with_header(self, title: str, subtitle: str = "") -> "Card":
        row = QHBoxLayout()
        row.setSpacing(10)
        column = QVBoxLayout()
        column.setSpacing(2)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("cardTitle")
        column.addWidget(self.title_label)
        if subtitle:
            self.subtitle_label = QLabel(subtitle)
            self.subtitle_label.setObjectName("cardSubtitle")
            self.subtitle_label.setWordWrap(True)
            column.addWidget(self.subtitle_label)
        row.addLayout(column, 1)
        self.header_layout = row
        self.body.addLayout(row)
        return self

    def add_header_widget(self, widget: QWidget) -> None:
        if self.header_layout is None:
            self.with_header("")
        assert self.header_layout is not None
        self.header_layout.addWidget(widget)

    def add(self, widget: QWidget, stretch: int = 0) -> None:
        self.body.addWidget(widget, stretch)

    def add_layout(self, layout) -> None:
        self.body.addLayout(layout)


class PageHeader(QWidget):
    def __init__(self, title: str, subtitle: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        column = QVBoxLayout()
        column.setSpacing(3)
        self.title = QLabel(title)
        self.title.setObjectName("pageTitle")
        self.subtitle = QLabel(subtitle)
        self.subtitle.setObjectName("pageSubtitle")
        self.subtitle.setWordWrap(True)
        column.addWidget(self.title)
        column.addWidget(self.subtitle)
        row.addLayout(column, 1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        row.addLayout(self.actions)

    def add_action(self, widget: QWidget) -> None:
        self.actions.addWidget(widget)

    def set_subtitle(self, text: str) -> None:
        self.subtitle.setText(text)


class StatCard(QFrame):
    clicked = Signal()

    def __init__(self, label: str, value: str = "—", sub: str = "", icon_name: str = "package", tone: str = "accent"):
        super().__init__()
        self.setObjectName("statCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(104)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.label = QLabel(label.upper())
        self.label.setObjectName("statLabel")
        self.icon = QLabel()
        self.icon.setPixmap(icon(icon_name, TONE_COLORS.get(tone, TONE_COLORS["accent"])[1], 18).pixmap(18, 18))
        top.addWidget(self.label)
        top.addStretch(1)
        top.addWidget(self.icon)
        layout.addLayout(top)
        self.value = QLabel(value)
        self.value.setObjectName("statValue")
        layout.addWidget(self.value)
        self.sub = QLabel(sub)
        self.sub.setObjectName("statSub")
        layout.addWidget(self.sub)

    def set(self, value: str, sub: str | None = None) -> None:
        self.value.setText(value)
        if sub is not None:
            self.sub.setText(sub)

    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class Chip(QLabel):
    def __init__(self, text: str = "", tone: str = "neutral", parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.set_tone(tone)

    def set_tone(self, tone: str) -> None:
        bg, fg, border = TONE_COLORS.get(tone, TONE_COLORS["neutral"])
        self.setStyleSheet(
            f"QLabel {{ background-color: {bg}; color: {fg}; border: 1px solid {border};"
            f" border-radius: 8px; padding: 2px 8px; font-size: 8.6pt; font-weight: 650; }}"
        )

    def set_tone_for_confidence(self, confidence: str) -> None:
        mapping = {
            "exact": "success",
            "native": "success",
            "alias": "success",
            "verified": "success",
            "same-name": "warning",
            "fuzzy": "warning",
            "unknown": "danger",
            "skipped": "neutral",
        }
        self.set_tone(mapping.get(confidence, "neutral"))


class Badge(QLabel):
    def __init__(self, text: str, tone: str = "neutral", parent: QWidget | None = None):
        super().__init__(text, parent)
        bg, fg, border = TONE_COLORS.get(tone, TONE_COLORS["neutral"])
        self.setStyleSheet(
            f"QLabel {{ background-color: {bg}; color: {fg}; border: 1px solid {border};"
            f" border-radius: 6px; padding: 1px 7px; font-size: 8.4pt; font-weight: 600; }}"
        )


class Banner(QFrame):
    def __init__(self, text: str, title: str = "", tone: str = "warning", icon_name: str = "alert", parent: QWidget | None = None):
        super().__init__(parent)
        names = {"warning": "warningBanner", "info": "infoBanner", "danger": "dangerBanner", "success": "infoBanner"}
        self.setObjectName(names.get(tone, "infoBanner"))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 11, 14, 11)
        layout.setSpacing(10)
        icon_label = QLabel()
        color = {"warning": COLORS["amber"], "danger": COLORS["red"], "success": COLORS["green"]}.get(tone, COLORS["cyan"])
        icon_label.setPixmap(icon(icon_name, color, 20).pixmap(20, 20))
        icon_label.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.addWidget(icon_label)
        column = QVBoxLayout()
        column.setSpacing(3)
        if title:
            title_label = QLabel(title)
            title_label.setStyleSheet("font-weight: 700;")
            column.addWidget(title_label)
        self.label = QLabel(text)
        self.label.setWordWrap(True)
        self.label.setStyleSheet(f"color: {COLORS['text_dim']};")
        column.addWidget(self.label)
        layout.addLayout(column, 1)
        self.action_layout = QHBoxLayout()
        self.action_layout.setSpacing(6)
        layout.addLayout(self.action_layout)

    def add_action(self, widget: QWidget) -> None:
        self.action_layout.addWidget(widget)


class EmptyState(QWidget):
    def __init__(self, title: str, text: str, icon_name: str = "sparkle", action: QWidget | None = None):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 40, 24, 40)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label = QLabel()
        icon_label.setPixmap(icon(icon_name, COLORS["muted"], 40).pixmap(40, 40))
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(icon_label)
        title_label = QLabel(title)
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title_label.setStyleSheet("font-size: 13pt; font-weight: 650;")
        layout.addWidget(title_label)
        text_label = QLabel(text)
        text_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text_label.setWordWrap(True)
        text_label.setStyleSheet(f"color: {COLORS['muted']};")
        layout.addWidget(text_label)
        if action:
            layout.addWidget(action, 0, Qt.AlignmentFlag.AlignCenter)


class SearchBox(QLineEdit):
    def __init__(self, placeholder: str = "Search…", parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("search")
        self.setPlaceholderText(placeholder)
        self.setClearButtonEnabled(True)
        self.addAction(icon("search", COLORS["muted"], 16), QLineEdit.ActionPosition.LeadingPosition)
        self.setMinimumWidth(240)


class KeyValueGrid(QWidget):
    def __init__(self, columns: int = 2, parent: QWidget | None = None):
        super().__init__(parent)
        from PySide6.QtWidgets import QGridLayout

        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(24)
        self.grid.setVerticalSpacing(8)
        self.columns = columns
        self._row = 0
        self._col = 0

    def add(self, label: str, value: str, *, mono: bool = False) -> None:
        box = QVBoxLayout()
        box.setSpacing(1)
        label_widget = QLabel(label.upper())
        label_widget.setStyleSheet(
            f"color: {COLORS['muted']}; font-size: 7.8pt; font-weight: 700; letter-spacing: 0.7px;"
        )
        value_widget = QLabel(value or "—")
        value_widget.setWordWrap(True)
        value_widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        if mono:
            value_widget.setStyleSheet(f"font-family: {MONO_STACK}; font-size: 9pt;")
        box.addWidget(label_widget)
        box.addWidget(value_widget)
        self.grid.addLayout(box, self._row, self._col)
        self._col += 1
        if self._col >= self.columns:
            self._col = 0
            self._row += 1


# --------------------------------------------------------------------------- #
# Table
# --------------------------------------------------------------------------- #
@dataclass
class Cell:
    text: Any = ""
    color: str | None = None
    background: str | None = None
    icon_name: str | None = None
    icon_color: str = COLORS["text_dim"]
    checkable: bool = False
    checked: bool = False
    tooltip: str = ""
    mono: bool = False
    sort_value: Any = None
    bold: bool = False
    align_right: bool = False
    data: dict[str, Any] = field(default_factory=dict)


class _NumberSortProxy(QSortFilterProxyModel):
    def lessThan(self, left, right):  # noqa: N802
        lv = left.data(Qt.ItemDataRole.UserRole)
        rv = right.data(Qt.ItemDataRole.UserRole)
        if lv is None or rv is None:
            return super().lessThan(left, right)
        try:
            return float(lv) < float(rv)
        except (TypeError, ValueError):
            return str(lv).lower() < str(rv).lower()


class Table(QTableView):
    row_clicked = Signal(int)
    check_changed = Signal(int, bool)
    double_clicked = Signal(int)

    def __init__(
        self,
        headers: Sequence[str],
        *,
        check_column: int | None = None,
        stretch_column: int | None = None,
        sortable: bool = True,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.headers = list(headers)
        self.check_column = check_column
        self.model = QStandardItemModel(0, len(headers), self)
        self.model.setHorizontalHeaderLabels(self.headers)
        self.proxy = _NumberSortProxy(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(Qt.ItemDataRole.UserRole)
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.proxy.setFilterKeyColumn(-1)
        self.setModel(self.proxy)
        self.setSortingEnabled(sortable)
        self.setAlternatingRowColors(True)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(34)
        self.horizontalHeader().setHighlightSections(False)
        self.horizontalHeader().setSortIndicatorShown(False)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        if stretch_column is not None and 0 <= stretch_column < len(headers):
            self.horizontalHeader().setSectionResizeMode(stretch_column, self.horizontalHeader().ResizeMode.Stretch)
        if check_column is not None:
            self.setColumnWidth(check_column, 38)
        self._updating = False
        self._row_data: list[dict[str, Any]] = []
        self.clicked.connect(self._on_clicked)
        self.doubleClicked.connect(self._on_double_clicked)
        self.model.itemChanged.connect(self._on_item_changed)

    # ------------------------------------------------------------------ #
    def set_rows(self, rows: Iterable[Sequence[Any]], row_data: Iterable[dict[str, Any]] | None = None) -> None:
        self._updating = True
        self.model.removeRows(0, self.model.rowCount())
        data_list = list(row_data) if row_data is not None else []
        for row_index, row in enumerate(rows):
            items: list[QStandardItem] = []
            for col_index, value in enumerate(row):
                cell = value if isinstance(value, Cell) else Cell(text=value)
                item = QStandardItem()
                text = "" if cell.text is None else str(cell.text)
                item.setText(text)
                item.setData(cell.sort_value if cell.sort_value is not None else cell.text, Qt.ItemDataRole.UserRole)
                if cell.color:
                    item.setForeground(QBrush(QColor(cell.color)))
                if cell.background:
                    item.setBackground(QBrush(QColor(cell.background)))
                if cell.icon_name:
                    item.setIcon(icon(cell.icon_name, cell.icon_color, 17))
                if cell.checkable:
                    item.setFlags(
                        Qt.ItemFlag.ItemIsEnabled
                        | Qt.ItemFlag.ItemIsSelectable
                        | Qt.ItemFlag.ItemIsUserCheckable
                    )
                    item.setCheckState(Qt.CheckState.Checked if cell.checked else Qt.CheckState.Unchecked)
                if cell.tooltip:
                    item.setToolTip(cell.tooltip)
                if cell.mono:
                    font = QFont()
                    font.setFamilies(["JetBrains Mono", "DejaVu Sans Mono", "monospace"])
                    font.setPointSizeF(9.2)
                    item.setFont(font)
                if cell.bold:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                if cell.align_right:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                items.append(item)
            if row_data is not None and row_index < len(data_list):
                payload = data_list[row_index]
                items[0].setData(payload, Qt.ItemDataRole.UserRole + 1)
                self._row_data.append(payload)
            else:
                self._row_data.append({})
            self.model.appendRow(items)
        self._updating = False

    def set_filter(self, text: str) -> None:
        self.proxy.setFilterFixedString(text)

    def set_column_widths(self, widths: dict[int, int]) -> None:
        for column, width in widths.items():
            self.setColumnWidth(column, width)

    def row_data(self, source_row: int) -> dict[str, Any]:
        if 0 <= source_row < len(self._row_data):
            return self._row_data[source_row]
        return {}

    def selected_data(self) -> dict[str, Any] | None:
        indexes = self.selectionModel().selectedRows()
        if not indexes:
            return None
        source = self.proxy.mapToSource(indexes[0])
        return self.row_data(source.row())

    def selected_source_row(self) -> int | None:
        indexes = self.selectionModel().selectedRows()
        if not indexes:
            return None
        return self.proxy.mapToSource(indexes[0]).row()

    def set_all_checked(self, checked: bool) -> None:
        if self.check_column is None:
            return
        self._updating = True
        for row in range(self.model.rowCount()):
            item = self.model.item(row, self.check_column)
            if item is not None and item.isCheckable():
                item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self._updating = False
        for row in range(self.model.rowCount()):
            self.check_changed.emit(row, checked)

    def set_checked_rows(self, rows: Iterable[int], checked: bool = True) -> None:
        if self.check_column is None:
            return
        self._updating = True
        for row in rows:
            item = self.model.item(row, self.check_column)
            if item is not None:
                item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self._updating = False

    def _on_clicked(self, index) -> None:
        source = self.proxy.mapToSource(index)
        self.row_clicked.emit(source.row())

    def _on_double_clicked(self, index) -> None:
        source = self.proxy.mapToSource(index)
        self.double_clicked.emit(source.row())

    def _on_item_changed(self, item: QStandardItem) -> None:
        if self._updating or self.check_column is None:
            return
        if item.column() != self.check_column:
            return
        self.check_changed.emit(item.row(), item.checkState() == Qt.CheckState.Checked)


class CheckableTable(Table):
    """Convenience table with a checkbox as the first column."""

    def __init__(self, headers: Sequence[str], *, stretch_column: int = 1, parent: QWidget | None = None):
        super().__init__(["", *headers], check_column=0, stretch_column=stretch_column, parent=parent)
