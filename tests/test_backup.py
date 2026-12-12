from __future__ import annotations

import gzip
import json
import tarfile
from pathlib import Path

try:
    from compression import zstd
except ImportError:  # Python < 3.14
    zstd = None

from distrohopper.core.backup import BackupManager, BackupOptions
from distrohopper.core.configs import scan_configs
from distrohopper.core.homefiles import DEFAULT_EXCLUDES, scan_home
from distrohopper.core.packages import PackageScan
from distrohopper.util import human_size


def _make_home(root: Path) -> Path:
    (root / ".config" / "kitty").mkdir(parents=True)
    (root / ".config" / "kitty" / "kitty.conf").write_text("font_size 12\n")
    (root / ".config" / "kitty" / "theme.conf").write_text("bg #111111\n")
    (root / ".bashrc").write_text("export EDITOR=nvim\nalias ll='ls -l'\n")
    (root / "Documents").mkdir()
    (root / "Documents" / "notes.txt").write_text("a note\n" * 100)
    (root / "Documents" / "node_modules").mkdir()
    (root / "Documents" / "node_modules" / "junk.js").write_text("junk")
    (root / "Downloads").mkdir()
    (root / "Downloads" / "large.bin").write_bytes(b"x" * 5000)
    return root


def _prepare(home: Path):
    scans = scan_configs(only=["shell-bash", "terminal-kitty"], home=home)
    home_scan = scan_home(home=home, custom_paths=[])
    documents = [item for item in home_scan.items if item.name == "Documents"]
    options = BackupOptions(
        label="Test checkpoint",
        config_ids={"shell-bash", "terminal-kitty"},
        home_items=documents,
        excludes=list(DEFAULT_EXCLUDES),
        include_packages=False,
        include_system=False,
        home_dir=str(home),
    )
    return scans, home_scan, options


def test_create_rolling_restore_export(tmp_path: Path) -> None:
    home = _make_home(tmp_path / "home")
    scans, home_scan, options = _prepare(home)
    manager = BackupManager(tmp_path / "repo")
    first = manager.create_snapshot(
        options,
        config_scans=scans,
        system_info={"distro": {"pretty_name": "Test Linux"}, "desktop": {"desktop": "KDE Plasma"}},
        package_scan=PackageScan(),
    )
    assert first.ok and first.snapshot is not None
    snapshot = first.snapshot
    assert snapshot.kind == "full"
    assert snapshot.file_count == 5  # bashrc, two kitty files, one document + generated README
    assert snapshot.package_count == 0
    files = manager.snapshot_files(snapshot.id)
    paths = {Path(item["rel_path"]).as_posix() for item in files}
    assert ".bashrc" in paths
    assert "Documents/notes.txt" in paths
    assert not any("node_modules" in path for path in paths)
    assert manager.repo.manifest_for(snapshot.id).is_file()

    stats = manager.stats()
    assert stats["snapshots"] == 1
    assert stats["objects"] > 0
    assert stats["dedupe_ratio"] >= 0

    # Rolling update reuses all objects and adds a new changed file.
    scans2 = scan_configs(only=["shell-bash", "terminal-kitty"], home=home)
    options2 = BackupOptions.from_dict(options.as_dict())
    options2.label = "Rolling update"
    second = manager.update_snapshot(
        snapshot.id,
        options=options2,
        config_scans=scans2,
        system_info={"distro": {"pretty_name": "Test Linux"}},
        package_scan=PackageScan(),
    )
    assert second.snapshot is not None
    assert second.snapshot.kind == "rolling"
    assert second.snapshot.parent_id == snapshot.id
    assert second.reused_files >= 3
    assert second.new_bytes == 0 or second.new_bytes < 4096

    (home / "Documents" / "notes.txt").write_text("changed note\n")
    scans3 = scan_configs(only=["shell-bash", "terminal-kitty"], home=home)
    third = manager.update_snapshot(
        second.snapshot.id,
        options=options2,
        config_scans=scans3,
        system_info={"distro": {"pretty_name": "Test Linux"}},
        package_scan=PackageScan(),
    )
    assert third.snapshot is not None
    assert third.new_objects >= 1
    assert manager.latest_snapshot().id == third.snapshot.id

    # Restore into a staging folder.
    destination = tmp_path / "restore"
    restore = manager.restore(third.snapshot.id, destination=destination)
    assert restore.errors == []
    assert (destination / ".bashrc").read_text().startswith("export EDITOR")
    assert (destination / "Documents" / "notes.txt").read_text() == "changed note\n"
    assert (destination / ".config" / "kitty" / "kitty.conf").read_text() == "font_size 12\n"
    assert not (destination / "Documents" / "node_modules").exists()
    assert (destination / "generated" / "README.txt").is_file()

    # Dry run does not write.
    dry_dest = tmp_path / "dry"
    dry = manager.restore(third.snapshot.id, destination=dry_dest, dry_run=True)
    assert dry.restored >= 4
    assert not dry_dest.exists()

    # Archive export.
    archive = manager.export_archive(third.snapshot.id, tmp_path / "backup.tar.zst")
    assert archive.is_file()
    if zstd is not None:
        compressed = zstd.ZstdFile(str(archive), "rb")
    else:
        compressed = gzip.open(archive, "rb")
    with compressed, tarfile.open(fileobj=compressed, mode="r|") as tar:
        names = {member.name for member in tar}
    assert any(name.endswith("/home/.bashrc") for name in names)
    assert any(name.endswith("/generated/dconf.ini") for name in names) is False
    assert any(name.endswith("/manifest.json") for name in names)

    # Integrity verification.
    report = manager.verify()
    assert report["missing"] == 0
    assert report["corrupt"] == 0

    # Delete the rolling snapshots and garbage collect.
    manager.delete_snapshot(third.snapshot.id, collect=False)
    manager.delete_snapshot(second.snapshot.id, collect=True)
    assert len(manager.list_snapshots()) == 1
    assert manager.get_snapshot(third.snapshot.id) is None


