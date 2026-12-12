"""Base class for GUI pages."""

from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWidget

from ..widgets import PageHeader


class BasePage(QWidget):
    page_name = ""

    def __init__(self, ctx, main_window, title: str, subtitle: str = ""):
        super().__init__()
        self.ctx = ctx
        self.main = main_window
        self.setAutoFillBackground(True)
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(28, 22, 28, 18)
        self.outer.setSpacing(16)
        self.header = PageHeader(title, subtitle)
        self.outer.addWidget(self.header)
        self.content = QVBoxLayout()
        self.content.setSpacing(16)
        self.outer.addLayout(self.content, 1)

    def activate(self) -> None:
        """Called whenever the page becomes visible."""
