"""SQLite-backed catalog for snapshots, packages, configs and files."""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from .. import __version__
from ..util import atomic_write_json, ensure_dir, now_iso, read_json

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS snapshots (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    label TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'full',
    parent_id TEXT,
    system_json TEXT NOT NULL DEFAULT '{}',
    package_count INTEGER NOT NULL DEFAULT 0,
    config_count INTEGER NOT NULL DEFAULT 0,
    file_count INTEGER NOT NULL DEFAULT 0,
    total_bytes INTEGER NOT NULL DEFAULT 0,
    new_bytes INTEGER NOT NULL DEFAULT 0,
    options_json TEXT NOT NULL DEFAULT '{}',
    note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS packages (
    snapshot_id TEXT NOT NULL,
    name TEXT NOT NULL,
    version TEXT NOT NULL DEFAULT '',
    manager TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'native',
    arch TEXT NOT NULL DEFAULT '',
    explicit INTEGER NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT '',
    origin TEXT NOT NULL DEFAULT '',
    size INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (snapshot_id, name, manager)
);
CREATE INDEX IF NOT EXISTS idx_packages_snapshot ON packages(snapshot_id);
CREATE INDEX IF NOT EXISTS idx_packages_name ON packages(name);
CREATE TABLE IF NOT EXISTS files (
    snapshot_id TEXT NOT NULL,
    path TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    object_hash TEXT NOT NULL,
    size INTEGER NOT NULL DEFAULT 0,
    mode INTEGER NOT NULL DEFAULT 0,
    mtime REAL NOT NULL DEFAULT 0,
    category TEXT NOT NULL DEFAULT 'config',
    entry_id TEXT NOT NULL DEFAULT '',
    home_group TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (snapshot_id, path)
);
CREATE INDEX IF NOT EXISTS idx_files_snapshot ON files(snapshot_id);
CREATE INDEX IF NOT EXISTS idx_files_hash ON files(object_hash);
CREATE TABLE IF NOT EXISTS configs (
    snapshot_id TEXT NOT NULL,
    catalog_id TEXT NOT NULL,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    present INTEGER NOT NULL DEFAULT 0,
    file_count INTEGER NOT NULL DEFAULT 0,
    total_bytes INTEGER NOT NULL DEFAULT 0,
    sensitive INTEGER NOT NULL DEFAULT 0,
    paths_json TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (snapshot_id, catalog_id)
);
CREATE TABLE IF NOT EXISTS home_selection (
    snapshot_id TEXT NOT NULL,
    path TEXT NOT NULL,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    selected INTEGER NOT NULL DEFAULT 0,
    file_count INTEGER NOT NULL DEFAULT 0,
    total_bytes INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (snapshot_id, path)
);
"""


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


@dataclass
class SnapshotRecord:
    id: str
    created_at: str
    label: str
    kind: str = "full"
    parent_id: str | None = None
    system: dict[str, Any] = field(default_factory=dict)
    package_count: int = 0
    config_count: int = 0
    file_count: int = 0
    total_bytes: int = 0
    new_bytes: int = 0
    options: dict[str, Any] = field(default_factory=dict)
    note: str = ""

    @property
    def created_datetime(self) -> datetime:
        try:
            return datetime.fromisoformat(self.created_at)
        except ValueError:
            return datetime.now()

    @property
    def distro_name(self) -> str:
        return (self.system.get("distro") or {}).get("pretty_name", "") or ""

    @property
    def desktop_name(self) -> str:
        return (self.system.get("desktop") or {}).get("desktop", "") or ""

    @property
    def manager(self) -> str:
        return (self.system.get("distro") or {}).get("package_manager", "") or ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "created_at": self.created_at,
            "label": self.label,
            "kind": self.kind,
            "parent_id": self.parent_id,
            "system": self.system,
            "package_count": self.package_count,
            "config_count": self.config_count,
            "file_count": self.file_count,
            "total_bytes": self.total_bytes,
            "new_bytes": self.new_bytes,
            "options": self.options,
            "note": self.note,
        }

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "SnapshotRecord":
        return cls(
            id=row["id"],
            created_at=row["created_at"],
            label=row["label"],
            kind=row["kind"],
            parent_id=row["parent_id"],
            system=_load_json(row["system_json"]),
            package_count=row["package_count"],
            config_count=row["config_count"],
            file_count=row["file_count"],
            total_bytes=row["total_bytes"],
            new_bytes=row["new_bytes"],
            options=_load_json(row["options_json"]),
            note=row["note"],
        )


def _load_json(text: str | None) -> dict[str, Any]:
    try:
        value = json.loads(text or "{}")
        return value if isinstance(value, dict) else {}
    except ValueError:
        return {}


class RepositoryDB:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._local = threading.local()
        self._write_lock = threading.RLock()

    # ------------------------------------------------------------------ #
    def connect(self) -> sqlite3.Connection:
        connection = getattr(self._local, "connection", None)
        if connection is None:
            connection = sqlite3.connect(str(self.path), timeout=30, check_same_thread=False)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute("PRAGMA foreign_keys=ON")
            self._local.connection = connection
        return connection

    def close(self) -> None:
        connection = getattr(self._local, "connection", None)
        if connection is not None:
            connection.close()
            self._local.connection = None

    def init_schema(self) -> None:
        connection = self.connect()
        with self._write_lock, connection:
            connection.executescript(SCHEMA)
            connection.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
            connection.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES('created_with', ?)",
                (__version__,),
            )

    # ------------------------------------------------------------------ #
    def get_meta(self, key: str, default: str | None = None) -> str | None:
        row = self.connect().execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_meta(self, key: str, value: str) -> None:
        connection = self.connect()
        with self._write_lock, connection:
            connection.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )

    # ------------------------------------------------------------------ #
    def add_snapshot(self, snapshot: SnapshotRecord) -> None:
        connection = self.connect()
        with self._write_lock, connection:
            connection.execute(
                """INSERT INTO snapshots
                   (id, created_at, label, kind, parent_id, system_json, package_count,
                    config_count, file_count, total_bytes, new_bytes, options_json, note)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    snapshot.id,
                    snapshot.created_at,
                    snapshot.label,
                    snapshot.kind,
                    snapshot.parent_id,
                    _json(snapshot.system),
                    snapshot.package_count,
                    snapshot.config_count,
                    snapshot.file_count,
                    snapshot.total_bytes,
                    snapshot.new_bytes,
                    _json(snapshot.options),
                    snapshot.note,
                ),
            )

    def update_snapshot_counts(self, snapshot_id: str, **counts: int) -> None:
        allowed = {"package_count", "config_count", "file_count", "total_bytes", "new_bytes"}
        updates = {key: value for key, value in counts.items() if key in allowed}
        if not updates:
            return
        connection = self.connect()
        clause = ", ".join(f"{key}=?" for key in updates)
        with self._write_lock, connection:
            connection.execute(
                f"UPDATE snapshots SET {clause} WHERE id=?",
                (*updates.values(), snapshot_id),
            )

    def get_snapshot(self, snapshot_id: str) -> SnapshotRecord | None:
        row = self.connect().execute("SELECT * FROM snapshots WHERE id=?", (snapshot_id,)).fetchone()
        return SnapshotRecord.from_row(row) if row else None

    def latest_snapshot(self) -> SnapshotRecord | None:
        row = self.connect().execute(
            "SELECT * FROM snapshots ORDER BY created_at DESC, rowid DESC LIMIT 1"
        ).fetchone()
        return SnapshotRecord.from_row(row) if row else None

    def list_snapshots(self) -> list[SnapshotRecord]:
        rows = self.connect().execute(
            "SELECT * FROM snapshots ORDER BY created_at DESC, rowid DESC"
        ).fetchall()
        return [SnapshotRecord.from_row(row) for row in rows]

    def delete_snapshot(self, snapshot_id: str) -> None:
        connection = self.connect()
        with self._write_lock, connection:
            for table in ("packages", "files", "configs", "home_selection", "snapshots"):
                connection.execute(f"DELETE FROM {table} WHERE {'id' if table == 'snapshots' else 'snapshot_id'}=?", (snapshot_id,))

    # ------------------------------------------------------------------ #
    def add_packages(self, snapshot_id: str, packages: Iterable[dict[str, Any]]) -> None:
        rows = [
            (
                snapshot_id,
                item.get("name", ""),
                str(item.get("version", "")),
                item.get("manager", ""),
                item.get("source", "native"),
                item.get("arch", ""),
                int(item.get("explicit", 0) or 0),
                item.get("description", "") or "",
                item.get("origin", "") or "",
                int(item.get("size", 0) or 0),
            )
            for item in packages
            if item.get("name")
        ]
        if not rows:
            return
        connection = self.connect()
        with self._write_lock, connection:
            connection.executemany(
                """INSERT OR REPLACE INTO packages
                   (snapshot_id, name, version, manager, source, arch, explicit, description, origin, size)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                rows,
            )

    def packages_for(self, snapshot_id: str) -> list[dict[str, Any]]:
        rows = self.connect().execute(
            "SELECT * FROM packages WHERE snapshot_id=? ORDER BY source, manager, name COLLATE NOCASE",
            (snapshot_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def package_managers_for(self, snapshot_id: str) -> dict[str, int]:
        rows = self.connect().execute(
            "SELECT manager, COUNT(*) AS count FROM packages WHERE snapshot_id=? GROUP BY manager",
            (snapshot_id,),
        ).fetchall()
        return {row["manager"]: row["count"] for row in rows}

    def target_names(self, snapshot_id: str, manager: str) -> set[str]:
        rows = self.connect().execute(
            "SELECT name FROM packages WHERE snapshot_id=? AND manager=?",
            (snapshot_id, manager),
        ).fetchall()
        return {row["name"] for row in rows}

    # ------------------------------------------------------------------ #
    def add_files(self, snapshot_id: str, files: Iterable[dict[str, Any]]) -> None:
        rows = [
            (
                snapshot_id,
                item["path"],
                item["rel_path"],
                item["object_hash"],
                int(item.get("size", 0) or 0),
                int(item.get("mode", 0) or 0),
                float(item.get("mtime", 0) or 0),
                item.get("category", "config"),
                item.get("entry_id", ""),
                item.get("home_group", ""),
            )
            for item in files
        ]
        if not rows:
            return
        connection = self.connect()
        with self._write_lock, connection:
            connection.executemany(
                """INSERT OR REPLACE INTO files
                   (snapshot_id, path, rel_path, object_hash, size, mode, mtime, category, entry_id, home_group)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                rows,
            )

    def files_for(self, snapshot_id: str, *, category: str | None = None, entry_id: str | None = None) -> list[dict[str, Any]]:
        clauses = ["snapshot_id=?"]
        params: list[Any] = [snapshot_id]
        if category:
            clauses.append("category=?")
            params.append(category)
        if entry_id:
            clauses.append("entry_id=?")
            params.append(entry_id)
        rows = self.connect().execute(
            f"SELECT * FROM files WHERE {' AND '.join(clauses)} ORDER BY path",
            params,
        ).fetchall()
        return [dict(row) for row in rows]

    def count_files(self, snapshot_id: str, category: str | None = None) -> int:
        if category:
            row = self.connect().execute(
                "SELECT COUNT(*) AS c FROM files WHERE snapshot_id=? AND category=?",
                (snapshot_id, category),
            ).fetchone()
        else:
            row = self.connect().execute(
                "SELECT COUNT(*) AS c FROM files WHERE snapshot_id=?", (snapshot_id,)
            ).fetchone()
        return int(row["c"]) if row else 0

    def file_lookup(self, snapshot_id: str) -> dict[str, tuple[str, int, float]]:
        """Return path -> (object_hash, size, mtime) for incremental reuse."""
        rows = self.connect().execute(
            "SELECT path, object_hash, size, mtime FROM files WHERE snapshot_id=?",
            (snapshot_id,),
        ).fetchall()
        return {row["path"]: (row["object_hash"], row["size"], row["mtime"]) for row in rows}

    def referenced_hashes(self) -> set[str]:
        rows = self.connect().execute("SELECT DISTINCT object_hash FROM files").fetchall()
        return {row["object_hash"] for row in rows}

    def all_file_paths(self) -> dict[str, dict[str, Any]]:
        rows = self.connect().execute("SELECT * FROM files").fetchall()
        return {row["path"]: dict(row) for row in rows}

    # ------------------------------------------------------------------ #
    def add_configs(self, snapshot_id: str, configs: Iterable[dict[str, Any]]) -> None:
        rows = [
            (
                snapshot_id,
                item["catalog_id"],
                item.get("name", ""),
                item.get("category", ""),
                int(bool(item.get("present", True))),
                int(item.get("file_count", 0) or 0),
                int(item.get("total_bytes", 0) or 0),
                int(bool(item.get("sensitive", False))),
                _json(item.get("paths", [])),
            )
            for item in configs
        ]
        if not rows:
            return
        connection = self.connect()
        with self._write_lock, connection:
            connection.executemany(
                """INSERT OR REPLACE INTO configs
                   (snapshot_id, catalog_id, name, category, present, file_count, total_bytes, sensitive, paths_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                rows,
            )

    def configs_for(self, snapshot_id: str) -> list[dict[str, Any]]:
        rows = self.connect().execute(
            "SELECT * FROM configs WHERE snapshot_id=? ORDER BY category, name",
            (snapshot_id,),
        ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            try:
                item["paths"] = json.loads(item.pop("paths_json") or "[]")
            except ValueError:
                item["paths"] = []
            result.append(item)
        return result

    def add_home_selection(self, snapshot_id: str, items: Iterable[dict[str, Any]]) -> None:
        rows = [
            (
                snapshot_id,
                item["path"],
                item.get("name", ""),
                item.get("category", ""),
                int(bool(item.get("selected", True))),
                int(item.get("file_count", 0) or 0),
                int(item.get("total_bytes", 0) or 0),
            )
            for item in items
        ]
        if not rows:
            return
        connection = self.connect()
        with self._write_lock, connection:
            connection.executemany(
                """INSERT OR REPLACE INTO home_selection
                   (snapshot_id, path, name, category, selected, file_count, total_bytes)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                rows,
            )

    def home_for(self, snapshot_id: str) -> list[dict[str, Any]]:
        rows = self.connect().execute(
            "SELECT * FROM home_selection WHERE snapshot_id=? ORDER BY category, name",
            (snapshot_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------ #
    def stats(self) -> dict[str, Any]:
        snapshots = self.connect().execute("SELECT COUNT(*) AS c FROM snapshots").fetchone()["c"]
        packages = self.connect().execute("SELECT COUNT(*) AS c FROM packages").fetchone()["c"]
        files = self.connect().execute("SELECT COUNT(*) AS c FROM files").fetchone()["c"]
        logical = self.connect().execute("SELECT COALESCE(SUM(size),0) AS s FROM files").fetchone()["s"]
        return {
            "snapshots": snapshots,
            "packages": packages,
            "file_references": files,
            "logical_bytes": logical,
        }

    def vacuum(self) -> None:
        connection = self.connect()
        with self._write_lock:
            connection.execute("VACUUM")

    def checkpoint(self) -> None:
        """Flush the WAL before copying a repository to another location."""
        connection = self.connect()
        with self._write_lock:
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")


class Repository:
    """A DistroHopper repository: database + object store + snapshot manifests."""

    def __init__(self, root: Path):
        self.root = Path(root).expanduser().resolve()
        self.db = RepositoryDB(self.root / "db.sqlite3")
        self.snapshots_dir = self.root / "snapshots"
        self.exports_dir = self.root / "exports"
        self.manifest_path = self.root / "distrohopper.json"

    def initialize(self) -> "Repository":
        ensure_dir(self.root)
        ensure_dir(self.snapshots_dir)
        ensure_dir(self.exports_dir)
        ensure_dir(self.root / "objects")
        self.db.init_schema()
        try:
            repository_version = int(self.db.get_meta("schema_version") or SCHEMA_VERSION)
        except ValueError:
            repository_version = SCHEMA_VERSION
        if repository_version > SCHEMA_VERSION:
            raise RuntimeError(
                f"This repository uses schema {repository_version}, but this version of "
                f"DistroHopper supports schema {SCHEMA_VERSION}. Update DistroHopper first."
            )
        if not self.manifest_path.exists():
            atomic_write_json(
                self.manifest_path,
                {
                    "format": "distrohopper-repository",
                    "version": 1,
                    "created_at": now_iso(),
                    "app_version": __version__,
                    "description": "Portable DistroHopper desktop backup repository",
                },
            )
        return self

    @property
    def exists(self) -> bool:
        return (self.root / "db.sqlite3").is_file()

    @property
    def objects_dir(self) -> Path:
        return self.root / "objects"

    def snapshot_dir(self, snapshot_id: str) -> Path:
        return self.snapshots_dir / snapshot_id

    def manifest_for(self, snapshot_id: str) -> Path:
        return self.snapshot_dir(snapshot_id) / "manifest.json"

    def write_manifest(self, snapshot: SnapshotRecord, packages: list[dict[str, Any]], configs: list[dict[str, Any]], files: list[dict[str, Any]], home_items: list[dict[str, Any]]) -> Path:
        directory = ensure_dir(self.snapshot_dir(snapshot.id))
        payload = {
            "format": "distrohopper-snapshot",
            "version": 1,
            "snapshot": snapshot.as_dict(),
            "packages": packages,
            "configs": configs,
            "home": home_items,
            "files": files,
        }
        path = directory / "manifest.json"
        atomic_write_json(path, payload)
        return path

    def read_manifest(self, snapshot_id: str) -> dict[str, Any] | None:
        path = self.manifest_for(snapshot_id)
        if not path.is_file():
            return None
        return read_json(path)

    def import_manifest(self, path: Path) -> SnapshotRecord:
        """Import a snapshot manifest from another repository (portable restore)."""
        payload = read_json(path, default=None)
        if not isinstance(payload, dict) or payload.get("format") != "distrohopper-snapshot":
            raise ValueError(f"Not a DistroHopper snapshot manifest: {path}")
        raw = payload.get("snapshot", {})
        snapshot = SnapshotRecord(
            id=raw.get("id") or "",
            created_at=raw.get("created_at", now_iso()),
            label=raw.get("label", "imported"),
            kind=raw.get("kind", "full"),
            parent_id=raw.get("parent_id"),
            system=raw.get("system", {}),
            package_count=int(raw.get("package_count", 0) or 0),
            config_count=int(raw.get("config_count", 0) or 0),
            file_count=int(raw.get("file_count", 0) or 0),
            total_bytes=int(raw.get("total_bytes", 0) or 0),
            new_bytes=int(raw.get("new_bytes", 0) or 0),
            options=raw.get("options", {}),
            note=raw.get("note", ""),
        )
        if not snapshot.id:
            from ..util import short_id

            snapshot.id = short_id(12)
        self.db.add_snapshot(snapshot)
        self.db.add_packages(snapshot.id, payload.get("packages", []))
        self.db.add_configs(snapshot.id, payload.get("configs", []))
        self.db.add_home_selection(snapshot.id, payload.get("home", []))
        self.db.add_files(snapshot.id, payload.get("files", []))
        return snapshot

    def copy_to(self, root: Path | str) -> "Repository":
        """Consistently copy database, objects and manifests to a new root."""
        import shutil

        target = Repository(Path(root)).initialize()
        self.db.checkpoint()
        source_connection = self.db.connect()
        target_connection = sqlite3.connect(str(target.root / "db.sqlite3"))
        try:
            source_connection.backup(target_connection)
            target_connection.commit()
        finally:
            target_connection.close()
        for source_dir, target_dir, ignore in (
            (self.objects_dir, target.objects_dir, shutil.ignore_patterns(".tmp")),
            (self.snapshots_dir, target.snapshots_dir, None),
            (self.exports_dir, target.exports_dir, None),
        ):
            if source_dir.is_dir():
                shutil.copytree(source_dir, target_dir, dirs_exist_ok=True, ignore=ignore)
        if self.manifest_path.is_file():
            shutil.copy2(self.manifest_path, target.manifest_path)
        return target

    def close(self) -> None:
        self.db.close()
