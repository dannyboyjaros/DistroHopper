"""Migration planning: map packages and configuration onto a target distribution."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..util import human_size, now_iso
from .database import SnapshotRecord
from .pkgmap import (
    CONFIDENCE_LABEL,
    LANGUAGE_MANAGERS,
    NATIVE_MANAGERS,
    Mapping,
    PackageMap,
    distro_by_id,
    load_package_map,
    search_command,
)

LANGUAGE_FILES = {
    "pip": "requirements.txt",
    "npm": "npm-global.txt",
    "cargo": "cargo-installed.txt",
    "gem": "gems.txt",
}


@dataclass
class ConfigPlanItem:
    catalog_id: str
    name: str
    category: str
    file_count: int
    total_bytes: int
    sensitive: bool
    present: bool
    action: str
    note: str = ""


@dataclass
class MigrationPlan:
    snapshot: SnapshotRecord
    target_id: str
    target_name: str
    target_family: str
    target_manager: str
    generated_at: str = field(default_factory=now_iso)
    packages: list[Mapping] = field(default_factory=list)
    configs: list[ConfigPlanItem] = field(default_factory=list)
    home: list[dict[str, Any]] = field(default_factory=list)
    language_exports: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    notes: str = ""
    target_notes: str = ""
    desktop_notes: str = ""
    options: dict[str, Any] = field(default_factory=dict)
    source_packages: list[dict[str, Any]] = field(default_factory=list)
    config_archive_note: str = ""
    omitted_dependencies: int = 0

    # ------------------------------------------------------------------ #
    @property
    def install_groups(self) -> dict[str, list[str]]:
        groups: dict[str, list[str]] = {}
        for mapping in self.packages:
            if not mapping.mapped or not mapping.target_name:
                continue
            if mapping.confidence == "skipped":
                continue
            groups.setdefault(mapping.target_manager, [])
            for target in [mapping.target_name, *mapping.alternatives]:
                if target and target not in groups[mapping.target_manager]:
                    groups[mapping.target_manager].append(target)
        for manager in groups:
            groups[manager].sort()
        return groups

    @property
    def skipped(self) -> list[Mapping]:
        return [m for m in self.packages if m.confidence in ("skipped",)]

    @property
    def unknown(self) -> list[Mapping]:
        return [m for m in self.packages if m.confidence in ("unknown",) and m.source_manager in NATIVE_MANAGERS]

    @property
    def unverified(self) -> list[Mapping]:
        return [m for m in self.packages if m.confidence in ("same-name", "fuzzy")]

    @property
    def flatpak_mappings(self) -> list[Mapping]:
        return [m for m in self.packages if m.target_manager == "flatpak"]

    @property
    def snap_mappings(self) -> list[Mapping]:
        return [m for m in self.packages if m.target_manager == "snap"]

    @property
    def language_mappings(self) -> list[Mapping]:
        return [m for m in self.packages if m.target_manager in LANGUAGE_MANAGERS]

    def confidence_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for mapping in self.packages:
            if mapping.target_manager in LANGUAGE_MANAGERS:
                continue
            counts[mapping.confidence] = counts.get(mapping.confidence, 0) + 1
        return counts

    @property
    def mapped_count(self) -> int:
        return sum(
            1
            for mapping in self.packages
            if mapping.mapped and mapping.target_manager not in LANGUAGE_MANAGERS
        )

    @property
    def total_native(self) -> int:
        return sum(
            1
            for mapping in self.packages
            if mapping.source_manager in NATIVE_MANAGERS and mapping.confidence != "skipped"
        )

    @property
    def native_mapped_count(self) -> int:
        return sum(
            1
            for mapping in self.packages
            if mapping.source_manager in NATIVE_MANAGERS and mapping.mapped
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "snapshot_id": self.snapshot.id,
            "snapshot_label": self.snapshot.label,
            "target": {
                "id": self.target_id,
                "name": self.target_name,
                "family": self.target_family,
                "manager": self.target_manager,
            },
            "generated_at": self.generated_at,
            "summary": {
                "mapped": self.mapped_count,
                "unknown": len(self.unknown),
                "skipped": len(self.skipped),
                "omitted_dependencies": self.omitted_dependencies,
                "flatpak": len(self.flatpak_mappings),
                "snap": len(self.snap_mappings),
                "language": len(self.language_mappings),
                "configs": len(self.configs),
                "home_items": len(self.home),
            },
            "packages": [mapping.as_dict() for mapping in self.packages],
            "configs": [item.__dict__ for item in self.configs],
            "home": self.home,
            "warnings": self.warnings,
            "install_groups": self.install_groups,
        }


def build_plan(
    snapshot: SnapshotRecord,
    target_id: str,
    *,
    packages: list[dict[str, Any]] | None = None,
    configs: list[dict[str, Any]] | None = None,
    home: list[dict[str, Any]] | None = None,
    package_map: PackageMap | None = None,
    include_flatpak: bool = True,
    include_snap: bool = True,
    include_language: bool = True,
    include_dev: bool = False,
    include_dependencies: bool = False,
    target_index: set[str] | None = None,
) -> MigrationPlan:
    package_map = package_map or load_package_map()
    target = distro_by_id(target_id)
    if not target:
        raise ValueError(f"Unknown target distribution: {target_id}")
    target_manager = target.get("manager", "")
    plan = MigrationPlan(
        snapshot=snapshot,
        target_id=target_id,
        target_name=target.get("name", target_id),
        target_family=target.get("family", ""),
        target_manager=target_manager,
        notes=target.get("notes", ""),
        target_notes=target.get("desktop_notes", ""),
        desktop_notes=target.get("desktop_notes", ""),
        source_packages=packages or [],
        options={
            "include_flatpak": include_flatpak,
            "include_snap": include_snap,
            "include_language": include_language,
            "include_dev": include_dev,
            "include_dependencies": include_dependencies,
        },
    )

    native_packages = [
        package
        for package in (packages or [])
        if package.get("source", "native") == "native"
    ]
    # Only filter dependencies when the scanner actually identified explicit
    # installs (apt-mark, pacman -Qe, dnf userinstalled, Portage @world, ...).
    has_explicit = any(bool(package.get("explicit")) for package in native_packages)

    language_packages: list[dict[str, Any]] = []
    for package in packages or []:
        name = package.get("name", "")
        manager = package.get("manager", "")
        source = package.get("source", "native")
        version = str(package.get("version", ""))
        if not name:
            continue
        if source == "language" or manager in LANGUAGE_MANAGERS:
            language_packages.append(package)
            continue
        if manager == "flatpak":
            if include_flatpak:
                mapping = Mapping(
                    source_name=name,
                    source_version=version,
                    source_manager="flatpak",
                    target_manager="flatpak",
                    target_name=name,
                    confidence="exact",
                    method="Flatpak application ID",
                    note="Preserved by application ID.",
                )
                plan.packages.append(mapping)
            else:
                plan.packages.append(
                    Mapping(
                        source_name=name,
                        source_version=version,
                        source_manager="flatpak",
                        target_manager="flatpak",
                        confidence="skipped",
                        method="Flatpak disabled",
                        note="Enable Flatpak migration to reinstall this app.",
                    )
                )
            continue
        if manager == "snap":
            snap_runtime = name.startswith(
                ("core", "gnome-", "kde-frameworks-", "gtk-common-themes", "bare", "snapd")
            )
            if include_snap and not snap_runtime:
                plan.packages.append(
                    Mapping(
                        source_name=name,
                        source_version=version,
                        source_manager="snap",
                        target_manager="snap",
                        target_name=name,
                        confidence="exact",
                        method="Snap name",
                        note="Requires snapd on the target.",
                    )
                )
            elif snap_runtime:
                plan.packages.append(
                    Mapping(
                        source_name=name,
                        source_version=version,
                        source_manager="snap",
                        target_manager="snap",
                        confidence="skipped",
                        method="Snap runtime/base",
                        note="Installed automatically by snapd.",
                    )
                )
            else:
                plan.packages.append(
                    Mapping(
                        source_name=name,
                        source_version=version,
                        source_manager="snap",
                        target_manager="snap",
                        confidence="skipped",
                        method="Snap disabled",
                    )
                )
            continue
        if manager not in NATIVE_MANAGERS:
            plan.packages.append(
                Mapping(
                    source_name=name,
                    source_version=version,
                    source_manager=manager or source,
                    target_manager=target_manager,
                    confidence="unknown",
                    method="unsupported source",
                    note="This package source is not migrated automatically.",
                )
            )
            continue
        if has_explicit and not include_dependencies and not package.get("explicit"):
            plan.omitted_dependencies += 1
            continue
        mapping = package_map.map_package(
            name,
            manager,
            target_manager,
            target_index=target_index,
            include_dev=include_dev,
            version=version,
        )
        if manager == "pacman" and package.get("origin") and "AUR" in str(package.get("origin")):
            mapping.note = (mapping.note + " " if mapping.note else "") + "Source was an AUR/foreign package: verify the target name."
        plan.packages.append(mapping)

    # Language ecosystems.
    if include_language and language_packages:
        grouped: dict[str, list[dict[str, Any]]] = {}
        for package in language_packages:
            grouped.setdefault(package.get("manager", ""), []).append(package)
        for manager, items in grouped.items():
            for item in sorted(items, key=lambda p: p.get("name", "")):
                plan.packages.append(
                    Mapping(
                        source_name=item.get("name", ""),
                        source_version=str(item.get("version", "")),
                        source_manager=manager,
                        target_manager=manager,
                        target_name=item.get("name", ""),
                        confidence="exact",
                        method="language package export",
                        note=f"Exported to {LANGUAGE_FILES.get(manager, manager)}.",
                    )
                )
            plan.language_exports[LANGUAGE_FILES.get(manager, f"{manager}.txt")] = _language_text(manager, items)
    elif language_packages:
        for item in language_packages:
            plan.packages.append(
                Mapping(
                    source_name=item.get("name", ""),
                    source_version=str(item.get("version", "")),
                    source_manager=item.get("manager", ""),
                    target_manager=item.get("manager", ""),
                    confidence="skipped",
                    method="language migration disabled",
                )
            )

    # Configs. Entries that were selected but absent on the source machine are
    # not part of the restore plan.
    for item in configs or []:
        if not item.get("present", False):
            continue
        catalog_id = item.get("catalog_id", "")
        action, note = _config_action(catalog_id, item)
        plan.configs.append(
            ConfigPlanItem(
                catalog_id=catalog_id,
                name=item.get("name", catalog_id),
                category=item.get("category", ""),
                file_count=int(item.get("file_count", 0) or 0),
                total_bytes=int(item.get("total_bytes", 0) or 0),
                sensitive=bool(item.get("sensitive", False)),
                present=bool(item.get("present", False)),
                action=action,
                note=note,
            )
        )

    plan.home = list(home or [])
    plan.config_archive_note = (
        "Configuration files are stored in the rolling backup repository. "
        "Restore them with: distrohopper backup restore "
        f"{snapshot.id} --categories config --dest \"$HOME\" --overwrite"
    )

    # Warnings.
    unknown_native = plan.unknown
    if unknown_native:
        plan.warnings.append(
            f"{len(unknown_native)} native package(s) have no confident mapping. "
            "Search the target repositories before installing."
        )
    unverified = plan.unverified
    if unverified:
        plan.warnings.append(
            f"{len(unverified)} package(s) were mapped by name similarity only. "
            "The install script includes them, but verify they exist in the target repositories."
        )
    if plan.omitted_dependencies:
        plan.warnings.append(
            f"{plan.omitted_dependencies} automatically installed dependencies were omitted. "
            "Enable 'Deps' to include them, or let the target package manager resolve them."
        )
    skipped = plan.skipped
    if skipped:
        plan.warnings.append(
            f"{len(skipped)} package(s) are skipped (development/documentation packages or disabled sources)."
        )
    if any(m.canonical == "nvidia-driver" for m in plan.packages):
        plan.warnings.append(
            "NVIDIA drivers are hardware and kernel specific. Install the target distro's recommended driver instead of copying version numbers."
        )
    if plan.flatpak_mappings and include_flatpak:
        plan.warnings.append("Flatpak apps require Flatpak and the Flathub remote on the target.")
    if plan.snap_mappings and include_snap:
        plan.warnings.append("Snap apps require snapd; some distributions do not ship it by default.")
    sensitive_configs = [item for item in plan.configs if item.sensitive]
    if sensitive_configs:
        plan.warnings.append(
            f"{len(sensitive_configs)} sensitive configuration group(s) are included (credentials, keys or sessions). "
            "Review them before restoring."
        )
    appimage_configs = [
        item for item in plan.configs if item.catalog_id.startswith("appimage:")
    ]
    if appimage_configs:
        plan.warnings.append(
            f"{len(appimage_configs)} AppImage configuration group(s) will be restored, but AppImage binaries "
            "are not backed up. Copy the .AppImage files to the new machine separately."
        )
    source_desktop = snapshot.desktop_name
    if source_desktop:
        plan.warnings.append(
            f"Snapshot desktop was {source_desktop}. Desktop settings are only useful on a compatible desktop environment."
        )
    if target_manager == "emerge":
        plan.warnings.append(
            "Gentoo package names include categories and USE flags. Build times can be very long; consider --jobs and a binary host."
        )
    if target_manager == "nix":
        plan.warnings.append(
            "On NixOS, prefer declaring packages in configuration.nix. 'nix profile install' is provided as an imperative shortcut."
        )

    return plan


def _config_action(catalog_id: str, item: dict[str, Any]) -> tuple[str, str]:
    if not item.get("present", False):
        return "Skip", "No files were found for this entry when the snapshot was created."
    note = ""
    if catalog_id == "dconf":
        return (
            "dconf load / < generated/dconf.ini",
            "Install the desktop first, then load the textual dump. Verify key names on the target desktop.",
        )
    if catalog_id in ("kde", "gnome", "xfce", "cinnamon", "mate", "lxqt"):
        note = "Restore after the desktop environment and its theme packages are installed, then log out and back in."
    elif catalog_id.startswith("browser"):
        note = "Contains browser profile data. Close the browser before restoring; consider importing bookmarks only."
    elif catalog_id in ("dev-ssh", "dev-gpg", "system-keyring", "dev-cloud", "sync-syncthing"):
        note = "Sensitive. Prefer regenerating credentials or transferring them encrypted."
    elif catalog_id.startswith("system"):
        note = "Review paths and device-specific settings after restoring."
    return "Restore files", note


def _language_text(manager: str, items: list[dict[str, Any]]) -> str:
    lines = []
    for item in sorted(items, key=lambda p: p.get("name", "")):
        name = item.get("name", "")
        version = str(item.get("version", "") or "")
        if manager == "pip":
            lines.append(f"{name}=={version}" if version else name)
        elif manager == "cargo":
            lines.append(f"cargo install {name}")
        elif manager == "gem":
            lines.append(f"gem install {name}" + (f" -v {version}" if version else ""))
        else:
            lines.append(name)
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- #
# Script / report rendering
# --------------------------------------------------------------------------- #
def plan_script(plan: MigrationPlan) -> str:
    groups = plan.install_groups
    target = distro_by_id(plan.target_id) or {}
    update = target.get("update", "")
    lines = [
        "#!/usr/bin/env bash",
        "# Generated by DistroHopper",
        f"# Snapshot: {plan.snapshot.id} ({plan.snapshot.label})",
        f"# Source:   {plan.snapshot.distro_name or 'unknown'} / {plan.snapshot.desktop_name or 'unknown desktop'}",
        f"# Target:   {plan.target_name} ({plan.target_manager})",
        f"# Created:  {plan.generated_at}",
        "#",
        "# Review this script before running it. Maps marked UNKNOWN are not installed",
        "# automatically. Re-run with DRY_RUN=1 to print commands without executing.",
        "set -euo pipefail",
        "",
        'DRY_RUN="${DRY_RUN:-0}"',
        'SUDO="${SUDO:-sudo}"',
        "",
        "run() {",
        '  if [ "$DRY_RUN" = "1" ]; then',
        '    printf "  + %s\\n" "$*"',
        "  else",
        '    "$@"',
        "  fi",
        "}",
        "",
        "# ---------------------------------------------------------------",
        "# 1. Refresh package metadata",
        "# ---------------------------------------------------------------",
    ]
    if update:
        lines.append(f"# {update}")
        lines.append("# run " + update.replace("sudo ", "$SUDO "))
    else:
        lines.append("# Refresh your package manager metadata before continuing.")
    lines.append("")

    if plan.target_manager in groups and groups[plan.target_manager]:
        packages = groups[plan.target_manager]
        lines.extend(
            [
                "# ---------------------------------------------------------------",
                f"# 2. Install native packages ({len(packages)})",
                "# ---------------------------------------------------------------",
            ]
        )
        chunk = 40
        for index in range(0, len(packages), chunk):
            batch = packages[index : index + chunk]
            lines.append(_install_for_target(plan, batch))
        lines.append("")

    if groups.get("flatpak"):
        lines.extend(
            [
                "# ---------------------------------------------------------------",
                f"# 3. Flatpak applications ({len(groups['flatpak'])})",
                "# ---------------------------------------------------------------",
                "if command -v flatpak >/dev/null 2>&1; then",
                "  run flatpak remote-add --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo",
            ]
        )
        for name in groups["flatpak"]:
            lines.append(f"  run flatpak install -y flathub {_q(name)}")
        lines.append("else")
        lines.append('  echo "Flatpak not installed; install it or skip the Flatpak apps." >&2')
        lines.append("fi")
        lines.append("")

    if groups.get("snap"):
        lines.extend(
            [
                "# ---------------------------------------------------------------",
                f"# 4. Snap applications ({len(groups['snap'])})",
                "# ---------------------------------------------------------------",
                "if command -v snap >/dev/null 2>&1; then",
            ]
        )
        for name in groups["snap"]:
            lines.append(f"  run $SUDO snap install {_q(name)}")
        lines.append("else")
        lines.append('  echo "snapd not installed; skip or install snapd first." >&2')
        lines.append("fi")
        lines.append("")

    if plan.language_exports:
        lines.extend(
            [
                "# ---------------------------------------------------------------",
                "# 5. Language packages (optional, review first)",
                "# ---------------------------------------------------------------",
                "# requirements.txt:    run python3 -m pip install --user -r requirements.txt",
                "# npm-global.txt:      run xargs -a npm-global.txt npm install -g",
                "# cargo-installed.txt: run xargs -a cargo-installed.txt cargo install",
                "# gems.txt:            install listed gems with gem install",
                "",
            ]
        )

    lines.extend(
        [
            "# ---------------------------------------------------------------",
            "# 6. Configuration restore",
            "# ---------------------------------------------------------------",
            "# Restore from the DistroHopper repository on the target machine:",
            f"#   distrohopper backup restore {plan.snapshot.id} --categories config --dest \"$HOME\" --overwrite",
            "#",
            "# dconf (GNOME and compatible desktops), if generated:",
            "#   dconf load / < <snapshot-export>/generated/dconf.ini",
            "#",
            "# Selected configuration groups:",
        ]
    )
    if plan.configs:
        for item in plan.configs:
            if item.present:
                flag = " [SENSITIVE]" if item.sensitive else ""
                lines.append(f"#   - {item.name} ({item.file_count} files){flag}: {item.action}")
    else:
        lines.append("#   (no configuration groups were selected in this checkpoint)")
    lines.append("")

    lines.extend(
        [
            "# ---------------------------------------------------------------",
            "# 7. Home files restore",
            "# ---------------------------------------------------------------",
            f"#   distrohopper backup restore {plan.snapshot.id} --categories home --dest \"$HOME\" --overwrite",
            "#",
            "# Included groups:",
        ]
    )
    if plan.home:
        for item in plan.home:
            lines.append(
                f"#   - {item.get('name', item.get('path', ''))}: {human_size(int(item.get('total_bytes', 0) or 0))}"
            )
    else:
        lines.append("#   (no home folders were selected in this checkpoint)")
    lines.append("")

    if plan.unknown:
        lines.extend(
            [
                "# ---------------------------------------------------------------",
                "# 8. Packages that need manual attention",
                "# ---------------------------------------------------------------",
            ]
        )
        for mapping in plan.unknown[:60]:
            lines.append(f"#   {mapping.source_manager}: {mapping.source_name} ({mapping.source_version})")
            lines.append(f"#     search: {search_command(plan.target_id, mapping.source_name)}")
        if len(plan.unknown) > 60:
            lines.append(f"#   ... and {len(plan.unknown) - 60} more")
        lines.append("")

    if plan.warnings:
        lines.extend(
            [
                "# ---------------------------------------------------------------",
                "# Warnings",
                "# ---------------------------------------------------------------",
            ]
        )
        for warning in plan.warnings:
            lines.append(f"# ! {warning}")
        lines.append("")

    lines.append('echo "DistroHopper migration script finished."')
    lines.append("")
    return "\n".join(lines)


def _install_for_target(plan: MigrationPlan, packages: list[str]) -> str:
    if plan.target_manager == "apt":
        return "run $SUDO apt install -y " + " ".join(_q(package) for package in packages)
    if plan.target_manager == "pacman":
        return "run $SUDO pacman -S --needed --noconfirm " + " ".join(_q(package) for package in packages)
    if plan.target_manager == "dnf":
        return "run $SUDO dnf install -y " + " ".join(_q(package) for package in packages)
    if plan.target_manager == "zypper":
        return "run $SUDO zypper install -y " + " ".join(_q(package) for package in packages)
    if plan.target_manager == "emerge":
        return "run $SUDO emerge --ask=n " + " ".join(_q(package) for package in packages)
    if plan.target_manager == "xbps":
        return "run $SUDO xbps-install -y " + " ".join(_q(package) for package in packages)
    if plan.target_manager == "apk":
        return "run $SUDO apk add " + " ".join(_q(package) for package in packages)
    if plan.target_manager == "nix":
        return "run nix profile install " + " ".join(f"nixpkgs#{_q(package)}" for package in packages)
    template = (distro_by_id(plan.target_id) or {}).get("install", "")
    if template:
        return "run " + template.replace("{pkgs}", " ".join(_q(package) for package in packages))
    return "# Unsupported target manager: " + plan.target_manager


def _q(value: str) -> str:
    import shlex

    return shlex.quote(value)


def export_plan_bundle(plan: MigrationPlan, manager: Any, output_dir: Path | str) -> dict[str, Path]:
    """Write script, report, JSON plan, language exports and generated files.

    ``manager`` is a :class:`~distrohopper.core.backup.BackupManager`; the
    helper is duck-typed so importing backup here would not create a cycle.
    """
    from pathlib import Path as _Path

    output_dir = _Path(output_dir).expanduser()
    output_dir.mkdir(parents=True, exist_ok=True)
    script_path = output_dir / f"install-{plan.target_id}.sh"
    report_path = output_dir / f"migration-{plan.target_id}.md"
    plan_path = output_dir / f"plan-{plan.target_id}.json"
    script_path.write_text(plan_script(plan), encoding="utf-8")
    script_path.chmod(0o755)
    report_path.write_text(plan_markdown(plan), encoding="utf-8")
    plan_path.write_text(
        json.dumps(plan.as_dict(), indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )
    for filename, content in plan.language_exports.items():
        (output_dir / filename).write_text(content, encoding="utf-8")
    generated_dir = output_dir / "generated"
    try:
        generated_files = manager.db.files_for(plan.snapshot.id, category="generated")
    except Exception:
        generated_files = []
    for file in generated_files:
        try:
            generated_dir.mkdir(parents=True, exist_ok=True)
            manager.objects.get_to(
                file["object_hash"],
                generated_dir / _Path(file["rel_path"]).name,
            )
        except (OSError, FileNotFoundError):
            continue
    return {
        "script": script_path,
        "report": report_path,
        "plan": plan_path,
        "directory": output_dir,
    }


def plan_markdown(plan: MigrationPlan) -> str:
    counts = plan.confidence_counts()
    lines = [
        f"# DistroHopper migration plan: {plan.snapshot.distro_name or 'source'} → {plan.target_name}",
        "",
        f"- **Snapshot:** `{plan.snapshot.id}` — {plan.snapshot.label}",
        f"- **Created:** {plan.snapshot.created_at}",
        f"- **Source:** {plan.snapshot.distro_name or 'unknown'} / {plan.snapshot.desktop_name or 'unknown desktop'}",
        f"- **Target:** {plan.target_name} ({plan.target_manager})",
        f"- **Plan generated:** {plan.generated_at}",
        "",
        "## Summary",
        "",
        f"- Native packages: **{plan.total_native}**",
        f"- Confidently mapped: **{plan.mapped_count}**",
        f"- Need manual mapping: **{len(plan.unknown)}**",
        f"- Skipped: **{len(plan.skipped)}**",
        f"- Dependencies omitted: **{plan.omitted_dependencies}**",
        f"- Flatpak: **{len(plan.flatpak_mappings)}**",
        f"- Snap: **{len(plan.snap_mappings)}**",
        f"- Language packages: **{len(plan.language_mappings)}**",
        f"- Config groups: **{len(plan.configs)}**",
        f"- Home groups: **{len(plan.home)}**",
        "",
        "Confidence: "
        + ", ".join(f"{CONFIDENCE_LABEL.get(key, key)} {value}" for key, value in sorted(counts.items()))
        + ".",
        "",
    ]
    if plan.notes:
        lines.extend(["## Target notes", "", plan.notes, ""])
    groups = plan.install_groups
    native = groups.get(plan.target_manager, [])
    if native:
        lines.extend(["## Native packages to install", "", "```bash", _install_for_target(plan, native), "```", ""])
    if groups.get("flatpak"):
        lines.extend(
            [
                "## Flatpak applications",
                "",
                "```bash",
                "flatpak remote-add --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo",
                *[f"flatpak install -y flathub {name}" for name in groups["flatpak"]],
                "```",
                "",
            ]
        )
    if groups.get("snap"):
        lines.extend(
            [
                "## Snap applications",
                "",
                "```bash",
                *[f"sudo snap install {name}" for name in groups["snap"]],
                "```",
                "",
            ]
        )
    if plan.unknown:
        lines.extend(
            [
                "## Packages needing manual mapping",
                "",
                "| Source | Version | Manager | Suggested search |",
                "| --- | --- | --- | --- |",
            ]
        )
        for mapping in plan.unknown:
            lines.append(
                f"| {mapping.source_name} | {mapping.source_version} | {mapping.source_manager} | "
                f"`{search_command(plan.target_id, mapping.source_name)}` |"
            )
        lines.append("")
    if plan.configs:
        lines.extend(
            [
                "## Configuration restore",
                "",
                "| Group | Files | Size | Sensitive | Action |",
                "| --- | ---: | ---: | :---: | --- |",
            ]
        )
        for item in plan.configs:
            lines.append(
                f"| {item.name} | {item.file_count} | {human_size(item.total_bytes)} | "
                f"{'yes' if item.sensitive else ''} | {item.action} |"
            )
        lines.extend(["", f"> {plan.config_archive_note}", ""])
    if plan.home:
        lines.extend(["## Home data", "", "| Group | Files | Size |", "| --- | ---: | ---: |"])
        for item in plan.home:
            lines.append(
                f"| {item.get('name', '')} | {item.get('file_count', 0)} | {human_size(int(item.get('total_bytes', 0) or 0))} |"
            )
        lines.append("")
    if plan.language_exports:
        lines.extend(["## Language package exports", ""])
        for filename, content in plan.language_exports.items():
            lines.extend([f"### {filename}", "", "```", content.strip(), "```", ""])
    if plan.warnings:
        lines.extend(["## Warnings", ""])
        lines.extend(f"- {warning}" for warning in plan.warnings)
        lines.append("")
    lines.append("---")
    lines.append("*Generated by DistroHopper. Review every command before running it.*")
    lines.append("")
    return "\n".join(lines)
