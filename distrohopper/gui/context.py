"""Shared application state between GUI pages."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, Signal

from .. import paths
from ..core.backup import BackupManager, BackupOptions
from ..core.configs import ConfigCatalog, ConfigScan, load_catalog, scan_configs
from ..core.homefiles import DEFAULT_EXCLUDES, HomeItem, HomeScan, scan_home
from ..core.packages import PackageScan, scan_packages
from ..core.system_info import detect_system
from ..util import atomic_write_json, read_json

ProgressFn = Callable[[str, int, int, str], None]


class AppContext(QObject):
    systemUpdated = Signal(object)
    packagesUpdated = Signal(object)
    configsUpdated = Signal(list)
    configSelectionChanged = Signal()
    homeUpdated = Signal(object)
    snapshotsUpdated = Signal(list)
    status = Signal(str)
    progress = Signal(str, int, int, str)
    busyChanged = Signal(bool)
    repoChanged = Signal(str)

    def __init__(self, repo_root: Path | None = None, parent: QObject | None = None):
        super().__init__(parent)
        self.settings = self._load_settings()
        configured = self.settings.get("repo") or str(paths.default_repo_root())
        self.repo_root = Path(repo_root or configured).expanduser().resolve()
        self.manager = BackupManager(self.repo_root, level=int(self.settings.get("level", 3)))
        self.catalog: ConfigCatalog = load_catalog()
        self.system_info: dict[str, Any] | None = None
        self.package_scan: PackageScan | None = None
        self.config_scans: list[ConfigScan] = []
        self.home_scan: HomeScan | None = None
        self.config_selection: set[str] = self.catalog.recommended_ids()
        self.home_selection: set[str] = set()
        self.config_selection_touched = False
        self.home_selection_touched = False
        self.custom_paths: list[str] = list(self.settings.get("custom_paths", []))
        self.excludes: list[str] = list(self.settings.get("excludes") or DEFAULT_EXCLUDES)
        self.bootstrap_done = False
        self.bootstrap_error = ""
        self._busy = 0
        self._bootstrapping = False
        self._bootstrapping_runner = None
        self._apply_saved_selections()

    # ------------------------------------------------------------------ #
    def _load_settings(self) -> dict[str, Any]:
        payload = read_json(paths.settings_path(), default={})
        if not isinstance(payload, dict):
            return {}
        return payload

    def _apply_saved_selections(self) -> None:
        saved = self.settings.get("config_selection")
        if isinstance(saved, list):
            # Dynamic Flatpak/AppImage entries are discovered during the scan,
            # so keep the saved IDs until the catalog has refreshed.
            self.config_selection = set(saved)
            self.config_selection_touched = True
        if self.settings.get("include_sensitive_defaults"):
            self.config_selection |= self.catalog.sensitive_ids()

    def save_settings(self) -> None:
        self.settings.update(
            {
                "repo": str(self.repo_root),
                "excludes": list(self.excludes),
                "custom_paths": list(self.custom_paths),
                "level": self.manager.objects.level,
                "include_sensitive_defaults": bool(self.settings.get("include_sensitive_defaults", False)),
                "include_language": bool(self.settings.get("include_language", True)),
                "config_selection": sorted(self.config_selection),
                "last_target": self.settings.get("last_target", "arch"),
            }
        )
        try:
            atomic_write_json(paths.settings_path(), self.settings)
        except OSError as exc:
            self.status.emit(f"Could not save settings: {exc}")

    def set_repo(self, repo_root: Path | str, *, force: bool = False) -> None:
        new_root = Path(repo_root).expanduser().resolve()
        if new_root == self.repo_root and not force:
            return
        self.save_settings()
        # Build the new manager before closing the old one so a bad path does
        # not leave the application without a working repository.
        new_manager = BackupManager(new_root, level=int(self.settings.get("level", 3)))
        old_manager = self.manager
        self.manager = new_manager
        try:
            old_manager.close()
        except Exception:
            pass
        self.repo_root = new_root
        self.system_info = None
        self.package_scan = None
        self.config_scans = []
        self.home_scan = None
        self.home_selection = set()
        self.bootstrap_done = False
        self._bootstrapping = False
        self.settings["repo"] = str(new_root)
        self.save_settings()
        self.repoChanged.emit(str(new_root))
        self.snapshotsUpdated.emit(self.manager.list_snapshots())
        self.status.emit(f"Repository: {new_root}")

    def relocate_repository(
        self,
        new_root: Path | str,
        *,
        copy_existing: bool = False,
        progress: ProgressFn | None = None,
    ) -> Path:
        """Switch the active repository, optionally copying the current one.

        This keeps the current machine scans intact; only backup storage moves.
        """

        from ..util import is_within

        target = Path(new_root).expanduser().resolve()
        old_root = self.repo_root
        if target == old_root:
            return target
        if is_within(target, old_root):
            raise RuntimeError("The new storage folder cannot be inside the current repository.")
        if copy_existing and is_within(old_root, target):
            raise RuntimeError("Choose a dedicated folder rather than a parent of the current repository.")
        if self._bootstrapping or self._busy:
            raise RuntimeError("Finish the current scan or backup before changing storage location.")
        if progress:
            progress("storage", 0, 0, f"Opening repository at {target}")
        if copy_existing:
            if (target / "db.sqlite3").is_file():
                raise RuntimeError(
                    "That folder already contains a DistroHopper repository. Open it instead of copying into it."
                )
            if target.exists() and any(target.iterdir()):
                raise RuntimeError(
                    f"{target} is not empty and is not a DistroHopper repository. Choose an empty folder."
                )
            target.mkdir(parents=True, exist_ok=True)
            if progress:
                progress("storage", 0, 0, f"Copying {old_root} to {target}")
            self.manager.copy_repository(target)
        old_manager = self.manager
        self.manager = BackupManager(target, level=int(self.settings.get("level", 3)))
        try:
            old_manager.close()
        except Exception:
            pass
        self.repo_root = target
        self.settings["repo"] = str(target)
        self.save_settings()
        self.repoChanged.emit(str(target))
        self.snapshotsUpdated.emit(self.manager.list_snapshots())
        self.status.emit(f"Backup storage: {target}")
        if progress:
            progress("done", 1, 1, f"Backup storage set to {target}")
        return target

    # ------------------------------------------------------------------ #
    def notify_busy(self, delta: int) -> None:
        self._busy = max(0, self._busy + delta)
        self.busyChanged.emit(self._busy > 0)

    def bootstrap(self, runner, *, force: bool = False) -> None:
        """Run the scan pipeline in stages so the dashboard becomes useful immediately."""
        if self._bootstrapping:
            self.status.emit("A scan is already running — progress is shown at the bottom.")
            return
        if self.bootstrap_done and not force:
            return
        self._bootstrapping = True
        self._bootstrapping_runner = runner
        self.bootstrap_done = True
        self.bootstrap_error = ""
        self.snapshotsUpdated.emit(self.manager.list_snapshots())
        self._stage_system(runner)

    def _stage_system(self, runner) -> None:
        self.notify_busy(1)
        self.status.emit("Detecting distribution and desktop…")
        self.progress.emit("scan", 0, 1, "Detecting distribution and desktop")

        def done(info: dict[str, Any]) -> None:
            self.notify_busy(-1)
            self.system_info = info
            self.systemUpdated.emit(info)
            self.progress.emit("scan", 1, 1, f"Detected {info.get('distro', {}).get('pretty_name', 'Linux')}")
            self._stage_packages(runner)

        def failed(message: str, _details: str) -> None:
            self.notify_busy(-1)
            self.bootstrap_error = message
            self.status.emit(f"System detection failed: {message}")
            self._stage_packages(runner)

        runner.submit(detect_system, on_done=done, on_error=failed)

    def _stage_packages(self, runner) -> None:
        self.notify_busy(1)
        self.status.emit("Reading installed packages…")
        include_language = bool(self.settings.get("include_language", True))
        self.progress.emit("packages", 0, 0, "Reading native package databases")
        from ..util import host_access_description

        def work(progress: ProgressFn) -> PackageScan:
            return scan_packages(
                include_language=include_language,
                progress=lambda stage, message: progress("packages", 0, 0, message),
            )

        def done(scan: PackageScan) -> None:
            self.notify_busy(-1)
            self.package_scan = scan
            self.packagesUpdated.emit(scan)
            detail = f"{len(scan.packages):,} packages · {host_access_description()}"
            self.progress.emit("packages", 1, 1, detail)
            self.status.emit(detail)
            self._stage_configs(runner)

        def failed(message: str, _details: str) -> None:
            self.notify_busy(-1)
            self.bootstrap_error = message
            self.status.emit(f"Package scan failed: {message}")
            self._stage_configs(runner)

        runner.submit(
            work,
            on_done=done,
            on_error=failed,
            on_progress=self.progress.emit,
            pass_progress=True,
        )

    def _stage_configs(self, runner) -> None:
        self.notify_busy(1)
        self.status.emit("Scanning configuration catalog…")
        total_groups = len(self.catalog.entries)
        self.progress.emit("configs", 0, total_groups, f"Checking {total_groups} configuration groups")

        def work(progress: ProgressFn) -> list[ConfigScan]:
            return scan_configs(
                progress=lambda current, total, name: progress(
                    "configs", current, total, f"Scanning {name}"
                )
            )

        def done(scans: list[ConfigScan]) -> None:
            self.notify_busy(-1)
            self.config_scans = scans
            self._merge_selections()
            self.configsUpdated.emit(scans)
            self.status.emit(f"{sum(1 for scan in scans if scan.present)} configuration groups found")
            self._stage_home(runner)

        def failed(message: str, _details: str) -> None:
            self.notify_busy(-1)
            self.bootstrap_error = message
            self.status.emit(f"Configuration scan failed: {message}")
            self._stage_home(runner)

        runner.submit(
            work,
            on_done=done,
            on_error=failed,
            on_progress=self.progress.emit,
            pass_progress=True,
        )

    def _stage_home(self, runner) -> None:
        self.notify_busy(1)
        self.status.emit("Measuring home directories…")
        self.progress.emit("home", 0, 0, "Measuring home folders")

        def work(progress: ProgressFn) -> HomeScan:
            return scan_home(
                custom_paths=self.custom_paths,
                excludes=self.excludes,
                progress=lambda current, total, name: progress(
                    "home", current, total, f"Measuring {name}"
                ),
            )

        def done(scan: HomeScan) -> None:
            self.notify_busy(-1)
            self.home_scan = scan
            self._merge_selections()
            self.homeUpdated.emit(scan)
            self._bootstrapping = False
            self.snapshotsUpdated.emit(self.manager.list_snapshots())
            packages = len(self.package_scan.packages) if self.package_scan else 0
            configs = sum(1 for scan in self.config_scans if scan.present)
            summary = f"Scan complete · {packages:,} packages · {configs} config groups"
            self.status.emit(summary)
            self.progress.emit("done", 1, 1, summary)

        def failed(message: str, _details: str) -> None:
            self.notify_busy(-1)
            self.bootstrap_error = message
            self._bootstrapping = False
            self.status.emit(f"Home scan failed: {message}")
            self.progress.emit("done", 1, 1, "Scan finished with warnings")

        runner.submit(
            work,
            on_done=done,
            on_error=failed,
            on_progress=self.progress.emit,
            pass_progress=True,
        )

    def _merge_selections(self) -> None:
        present_ids = {scan.id for scan in self.config_scans if scan.present}
        if self.config_selection_touched:
            self.config_selection &= set(self.catalog.by_id)
        else:
            self.config_selection = (self.catalog.recommended_ids() & present_ids) or self.catalog.recommended_ids()
            if self.settings.get("include_sensitive_defaults"):
                self.config_selection |= self.catalog.sensitive_ids()
        if self.home_scan:
            allowed = {str(item.path) for item in self.home_scan.items}
            if not self.home_selection_touched:
                self.home_selection = {
                    str(item.path) for item in self.home_scan.items if item.selected_default
                }
            self.home_selection &= allowed

    # ------------------------------------------------------------------ #
    def refresh_system(self, runner) -> None:
        self.notify_busy(1)
        self.status.emit("Rescanning system…")
        self.progress.emit("scan", 0, 1, "Detecting distribution, desktop and hardware")

        def done(info: dict[str, Any]) -> None:
            self.notify_busy(-1)
            self.system_info = info
            self.systemUpdated.emit(info)
            self.status.emit("System detection refreshed")
            self.progress.emit(
                "done", 1, 1, f"System refreshed · {info.get('distro', {}).get('pretty_name', 'Linux')}"
            )

        def failed(message: str, _details: str) -> None:
            self.notify_busy(-1)
            self.status.emit(f"System scan failed: {message}")
            self.progress.emit("done", 1, 1, f"System scan failed: {message}")

        runner.submit(detect_system, on_done=done, on_error=failed)

    def refresh_packages(self, runner, *, include_language: bool | None = None) -> None:
        if include_language is None:
            include_language = bool(self.settings.get("include_language", True))
        self.notify_busy(1)
        self.status.emit("Scanning installed packages…")
        self.progress.emit("packages", 0, 0, "Reading native package databases")

        def work(progress: ProgressFn) -> PackageScan:
            return scan_packages(
                include_language=include_language,
                progress=lambda stage, message: progress("packages", 0, 0, message),
            )

        def done(scan: PackageScan) -> None:
            self.notify_busy(-1)
            self.package_scan = scan
            self.packagesUpdated.emit(scan)
            detail = f"Package inventory refreshed · {len(scan.packages):,} packages"
            self.status.emit(detail)
            self.progress.emit("done", 1, 1, detail)

        def failed(message: str, _details: str) -> None:
            self.notify_busy(-1)
            self.status.emit(f"Package scan failed: {message}")
            self.progress.emit("done", 1, 1, f"Package scan failed: {message}")

        runner.submit(
            work,
            on_done=done,
            on_error=failed,
            on_progress=self.progress.emit,
            pass_progress=True,
        )

    def refresh_configs(self, runner) -> None:
        self.notify_busy(1)
        self.status.emit("Scanning configuration catalog…")
        total_groups = len(self.catalog.entries)
        self.progress.emit("configs", 0, total_groups, f"Checking {total_groups} configuration groups")

        def work(progress: ProgressFn) -> list[ConfigScan]:
            return scan_configs(
                progress=lambda current, total, name: progress(
                    "configs", current, total, f"Scanning {name}"
                )
            )

        def done(scans: list[ConfigScan]) -> None:
            self.notify_busy(-1)
            self.config_scans = scans
            self._merge_selections()
            self.configsUpdated.emit(scans)
            detail = f"Configuration scan complete · {sum(1 for s in scans if s.present)} groups found"
            self.status.emit(detail)
            self.progress.emit("done", 1, 1, detail)

        def failed(message: str, _details: str) -> None:
            self.notify_busy(-1)
            self.status.emit(f"Configuration scan failed: {message}")
            self.progress.emit("done", 1, 1, f"Configuration scan failed: {message}")

        runner.submit(
            work,
            on_done=done,
            on_error=failed,
            on_progress=self.progress.emit,
            pass_progress=True,
        )

    def refresh_home(
        self,
        runner,
        *,
        measure_all: bool = False,
        measure_paths: list[str] | None = None,
    ) -> None:
        self.notify_busy(1)
        self.status.emit("Measuring home directories…")
        self.progress.emit("home", 0, 0, "Measuring home folders")
        extra_paths = list(measure_paths or [])

        def work(progress: ProgressFn) -> HomeScan:
            return scan_home(
                custom_paths=self.custom_paths,
                excludes=self.excludes,
                measure_all=measure_all,
                measure_paths=extra_paths,
                progress=lambda current, total, name: progress(
                    "home", current, total, f"Measuring {name}"
                ),
            )

        def done(scan: HomeScan) -> None:
            self.notify_busy(-1)
            self.home_scan = scan
            allowed = {str(item.path) for item in scan.items}
            if not self.home_selection_touched:
                self.home_selection = {str(item.path) for item in scan.items if item.selected_default}
            self.home_selection &= allowed
            self.homeUpdated.emit(scan)
            self.status.emit("Home directory scan complete")
            self.progress.emit("done", 1, 1, "Home directory scan complete")

        def failed(message: str, _details: str) -> None:
            self.notify_busy(-1)
            self.status.emit(f"Home scan failed: {message}")
            self.progress.emit("done", 1, 1, f"Home scan failed: {message}")

        runner.submit(
            work,
            on_done=done,
            on_error=failed,
            on_progress=self.progress.emit,
            pass_progress=True,
        )

    # ------------------------------------------------------------------ #
    def selected_config_scans(self) -> list[ConfigScan]:
        return [scan for scan in self.config_scans if scan.id in self.config_selection]

    def selected_home_items(self) -> list[HomeItem]:
        if not self.home_scan:
            return []
        return [item for item in self.home_scan.items if str(item.path) in self.home_selection]

    def config_selected_bytes(self) -> int:
        return sum(scan.total_bytes for scan in self.selected_config_scans())

    def home_selected_bytes(self) -> int:
        return sum(item.bytes for item in self.selected_home_items())

    def backup_options(self, *, label: str = "", note: str = "", include_packages: bool = True, include_system: bool = True, include_home: bool = True) -> BackupOptions:
        # ``None`` means "scan the recommended home folders" inside the backup
        # engine. Once a home scan exists we honor the user's exact selection.
        if not include_home:
            home_items = []
        elif self.home_scan is not None:
            home_items = self.selected_home_items()
        else:
            home_items = None
        return BackupOptions(
            label=label,
            note=note,
            config_ids=set(self.config_selection),
            home_items=home_items,
            custom_paths=list(self.custom_paths),
            excludes=list(self.excludes),
            include_packages=include_packages,
            include_language=bool(self.settings.get("include_language", True)),
            include_system=include_system,
            include_home=include_home,
            level=self.manager.objects.level,
            home_dir=str(Path.home()),
        )

    def set_config_selection(self, ids: set[str]) -> None:
        self.config_selection = set(ids)
        self.config_selection_touched = True
        self.configSelectionChanged.emit()

    def set_home_selection(self, paths: set[str]) -> None:
        self.home_selection = set(paths)
        self.home_selection_touched = True

    def refresh_snapshots(self) -> None:
        self.snapshotsUpdated.emit(self.manager.list_snapshots())

    def close(self) -> None:
        self.save_settings()
        try:
            self.manager.close()
        except Exception:
            pass
