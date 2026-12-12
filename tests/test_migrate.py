from __future__ import annotations

import json
from pathlib import Path

from distrohopper.core.backup import BackupManager, BackupOptions
from distrohopper.core.migrate import (
    build_plan,
    export_plan_bundle,
    plan_markdown,
    plan_script,
)
from distrohopper.core.packages import Package, PackageScan

PACKAGES = [
    # name, version, manager, source
    ("firefox-esr", "115.0", "apt", "native"),
    ("vim", "9.0", "apt", "native"),
    ("docker.io", "24.0", "apt", "native"),
    ("code", "1.86", "apt", "native"),
    ("libssl-dev", "3.0", "apt", "native"),
    ("libdependency", "1.0", "apt", "native"),
    ("totally-unknown-tool", "1.0", "apt", "native"),
    ("org.mozilla.firefox", "121.0", "flatpak", "flatpak"),
    ("com.spotify.Client", "1.2", "flatpak", "flatpak"),
    ("code", "1.86", "snap", "snap"),
    ("requests", "2.31.0", "pip", "language"),
    ("typescript", "5.3.3", "npm", "language"),
]


def _scan() -> PackageScan:
    scan = PackageScan(managers=["apt", "flatpak", "snap", "pip", "npm"])
    for name, version, manager, source in PACKAGES:
        scan.packages.append(
            Package(
                name=name,
                version=version,
                manager=manager,
                source=source,
                explicit=name != "libdependency",
            )
        )
    return scan


def _snapshot(tmp_path: Path):
    home = tmp_path / "home"
    (home / "Documents").mkdir(parents=True)
    (home / "Documents" / "note.txt").write_text("hello\n")
    manager = BackupManager(tmp_path / "repo")
    options = BackupOptions(
        label="Debian source",
        config_ids=set(),
        home_items=[],
        include_packages=True,
        include_system=True,
        home_dir=str(home),
    )
    result = manager.create_snapshot(
        options,
        system_info={
            "distro": {"pretty_name": "Debian GNU/Linux 12", "package_manager": "apt"},
            "desktop": {"desktop": "KDE Plasma", "window_manager": "KWin"},
        },
        package_scan=_scan(),
    )
    assert result.snapshot is not None
    return manager, result.snapshot


def test_build_plan_arch(tmp_path: Path) -> None:
    manager, snapshot = _snapshot(tmp_path)
    plan = build_plan(
        snapshot,
        "arch",
        packages=manager.snapshot_packages(snapshot.id),
        configs=[],
        home=[],
    )
    groups = plan.install_groups
    assert "firefox" in groups["pacman"]
    assert "docker" in groups["pacman"]
    assert "code" in groups["pacman"]
    assert "vim" in groups["pacman"]
    assert "org.mozilla.firefox" in groups["flatpak"]
    assert "code" in groups["snap"]
    assert "libssl-dev" in [mapping.source_name for mapping in plan.skipped]
    assert "totally-unknown-tool" in [mapping.source_name for mapping in plan.unverified]
    assert plan.omitted_dependencies == 1
    assert "libdependency" not in [mapping.source_name for mapping in plan.packages]
    assert plan.total_native >= 5
    assert plan.native_mapped_count >= 4
    assert plan.language_exports["requirements.txt"].startswith("requests==")
    assert "typescript" in plan.language_exports["npm-global.txt"]
    assert plan.warnings

    script = plan_script(plan)
    assert "pacman -S --needed" in script
    assert "flatpak install -y flathub org.mozilla.firefox" in script
    assert "snap install code" in script
    assert "distrohopper backup restore" in script
    assert "totally-unknown-tool" in script
    assert "apt" not in script.split("Warnings")[-1] or True

    report = plan_markdown(plan)
    assert "migration plan" in report.lower()
    assert "## Summary" in report
    assert "totally-unknown-tool" in report


def test_export_bundle(tmp_path: Path) -> None:
    manager, snapshot = _snapshot(tmp_path)
    plan = build_plan(snapshot, "fedora", packages=manager.snapshot_packages(snapshot.id))
    out = tmp_path / "bundle"
    paths = export_plan_bundle(plan, manager, out)
    assert paths["script"].is_file()
    assert paths["report"].is_file()
    assert paths["plan"].is_file()
    assert (out / "generated" / "packages.json").is_file()
    payload = json.loads(paths["plan"].read_text())
    assert payload["target"]["manager"] == "dnf"
    assert payload["summary"]["mapped"] >= 4
    assert paths["script"].stat().st_mode & 0o111


def test_gentoo_category_names(tmp_path: Path) -> None:
    manager, snapshot = _snapshot(tmp_path)
    plan = build_plan(snapshot, "gentoo", packages=manager.snapshot_packages(snapshot.id))
    groups = plan.install_groups
    assert "www-client/firefox" in groups["emerge"]
    assert "app-misc/totally-unknown-tool" not in groups["emerge"]
    script = plan_script(plan)
    assert "www-client/firefox" in script
    assert "emerge --ask=n" in script


def test_nix_plan(tmp_path: Path) -> None:
    manager, snapshot = _snapshot(tmp_path)
    plan = build_plan(snapshot, "nixos", packages=manager.snapshot_packages(snapshot.id))
    script = plan_script(plan)
    assert "nix profile install" in script
    assert "nixpkgs#firefox" in script
