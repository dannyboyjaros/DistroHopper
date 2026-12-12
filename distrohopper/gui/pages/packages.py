"""Installed software inventory page."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
)

from ...core.packages import PackageScan
from ...util import host_access_description, host_bridge, sandbox_kind
from ..icons import icon
from ..theme import COLORS
from ..widgets import Banner, Card, SearchBox, StatCard, Table
from .base import BasePage


class PackagesPage(BasePage):
    page_name = "packages"

    def __init__(self, ctx, main_window):
        super().__init__(
            ctx,
            main_window,
            "Installed software",
            "A versioned inventory of native, Flatpak, Snap and language packages.",
        )
        self._scan: PackageScan | None = None
        self._build()
        ctx.packagesUpdated.connect(self._update)

    def _build(self) -> None:
        self.refresh_button = QPushButton("Rescan")
        self.refresh_button.setIcon(icon("refresh", COLORS["text_dim"], 16))
        self.refresh_button.clicked.connect(lambda: self.ctx.refresh_packages(self.main.runner))
        self.header.add_action(self.refresh_button)
        export = QPushButton("Export")
        export.setIcon(icon("download", COLORS["text_dim"], 16))
        export.clicked.connect(self._export)
        self.header.add_action(export)

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.stat_total = StatCard("Total packages", "—", "Waiting for scan", "package", "accent")
        self.stat_native = StatCard("Native", "—", "apt / pacman / dnf / emerge", "system", "cyan")
        self.stat_other = StatCard("Flatpak & Snap", "—", "Cross-distro apps", "package_download", "success")
        self.stat_language = StatCard("Language packages", "—", "pip / npm / cargo / gem", "terminal", "warning")
        for card in (self.stat_total, self.stat_native, self.stat_other, self.stat_language):
            stats.addWidget(card, 1)
        self.content.addLayout(stats)

        self.sandbox_banner = Banner(
            "DistroHopper is running inside a Flatpak sandbox and cannot reach the host's package databases. "
            "Package counts will only include the sandbox. Start DistroHopper outside the Flatpak or grant it "
            "the org.freedesktop.Flatpak host-spawn permission.",
            "Host package databases are not visible",
            "warning",
        )
        self.sandbox_banner.setVisible(bool(sandbox_kind()) and not host_bridge())
        self.content.addWidget(self.sandbox_banner)

        card = Card()
        toolbar = QHBoxLayout()
        toolbar.setSpacing(9)
        self.search = SearchBox("Filter packages, versions or descriptions…")
        self.search.textChanged.connect(lambda text: self.table.set_filter(text))
        toolbar.addWidget(self.search, 2)
        self.manager_combo = QComboBox()
        self.manager_combo.setMinimumWidth(140)
        self.manager_combo.addItem("All managers", "")
        self.manager_combo.currentIndexChanged.connect(lambda _: self._apply_filters())
        toolbar.addWidget(self.manager_combo)
        self.source_combo = QComboBox()
        self.source_combo.setMinimumWidth(130)
        for label, value in (("All sources", ""), ("Native", "native"), ("Flatpak", "flatpak"), ("Snap", "snap"), ("Language", "language")):
            self.source_combo.addItem(label, value)
        self.source_combo.currentIndexChanged.connect(lambda _: self._apply_filters())
        toolbar.addWidget(self.source_combo)
        self.explicit_only = QCheckBox("Manual installs only")
        self.explicit_only.stateChanged.connect(lambda _: self._apply_filters())
        toolbar.addWidget(self.explicit_only)
        self.language_toggle = QCheckBox("Include language")
        self.language_toggle.setChecked(bool(self.ctx.settings.get("include_language", True)))
        self.language_toggle.stateChanged.connect(self._toggle_language)
        toolbar.addWidget(self.language_toggle)
        toolbar.addStretch(1)
        self.count_label = QLabel("—")
        self.count_label.setStyleSheet(f"color: {COLORS['muted']};")
        toolbar.addWidget(self.count_label)
        card.add_layout(toolbar)

        self.table = Table(
            ["Package", "Version", "Manager", "Source", "Explicit", "Description"],
            stretch_column=5,
        )
        self.table.setMinimumHeight(420)
        self.table.set_column_widths({0: 190, 1: 140, 2: 95, 3: 90, 4: 75})
        card.add(self.table)
        self.legend = QLabel(
            "Tip: package versions are captured in every checkpoint. The Migration page maps this list "
            "onto a different distribution's package manager."
        )
        self.source_label = QLabel("")
        self.source_label.setStyleSheet(f"color: {COLORS['muted']}; font-size: 9pt;")
        card.add(self.source_label)
        self.legend.setWordWrap(True)
        self.legend.setStyleSheet(f"color: {COLORS['muted']}; font-size: 9pt;")
        card.add(self.legend)
        self.content.addWidget(card, 1)

    # ------------------------------------------------------------------ #
    def activate(self) -> None:
        if self._scan is None:
            self._update(self.ctx.package_scan)
        if self.ctx.package_scan is None:
            self.ctx.refresh_packages(self.main.runner)

    def _toggle_language(self, _state: int) -> None:
        include = self.language_toggle.isChecked()
        self.ctx.settings["include_language"] = include
        self.ctx.refresh_packages(self.main.runner, include_language=include)

    def _update(self, scan: PackageScan | None) -> None:
        self._scan = scan
        if not scan:
            return
        native = sum(1 for p in scan.packages if p.source == "native")
        flat_snap = sum(1 for p in scan.packages if p.source in ("flatpak", "snap"))
        language = sum(1 for p in scan.packages if p.source == "language")
        self.stat_total.set(f"{len(scan.packages):,}", f"{len(scan.managers)} package sources detected")
        self.stat_native.set(f"{native:,}", f"{self._top_managers(scan)}")
        self.stat_other.set(f"{flat_snap:,}", "Apps preserved by ID")
        self.stat_language.set(f"{language:,}", "Exported as requirements files")
        self.source_label.setText(
            f"Inventory source: {host_access_description()}  ·  "
            f"{len(scan.packages):,} packages across {len(scan.managers)} package sources"
        )
        self.sandbox_banner.setVisible(bool(sandbox_kind()) and not host_bridge())
        managers = sorted({p.manager for p in scan.packages})
        current = self.manager_combo.currentData()
        self.manager_combo.blockSignals(True)
        self.manager_combo.clear()
        self.manager_combo.addItem("All managers", "")
        for manager in managers:
            count = sum(1 for p in scan.packages if p.manager == manager)
            self.manager_combo.addItem(f"{manager} ({count})", manager)
        index = self.manager_combo.findData(current)
        self.manager_combo.setCurrentIndex(max(0, index))
        self.manager_combo.blockSignals(False)
        self._apply_filters()

    def _top_managers(self, scan: PackageScan) -> str:
        counts: dict[str, int] = {}
        for package in scan.packages:
            if package.source == "native":
                counts[package.manager] = counts.get(package.manager, 0) + 1
        return " · ".join(f"{manager} {count}" for manager, count in sorted(counts.items(), key=lambda item: -item[1])[:3]) or "—"

    def _apply_filters(self) -> None:
        if not self._scan:
            return
        manager = self.manager_combo.currentData() or ""
        source = self.source_combo.currentData() or ""
        explicit_only = self.explicit_only.isChecked()
        packages = []
        for package in self._scan.packages:
            if manager and package.manager != manager:
                continue
            if source and package.source != source:
                continue
            if explicit_only and not package.explicit:
                continue
            packages.append(package)
        rows = []
        data = []
        for package in packages:
            rows.append(
                [
                    package.name,
                    package.version,
                    package.manager,
                    package.source,
                    "yes" if package.explicit else "",
                    package.description,
                ]
            )
            data.append(
                {
                    "name": package.name,
                    "version": package.version,
                    "manager": package.manager,
                    "source": package.source,
                    "explicit": package.explicit,
                    "description": package.description,
                    "origin": package.origin,
                }
            )
        self.table.set_rows(rows, data)
        self.count_label.setText(f"{len(packages):,} of {len(self._scan.packages):,} packages")

    # ------------------------------------------------------------------ #
    def _export(self) -> None:
        if not self._scan:
            return
        filename, selected = QFileDialog.getSaveFileName(
            self,
            "Export package inventory",
            str(Path.home() / "distrohopper-packages.json"),
            "JSON (*.json);;CSV (*.csv)",
        )
        if not filename:
            return
        path = Path(filename)
        if selected.startswith("CSV") or path.suffix.lower() == ".csv":
            if not path.suffix:
                path = path.with_suffix(".csv")
            with open(path, "w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(["name", "version", "manager", "source", "explicit", "description"])
                for package in self._scan.packages:
                    writer.writerow(
                        [package.name, package.version, package.manager, package.source, int(package.explicit), package.description]
                    )
        else:
            if not path.suffix:
                path = path.with_suffix(".json")
            path.write_text(json.dumps(self._scan.as_payload(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        self.main.show_toast(f"Package inventory exported to {path.name}")
