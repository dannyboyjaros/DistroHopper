"""Rolling, content-addressed backups and restores of configs and home data."""

from __future__ import annotations

import fcntl
import logging
import os
import shutil
import tarfile
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

from .. import __version__
from ..util import (
    human_size,
    human_time,
    is_within,
    now_iso,
    short_id,
)
from .configs import (
    ConfigScan,
    generate_dconf_dump,
    generate_gsettings_dump,
    load_catalog,
    scan_configs,
)
from .database import Repository, RepositoryDB, SnapshotRecord
from .homefiles import (
    DEFAULT_EXCLUDES,
    HomeItem,
    collect_home_files,
    scan_home,
)
from .objects import ObjectStats, ObjectStore
from .packages import PackageScan, scan_packages
from .system_info import detect_system

ProgressFn = Callable[[str, int, int, str], None]
logger = logging.getLogger(__name__)


def _progress(fn: ProgressFn | None, stage: str, current: int, total: int, detail: str = "") -> None:
    if fn:
        try:
            fn(stage, current, total, detail)
        except Exception:
            pass


@dataclass
class BackupOptions:
    label: str = ""
    note: str = ""
    config_ids: set[str] | None = None
    home_items: list[HomeItem] | None = None
    custom_paths: list[str] = field(default_factory=list)
    excludes: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDES))
    include_packages: bool = True
    include_language: bool = True
    include_system: bool = True
    include_home: bool = True
    level: int = 3
    home_dir: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "note": self.note,
            "config_ids": sorted(self.config_ids) if self.config_ids is not None else None,
            "home": (
                None
                if self.home_items is None
                else [
                    {"path": item.path.as_posix(), "name": item.name, "category": item.category}
                    for item in self.home_items
                ]
            ),
            "custom_paths": list(self.custom_paths),
            "excludes": list(self.excludes),
            "include_packages": self.include_packages,
            "include_language": self.include_language,
            "include_system": self.include_system,
            "include_home": self.include_home,
            "level": self.level,
            "home_dir": self.home_dir,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "BackupOptions":
        raw_home = payload.get("home")
        home_items = None
        if raw_home is not None:
            home_items = []
            for item in raw_home or []:
                path = item.get("path", "")
                home_items.append(
                    HomeItem(
                        path=Path(path),
                        name=item.get("name", Path(path).name),
                        category=item.get("category", ""),
                        recommended=True,
                    )
                )
        return cls(
            label=payload.get("label", ""),
            note=payload.get("note", ""),
            config_ids=set(payload["config_ids"]) if payload.get("config_ids") is not None else None,
            home_items=home_items,
            custom_paths=list(payload.get("custom_paths", [])),
            excludes=list(payload.get("excludes") or DEFAULT_EXCLUDES),
            include_packages=bool(payload.get("include_packages", True)),
            include_language=bool(payload.get("include_language", True)),
            include_system=bool(payload.get("include_system", True)),
            include_home=bool(payload.get("include_home", True)),
            level=int(payload.get("level", 3) or 3),
            home_dir=payload.get("home_dir", "") or "",
        )


@dataclass
class BackupResult:
    snapshot: SnapshotRecord | None = None
    new_objects: int = 0
    new_bytes: int = 0
    reused_files: int = 0
    total_files: int = 0
    total_bytes: int = 0
    configs: list[ConfigScan] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    duration: float = 0.0

    @property
    def ok(self) -> bool:
        return self.snapshot is not None


@dataclass
class RestoreResult:
    restored: int = 0
    skipped: int = 0
    bytes: int = 0
    errors: list[str] = field(default_factory=list)
    safety_dir: Path | None = None
    destination: str = ""
    dry_run: bool = False


class RepositoryLock:
    def __init__(self, root: Path, timeout: float = 20.0):
        self.path = Path(root) / ".lock"
        self.timeout = timeout
        self.handle = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = open(self.path, "a+")
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    self.handle.close()
                    raise RuntimeError(
                        "Another DistroHopper process is using this repository. "
                        "Close it or wait for the running backup to finish."
                    )
                time.sleep(0.15)

    def __exit__(self, exc_type, exc, tb):
        if self.handle:
            try:
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
            finally:
                self.handle.close()
                self.handle = None
        return False


