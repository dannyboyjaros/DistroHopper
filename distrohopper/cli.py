"""Command line interface for DistroHopper."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Iterable

from . import __app_name__, __version__, paths
from .core.backup import BackupManager, BackupOptions
from .core.configs import load_catalog, scan_configs, total_scan_size
from .core.homefiles import (
    DEFAULT_EXCLUDES,
    HomeItem,
    parse_rules,
    scan_home,
)
from .core.migrate import build_plan, plan_markdown, plan_script
from .core.packages import scan_packages
from .core.pkgmap import (
    distro_list,
)
from .core.system_info import detect_system, summary_rows
from .logging_setup import install_exception_hook, setup_logging
from .util import human_size, human_time


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _repo_path(args: argparse.Namespace) -> Path:
    if getattr(args, "repo", None):
        return Path(args.repo).expanduser().resolve()
    return paths.default_repo_root()


def _manager(args: argparse.Namespace) -> BackupManager:
    return BackupManager(_repo_path(args), level=getattr(args, "level", 3))


def _print_table(headers: list[str], rows: Iterable[Iterable[Any]]) -> None:
    rows = [[("" if value is None else str(value)) for value in row] for row in rows]
    widths = [len(header) for header in headers]
    for row in rows:
        for index, value in enumerate(row):
            if index < len(widths):
                widths[index] = max(widths[index], len(value))
    line = "  ".join(header.ljust(widths[index]) for index, header in enumerate(headers))
    print(line)
    print("  ".join("-" * width for width in widths))
    for row in rows:
        print("  ".join(value.ljust(widths[index]) for index, value in enumerate(row)))


class ProgressPrinter:
    def __init__(self, quiet: bool = False):
        self.quiet = quiet
        self.last = ""

    def __call__(self, stage: str, current: int, total: int, detail: str = "") -> None:
        if self.quiet:
            return
        if total <= 0:
            percent = 0
        else:
            percent = int(current * 100 / total)
        message = f"[{stage}] {current}/{total} ({percent}%) {detail}"[:160]
        if message == self.last:
            return
        self.last = message
        if sys.stderr.isatty():
            print("\r" + message.ljust(150), end="", file=sys.stderr, flush=True)
            if stage in ("done", "restore", "export") and current >= total:
                print(file=sys.stderr)
        else:
            if current == total or current == 0 or current % max(1, total // 10) == 0:
                print(message, file=sys.stderr)


def _parse_config_selection(value: str) -> set[str] | None:
    catalog = load_catalog()
    catalog.refresh_dynamic()
    value = (value or "recommended").strip()
    if value in ("recommended", "default"):
        return catalog.recommended_ids()
    if value == "all":
        return {entry.id for entry in catalog.entries}
    if value in ("none", ""):
        return set()
    ids = {item.strip() for item in value.split(",") if item.strip()}
    unknown = ids - set(catalog.by_id)
    if unknown:
        raise SystemExit(f"Unknown config id(s): {', '.join(sorted(unknown))}")
    return ids


def _parse_home_selection(
    value: str,
    *,
    home: Path,
    excludes: list[str],
    custom: list[str],
) -> list[HomeItem]:
    value = (value or "recommended").strip()
    scan = scan_home(home=home, excludes=excludes, custom_paths=custom)
    if value == "none":
        return []
    if value == "recommended":
        return [item for item in scan.items if item.selected_default]
    if value == "all":
        return list(scan.items)
    names = {item.strip() for item in value.split(",") if item.strip()}
    selected = [item for item in scan.items if item.name in names or str(item.path) in names]
    found = {item.name for item in selected} | {str(item.path) for item in selected}
    unknown = {name for name in names if name not in found}
    if unknown and not custom:
        print(f"warning: home items not found: {', '.join(sorted(unknown))}", file=sys.stderr)
    return selected


def _snapshot_or_latest(manager: BackupManager, snapshot_id: str | None):
    snapshot = manager.get_snapshot(snapshot_id) if snapshot_id else manager.latest_snapshot()
    if not snapshot:
        raise SystemExit("No snapshot found. Create one with: distrohopper backup create")
    return snapshot


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #
def cmd_scan(args: argparse.Namespace) -> int:
    info = detect_system()
    if args.json:
        payload = {"system": info}
        if args.packages:
            payload["packages"] = scan_packages(include_language=args.language).as_payload()
        if args.configs:
            scans = scan_configs()
            payload["configs"] = [scan.as_dict() for scan in scans]
        if args.home:
            payload["home"] = [item.as_dict() for item in scan_home().items]
        print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
        return 0
    rows = summary_rows(info)
    print(f"\n{__app_name__} system report  ·  {info['generated_at']}\n")
    current = ""
    for section, label, value in rows:
        if section != current:
            print(f"\n{section}")
            print("-" * len(section))
            current = section
        print(f"  {label:<26} {value}")
    print("\nPackage managers")
    print("----------------")
    for manager in info.get("package_managers", []):
        state = "available" if manager.get("available") else "not found"
        print(f"  {manager['label']:<26} {state}  {manager.get('version', '')}")
    if info.get("flatpak_remotes"):
        print("\nFlatpak remotes")
        print("---------------")
        for remote in info["flatpak_remotes"]:
            print(f"  {remote['name']:<26} {remote['url']}")
    if args.configs:
        scans = scan_configs()
        files, size = total_scan_size(scans)
        print(f"\nConfiguration: {sum(1 for s in scans if s.present)} groups present, "
              f"{files} files, {human_size(size)}")
        for scan in scans:
            if scan.present:
                print(f"  {scan.entry.name:<40} {scan.total_files:>6} files  {human_size(scan.total_bytes):>9}")
    if args.home:
        home_scan = scan_home()
        print("\nHome data")
        print("---------")
        for item in home_scan.items:
            flag = "*" if item.selected_default else " "
            print(f"  {flag} {item.name:<30} {human_size(item.bytes):>10}  {item.files} files")
    if args.packages:
        packages = scan_packages(include_language=args.language)
        print(f"\nPackages: {len(packages.packages)}")
        for manager, count in sorted(packages.counts.items()):
            print(f"  {manager:<12} {count}")
    return 0


def cmd_config_list(args: argparse.Namespace) -> int:
    catalog = load_catalog()
    catalog.refresh_dynamic()
    scans = None
    if args.scan:
        scans = {scan.id: scan for scan in scan_configs()}
    current = ""
    for entry_count, entry in enumerate(catalog.entries):
        if entry.category != current:
            current = entry.category
            print(f"\n{current}")
            print("-" * len(current))
        scan = scans.get(entry.id) if scans else None
        mark = "*" if entry.recommended and not entry.sensitive else " "
        if entry.sensitive:
            mark = "!"
        status = ""
        if scan:
            status = f"{scan.total_files:>5} files {human_size(scan.total_bytes):>9}" if scan.present else "not present"
        print(f"  {mark} {entry.id:<28} {entry.name:<38} {status}")
    print("\n  * recommended   ! sensitive (off by default)")
    return 0


def cmd_targets(args: argparse.Namespace) -> int:
    if args.json:
        print(json.dumps(distro_list(), indent=2))
        return 0
    print("Supported migration targets\n")
    _print_table(
        ["ID", "Distribution", "Family", "Manager", "Notes"],
        [
            (distro["id"], distro["name"], distro.get("family", ""), distro.get("manager", ""), distro.get("notes", "")[:60])
            for distro in distro_list()
        ],
    )
    return 0


def cmd_backup_create(args: argparse.Namespace) -> int:
    manager = _manager(args)
    home = Path(args.home_dir).expanduser() if args.home_dir else Path.home()
    excludes = list(DEFAULT_EXCLUDES)
    if args.exclude:
        excludes.extend(args.exclude)
    if args.exclude_file:
        excludes.extend(parse_rules(Path(args.exclude_file).read_text(encoding="utf-8")))
    custom = [str(Path(p).expanduser()) for p in (args.path or [])]
    config_ids = _parse_config_selection(args.configs) if args.configs is not None else None
    home_items = _parse_home_selection(args.home_selection, home=home, excludes=excludes, custom=custom) if args.home_selection is not None else None

    print(f"Repository: {manager.root}")
    print("Scanning system, packages and configuration...")
    system_info = None if args.no_system else detect_system()
    package_scan = None if args.no_packages else scan_packages(include_language=not args.no_language)
    options = BackupOptions(
        label=args.label or "",
        note=args.note or "",
        config_ids=config_ids,
        home_items=home_items,
        custom_paths=custom,
        excludes=excludes,
        include_packages=not args.no_packages,
        include_language=not args.no_language,
        include_system=not args.no_system,
        include_home=args.home_selection != "none",
        level=args.level,
        home_dir=str(home),
    )
    result = manager.create_snapshot(
        options,
        system_info=system_info,
        package_scan=package_scan,
        progress=ProgressPrinter(args.quiet),
    )
    if not result.snapshot:
        print("Backup failed.", file=sys.stderr)
        return 1
    snapshot = result.snapshot
    print(f"\nCreated snapshot {snapshot.id}")
    print(f"  Label:    {snapshot.label}")
    print(f"  Files:    {snapshot.file_count} ({human_size(snapshot.total_bytes)})")
    print(f"  Packages: {snapshot.package_count}")
    print(f"  Configs:  {snapshot.config_count} groups")
    print(f"  New data: {human_size(result.new_bytes)} across {result.new_objects} objects")
    if result.reused_files:
        print(f"  Reused:   {result.reused_files} unchanged files")
    if result.errors:
        print(f"  Warnings: {len(result.errors)}")
        for error in result.errors[:10]:
            print(f"    - {error}")
    if args.json:
        print(json.dumps(snapshot.as_dict(), indent=2, default=str))
    return 0


def cmd_backup_update(args: argparse.Namespace) -> int:
    manager = _manager(args)
    parent = _snapshot_or_latest(manager, args.snapshot)
    options = BackupOptions.from_dict(parent.options)
    if args.label is not None:
        options.label = args.label
    if args.note is not None:
        options.note = args.note
    if args.configs is not None:
        options.config_ids = _parse_config_selection(args.configs)
    print(f"Rolling update of {parent.id} ({parent.label})")
    print("Only new and changed files are added to the object store.")
    package_scan = None if args.no_packages else scan_packages(include_language=options.include_language)
    result = manager.update_snapshot(
        parent.id,
        options=options,
        package_scan=package_scan,
        progress=ProgressPrinter(args.quiet),
    )
    if not result.snapshot:
        return 1
    snapshot = result.snapshot
    print(f"\nCreated rolling snapshot {snapshot.id}")
    print(f"  Files:    {snapshot.file_count} ({human_size(snapshot.total_bytes)})")
    print(f"  New data: {human_size(result.new_bytes)} ({result.new_objects} new objects)")
    print(f"  Reused:   {result.reused_files} unchanged files")
    return 0


def cmd_backup_list(args: argparse.Namespace) -> int:
    manager = _manager(args)
    snapshots = manager.list_snapshots()
    if args.json:
        print(json.dumps([snapshot.as_dict() for snapshot in snapshots], indent=2, ensure_ascii=False, default=str))
        return 0
    if not snapshots:
        print("No snapshots yet. Run: distrohopper backup create")
        return 0
    _print_table(
        ["ID", "Created", "Label", "Kind", "Files", "Data", "New", "Packages", "Source"],
        [
            (
                snapshot.id,
                human_time(snapshot.created_at),
                snapshot.label[:44],
                snapshot.kind,
                snapshot.file_count,
                human_size(snapshot.total_bytes),
                human_size(snapshot.new_bytes) if snapshot.kind == "rolling" else "-",
                snapshot.package_count,
                snapshot.distro_name[:28],
            )
            for snapshot in snapshots
        ],
    )
    print(f"\nRepository: {manager.root}")
    return 0


def cmd_backup_show(args: argparse.Namespace) -> int:
    manager = _manager(args)
    snapshot = _snapshot_or_latest(manager, args.snapshot)
    if args.json:
        payload = snapshot.as_dict()
        payload["packages"] = manager.snapshot_packages(snapshot.id)
        payload["configs"] = manager.snapshot_configs(snapshot.id)
        payload["home"] = manager.snapshot_home(snapshot.id)
        print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
        return 0
    system = snapshot.system
    distro = system.get("distro", {})
    desktop = system.get("desktop", {})
    print(f"\nSnapshot {snapshot.id}\n{'=' * (9 + len(snapshot.id))}")
    print(f"Label:      {snapshot.label}")
    print(f"Created:    {snapshot.created_at} ({human_time(snapshot.created_at)})")
    print(f"Kind:       {snapshot.kind}" + (f" (parent {snapshot.parent_id})" if snapshot.parent_id else ""))
    print(f"Source:     {distro.get('pretty_name', 'unknown')}")
    print(f"Desktop:    {desktop.get('desktop', 'unknown')} / {desktop.get('window_manager', 'unknown')}")
    print(f"Files:      {snapshot.file_count} ({human_size(snapshot.total_bytes)})")
    print(f"Packages:   {snapshot.package_count}")
    print(f"Configs:    {snapshot.config_count} groups")
    print(f"New data:   {human_size(snapshot.new_bytes)}")
    managers = manager.db.package_managers_for(snapshot.id)
    if managers:
        print("\nPackages by manager")
        for manager_name, count in sorted(managers.items()):
            print(f"  {manager_name:<12} {count}")
    configs = [item for item in manager.snapshot_configs(snapshot.id) if item.get("present")]
    if configs:
        print("\nConfiguration groups")
        for config in configs:
            flag = "!" if config.get("sensitive") else " "
            print(f"  {flag} {config['name']:<40} {config['file_count']:>5} files  {human_size(config['total_bytes']):>9}")
    home = manager.snapshot_home(snapshot.id)
    if home:
        print("\nHome groups")
        for item in home:
            print(f"    {item['name']:<30} {human_size(item['total_bytes']):>9}  {item['file_count']} files")
    return 0


def cmd_backup_verify(args: argparse.Namespace) -> int:
    manager = _manager(args)
    report = manager.verify(args.snapshot, progress=ProgressPrinter(args.quiet))
    print(json.dumps(report, indent=2, default=str))
    return 1 if report.get("corrupt") or report.get("missing") else 0


def cmd_backup_restore(args: argparse.Namespace) -> int:
    manager = _manager(args)
    snapshot = _snapshot_or_latest(manager, args.snapshot)
    categories = [part.strip() for part in args.categories.split(",") if part.strip()]
    entries = [part.strip() for part in args.entries.split(",")] if args.entries else None
    groups = [part.strip() for part in args.home_groups.split(",")] if args.home_groups else None
    destination = Path(args.dest).expanduser() if args.dest else None
    print(f"Restoring snapshot {snapshot.id} ({snapshot.label})")
    if destination is None and not args.dry_run:
        print("Restoring in place. Existing files are preserved unless --overwrite is given.")
    result = manager.restore(
        snapshot.id,
        destination=destination,
        categories=categories,
        entry_ids=entries,
        home_groups=groups,
        overwrite=args.overwrite,
        dry_run=args.dry_run,
        progress=ProgressPrinter(args.quiet),
    )
    print(f"\nRestored: {result.restored} files ({human_size(result.bytes)})")
    if result.skipped:
        print(f"Skipped:  {result.skipped} existing files (use --overwrite to replace)")
    if result.safety_dir:
        print(f"Safety copy of overwritten files: {result.safety_dir}")
    if result.errors:
        print(f"Errors:   {len(result.errors)}", file=sys.stderr)
        for error in result.errors[:20]:
            print(f"  - {error}", file=sys.stderr)
    return 1 if result.errors else 0


def cmd_backup_export(args: argparse.Namespace) -> int:
    manager = _manager(args)
    snapshot = _snapshot_or_latest(manager, args.snapshot)
    output = Path(args.out).expanduser() if args.out else (
        manager.repo.exports_dir / f"distrohopper-{snapshot.id}.tar.zst"
    )
    categories = [part.strip() for part in args.categories.split(",") if part.strip()]
    path = manager.export_archive(
        snapshot.id,
        output,
        categories=categories,
        progress=ProgressPrinter(args.quiet),
    )
    print(f"Exported archive: {path} ({human_size(path.stat().st_size)})")
    return 0


def cmd_backup_delete(args: argparse.Namespace) -> int:
    manager = _manager(args)
    snapshot = manager.get_snapshot(args.snapshot)
    if not snapshot:
        print(f"Snapshot not found: {args.snapshot}", file=sys.stderr)
        return 1
    if not args.yes:
        answer = input(f"Delete snapshot {snapshot.id} ({snapshot.label})? [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            print("Aborted.")
            return 1
    freed = manager.delete_snapshot(snapshot.id, collect=args.gc)
    print(f"Deleted snapshot {snapshot.id}" + (f", freed {human_size(freed)}" if args.gc else ""))
    return 0


def cmd_backup_gc(args: argparse.Namespace) -> int:
    manager = _manager(args)
    result = manager.garbage_collect(dry_run=args.dry_run)
    verb = "Would remove" if args.dry_run else "Removed"
    print(f"{verb} {result['objects']} unreferenced objects ({human_size(result['bytes'])})")
    return 0


def cmd_repo_info(args: argparse.Namespace) -> int:
    manager = _manager(args)
    stats = manager.stats()
    if args.json:
        print(json.dumps(stats, indent=2, default=str))
        return 0
    print(f"\nRepository: {stats['repo_root']}")
    print(f"Compression: {stats['compression']}")
    print(f"Snapshots:   {stats['snapshots']}")
    print(f"Packages:    {stats['packages']} records")
    print(f"Files:       {stats['file_references']} references, {human_size(stats['logical_bytes'])} logical")
    print(f"Objects:     {stats['objects']} ({human_size(stats['stored_bytes'])} stored)")
    print(f"Manifests:   {human_size(stats['manifest_bytes'])}")
    print(f"Database:    {human_size(stats['database_bytes'])}")
    print(f"Total disk:  {human_size(stats['physical_bytes'])}")
    print(f"Dedupe ratio:{stats['dedupe_ratio']:.2f}x")
    return 0


def cmd_migrate_plan(args: argparse.Namespace) -> int:
    manager = _manager(args)
    snapshot = _snapshot_or_latest(manager, args.snapshot)
    target_index = None
    if args.index:
        from .core.pkgmap import load_target_index

        target_index = load_target_index(args.index)
    plan = build_plan(
        snapshot,
        args.target,
        packages=manager.snapshot_packages(snapshot.id),
        configs=manager.snapshot_configs(snapshot.id),
        home=manager.snapshot_home(snapshot.id),
        include_flatpak=not args.no_flatpak,
        include_snap=not args.no_snap,
        include_language=not args.no_language,
        include_dev=args.include_dev,
        include_dependencies=args.include_dependencies,
        target_index=target_index,
    )
    out_dir = Path(args.out_dir).expanduser() if args.out_dir else (
        manager.repo.exports_dir / f"{snapshot.id}-migration-{args.target}"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    script_path = out_dir / f"install-{args.target}.sh"
    report_path = out_dir / f"migration-{args.target}.md"
    plan_path = out_dir / f"plan-{args.target}.json"
    script_path.write_text(plan_script(plan), encoding="utf-8")
    script_path.chmod(0o755)
    report_path.write_text(plan_markdown(plan), encoding="utf-8")
    plan_path.write_text(json.dumps(plan.as_dict(), indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    for filename, content in plan.language_exports.items():
        (out_dir / filename).write_text(content, encoding="utf-8")
    # Extract generated files (dconf dump, package inventory, ...) next to the plan.
    generated = manager.db.files_for(snapshot.id, category="generated")
    for file in generated:
        try:
            (out_dir / "generated").mkdir(exist_ok=True)
            manager.objects.get_to(file["object_hash"], out_dir / "generated" / Path(file["rel_path"]).name)
        except (OSError, FileNotFoundError):
            pass

    if args.json:
        print(json.dumps(plan.as_dict(), indent=2, ensure_ascii=False, default=str))
    else:
        counts = plan.confidence_counts()
        print(f"\nMigration plan: {snapshot.distro_name or 'source'} → {plan.target_name} ({plan.target_manager})")
        print(f"Snapshot: {snapshot.id} · {snapshot.label}\n")
        print(f"  Native packages      {plan.total_native}")
        print(f"  Confidently mapped   {plan.mapped_count}")
        print(f"  Unknown              {len(plan.unknown)}")
        print(f"  Skipped              {len(plan.skipped)}")
        print(f"  Dependencies omitted {plan.omitted_dependencies}")
        print(f"  Flatpak / Snap       {len(plan.flatpak_mappings)} / {len(plan.snap_mappings)}")
        print(f"  Language packages    {len(plan.language_mappings)}")
        print(f"  Config groups        {len(plan.configs)}")
        print("\nConfidence: " + ", ".join(f"{key}={value}" for key, value in sorted(counts.items())))
        groups = plan.install_groups
        native = groups.get(plan.target_manager, [])
        if native:
            print(f"\nInstall command ({len(native)} packages):")
            from .core.migrate import _install_for_target

            print("  " + _install_for_target(plan, native).replace("run $SUDO ", "sudo ").replace("$SUDO", "sudo"))
        if plan.unknown:
            print(f"\nNeeds manual mapping ({len(plan.unknown)}):")
            _print_table(
                ["Source", "Version", "Manager", "Suggested search"],
                [
                    (
                        mapping.source_name,
                        mapping.source_version,
                        mapping.source_manager,
                        _search_hint(args.target, mapping.source_name),
                    )
                    for mapping in plan.unknown[:30]
                ],
            )
            if len(plan.unknown) > 30:
                print(f"  ... and {len(plan.unknown) - 30} more")
        if plan.warnings:
            print("\nWarnings:")
            for warning in plan.warnings:
                print(f"  ! {warning}")
        print(f"\nPlan:   {plan_path}")
        print(f"Script: {script_path}")
        print(f"Report: {report_path}")
    return 0


def _search_hint(target: str, package: str) -> str:
    from .core.pkgmap import search_command

    return search_command(target, package)


def cmd_migrate_apply(args: argparse.Namespace) -> int:
    from .core.execute import ExecutionOptions, MigrationExecutor

    manager = _manager(args)
    snapshot = _snapshot_or_latest(manager, args.snapshot)
    system = detect_system()
    current_manager = system.get("distro", {}).get("package_manager", "")
    plan = build_plan(
        snapshot,
        args.target,
        packages=manager.snapshot_packages(snapshot.id),
        configs=manager.snapshot_configs(snapshot.id),
        home=manager.snapshot_home(snapshot.id),
        include_flatpak=not args.no_flatpak,
        include_snap=not args.no_snap,
        include_language=not args.no_language,
        include_dev=args.include_dev,
        include_dependencies=args.include_dependencies,
    )
    if plan.target_manager != current_manager:
        print(
            f"Refusing to run: plan targets {plan.target_manager}, this machine uses "
            f"{current_manager or 'an unknown package manager'}. Use --target for this machine.",
            file=sys.stderr,
        )
        return 2
    options = ExecutionOptions(
        install_native=not args.no_native,
        install_flatpak=not args.no_flatpak,
        install_snap=not args.no_snap,
        install_language=not args.no_language,
        restore_configs=not args.no_configs,
        restore_home=not args.no_home,
        restore_dconf=not args.no_dconf,
        dry_run=args.dry_run,
    )
    if not args.yes and not args.dry_run:
        print(
            f"About to migrate {snapshot.id} onto this machine:\n"
            f"  native packages : {len(plan.install_groups.get(plan.target_manager, []))}\n"
            f"  Flatpak / Snap  : {len(plan.flatpak_mappings)} / {len(plan.snap_mappings)}\n"
            f"  config groups   : {len(plan.configs)}\n"
            f"  home groups     : {len(plan.home)}\n"
            "Packages will be installed with administrator privileges and files overwritten with safety copies."
        )
        answer = input("Continue? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("Aborted.")
            return 1
    executor = MigrationExecutor(
        plan,
        manager,
        options,
        progress=ProgressPrinter(args.quiet),
    )
    result = executor.run()
    print(f"\nNative packages: {result.native_installed}")
    print(f"Flatpak / Snap: {result.flatpak_installed} / {result.snap_installed}")
    print(f"Language packages: {result.language_installed}")
    print(f"Config files: {result.config_files:,}")
    print(f"Home files: {result.home_files:,}")
    print(f"Elapsed: {result.duration:.1f}s")
    if result.reboot_required:
        print("A reboot is required to finish applying packages on this rpm-ostree system.")
    if result.dry_run:
        print("\nDry-run commands:")
        for command in result.commands:
            print(command)
    if result.errors:
        print(f"\nErrors ({len(result.errors)}):", file=sys.stderr)
        for error in result.errors[:20]:
            print(f"  - {error}", file=sys.stderr)
        return 1
    if result.dry_run:
        print("\nDry run complete; nothing was changed.")
        return 0
    print("Migration applied successfully. Log out or reboot to update the desktop.")
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    from .demo import seed_demo

    root = Path(args.repo).expanduser().resolve() if args.repo else paths.demo_repo_root()
    print(f"Creating demo workspace at {root}")
    seed_demo(root, force=not args.keep, progress=ProgressPrinter(args.quiet))
    print("\nDemo workspace ready.")
    print(f"  Repository: {root}")
    print("Launch the GUI with:")
    print(f"  DISTROHOPPER_HOME={root} distrohopper gui")
    return 0


def cmd_gui(args: argparse.Namespace) -> int:
    try:
        from .gui.app import run_gui
    except ImportError as exc:  # pragma: no cover - depends on optional GUI deps
        print(
            "The graphical interface needs PySide6.\n"
            "Install it with:  pip install 'distrohopper[gui]'\n"
            f"Import error: {exc}",
            file=sys.stderr,
        )
        return 1
    return run_gui(repo_root=_repo_path(args))


# --------------------------------------------------------------------------- #
# Parser
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="distrohopper",
        description="Portable Linux desktop migration and rolling configuration backup.",
    )
    parser.add_argument("--version", action="version", version=f"{__app_name__} {__version__}")
    parser.add_argument("--repo", "-r", help="Repository directory (default: XDG data dir)")
    parser.add_argument("--json", action="store_true", help="Emit JSON where supported")
    parser.add_argument("--quiet", "-q", action="store_true", help="Suppress progress output")
    parser.add_argument("--verbose", "-v", action="store_true", help="Verbose diagnostic output")
    parser.add_argument("--level", type=int, default=3, help="Compression level 1-19 (default 3)")

    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="Scan the running system")
    p_scan.add_argument("--packages", action="store_true", help="Include installed packages")
    p_scan.add_argument("--configs", action="store_true", help="Include configuration catalog scan")
    p_scan.add_argument("--home", action="store_true", help="Include home directory scan")
    p_scan.add_argument("--language", action="store_true", help="Include language package managers")
    p_scan.set_defaults(func=cmd_scan)

    p_cfg = sub.add_parser("configs", help="Inspect the configuration catalog")
    cfg_sub = p_cfg.add_subparsers(dest="config_command", required=True)
    p_cfg_list = cfg_sub.add_parser("list", help="List catalog entries")
    p_cfg_list.add_argument("--scan", action="store_true", help="Check which entries exist on this system")
    p_cfg_list.set_defaults(func=cmd_config_list)

    p_targets = sub.add_parser("targets", help="List supported migration targets")
    p_targets.set_defaults(func=cmd_targets)

    p_backup = sub.add_parser("backup", help="Create, inspect and restore rolling backups")
    backup_sub = p_backup.add_subparsers(dest="backup_command", required=True)

    p_create = backup_sub.add_parser("create", help="Create a full checkpoint")
    p_create.add_argument("--label", help="Snapshot label")
    p_create.add_argument("--note", help="Snapshot note")
    p_create.add_argument("--configs", help="recommended|all|none|comma-separated ids")
    p_create.add_argument("--home-selection", dest="home_selection", default="recommended",
                          help="recommended|all|none|comma-separated top-level names")
    p_create.add_argument("--home-dir", help="Home directory to back up (default: $HOME)")
    p_create.add_argument("--path", action="append", help="Additional path to include (repeatable)")
    p_create.add_argument("--exclude", action="append", help="Extra exclude glob (repeatable)")
    p_create.add_argument("--exclude-file", help="File with one exclude glob per line")
    p_create.add_argument("--no-packages", action="store_true", help="Skip package inventory")
    p_create.add_argument("--no-language", action="store_true", help="Skip pip/npm/cargo/gem")
    p_create.add_argument("--no-system", action="store_true", help="Skip system report")
    p_create.set_defaults(func=cmd_backup_create)

    p_update = backup_sub.add_parser("update", help="Create a rolling snapshot from the latest (or given) snapshot")
    p_update.add_argument("--snapshot", help="Parent snapshot id (default: latest)")
    p_update.add_argument("--label", help="Override label")
    p_update.add_argument("--note", help="Override note")
    p_update.add_argument("--configs", help="Change config selection")
    p_update.add_argument("--no-packages", action="store_true", help="Skip package inventory")
    p_update.set_defaults(func=cmd_backup_update)

    p_list = backup_sub.add_parser("list", help="List snapshots")
    p_list.set_defaults(func=cmd_backup_list)

    p_show = backup_sub.add_parser("show", help="Show snapshot details")
    p_show.add_argument("snapshot", nargs="?")
    p_show.set_defaults(func=cmd_backup_show)

    p_verify = backup_sub.add_parser("verify", help="Verify object integrity")
    p_verify.add_argument("snapshot", nargs="?")
    p_verify.set_defaults(func=cmd_backup_verify)

    p_restore = backup_sub.add_parser("restore", help="Restore files from a snapshot")
    p_restore.add_argument("snapshot", nargs="?")
    p_restore.add_argument("--dest", help="Destination directory (omit to restore in place)")
    p_restore.add_argument("--categories", default="config,home,generated")
    p_restore.add_argument("--entries", help="Comma-separated config catalog ids")
    p_restore.add_argument("--home-groups", help="Comma-separated home group names")
    p_restore.add_argument("--overwrite", action="store_true")
    p_restore.add_argument("--dry-run", action="store_true")
    p_restore.set_defaults(func=cmd_backup_restore)

    p_export = backup_sub.add_parser("export", help="Export a portable tar.zst archive")
    p_export.add_argument("snapshot", nargs="?")
    p_export.add_argument("--out", help="Output archive path")
    p_export.add_argument("--categories", default="config,home,generated")
    p_export.set_defaults(func=cmd_backup_export)

    p_delete = backup_sub.add_parser("delete", help="Delete a snapshot")
    p_delete.add_argument("snapshot")
    p_delete.add_argument("--yes", "-y", action="store_true")
    p_delete.add_argument("--gc", action="store_true", help="Garbage collect unreferenced objects")
    p_delete.set_defaults(func=cmd_backup_delete)

    p_gc = backup_sub.add_parser("gc", help="Garbage collect unreferenced objects")
    p_gc.add_argument("--dry-run", action="store_true")
    p_gc.set_defaults(func=cmd_backup_gc)

    p_repo = sub.add_parser("repo", help="Repository information")
    repo_sub = p_repo.add_subparsers(dest="repo_command", required=True)
    p_info = repo_sub.add_parser("info", help="Show repository statistics")
    p_info.set_defaults(func=cmd_repo_info)

    p_migrate = sub.add_parser("migrate", help="Generate a cross-distro migration plan")
    migrate_sub = p_migrate.add_subparsers(dest="migrate_command", required=True)
    p_plan = migrate_sub.add_parser("plan", help="Build a migration plan")
    p_plan.add_argument("--target", "-t", required=True, help="Target distro id (see: distrohopper targets)")
    p_plan.add_argument("--snapshot", help="Source snapshot id (default: latest)")
    p_plan.add_argument("--out-dir", help="Output directory for script/report")
    p_plan.add_argument("--index", help="Target package list file for verified mapping")
    p_plan.add_argument("--no-flatpak", action="store_true")
    p_plan.add_argument("--no-snap", action="store_true")
    p_plan.add_argument("--no-language", action="store_true")
    p_plan.add_argument("--include-dev", action="store_true", help="Include -dev/-dbg/-doc packages")
    p_plan.add_argument(
        "--include-dependencies",
        action="store_true",
        help="Include automatically installed dependencies (off by default)",
    )
    p_plan.set_defaults(func=cmd_migrate_plan)

    p_apply = migrate_sub.add_parser("apply", help="Apply a migration plan to this machine")
    p_apply.add_argument("--target", "-t", required=True, help="Target distro id (must match this machine)")
    p_apply.add_argument("--snapshot", help="Source snapshot id (default: latest)")
    p_apply.add_argument("--dry-run", action="store_true", help="Print commands without changing anything")
    p_apply.add_argument("--yes", "-y", action="store_true", help="Do not ask for confirmation")
    p_apply.add_argument("--no-native", action="store_true", help="Skip native packages")
    p_apply.add_argument("--no-flatpak", action="store_true", help="Skip Flatpak apps")
    p_apply.add_argument("--no-snap", action="store_true", help="Skip Snap apps")
    p_apply.add_argument("--no-language", action="store_true", help="Skip pip/npm/cargo/gem")
    p_apply.add_argument("--no-configs", action="store_true", help="Skip configuration restore")
    p_apply.add_argument("--no-dconf", action="store_true", help="Skip dconf desktop settings load")
    p_apply.add_argument("--no-home", action="store_true", help="Skip home file restore")
    p_apply.add_argument("--include-dev", action="store_true", help="Include -dev/-dbg/-doc packages")
    p_apply.add_argument(
        "--include-dependencies",
        action="store_true",
        help="Include automatically installed dependencies",
    )
    p_apply.set_defaults(func=cmd_migrate_apply)

    p_demo = sub.add_parser("demo", help="Create a demo workspace")
    p_demo.add_argument("--keep", action="store_true", help="Keep existing demo data")
    p_demo.set_defaults(func=cmd_demo)

    p_gui = sub.add_parser("gui", help="Launch the graphical interface")
    p_gui.set_defaults(func=cmd_gui)

    return parser


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    # Double-clicking / launching the portable binary opens the GUI.
    if not argv:
        argv = ["gui"]
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "repo", None):
        os.environ["DISTROHOPPER_HOME"] = str(Path(args.repo).expanduser().resolve())
    setup_logging(verbose=getattr(args, "verbose", False))
    install_exception_hook()
    logging.getLogger("distrohopper.cli").debug("command: %s", " ".join(argv))
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130
    except SystemExit:
        raise
    except Exception as exc:  # pragma: no cover - CLI boundary
        logging.getLogger("distrohopper.cli").exception("command failed")
        if os.environ.get("DISTROHOPPER_DEBUG"):
            raise
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
