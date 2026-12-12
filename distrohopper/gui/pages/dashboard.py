"""Dashboard page: system at a glance, rolling backup state, migration readiness."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ... import paths
from ...core.migrate import build_plan
from ...core.pkgmap import distro_by_id
from ...util import human_size, human_time
from ..icons import icon
from ..theme import COLORS
from ..widgets import (
    Badge,
    Card,
    Chip,
    EmptyState,
    KeyValueGrid,
    StatCard,
    discard,
)
from .base import BasePage

READINESS_TARGETS = ["arch", "fedora", "opensuse-tumbleweed", "debian"]


class DashboardPage(BasePage):
    page_name = "dashboard"

    def __init__(self, ctx, main_window):
        super().__init__(
            ctx,
            main_window,
            "Dashboard",
            "A rolling snapshot of your desktop — ready for the next distribution.",
        )
        self._readiness_cache: dict[str, dict] = {}
        self._readiness_pending = False
        self._build()
        ctx.systemUpdated.connect(self._on_system)
        ctx.packagesUpdated.connect(lambda _scan: self._refresh_stats())
        ctx.configsUpdated.connect(lambda _scans: self._refresh_stats())
        ctx.homeUpdated.connect(lambda _scan: self._refresh_stats())
        ctx.snapshotsUpdated.connect(self._on_snapshots)

    # ------------------------------------------------------------------ #
    def _build(self) -> None:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_content = QWidget()
        layout = QVBoxLayout(self.scroll_content)
        layout.setContentsMargins(0, 0, 5, 10)
        layout.setSpacing(16)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        scroll.setWidget(self.scroll_content)
        self.content.addWidget(scroll, 1)

        # Hero ---------------------------------------------------------
        hero = QFrame()
        hero.setObjectName("hero")
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(26, 24, 26, 24)
        hero_layout.setSpacing(20)
        left = QVBoxLayout()
        left.setSpacing(9)
        tag = Chip("ROLLING DESKTOP BACKUP", "accent")
        tag.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        left.addWidget(tag, 0, Qt.AlignmentFlag.AlignLeft)
        self.hero_title = QLabel("Your desktop,\nready to hop.")
        self.hero_title.setObjectName("heroTitle")
        left.addWidget(self.hero_title)
        self.hero_text = QLabel(
            "Scan this machine, keep your configuration in a deduplicated rolling archive, "
            "and map every package onto a new distribution."
        )
        self.hero_text.setObjectName("heroText")
        self.hero_text.setWordWrap(True)
        self.hero_text.setMaximumWidth(620)
        left.addWidget(self.hero_text)
        left.addSpacing(4)
        buttons = QHBoxLayout()
        buttons.setSpacing(9)
        self.checkpoint_button = QPushButton("Create checkpoint")
        self.checkpoint_button.setProperty("variant", "primary")
        self.checkpoint_button.setIcon(icon("plus", "#ffffff", 17))
        self.checkpoint_button.clicked.connect(self.main.create_checkpoint)
        buttons.addWidget(self.checkpoint_button)
        self.migrate_button = QPushButton("Plan a migration")
        self.migrate_button.setProperty("variant", "ghost")
        self.migrate_button.setIcon(icon("migrate", COLORS["text_dim"], 17))
        self.migrate_button.clicked.connect(lambda: self.main.navigate("migrate"))
        buttons.addWidget(self.migrate_button)
        buttons.addStretch(1)
        left.addLayout(buttons)
        hero_layout.addLayout(left, 1)
        art = QLabel()
        art.setPixmap(self._hero_pixmap())
        art.setAlignment(Qt.AlignmentFlag.AlignCenter)
        art.setFixedSize(168, 168)
        hero_layout.addWidget(art, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(hero)

        # Stat cards ---------------------------------------------------
        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.stat_packages = StatCard("Installed software", "—", "Waiting for scan", "package", "accent")
        self.stat_configs = StatCard("Config groups", "—", "Waiting for scan", "configs", "cyan")
        self.stat_home = StatCard("Home data", "—", "Waiting for scan", "folder", "success")
        self.stat_snapshots = StatCard("Checkpoints", "—", "No backups yet", "backup", "warning")
        self.stat_packages.clicked.connect(lambda: self.main.navigate("packages"))
        self.stat_configs.clicked.connect(lambda: self.main.navigate("configs"))
        self.stat_home.clicked.connect(lambda: self.main.navigate("home"))
        self.stat_snapshots.clicked.connect(lambda: self.main.navigate("backups"))
        for card in (self.stat_packages, self.stat_configs, self.stat_home, self.stat_snapshots):
            stats.addWidget(card, 1)
        layout.addLayout(stats)

        # Two-column content ------------------------------------------
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(14)
        layout.addLayout(grid)

        system_card = Card()
        system_card.with_header("Current system", "Detected on this machine")
        details_button = QPushButton("Details")
        details_button.setProperty("variant", "subtle")
        details_button.clicked.connect(lambda: self.main.navigate("system"))
        system_card.add_header_widget(details_button)
        self.system_grid = KeyValueGrid(columns=2)
        system_card.add(self.system_grid)
        grid.addWidget(system_card, 0, 0)

        readiness_card = Card()
        readiness_card.with_header("Migration readiness", "How much of this desktop maps to each target")
        refresh = QPushButton("Refresh")
        refresh.setProperty("variant", "subtle")
        refresh.setIcon(icon("refresh", COLORS["text_dim"], 15))
        refresh.clicked.connect(self._compute_readiness)
        readiness_card.add_header_widget(refresh)
        self.readiness_box = QVBoxLayout()
        self.readiness_box.setSpacing(9)
        self.readiness_empty = QLabel("Create a checkpoint to see package mapping coverage.")
        self.readiness_empty.setWordWrap(True)
        self.readiness_empty.setStyleSheet(f"color: {COLORS['muted']};")
        self.readiness_box.addWidget(self.readiness_empty)
        readiness_card.add_layout(self.readiness_box)
        self.readiness_card = readiness_card
        grid.addWidget(readiness_card, 0, 1)

        latest_card = Card()
        latest_card.with_header("Latest checkpoint", "Rolling update adds only changed data")
        self.latest_box = QVBoxLayout()
        self.latest_box.setSpacing(10)
        self.latest_empty = EmptyState(
            "No checkpoint yet",
            "Create your first checkpoint to capture packages, configuration and important files.",
            "backup",
        )
        self.latest_box.addWidget(self.latest_empty)
        latest_card.add_layout(self.latest_box)
        self.latest_card = latest_card
        grid.addWidget(latest_card, 1, 0)

        actions_card = Card()
        actions_card.with_header("Quick actions", "Common tasks")
        quick = QVBoxLayout()
        quick.setSpacing(6)
        for label, icon_name, callback in (
            ("Rescan this machine", "refresh", lambda: self.main.rescan_all()),
            ("Open configuration catalog", "configs", lambda: self.main.navigate("configs")),
            ("Export latest snapshot", "download", self.main.export_latest),
            ("Repository settings", "settings", lambda: self.main.navigate("settings")),
        ):
            button = QPushButton(label)
            button.setProperty("variant", "subtle")
            button.setIcon(icon(icon_name, COLORS["text_dim"], 17))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(callback)
            quick.addWidget(button)
        actions_card.add_layout(quick)
        grid.addWidget(actions_card, 1, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        layout.addStretch(1)

    def _hero_pixmap(self) -> QPixmap:
        asset = paths.assets_dir() / "icon.svg"
        if asset.is_file():
            renderer = QSvgRenderer(str(asset))
            pixmap = QPixmap(150, 150)
            pixmap.fill(Qt.GlobalColor.transparent)
            from PySide6.QtGui import QPainter

            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            renderer.render(painter)
            painter.end()
            return pixmap
        return icon("migrate", COLORS["accent"], 110).pixmap(110, 110)

    # ------------------------------------------------------------------ #
    def activate(self) -> None:
        if not self.ctx.system_info and self.ctx.bootstrap_error:
            self.main.rescan_all()
        self._refresh_stats()
        self._on_snapshots(self.ctx.manager.list_snapshots())

    def _on_system(self, info: dict) -> None:
        distro = info.get("distro", {})
        desktop = info.get("desktop", {})
        system = info.get("system", {})
        self.hero_text.setText(
            f"{distro.get('pretty_name', 'This Linux system')} with "
            f"{desktop.get('desktop', 'an unknown desktop')} on "
            f"{desktop.get('session_type', 'unknown').upper()}. "
            "Keep what you like; move it anywhere."
        )
        while self.system_grid.grid.count():
            item = self.system_grid.grid.takeAt(0)
            widget = item.widget()
            if widget:
                discard(widget)
            elif item.layout():
                _clear_layout(item.layout())
        self.system_grid._row = 0
        self.system_grid._col = 0
        rows = [
            ("Distribution", distro.get("pretty_name", "")),
            ("Desktop", desktop.get("desktop", "")),
            ("Window manager", desktop.get("window_manager", "")),
            ("Session", (desktop.get("session_type") or "unknown").upper()),
            ("Display manager", desktop.get("display_manager", "")),
            ("Bootloader", system.get("bootloader", "")),
            ("Package manager", distro.get("package_manager", "")),
            ("Kernel", system.get("kernel", "")),
        ]
        for label, value in rows:
            self.system_grid.add(label, value)
        self._refresh_stats()
        self._on_snapshots(self.ctx.manager.list_snapshots())

    def _refresh_stats(self) -> None:
        scan = self.ctx.package_scan
        if scan:
            native = sum(1 for p in scan.packages if p.source == "native")
            other = len(scan.packages) - native
            self.stat_packages.set(
                f"{len(scan.packages):,}",
                f"{native:,} native · {other:,} other",
            )
        configs = self.ctx.config_scans
        if configs:
            present = sum(1 for scan in configs if scan.present)
            self.stat_configs.set(
                f"{present}",
                f"{len(self.ctx.config_selection)} selected · {human_size(self.ctx.config_selected_bytes())}",
            )
        home = self.ctx.home_scan
        if home:
            self.stat_home.set(
                human_size(self.ctx.home_selected_bytes()),
                f"{len(self.ctx.home_selection)} groups selected of {len(home.items)}",
            )

    def _on_snapshots(self, snapshots: list) -> None:
        self.stat_snapshots.set(
            str(len(snapshots)),
            human_time(snapshots[0].created_at) if snapshots else "No backups yet",
        )
        while self.latest_box.count():
            item = self.latest_box.takeAt(0)
            widget = item.widget()
            if widget:
                discard(widget)
        if not snapshots:
            self.latest_box.addWidget(
                EmptyState(
                    "No checkpoint yet",
                    "Create your first checkpoint to capture packages, configuration and important files.",
                    "backup",
                )
            )
            self._clear_readiness("Create a checkpoint to see package mapping coverage.")
            return
        snapshot = snapshots[0]
        top = QHBoxLayout()
        title = QLabel(snapshot.label)
        title.setWordWrap(True)
        title.setStyleSheet("font-size: 11.5pt; font-weight: 650;")
        top.addWidget(title, 1)
        top.addWidget(Badge(snapshot.kind.upper(), "success" if snapshot.kind == "rolling" else "accent"))
        self.latest_box.addLayout(top)
        meta = QLabel(
            f"{human_time(snapshot.created_at)}  ·  {snapshot.file_count:,} files  ·  "
            f"{human_size(snapshot.total_bytes)}  ·  {snapshot.package_count:,} packages"
        )
        meta.setStyleSheet(f"color: {COLORS['muted']};")
        meta.setWordWrap(True)
        self.latest_box.addWidget(meta)
        if snapshot.kind == "rolling":
            new = QLabel(f"+{human_size(snapshot.new_bytes)} new data added by this update")
            new.setStyleSheet(f"color: {COLORS['green']}; font-size: 9pt;")
            self.latest_box.addWidget(new)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        update = QPushButton("Rolling update")
        update.setProperty("variant", "primary")
        update.setIcon(icon("refresh", "#ffffff", 16))
        update.clicked.connect(self.main.quick_update)
        buttons.addWidget(update)
        restore = QPushButton("Restore")
        restore.setProperty("variant", "ghost")
        restore.setIcon(icon("upload", COLORS["text_dim"], 16))
        restore.clicked.connect(lambda: self.main.restore_latest())
        buttons.addWidget(restore)
        view = QPushButton("All checkpoints")
        view.setProperty("variant", "subtle")
        view.clicked.connect(lambda: self.main.navigate("backups"))
        buttons.addWidget(view)
        buttons.addStretch(1)
        self.latest_box.addLayout(buttons)
        self._readiness_cache.clear()
        self._compute_readiness()

    # ------------------------------------------------------------------ #
    def _clear_readiness(self, message: str) -> None:
        while self.readiness_box.count():
            item = self.readiness_box.takeAt(0)
            widget = item.widget()
            if widget:
                discard(widget)
            elif item.layout():
                _clear_layout(item.layout())
        label = QLabel(message)
        label.setWordWrap(True)
        label.setStyleSheet(f"color: {COLORS['muted']};")
        self.readiness_box.addWidget(label)

    def _compute_readiness(self) -> None:
        snapshot = self.ctx.manager.latest_snapshot()
        if not snapshot:
            self._clear_readiness("Create a checkpoint to see package mapping coverage.")
            return
        cache_key = snapshot.id
        if cache_key in self._readiness_cache:
            self._render_readiness(self._readiness_cache[cache_key])
            return
        if self._readiness_pending:
            return
        self._readiness_pending = True
        self._clear_readiness("Calculating package mapping coverage…")

        def work():
            packages = self.ctx.manager.snapshot_packages(snapshot.id)
            data = {}
            for target_id in READINESS_TARGETS:
                target = distro_by_id(target_id)
                if not target:
                    continue
                try:
                    plan = build_plan(snapshot, target_id, packages=packages)
                    data[target_id] = {
                        "name": target["name"],
                        "manager": target.get("manager", ""),
                        "mapped": plan.native_mapped_count,
                        "total": max(plan.total_native, 1),
                        "unknown": len(plan.unknown),
                    }
                except Exception:
                    continue
            return snapshot.id, data

        def done(result) -> None:
            self._readiness_pending = False
            snapshot_id, data = result
            self._readiness_cache[snapshot_id] = data
            latest = self.ctx.manager.latest_snapshot()
            if latest and latest.id == snapshot_id:
                self._render_readiness(data)

        def failed(_message: str, _details: str) -> None:
            self._readiness_pending = False
            self._clear_readiness("Could not calculate migration readiness.")

        self.main.runner.submit(work, on_done=done, on_error=failed)

    def _render_readiness(self, data: dict) -> None:
        if not data:
            self._clear_readiness("No package inventory in the latest checkpoint.")
            return
        self._clear_readiness("")
        for target_id, item in data.items():
            row = QWidget()
            row_layout = QVBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(4)
            top = QHBoxLayout()
            name = QLabel(item["name"])
            name.setStyleSheet("font-weight: 550;")
            top.addWidget(name)
            top.addStretch(1)
            stat = QLabel(f"{item['mapped']} / {item['total']} mapped")
            stat.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 9pt;")
            top.addWidget(stat)
            arrow = QPushButton()
            arrow.setProperty("variant", "subtle")
            arrow.setIcon(icon("chevron", COLORS["muted"], 15))
            arrow.setFixedSize(26, 26)
            arrow.setToolTip(f"Plan migration to {item['name']}")
            arrow.clicked.connect(lambda _=False, t=target_id: self.main.start_migration(t))
            top.addWidget(arrow)
            row_layout.addLayout(top)
            bar = QProgressBar()
            bar.setRange(0, item["total"])
            bar.setValue(item["mapped"])
            bar.setTextVisible(False)
            bar.setFixedHeight(8)
            row_layout.addWidget(bar)
            if item["unknown"]:
                note = QLabel(f"{item['unknown']} need manual mapping")
                note.setStyleSheet(f"color: {COLORS['amber']}; font-size: 8.2pt;")
                row_layout.addWidget(note)
            self.readiness_box.addWidget(row)


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget:
            discard(widget)
        elif item.layout():
            _clear_layout(item.layout())