class BackupManager:
    def __init__(
        self,
        repo_root: Path | str,
        *,
        compression: str | None = None,
        level: int = 3,
    ):
        self.repo = Repository(Path(repo_root))
        self.repo.initialize()
        stored_compression = self.repo.db.get_meta("compression") or "auto"
        self.objects = ObjectStore(
            self.repo.objects_dir,
            compression=compression or stored_compression,
            level=level,
        )
        self.repo.db.set_meta("compression", self.objects.compression)

    # ------------------------------------------------------------------ #
    @property
    def root(self) -> Path:
        return self.repo.root

    @property
    def db(self) -> RepositoryDB:
        return self.repo.db

    def copy_repository(self, target_root: Path | str) -> Path:
        """Copy this repository to another folder and return the new root."""
        target = self.repo.copy_to(target_root)
        return target.root

    def close(self) -> None:
        self.repo.close()

    def list_snapshots(self) -> list[SnapshotRecord]:
        return self.db.list_snapshots()

    def latest_snapshot(self) -> SnapshotRecord | None:
        return self.db.latest_snapshot()

    def get_snapshot(self, snapshot_id: str) -> SnapshotRecord | None:
        return self.db.get_snapshot(snapshot_id)

    def snapshot_packages(self, snapshot_id: str) -> list[dict[str, Any]]:
        return self.db.packages_for(snapshot_id)

    def snapshot_configs(self, snapshot_id: str) -> list[dict[str, Any]]:
        return self.db.configs_for(snapshot_id)

    def snapshot_home(self, snapshot_id: str) -> list[dict[str, Any]]:
        return self.db.home_for(snapshot_id)

    def snapshot_files(self, snapshot_id: str) -> list[dict[str, Any]]:
        return self.db.files_for(snapshot_id)

    # ------------------------------------------------------------------ #
    def create_snapshot(
        self,
        options: BackupOptions | None = None,
        *,
        parent_id: str | None = None,
        system_info: dict[str, Any] | None = None,
        package_scan: PackageScan | None = None,
        config_scans: list[ConfigScan] | None = None,
        progress: ProgressFn | None = None,
        kind: str | None = None,
    ) -> BackupResult:
        import time as _time

        started = _time.monotonic()
        options = options or BackupOptions()
        result = BackupResult()
        catalog = load_catalog()
        snapshot_id = self._new_snapshot_id()
        label = options.label.strip() or f"Checkpoint {datetime.now().strftime('%Y-%m-%d %H:%M')}"
        snapshot_kind = kind or ("rolling" if parent_id else "full")
        parent = self.db.get_snapshot(parent_id) if parent_id else None
        if parent_id and not parent:
            raise ValueError(f"Parent snapshot not found: {parent_id}")
        reuse_map = self.db.file_lookup(parent.id) if parent else {}

        with RepositoryLock(self.root):
            _progress(progress, "scan", 0, 1, "Scanning system configuration")
            if system_info is None and options.include_system:
                system_info = detect_system()
            system_info = system_info or {}

            if package_scan is None and options.include_packages:
                package_scan = scan_packages(include_language=options.include_language)
            if package_scan is None:
                package_scan = PackageScan()

            source_home = Path(options.home_dir).expanduser() if options.home_dir else None
            # Discover per-app Flatpak/AppImage/user config groups before
            # resolving the recommended selection.
            catalog.refresh_dynamic(source_home)
            # Configuration selection.
            if config_scans is None:
                if options.config_ids is None:
                    selected_ids = catalog.recommended_ids()
                else:
                    selected_ids = set(options.config_ids)
                def config_progress(index: int, total: int, name: str) -> None:
                    _progress(progress, "configs", index, total, f"Scanning {name}")
                config_scans = scan_configs(only=selected_ids, progress=config_progress, home=source_home)
            result.configs = config_scans
            selected_configs = [scan for scan in config_scans if options.config_ids is None or scan.id in (options.config_ids or set())]
            # If an explicit selection was made, honor it strictly.
            if options.config_ids is not None:
                selected_configs = [scan for scan in config_scans if scan.id in options.config_ids]

            home_items: list[HomeItem] = []
            if options.include_home:
                if options.home_items is None:
                    home_scan = scan_home(custom_paths=options.custom_paths, excludes=options.excludes, home=source_home)
                    home_items = [item for item in home_scan.items if item.selected_default]
                else:
                    home_items = list(options.home_items)
                home_items = [item for item in home_items if item.path.exists()]

            # Collect files.
            _progress(progress, "collect", 0, 1, "Collecting files")
            records: list[dict[str, Any]] = []
            seen_paths: set[str] = set()

            for scan in selected_configs:
                for file in scan.files:
                    key = str(file.path)
                    if key in seen_paths:
                        continue
                    seen_paths.add(key)
                    try:
                        stat = file.path.stat()
                    except OSError as exc:
                        result.errors.append(f"{file.path}: {exc}")
                        continue
                    records.append(
                        {
                            "path": key,
                            "rel_path": file.rel_path,
                            "size": file.size,
                            "mode": stat.st_mode,
                            "mtime": stat.st_mtime,
                            "category": "config",
                            "entry_id": scan.id,
                            "home_group": "",
                        }
                    )

            if home_items:
                home_files = collect_home_files(home_items, excludes=options.excludes)
                group_stats: dict[str, list[int]] = {}
                for path, rel_path, size in home_files:
                    group = rel_path.split("/", 1)[0]
                    entry = group_stats.setdefault(group, [0, 0])
                    entry[0] += 1
                    entry[1] += size
                for item in home_items:
                    stats = group_stats.get(item.name)
                    if stats:
                        item.files, item.bytes = stats
                for path, rel_path, size in home_files:
                    key = str(path)
                    if key in seen_paths:
                        continue
                    seen_paths.add(key)
                    try:
                        stat = path.stat()
                    except OSError as exc:
                        result.errors.append(f"{path}: {exc}")
                        continue
                    records.append(
                        {
                            "path": key,
                            "rel_path": rel_path,
                            "size": size,
                            "mode": stat.st_mode,
                            "mtime": stat.st_mtime,
                            "category": "home",
                            "entry_id": "",
                            "home_group": rel_path.split("/", 1)[0],
                        }
                    )

            generated = self._generated_files(
                options, system_info, package_scan, selected_configs, parent_id, snapshot_id, label
            )
            for name, data in generated.items():
                payload_bytes = data.encode("utf-8") if isinstance(data, str) else data
                digest, stored, created = self.objects.put_bytes(payload_bytes, level=options.level)
                records.append(
                    {
                        "path": f"__generated__/{name}",
                        "rel_path": f"generated/{name}",
                        "size": len(payload_bytes),
                        "mode": 0o644,
                        "mtime": time.time(),
                        "category": "generated",
                        "entry_id": "",
                        "home_group": "",
                        "object_hash": digest,
                        "prestored": stored,
                        "was_new": created,
                    }
                )
                result.new_bytes += stored
                result.new_objects += 1 if created else 0

            total = len(records)
            result.total_files = total
            result.total_bytes = sum(int(record["size"]) for record in records)
            stored_files: list[dict[str, Any]] = []
            for index, record in enumerate(records, start=1):
                if "object_hash" in record:
                    digest = record["object_hash"]
                    was_new = bool(record.get("was_new"))
                    stored = int(record.get("prestored", 0))
                else:
                    digest = None
                    was_new = False
                    stored = 0
                    parent_info = reuse_map.get(record["path"])
                    if (
                        parent_info
                        and parent_info[1] == record["size"]
                        and abs(parent_info[2] - record["mtime"]) < 0.001
                        and self.objects.has(parent_info[0])
                    ):
                        digest = parent_info[0]
                        result.reused_files += 1
                    else:
                        try:
                            digest, stored, was_new = self.objects.put_file(Path(record["path"]), known_hash=None)
                        except (OSError, PermissionError) as exc:
                            result.errors.append(f"{record['path']}: {exc}")
                            continue
                    if was_new:
                        result.new_objects += 1
                        result.new_bytes += stored
                record["object_hash"] = digest
                stored_files.append(record)
                if index % 25 == 0 or index == total:
                    _progress(progress, "store", index, total, record["rel_path"])

            # Persist.
            _progress(progress, "database", 0, 1, "Writing snapshot database")
            snapshot = SnapshotRecord(
                id=snapshot_id,
                created_at=now_iso(),
                label=label,
                kind=snapshot_kind,
                parent_id=parent.id if parent else None,
                system=system_info,
                package_count=len(package_scan.packages),
                config_count=sum(1 for scan in selected_configs if scan.present),
                file_count=len(stored_files),
                total_bytes=sum(int(record["size"]) for record in stored_files),
                new_bytes=result.new_bytes,
                options=options.as_dict(),
                note=options.note,
            )
            self.db.add_snapshot(snapshot)
            if options.include_packages:
                self.db.add_packages(snapshot.id, (package.as_dict() for package in package_scan.packages))
            self.db.add_configs(
                snapshot.id,
                (
                    {
                        "catalog_id": scan.id,
                        "name": scan.entry.name,
                        "category": scan.entry.category,
                        "present": scan.present,
                        "file_count": scan.total_files,
                        "total_bytes": scan.total_bytes,
                        "sensitive": scan.entry.sensitive,
                        "paths": scan.entry.display_paths,
                    }
                    for scan in selected_configs
                ),
            )
            self.db.add_home_selection(
                snapshot.id,
                (
                    {
                        "path": str(item.path),
                        "name": item.name,
                        "category": item.category,
                        "selected": True,
                        "file_count": item.files,
                        "total_bytes": item.bytes,
                    }
                    for item in home_items
                ),
            )
            self.db.add_files(
                snapshot.id,
                (
                    {
                        "path": record["path"],
                        "rel_path": record["rel_path"],
                        "object_hash": record["object_hash"],
                        "size": record["size"],
                        "mode": record["mode"],
                        "mtime": record["mtime"],
                        "category": record["category"],
                        "entry_id": record["entry_id"],
                        "home_group": record["home_group"],
                    }
                    for record in stored_files
                ),
            )
            self.repo.write_manifest(
                snapshot,
                self.db.packages_for(snapshot.id),
                self.db.configs_for(snapshot.id),
                self.db.files_for(snapshot.id),
                self.db.home_for(snapshot.id),
            )
            result.snapshot = snapshot
            result.duration = round(time.monotonic() - started, 2)
            logger.info(
                "created snapshot %s (%s): %d files, %d packages, %d errors",
                snapshot.id,
                snapshot.kind,
                snapshot.file_count,
                snapshot.package_count,
                len(result.errors),
            )
            if result.errors:
                logger.warning("backup completed with %d warnings: %s", len(result.errors), result.errors[:5])
            _progress(progress, "done", total, total, f"Snapshot {snapshot_id} created")
            return result

    def update_snapshot(
        self,
        parent_id: str | None = None,
        *,
        options: BackupOptions | None = None,
        progress: ProgressFn | None = None,
        **kwargs: Any,
    ) -> BackupResult:
        parent = self.db.get_snapshot(parent_id) if parent_id else self.db.latest_snapshot()
        if not parent:
            return self.create_snapshot(options, progress=progress, **kwargs)
        if options is None:
            options = BackupOptions.from_dict(parent.options)
            options.label = ""
        return self.create_snapshot(
            options,
            parent_id=parent.id,
            progress=progress,
            kind="rolling",
            **kwargs,
        )

    # ------------------------------------------------------------------ #
    def _new_snapshot_id(self) -> str:
        while True:
            candidate = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + short_id(4)
            if not self.db.get_snapshot(candidate):
                return candidate

    def _generated_files(
        self,
        options: BackupOptions,
        system_info: dict[str, Any],
        package_scan: PackageScan,
        selected_configs: list[ConfigScan],
        parent_id: str | None,
        snapshot_id: str,
        label: str,
    ) -> dict[str, str]:
        import json

        files: dict[str, str] = {}
        exporters = {name for scan in selected_configs for name in scan.entry.exporters}
        if "dconf" in exporters:
            dump = generate_dconf_dump()
            if dump.strip():
                files["dconf.ini"] = dump
            gsettings = generate_gsettings_dump()
            if gsettings.strip():
                files["gsettings.txt"] = gsettings
        if options.include_packages:
            payload = package_scan.as_payload()
            payload["distrohopper"] = {
                "snapshot_parent": parent_id or "",
                "captured_at": now_iso(),
                "version": __version__,
            }
            files["packages.json"] = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
        if options.include_system:
            files["system-report.json"] = json.dumps(system_info, indent=2, ensure_ascii=False, default=str) + "\n"
        files["README.txt"] = self._restore_readme(
            SnapshotRecord(
                id=snapshot_id,
                created_at=now_iso(),
                label=label or "checkpoint",
                system=system_info,
            ),
            options,
        )
        return files

    def _restore_readme(self, snapshot: SnapshotRecord, options: BackupOptions) -> str:
        distro = snapshot.system.get("distro", {}) if isinstance(snapshot.system, dict) else {}
        desktop = snapshot.system.get("desktop", {}) if isinstance(snapshot.system, dict) else {}
        lines = [
            "DistroHopper snapshot",
            "=====================",
            "",
            f"Snapshot:   {snapshot.id}",
            f"Label:      {snapshot.label}",
            f"Created:    {snapshot.created_at}",
            f"Source:     {distro.get('pretty_name', 'unknown')}",
            f"Desktop:    {desktop.get('desktop', 'unknown')} / {desktop.get('window_manager', 'unknown')}",
            "",
            "This repository uses content-addressed storage. Files are stored once and",
            "referenced by every snapshot, so rolling updates only add changed data.",
            "",
            "Restoring with the GUI:",
            "  1. Open Backups, select this snapshot and choose Restore.",
            "  2. Prefer restoring into a staging directory for inspection.",
            "  3. Select configs and/or home files, then apply.",
            "",
            "Restoring with the CLI:",
            f"  distrohopper backup restore {snapshot.id} --dest ~/restored",
            "",
            "Generated files:",
            "  packages.json      Installed software inventory and versions",
            "  system-report.json Detected distro, desktop and hardware",
            "  dconf.ini          dconf load / < dconf.ini",
            "",
            "Migration:",
            "  Use the Migration page to map this snapshot's packages onto another",
            "  distribution and export an install script.",
            "",
            f"Generated by DistroHopper {__version__}",
        ]
        return "\n".join(lines) + "\n"

    # ------------------------------------------------------------------ #
    def restore(
        self,
        snapshot_id: str,
        *,
        destination: Path | str | None = None,
        categories: Iterable[str] = ("config", "home", "generated"),
        entry_ids: Iterable[str] | None = None,
        home_groups: Iterable[str] | None = None,
        overwrite: bool = False,
        dry_run: bool = False,
        progress: ProgressFn | None = None,
    ) -> RestoreResult:
        snapshot = self.db.get_snapshot(snapshot_id)
        if not snapshot:
            raise ValueError(f"Snapshot not found: {snapshot_id}")
        categories = set(categories)
        entry_filter = set(entry_ids) if entry_ids is not None else None
        group_filter = set(home_groups) if home_groups is not None else None
        files = [
            file
            for file in self.db.files_for(snapshot_id)
            if file["category"] in categories
            and (entry_filter is None or file["category"] != "config" or file["entry_id"] in entry_filter)
            and (group_filter is None or file["category"] != "home" or file["home_group"] in group_filter)
        ]
        result = RestoreResult(destination=str(destination or "in place"), dry_run=dry_run)
        in_place = destination is None or str(destination).strip() == ""
        staging = None if in_place else Path(destination).expanduser().resolve()
        if staging is not None and not dry_run:
            staging.mkdir(parents=True, exist_ok=True)
        safety_dir = None
        if overwrite and not dry_run:
            safety_dir = self.root / "restore-safety" / datetime.now().strftime("%Y%m%d-%H%M%S")
            safety_dir.mkdir(parents=True, exist_ok=True)
            result.safety_dir = safety_dir
        total = len(files)
        home_root = Path.home().resolve()
        staging_root = staging.resolve() if staging is not None else None
        for index, file in enumerate(files, start=1):
            try:
                rel = Path(file["rel_path"])
                if not rel.parts or rel.is_absolute() or ".." in rel.parts:
                    raise ValueError("unsafe relative path in snapshot")
                if file["category"] == "generated":
                    name = rel.name
                    if not name or name in (".", ".."):
                        raise ValueError("invalid generated filename")
                    if in_place:
                        target = self.root / "exports" / snapshot_id / "generated" / name
                    else:
                        target = staging_root / "generated" / name  # type: ignore[operator]
                        if not is_within(target, staging_root):  # type: ignore[arg-type]
                            raise ValueError("generated path escapes destination")
                elif in_place:
                    target = Path(file["path"]).resolve()
                    if not is_within(target, home_root):
                        raise ValueError("refusing to restore a path outside the home directory")
                else:
                    target = (staging_root / rel).resolve()  # type: ignore[operator]
                    if not is_within(target, staging_root):  # type: ignore[arg-type]
                        raise ValueError("path escapes destination")
            except (ValueError, OSError) as exc:
                result.errors.append(f"{file.get('rel_path', file.get('path', '?'))}: {exc}")
                continue
            if target.exists() and not overwrite:
                result.skipped += 1
                continue
            if dry_run:
                result.restored += 1
                result.bytes += int(file["size"])
                continue
            try:
                if safety_dir is not None and target.exists():
                    guard = safety_dir / rel
                    guard.parent.mkdir(parents=True, exist_ok=True)
                    if target.is_file():
                        shutil.copy2(target, guard)
                self.objects.get_to(
                    file["object_hash"],
                    target,
                    mode=int(file["mode"]) or None,
                    mtime=float(file["mtime"]) or None,
                )
                result.restored += 1
                result.bytes += int(file["size"])
            except (OSError, FileNotFoundError, RuntimeError) as exc:
                result.errors.append(f"{target}: {exc}")
            if index % 25 == 0 or index == total:
                _progress(progress, "restore", index, total, str(target))
        if result.errors:
            logger.warning("restore completed with %d errors: %s", len(result.errors), result.errors[:5])
        else:
            logger.info("restored snapshot %s: %d files to %s", snapshot_id, result.restored, result.destination)
        return result

    # ------------------------------------------------------------------ #
    def export_archive(
        self,
        snapshot_id: str,
        output: Path | str,
        *,
        categories: Iterable[str] = ("config", "home", "generated"),
        progress: ProgressFn | None = None,
        include_manifest: bool = True,
    ) -> Path:
        import json

        snapshot = self.db.get_snapshot(snapshot_id)
        if not snapshot:
            raise ValueError(f"Snapshot not found: {snapshot_id}")
        output = Path(output).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
        files = [
            file
            for file in self.db.files_for(snapshot_id)
            if file["category"] in set(categories)
        ]
        files.sort(key=lambda f: (f["category"], f["rel_path"]))
        total = len(files)
        suffix = output.name.lower()
        if suffix.endswith(".tar.zst") and self._zstd is not None:
            compressed = self._zstd.ZstdFile(str(output), "wb", level=6)
        elif suffix.endswith(".tar.zst"):
            output = output.with_suffix(".tar.gz")
            compressed = __import__("gzip").open(output, "wb", compresslevel=6)
        elif suffix.endswith(".tar.gz") or suffix.endswith(".tgz"):
            compressed = __import__("gzip").open(output, "wb", compresslevel=6)
        else:
            compressed = open(output, "wb")

        try:
            with compressed, tarfile.open(fileobj=compressed, mode="w|") as archive:
                prefix = f"distrohopper-{snapshot_id}"
                if include_manifest:
                    manifest = json.dumps(
                        {
                            "snapshot": snapshot.as_dict(),
                            "files": files,
                            "packages": self.db.packages_for(snapshot_id),
                        },
                        indent=2,
                        ensure_ascii=False,
                        default=str,
                    ).encode()
                    info = tarfile.TarInfo(f"{prefix}/manifest.json")
                    info.size = len(manifest)
                    info.mtime = int(time.time())
                    info.mode = 0o644
                    import io

                    archive.addfile(info, io.BytesIO(manifest))
                for index, file in enumerate(files, start=1):
                    category = file["category"]
                    rel = Path(file["rel_path"])
                    if rel.is_absolute() or ".." in rel.parts:
                        print(f"warning: skipping unsafe archive path: {rel}")
                        continue
                    if category == "generated":
                        arcname = f"{prefix}/{rel.as_posix()}"
                    else:
                        arcname = f"{prefix}/home/{rel.as_posix()}"
                    info = tarfile.TarInfo(arcname)
                    info.size = int(file["size"])
                    info.mode = int(file["mode"]) & 0o7777 or 0o644
                    info.mtime = int(float(file["mtime"]) or time.time())
                    info.uid = os.getuid()
                    info.gid = os.getgid()
                    info.uname = os.environ.get("USER", "")
                    try:
                        with self.objects.open(file["object_hash"]) as handle:
                            archive.addfile(info, handle)
                    except (OSError, FileNotFoundError) as exc:
                        # Skip unreadable objects but keep exporting the rest.
                        print(f"warning: {arcname}: {exc}")
                        continue
                    if index % 25 == 0 or index == total:
                        _progress(progress, "export", index, total, arcname)
        except BaseException:
            if output.exists() and output.stat().st_size == 0:
                try:
                    output.unlink()
                except OSError:
                    pass
            raise
        return output

    @property
    def _zstd(self):
        from . import objects

        return objects._zstd

    # ------------------------------------------------------------------ #
    def delete_snapshot(self, snapshot_id: str, *, collect: bool = False) -> int:
        with RepositoryLock(self.root):
            self.db.delete_snapshot(snapshot_id)
            directory = self.repo.snapshot_dir(snapshot_id)
            if directory.is_dir():
                shutil.rmtree(directory)
            freed = 0
            if collect:
                count, freed = self.objects.garbage_collect(self.db.referenced_hashes())
            return freed

    def verify(self, snapshot_id: str | None = None, progress: ProgressFn | None = None) -> dict[str, object]:
        if snapshot_id:
            hashes = {file["object_hash"] for file in self.db.files_for(snapshot_id)}
        else:
            hashes = self.db.referenced_hashes()
        def inner(current: int, total: int, detail: str) -> None:
            _progress(progress, "verify", current, total, detail)
        report = self.objects.integrity_report(hashes, progress=inner)
        report["snapshot_id"] = snapshot_id or "all"
        return report

    def garbage_collect(self, *, dry_run: bool = False) -> dict[str, Any]:
        with RepositoryLock(self.root):
            referenced = self.db.referenced_hashes()
            count, freed = self.objects.garbage_collect(referenced, dry_run=dry_run)
        return {"objects": count, "bytes": freed, "dry_run": dry_run}

    def stats(self) -> dict[str, Any]:
        db_stats = self.db.stats()
        obj_stats: ObjectStats = self.objects.stats()
        manifest_bytes = 0
        for manifest in self.repo.snapshots_dir.glob("*/manifest.json"):
            try:
                manifest_bytes += manifest.stat().st_size
            except OSError:
                pass
        db_bytes = 0
        for suffix in ("", "-wal", "-shm"):
            try:
                db_bytes += (self.repo.root / f"db.sqlite3{suffix}").stat().st_size
            except OSError:
                pass
        return {
            **db_stats,
            "objects": obj_stats.objects,
            "stored_bytes": obj_stats.stored_bytes,
            "manifest_bytes": manifest_bytes,
            "database_bytes": db_bytes,
            "physical_bytes": obj_stats.stored_bytes + manifest_bytes + db_bytes,
            "dedupe_ratio": (
                (db_stats.get("logical_bytes", 0) / obj_stats.stored_bytes)
                if obj_stats.stored_bytes
                else 0.0
            ),
            "compression": self.objects.compression,
            "repo_root": str(self.root),
        }

    # ------------------------------------------------------------------ #
    def export_database_json(self, snapshot_id: str, output: Path) -> Path:
        import json

        snapshot = self.db.get_snapshot(snapshot_id)
        if not snapshot:
            raise ValueError(f"Snapshot not found: {snapshot_id}")
        payload = {
            "snapshot": snapshot.as_dict(),
            "packages": self.db.packages_for(snapshot_id),
            "configs": self.db.configs_for(snapshot_id),
            "home": self.db.home_for(snapshot_id),
            "files": self.db.files_for(snapshot_id),
        }
        output = Path(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
        return output

    def backup_summary(self, snapshot: SnapshotRecord) -> str:
        parts = [
            human_size(snapshot.total_bytes),
            f"{snapshot.file_count} files",
            f"{snapshot.package_count} packages",
            f"{human_time(snapshot.created_at)}",
        ]
        if snapshot.kind == "rolling":
            parts.append(f"+{human_size(snapshot.new_bytes)} new")
        return " · ".join(parts)
