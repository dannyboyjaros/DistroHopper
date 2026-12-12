"""Detailed system detection page."""

from __future__ import annotations

import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...core.system_info import summary_rows
from ...util import human_size
from ..icons import icon
from ..theme import COLORS
from ..widgets import Card, Chip, Table, discard
from .base import BasePage


class SystemPage(BasePage):
    page_name = "system"

    def __init__(self, ctx, main_window):
        super().__init__(
            ctx,
            main_window,
            "System scan",
            "Everything DistroHopper can detect about this distribution, desktop and machine.",
        )
        self._build()
        ctx.systemUpdated.connect(self._update)

    def _build(self) -> None:
        self.header.add_action(self._button("Raw report", "download", self._show_raw, ghost=True))
        self.header.add_action(self._button("Rescan", "refresh", lambda: self.ctx.refresh_system(self.main.runner)))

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

        self.summary_card = Card()
        self.summary_layout = QHBoxLayout()
        self.summary_layout.setSpacing(8)
        self.summary_card.add_layout(self.summary_layout)
        layout.addWidget(self.summary_card)

        details_card = Card()
        details_card.with_header("Detected configuration")
        self.details_subtitle = QLabel("")
        self.details_subtitle.setObjectName("cardSubtitle")
        details_card.add(self.details_subtitle)
        self.table = Table(["Section", "Setting", "Value"], stretch_column=2, sortable=True)
        self.table.setMinimumHeight(430)
        self.table.set_column_widths({0: 120, 1: 220})
        details_card.add(self.table)
        layout.addWidget(details_card)

        managers_card = Card()
        managers_card.with_header("Package managers", "Native and cross-distro sources found on this machine")
        self.managers_layout = QVBoxLayout()
        self.managers_layout.setSpacing(6)
        managers_card.add_layout(self.managers_layout)
        layout.addWidget(managers_card)

        remotes_card = Card()
        remotes_card.with_header("Flatpak remotes")
        self.remotes_layout = QVBoxLayout()
        self.remotes_layout.setSpacing(6)
        remotes_card.add_layout(self.remotes_layout)
        self.remotes_card = remotes_card
        layout.addWidget(remotes_card)

        disk_card = Card()
        disk_card.with_header("Hardware & storage")
        self.hardware_layout = QVBoxLayout()
        self.hardware_layout.setSpacing(6)
        disk_card.add_layout(self.hardware_layout)
        layout.addWidget(disk_card)
        layout.addStretch(1)

    def _button(self, text: str, icon_name: str, callback, ghost: bool = False) -> QPushButton:
        button = QPushButton(text)
        button.setProperty("variant", "ghost" if ghost else "default")
        button.setIcon(icon(icon_name, COLORS["text_dim"], 16))
        button.clicked.connect(callback)
        return button

    # ------------------------------------------------------------------ #
    def activate(self) -> None:
        if self.ctx.system_info:
            self._update(self.ctx.system_info)
        elif self.ctx.bootstrap_error:
            self.main.rescan_all()

    def _update(self, info: dict) -> None:
        distro = info.get("distro", {})
        desktop = info.get("desktop", {})
        system = info.get("system", {})
        hardware = info.get("hardware", {})
        while self.summary_layout.count():
            item = self.summary_layout.takeAt(0)
            if item.widget():
                discard(item.widget())
        chips = [
            (distro.get("pretty_name") or "Unknown distribution", "accent"),
            (f"{desktop.get('desktop', 'Unknown desktop')} · {(desktop.get('session_type') or 'unknown').upper()}", "info"),
            (f"WM: {desktop.get('window_manager', '?')}", "neutral"),
            (f"Boot: {system.get('bootloader', '?')}", "neutral"),
            (f"Init: {system.get('init', '?')}", "neutral"),
        ]
        for text, tone in chips:
            self.summary_layout.addWidget(Chip(text, tone))
        self.summary_layout.addStretch(1)

        rows = summary_rows(info)
        self.table.set_rows([[section, label, value] for section, label, value in rows])
        self.details_subtitle.setText(
            f"Detected at {info.get('generated_at', '')} · {len(rows)} attributes"
        )

        while self.managers_layout.count():
            item = self.managers_layout.takeAt(0)
            if item.widget():
                discard(item.widget())
        for manager in info.get("package_managers", []):
            row = QWidget()
            row.setMinimumHeight(26)
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 2, 0, 2)
            row_layout.setSpacing(9)
            available = bool(manager.get("available"))
            dot = QLabel()
            dot.setPixmap(icon("check" if available else "alert", COLORS["green"] if available else COLORS["muted"], 17).pixmap(17, 17))
            row_layout.addWidget(dot)
            label = QLabel(manager.get("label", manager.get("id", "")))
            label.setMinimumWidth(110)
            row_layout.addWidget(label)
            if available:
                chip = Chip("available", "success")
            else:
                chip = Chip("not found", "neutral")
            row_layout.addWidget(chip)
            version = QLabel(manager.get("version", ""))
            version.setStyleSheet(f"color: {COLORS['muted']}; font-size: 9pt;")
            version.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            row_layout.addWidget(version, 1)
            self.managers_layout.addWidget(row)

        remotes = info.get("flatpak_remotes", [])
        self.remotes_card.setVisible(bool(remotes))
        while self.remotes_layout.count():
            item = self.remotes_layout.takeAt(0)
            if item.widget():
                discard(item.widget())
        for remote in remotes:
            row = QLabel(f"{remote.get('name', '')}   {remote.get('url', '')}")
            row.setStyleSheet(f"color: {COLORS['text_dim']}; font-family: monospace; font-size: 9pt;")
            self.remotes_layout.addWidget(row)

        while self.hardware_layout.count():
            item = self.hardware_layout.takeAt(0)
            if item.widget():
                discard(item.widget())
        disk = hardware.get("home_disk") or {}
        entries = [
            ("CPU", hardware.get("cpu", "Unknown")),
            ("Threads", str(hardware.get("cores", "?"))),
            ("Memory", human_size(hardware.get("memory_bytes", 0))),
            ("GPU", ", ".join(hardware.get("gpus", [])) or "Unknown"),
            (
                "Home filesystem",
                f"{human_size(disk.get('used', 0))} used of {human_size(disk.get('total', 0))} "
                f"({human_size(disk.get('free', 0))} free)" if disk else "Unknown",
            ),
        ]
        for label_text, value in entries:
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 2, 0, 2)
            label = QLabel(label_text)
            label.setMinimumWidth(120)
            label.setStyleSheet(f"color: {COLORS['muted']};")
            row_layout.addWidget(label)
            value_label = QLabel(value)
            value_label.setWordWrap(True)
            row_layout.addWidget(value_label, 1)
            self.hardware_layout.addWidget(row)

    # ------------------------------------------------------------------ #
    def _show_raw(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("System report (JSON)")
        dialog.resize(820, 680)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(18, 18, 18, 18)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setPlainText(json.dumps(self.ctx.system_info or {}, indent=2, ensure_ascii=False, default=str))
        layout.addWidget(text, 1)
        buttons = QHBoxLayout()
        copy = QPushButton("Copy JSON")
        copy.setProperty("variant", "primary")
        copy.setIcon(icon("copy", "#ffffff", 15))

        def copy_all() -> None:
            QApplication.clipboard().setText(text.toPlainText())
            copy.setText("Copied")

        copy.clicked.connect(copy_all)
        buttons.addWidget(copy)
        buttons.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(dialog.accept)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        dialog.exec()