def test_restore_skips_existing_without_overwrite(tmp_path: Path) -> None:
    home = _make_home(tmp_path / "home")
    scans, home_scan, options = _prepare(home)
    manager = BackupManager(tmp_path / "repo")
    result = manager.create_snapshot(options, config_scans=scans, system_info={}, package_scan=PackageScan())
    assert result.snapshot is not None
    destination = tmp_path / "restore"
    destination.mkdir()
    (destination / ".bashrc").write_text("existing\n")
    restore = manager.restore(result.snapshot.id, destination=destination)
    assert restore.skipped == 1
    assert (destination / ".bashrc").read_text() == "existing\n"
    restore2 = manager.restore(result.snapshot.id, destination=destination, overwrite=True)
    assert restore2.skipped == 0
    assert restore2.safety_dir is not None
    assert (restore2.safety_dir / ".bashrc").read_text() == "existing\n"
    assert (destination / ".bashrc").read_text().startswith("export EDITOR")


def test_repository_copy_is_consistent(tmp_path: Path) -> None:
    home = _make_home(tmp_path / "home")
    scans, _home_scan, options = _prepare(home)
    manager = BackupManager(tmp_path / "repo")
    result = manager.create_snapshot(options, config_scans=scans, system_info={}, package_scan=PackageScan())
    assert result.snapshot is not None
    copied_root = manager.copy_repository(tmp_path / "repo-copy")
    copied = BackupManager(copied_root)
    assert [snapshot.id for snapshot in copied.list_snapshots()] == [result.snapshot.id]
    destination = tmp_path / "copy-restore"
    restored = copied.restore(result.snapshot.id, destination=destination)
    assert restored.errors == []
    assert (destination / "Documents" / "notes.txt").is_file()
    assert copied.verify()["missing"] == 0


def test_restore_rejects_path_traversal(tmp_path: Path) -> None:
    home = _make_home(tmp_path / "home")
    scans, _home_scan, options = _prepare(home)
    manager = BackupManager(tmp_path / "repo")
    result = manager.create_snapshot(options, config_scans=scans, system_info={}, package_scan=PackageScan())
    assert result.snapshot is not None
    connection = manager.db.connect()
    with connection:
        connection.execute(
            "UPDATE files SET rel_path=? WHERE snapshot_id=? AND category='config'",
            ("../../escaped-file", result.snapshot.id),
        )
    destination = tmp_path / "restore"
    restore = manager.restore(result.snapshot.id, destination=destination)
    assert restore.errors
    assert not (tmp_path / "escaped-file").exists()
    assert not (destination.parent / "escaped-file").exists()


def test_missing_object_is_reported(tmp_path: Path) -> None:
    home = _make_home(tmp_path / "home")
    scans, _home_scan, options = _prepare(home)
    manager = BackupManager(tmp_path / "repo")
    result = manager.create_snapshot(options, config_scans=scans, system_info={}, package_scan=PackageScan())
    assert result.snapshot is not None
    files = manager.snapshot_files(result.snapshot.id)
    digest = files[0]["object_hash"]
    path = manager.objects.existing_path(digest)
    assert path is not None
    path.unlink()
    report = manager.verify(result.snapshot.id)
    assert report["missing"] >= 1
