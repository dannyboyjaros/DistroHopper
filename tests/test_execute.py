from __future__ import annotations

from pathlib import Path

from distrohopper.core.backup import BackupManager, BackupOptions
from distrohopper.core.execute import ExecutionOptions, MigrationExecutor, current_target_id
from distrohopper.core.migrate import build_plan
from distrohopper.core.packages import Package, PackageScan


def _plan(tmp_path: Path):
    scan = PackageScan(managers=["apt"])
    for name, version in (("firefox-esr", "115"), ("vim", "9"), ("docker.io", "24")):
        scan.packages.append(
            Package(name=name, version=version, manager="apt", source="native", explicit=True)
        )
    manager = BackupManager(tmp_path / "repo")
    result = manager.create_snapshot(
        BackupOptions(label="source", config_ids=set(), home_items=[], include_system=False),
        package_scan=scan,
        system_info={"distro": {"pretty_name": "Test"}, "desktop": {}},
    )
    assert result.snapshot is not None
    plan = build_plan(result.snapshot, "arch", packages=manager.snapshot_packages(result.snapshot.id))
    return manager, plan


def test_dry_run_executor_builds_commands(tmp_path: Path) -> None:
    manager, plan = _plan(tmp_path)
    executor = MigrationExecutor(plan, manager, ExecutionOptions(dry_run=True))
    result = executor.run()
    assert result.ok
    assert result.dry_run
    assert result.native_installed == 3
    combined = "\n".join(result.commands)
    assert "pacman -S --needed --noconfirm" in combined
    assert "firefox" in combined
    assert result.config_files == 0


def test_current_target_mapping() -> None:
    assert current_target_id({"distro": {"id": "ubuntu", "family": "debian"}}) == "ubuntu"
    assert current_target_id({"distro": {"id": "bazzite", "family": "fedora"}}) == "fedora"
    assert current_target_id(None) is None
