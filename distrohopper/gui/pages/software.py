"""Software-centric view of configuration: what installed apps have settings."""

from __future__ import annotations

import html

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ...core.configs import ConfigScan, discover_appimages, load_catalog
from ...core.pkgmap import load_package_map
from ...util import human_size
from ..icons import icon
from ..theme import COLORS
from ..widgets import Card, Cell, SearchBox, StatCard, Table
from .base import BasePage


class SoftwareConfigsPage(BasePage):
    page_name = "software"

    def __init__(self, ctx, main_window):
        super().__init__(
            ctx,
            main_window,
            "Software configs",
            "Configuration grouped by the software it belongs to — see what is installed and what is captured.",
        )
        self._scans: dict[str, ConfigScan] = {}
        self._rows: list[dict] = []
        self._selected_id: str | None = None
        self._detail_entry_id: str | None = None
        self._build()
        ctx.configsUpdated.connect(lambda _scans: self._refresh())
        ctx.packagesUpdated.connect(lambda _scan: self._refresh())

    def _build(self) -> None:
        self.header.add_action(self._button("Create checkpoint", "plus", self.main.create_checkpoint, primary=True))
        self.header.add_action(self._button("Rescan configs", "refresh", lambda: self.ctx.refresh_configs(self.main.runner), ghost=True))

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.stat_apps = StatCard("Matched apps", "—", "Configs linked to packages", "package", "accent")
        self.stat_files = StatCard("Selected config files", "—", "Groups enabled for backup", "configs", "cyan")
        self.stat_size = StatCard("Selected config data", "—", "Logical file size", "archive", "success")
        self.stat_sensitive = StatCard("Sensitive groups", "—", "Credentials, keys, sessions", "shield", "warning")
        for card in (self.stat_apps, self.stat_files, self.stat_size, self.stat_sensitive):
            stats.addWidget(card, 1)
        self.content.addLayout(stats)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(9)
        self.search = SearchBox("Filter software, packages or config groups…")
        self.search.textChanged.connect(lambda text: self.table.set_filter(text))
        toolbar.addWidget(self.search, 1)
        self.only_present = QCheckBox("Only groups present")
        self.only_present.setChecked(True)
        self.only_present.stateChanged.connect(lambda _: self._refresh())
        toolbar.addWidget(self.only_present)
        self.only_selected = QCheckBox("Only selected for backup")
        self.only_selected.stateChanged.connect(lambda _: self._refresh())
        toolbar.addWidget(self.only_selected)
        self.count_label = QLabel("—")
        self.count_label.setStyleSheet(f"color: {COLORS['muted']};")
        toolbar.addWidget(self.count_label)
        self.content.addLayout(toolbar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        table_card = Card(margins=12)
        self.table = Table(
            ["Software config", "Category", "Installed as", "Files", "Size", "Sensitive", "Backup"],
            stretch_column=0,
        )
        self.table.set_column_widths({1: 110, 2: 135, 3: 52, 4: 68, 5: 84, 6: 74})
        self.table.setMinimumHeight(420)
        self.table.row_clicked.connect(self._on_row)
        self.table.double_clicked.connect(lambda _row: self._open_catalog())
        table_card.add(self.table)
        splitter.addWidget(table_card)

        detail_card = Card(margins=10)
        detail_card.setMaximumWidth(390)
        detail_inner = QWidget()
        detail_layout = QVBoxLayout(detail_inner)
        detail_layout.setContentsMargins(6, 6, 6, 6)
        detail_layout.setSpacing(8)
        self.detail = QTextBrowser()
        self.detail.setOpenExternalLinks(False)
        self.detail.setStyleSheet(
            f"QTextBrowser {{ background-color: {COLORS['bg_alt']}; border: none; }}"
        )
        detail_layout.addWidget(self.detail, 1)
        buttons = QHBoxLayout()
        buttons.setSpacing(7)
        self.toggle_backup_button = QPushButton("Enable")
        self.toggle_backup_button.setProperty("variant", "ghost")
        self.toggle_backup_button.setIcon(icon("check", COLORS["text_dim"], 15))
        self.toggle_backup_button.clicked.connect(self._toggle_selected)
        self.toggle_backup_button.setEnabled(False)
        buttons.addWidget(self.toggle_backup_button)
        self.open_catalog_button = QPushButton("Catalog")
        self.open_catalog_button.setProperty("variant", "ghost")
        self.open_catalog_button.setIcon(icon("configs", COLORS["text_dim"], 15))
        self.open_catalog_button.clicked.connect(self._open_catalog)
        self.open_catalog_button.setEnabled(False)
        buttons.addWidget(self.open_catalog_button)
        self.checkpoint_button = QPushButton("Backup…")
        self.checkpoint_button.setIcon(icon("backup", COLORS["text_dim"], 15))
        self.checkpoint_button.clicked.connect(self.main.create_checkpoint)
        buttons.addWidget(self.checkpoint_button)
        buttons.addStretch(1)
        detail_layout.addLayout(buttons)
        detail_card.add(detail_inner)
        splitter.addWidget(detail_card)
        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([920, 280])
        self.content.addWidget(splitter, 1)

        self._show_placeholder()

    def _button(self, text: str, icon_name: str, callback, *, primary: bool = False, ghost: bool = False) -> QPushButton:
        button = QPushButton(text)
        if primary:
            button.setProperty("variant", "primary")
            color = "#ffffff"
        else:
            button.setProperty("variant", "ghost" if ghost else "default")
            color = COLORS["text_dim"]
        button.setIcon(icon(icon_name, color, 16))
        button.clicked.connect(callback)
        return button

    # ------------------------------------------------------------------ #
    def activate(self) -> None:
        self._refresh()
        if not self.ctx.config_scans:
            self.ctx.refresh_configs(self.main.runner)

    def _refresh(self) -> None:
        self._scans = {scan.id: scan for scan in self.ctx.config_scans}
        self._rebuild()

    def _rebuild(self) -> None:
        only_present = self.only_present.isChecked()
        only_selected = self.only_selected.isChecked()
        packages = self.ctx.package_scan.packages if self.ctx.package_scan else []
        pmap = load_package_map()
        package_index = self._build_package_index(packages, pmap)
        flatpak_packages = {
            package.name: package
            for package in packages
            if package.source == "flatpak"
        }
        native_packages = {
            package.name.lower(): package
            for package in packages
            if package.source == "native"
        }
        rendered_flatpaks: set[str] = set()
        rendered_appimages: set[str] = set()
        rows = []
        data = []
        for entry in load_catalog().entries:
            scan = self._scans.get(entry.id)
            present = bool(scan and scan.present)
            selected = entry.id in self.ctx.config_selection
            if only_present and not present:
                continue
            if only_selected and not selected:
                continue
            installed = self._installed_for(entry, package_index)
            installed_text = " · ".join(installed[:3])
            if len(installed) > 3:
                installed_text += f"  +{len(installed) - 3}"
            if not installed:
                if entry.id.startswith("appimage:"):
                    installed_text = "portable AppImage"
                else:
                    installed_text = "general / shell" if not entry.packages else "not installed"
            display_name = entry.name
            if entry.id.startswith("flatpak:"):
                app_id = entry.id.split(":", 1)[1]
                flatpak = flatpak_packages.get(app_id)
                if flatpak and flatpak.description:
                    display_name = f"{flatpak.description} (Flatpak)"
                else:
                    display_name = f"{app_id} (Flatpak)"
                rendered_flatpaks.add(app_id)
            elif entry.id.startswith("appimage:"):
                rendered_appimages.add(entry.id.split(":", 1)[1])
            elif entry.id.startswith("userconfig:"):
                app_name = (entry.packages[0] if entry.packages else entry.name).lower()
                package = native_packages.get(app_name)
                if package and package.description:
                    display_name = f"{package.description} (user config)"
            for package in packages:
                if package.source != "flatpak":
                    continue
                canonical = pmap.canonical_for(package.name, package.manager)
                if package.name in entry.packages or canonical in entry.packages:
                    rendered_flatpaks.add(package.name)
            rows.append(
                [
                    Cell(text=display_name, tooltip=entry.notes or entry.id),
                    entry.category,
                    Cell(text=installed_text, tooltip="\n".join(installed)),
                    f"{scan.total_files:,}" if scan and scan.present else "—",
                    human_size(scan.total_bytes) if scan and scan.present else "—",
                    Cell(text="sensitive" if entry.sensitive else ""),
                    Cell(text="yes" if selected else "—", color=COLORS["green"] if selected else COLORS["muted"]),
                ]
            )
            data.append(
                {
                    "id": entry.id,
                    "display_name": display_name,
                    "present": present,
                    "selected": selected,
                    "installed": installed,
                }
            )

        # Installed Flatpaks without a config data directory still deserve a
        # row in the software view.
        if not only_selected:
            for app_id, package in sorted(flatpak_packages.items(), key=lambda item: item[0].lower()):
                if app_id in rendered_flatpaks:
                    continue
                label = package.description or app_id
                rows.append(
                    [
                        Cell(text=f"{label} (Flatpak)", tooltip=app_id),
                        "Flatpak apps",
                        Cell(
                            text=f"{app_id} {package.version} (flatpak)",
                            tooltip=f"{app_id} {package.version}",
                        ),
                        "—",
                        "—",
                        "",
                        "—",
                    ]
                )
                data.append(
                    {
                        "id": None,
                        "kind": "flatpak",
                        "app_id": app_id,
                        "display_name": f"{label} (Flatpak)",
                        "present": False,
                        "selected": False,
                        "installed": [f"{app_id} {package.version} (flatpak)"],
                    }
                )

        # Every AppImage gets a row, even before it has created config files.
        if not only_selected:
            for appimage in discover_appimages():
                if appimage["slug"] in rendered_appimages:
                    continue
                rows.append(
                    [
                        Cell(text=f"{appimage['name']} (AppImage)", tooltip=appimage["path"]),
                        "AppImage apps",
                        Cell(text=appimage["path"], tooltip=appimage["path"]),
                        "—",
                        "—",
                        "",
                        "—",
                    ]
                )
                data.append(
                    {
                        "id": None,
                        "kind": "appimage",
                        "path": appimage["path"],
                        "config_paths": appimage["config_paths"],
                        "display_name": f"{appimage['name']} (AppImage)",
                        "present": False,
                        "selected": False,
                        "installed": [appimage["path"]],
                    }
                )

        self.table.set_rows(rows, data)
        self._rows = data
        present_scans = [scan for scan in self._scans.values() if scan.present]
        selected_scans = [scan for scan in present_scans if scan.id in self.ctx.config_selection]
        files = sum(scan.total_files for scan in selected_scans)
        size = sum(scan.total_bytes for scan in selected_scans)
        matched_apps = sum(1 for item in data if item["id"] and item["installed"])
        self.stat_apps.set(str(matched_apps), f"{len(present_scans)} config groups present")
        self.stat_files.set(f"{files:,}", f"{len(selected_scans)} groups enabled for backup")
        self.stat_size.set(human_size(size), "Across selected groups")
        self.stat_sensitive.set(
            str(sum(1 for scan in selected_scans if scan.entry.sensitive)),
            "Selected sensitive groups",
        )
        self.count_label.setText(
            f"{len(data):,} software rows · {len(present_scans)} groups present · "
            f"{len(selected_scans)} selected"
        )
        if self._selected_id:
            index = next(
                (index for index, item in enumerate(self._rows) if item["id"] == self._selected_id),
                None,
            )
            if index is not None:
                self.table.selectRow(index)
                self._show_details(index)
                return
        self._show_placeholder()

    def _build_package_index(self, packages, pmap) -> dict[str, list[str]]:
        """Index installed packages once instead of rescanning for every group."""
        index: dict[str, list[str]] = {}
        for package in packages:
            display = f"{package.name} {package.version} ({package.manager})"
            canonical = pmap.canonical_for(package.name, package.manager)
            keys = {package.name, package.name.lower()}
            if canonical:
                keys.add(canonical)
                keys.add(canonical.lower())
            for key in keys:
                bucket = index.setdefault(key, [])
                if display not in bucket:
                    bucket.append(display)
        return index

    def _installed_for(self, entry, package_index: dict[str, list[str]]) -> list[str]:
        if not entry.packages:
            return []
        found: list[str] = []
        seen: set[str] = set()
        for wanted in entry.packages:
            for display in package_index.get(wanted, []):
                if display not in seen:
                    seen.add(display)
                    found.append(display)
            for display in package_index.get(wanted.lower(), []):
                if display not in seen:
                    seen.add(display)
                    found.append(display)
        return found

    # ------------------------------------------------------------------ #
    def _on_row(self, row: int) -> None:
        item = self.table.row_data(row)
        if not item:
            return
        self._selected_id = item.get("id")
        self._show_details(row)

    def _show_details(self, row: int) -> None:
        item = self.table.row_data(row)
        if not item:
            self._show_placeholder()
            return
        if item.get("kind") == "flatpak":
            self._detail_entry_id = None
            self.toggle_backup_button.setEnabled(False)
            self.open_catalog_button.setEnabled(False)
            app_id = item.get("app_id", "")
            data_dir = f"~/.var/app/{app_id}"
            self.detail.setHtml(
                f"""
                <html><body style="color:{COLORS['text']}; font-family:'Noto Sans'; font-size:10pt;">
                <h2>{html.escape(item.get('display_name', app_id))}</h2>
                <p style="color:{COLORS['muted']};">Flatpak application · installed package</p>
                <h3 style="color:{COLORS['muted']};">Application ID</h3>
                <p><code>{html.escape(app_id)}</code></p>
                <h3 style="color:{COLORS['muted']};">Data / config directory</h3>
                <p><code>{html.escape(data_dir)}</code></p>
                <p>No application data directory was detected for this Flatpak. Launch the app once so it creates
                its settings, then rescan configs. Flatpak apps are always reinstalled by application ID during
                migration.</p>
                </body></html>
                """
            )
            return
        if item.get("kind") == "appimage":
            self._detail_entry_id = None
            self.toggle_backup_button.setEnabled(False)
            self.open_catalog_button.setEnabled(False)
            path = item.get("path", "")
            candidates = item.get("config_paths") or []
            candidate_html = "".join(
                f"<li><code>{html.escape(candidate)}</code></li>" for candidate in candidates
            ) or "<li><i>No config directory was detected.</i></li>"
            self.detail.setHtml(
                f"""
                <html><body style="color:{COLORS['text']}; font-family:'Noto Sans'; font-size:10pt;">
                <h2>{html.escape(item.get('display_name', 'AppImage'))}</h2>
                <p style="color:{COLORS['muted']};">Portable AppImage · binary is not backed up</p>
                <h3 style="color:{COLORS['muted']};">AppImage file</h3>
                <p><code>{html.escape(path)}</code></p>
                <h3 style="color:{COLORS['muted']};">Configuration directories</h3>
                <ul>{candidate_html}</ul>
                <p>If this AppImage stores settings somewhere else, add that folder as a custom Home data path.
                Only configuration is captured; the AppImage binary itself is not backed up.</p>
                </body></html>
                """
            )
            return
        entry = load_catalog().get(item["id"])
        if not entry:
            self._show_placeholder()
            return
        scan = self._scans.get(entry.id)
        self._detail_entry_id = entry.id
        self.open_catalog_button.setEnabled(True)
        self.toggle_backup_button.setEnabled(True)
        self.toggle_backup_button.setText(
            "Disable" if item.get("selected") else "Enable"
        )
        status = "present" if item["present"] else "not found"
        backup_status = (
            '<span style="color:#45d6a4;">selected for backup</span>'
            if item.get("selected")
            else '<span style="color:#f07f8d;">not selected for backup</span>'
        )
        sensitive = '<span style="color:#f4c15d;">sensitive</span>' if entry.sensitive else ""
        paths = "".join(
            f"<li><code>{html.escape(path)}</code></li>" for path in entry.display_paths
        )
        installed = "".join(
            f"<li>{html.escape(package)}</li>" for package in item["installed"]
        ) or "<li><i>No matching installed package detected.</i></li>"
        files_html = ""
        if scan and scan.files:
            items = "".join(
                f"<tr><td><code>{html.escape(file.rel_path)}</code></td>"
                f"<td align='right'>{human_size(file.size)}</td></tr>"
                for file in scan.files[:150]
            )
            files_html = (
                f"<h3 style='color:{COLORS['muted']};'>Files ({scan.total_files:,})</h3>"
                f"<table width='100%' cellspacing='0' cellpadding='2'>{items}</table>"
            )
            if scan.total_files > 150:
                files_html += f"<p><i>… and {scan.total_files - 150:,} more files</i></p>"
        note = f"<p>{html.escape(entry.notes)}</p>" if entry.notes else ""
        body = f"""
        <html><body style="color:{COLORS['text']}; font-family:'Noto Sans'; font-size:10pt;">
        <h2 style="margin-bottom:2px;">{html.escape(item.get('display_name') or entry.name)}</h2>
        <p style="color:{COLORS['muted']};">{html.escape(entry.category)} &nbsp;·&nbsp;
        {status} &nbsp;·&nbsp; {backup_status} &nbsp; {sensitive}</p>
        {note}
        <h3 style="color:{COLORS['muted']};">Installed as</h3>
        <ul>{installed}</ul>
        <h3 style="color:{COLORS['muted']};">Configured packages</h3>
        <p>{html.escape(', '.join(entry.packages) or 'General desktop / shell configuration')}</p>
        <h3 style="color:{COLORS['muted']};">Paths</h3>
        <ul>{paths}</ul>
        {files_html}
        </body></html>
        """
        self.detail.setHtml(body)

    def _show_placeholder(self) -> None:
        self._selected_id = None
        self._detail_entry_id = None
        self.toggle_backup_button.setEnabled(False)
        self.open_catalog_button.setEnabled(False)
        self.detail.setHtml(
            f"<div style='color:{COLORS['muted']}; text-align:center; padding:60px;'>"
            "Select a software config group to see its installed packages, paths and files.</div>"
        )

    def _toggle_selected(self) -> None:
        if not self._detail_entry_id:
            return
        selection = set(self.ctx.config_selection)
        if self._detail_entry_id in selection:
            selection.discard(self._detail_entry_id)
        else:
            selection.add(self._detail_entry_id)
        self.ctx.set_config_selection(selection)
        self.ctx.settings["config_selection"] = sorted(selection)
        self._refresh()
        self.main.show_toast(
            "Configuration enabled for backup" if self._detail_entry_id in selection
            else "Configuration removed from backup"
        )

    def _open_catalog(self) -> None:
        if not self._selected_id:
            data = self.table.selected_data()
            if data:
                self._selected_id = data.get("id")
        if not self._selected_id:
            return
        self.main.navigate("configs")
        self.main.pages["configs"].select_entry(self._selected_id)  # type: ignore[attr-defined]
