"""Execute a migration plan on the current machine.

This is deliberately explicit: package installs use PolicyKit (`pkexec`) for
privileged package-manager commands, while configuration and home files are
restored as the logged-in user with safety copies of overwritten files.
"""

from __future__ import annotations

import logging
import shlex
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..util import CommandResult, run, system_path_exists, which
from .backup import BackupManager
from .migrate import MigrationPlan
from .pkgmap import distro_by_id

ProgressFn = Callable[[str, int, int, str], None]
logger = logging.getLogger(__name__)


@dataclass
class ExecutionOptions:
    install_native: bool = True
    install_flatpak: bool = True
    install_snap: bool = True
    install_language: bool = True
    restore_configs: bool = True
    restore_home: bool = True
    restore_dconf: bool = True
    dry_run: bool = False


@dataclass
class ExecutionResult:
    commands: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    native_installed: int = 0
    flatpak_installed: int = 0
    snap_installed: int = 0
    language_installed: int = 0
    config_files: int = 0
    home_files: int = 0
    reboot_required: bool = False
    dry_run: bool = False
    duration: float = 0.0

    @property
    def ok(self) -> bool:
        return not self.errors


def _progress(fn: ProgressFn | None, stage: str, current: int, total: int, detail: str = "") -> None:
    if fn:
        try:
            fn(stage, current, total, detail)
        except Exception:
            pass


class MigrationExecutor:
    def __init__(
        self,
        plan: MigrationPlan,
        manager: BackupManager,
        options: ExecutionOptions | None = None,
        *,
        progress: ProgressFn | None = None,
        command_runner: Callable[[list[str], float], CommandResult] | None = None,
    ):
        self.plan = plan
        self.manager = manager
        self.options = options or ExecutionOptions()
        self.progress = progress
        self._runner = command_runner

    # ------------------------------------------------------------------ #
    def run(self) -> ExecutionResult:
        started = time.monotonic()
        result = ExecutionResult(dry_run=self.options.dry_run)
        groups = self.plan.install_groups

        if self.options.install_native:
            native = groups.get(self.plan.target_manager, [])
            if native:
                self._install_native(native, result)
        if self.options.install_flatpak and groups.get("flatpak"):
            self._install_flatpak(groups["flatpak"], result)
        if self.options.install_snap and groups.get("snap"):
            self._install_snap(groups["snap"], result)
        if self.options.install_language and self.plan.language_exports:
            self._install_language(result)
        if self.options.restore_configs:
            self._restore("config", result)
        if self.options.restore_configs and self.options.restore_dconf:
            self._restore_dconf(result)
        if self.options.restore_home:
            self._restore("home", result)

        result.duration = round(time.monotonic() - started, 2)
        logger.info(
            "migration applied: %d native, %d flatpak, %d snap, %d config files, %d home files, %d errors",
            result.native_installed,
            result.flatpak_installed,
            result.snap_installed,
            result.config_files,
            result.home_files,
            len(result.errors),
        )
        summary = (
            f"Migration complete · {result.native_installed} native packages · "
            f"{result.config_files:,} config files · {result.home_files:,} home files"
        )
        _progress(self.progress, "done", 1, 1, summary)
        return result

    # ------------------------------------------------------------------ #
    def _install_native(self, packages: list[str], result: ExecutionResult) -> None:
        manager = self.plan.target_manager
        _progress(self.progress, "install", 0, len(packages), f"Installing {len(packages)} native packages")
        if manager == "nix":
            for index in range(0, len(packages), 10):
                batch = packages[index : index + 10]
                argv = ["nix", "profile", "install", *[f"nixpkgs#{pkg}" for pkg in batch]]
                if self._run_user(argv, result, timeout=1800):
                    result.native_installed += len(batch)
                _progress(self.progress, "install", min(index + 10, len(packages)), len(packages), "nix profile install")
            return

        script = self._native_script(packages)
        if self._run_root(script, result, timeout=3600, detail=f"Installing {len(packages)} packages"):
            result.native_installed += len(packages)

    def _native_script(self, packages: list[str]) -> str:
        manager = self.plan.target_manager
        chunks = [packages[index : index + 40] for index in range(0, len(packages), 40)]
        lines = ["set -e"]
        ostree = (
            manager == "dnf"
            and bool(which("rpm-ostree"))
            and system_path_exists("/run/ostree-booted")
        )
        if ostree:
            lines.append("rpm-ostree install -y --idempotent " + " ".join(shlex.quote(p) for p in packages))
            return "\n".join(lines)
        for chunk in chunks:
            quoted = " ".join(shlex.quote(package) for package in chunk)
            if manager == "apt":
                if chunk is chunks[0]:
                    lines.append("export DEBIAN_FRONTEND=noninteractive")
                    lines.append("apt-get update -qq")
                lines.append(f"apt-get install -y {quoted}")
            elif manager == "pacman":
                lines.append(f"pacman -S --needed --noconfirm {quoted}")
            elif manager == "dnf":
                lines.append(f"dnf install -y {quoted}")
            elif manager == "zypper":
                lines.append(f"zypper --non-interactive install -y {quoted}")
            elif manager == "emerge":
                lines.append(f"emerge --ask=n {quoted}")
            elif manager == "xbps":
                lines.append(f"xbps-install -y {quoted}")
            elif manager == "apk":
                lines.append(f"apk add {quoted}")
            else:
                distro = distro_by_id(self.plan.target_id) or {}
                template = distro.get("install", "")
                if template:
                    lines.append(template.replace("sudo ", "").replace("{pkgs}", quoted))
        return "\n".join(lines)

    def _install_flatpak(self, packages: list[str], result: ExecutionResult) -> None:
        _progress(self.progress, "flatpak", 0, len(packages), "Installing Flatpak applications")
        if not which("flatpak") and not self.options.dry_run:
            result.errors.append("Flatpak is not installed on this machine; Flatpak apps were not restored.")
            return
        self._run_user(["flatpak", "remote-add", "--if-not-exists", "flathub", "https://flathub.org/repo/flathub.flatpakrepo"], result)
        for index in range(0, len(packages), 20):
            batch = packages[index : index + 20]
            if self._run_user(["flatpak", "install", "-y", "flathub", *batch], result, timeout=3600):
                result.flatpak_installed += len(batch)
            _progress(self.progress, "flatpak", min(index + 20, len(packages)), len(packages), "Adding Flatpak apps")

    def _install_snap(self, packages: list[str], result: ExecutionResult) -> None:
        _progress(self.progress, "snap", 0, len(packages), "Installing Snap applications")
        if not which("snap") and not self.options.dry_run:
            result.errors.append("snapd is not installed on this machine; Snap apps were not restored.")
            return
        script = "set -e\n" + "\n".join(
            "snap install " + shlex.quote(package) for package in packages
        )
        if self._run_root(script, result, timeout=3600, detail="Installing Snap apps"):
            result.snap_installed += len(packages)

    def _install_language(self, result: ExecutionResult) -> None:
        exports = self.plan.language_exports
        if not exports:
            return
        temp_dir = Path(tempfile.mkdtemp(prefix="distrohopper-language-"))
        try:
            if "requirements.txt" in exports:
                path = temp_dir / "requirements.txt"
                path.write_text(exports["requirements.txt"], encoding="utf-8")
                self._run_user(
                    ["python3", "-m", "pip", "install", "--user", "-r", str(path)],
                    result,
                    timeout=1800,
                )
                result.language_installed += sum(
                    1 for mapping in self.plan.language_mappings if mapping.source_manager == "pip"
                )
            if "npm-global.txt" in exports:
                names = [line.strip() for line in exports["npm-global.txt"].splitlines() if line.strip()]
                if names:
                    self._run_user(["npm", "install", "-g", *names], result, timeout=1800)
            if "gems.txt" in exports:
                names = [line.strip() for line in exports["gems.txt"].splitlines() if line.strip()]
                for name in names:
                    self._run_user(["gem", "install", name], result, timeout=900)
            if "cargo-installed.txt" in exports:
                for line in exports["cargo-installed.txt"].splitlines():
                    name = line.replace("cargo install", "").strip()
                    if name:
                        self._run_user(["cargo", "install", name], result, timeout=3600)
            _progress(self.progress, "language", 1, 1, "Language packages processed")
        finally:
            import shutil

            shutil.rmtree(temp_dir, ignore_errors=True)

    # ------------------------------------------------------------------ #
    def _restore(self, category: str, result: ExecutionResult) -> None:
        files = self.manager.db.files_for(self.plan.snapshot.id, category=category)
        if not files:
            return
        label = "configuration" if category == "config" else "home data"
        _progress(self.progress, f"restore-{category}", 0, len(files), f"Restoring {label}")
        if self.options.dry_run:
            if category == "config":
                result.config_files = len(files)
            else:
                result.home_files = len(files)
            return
        restore = self.manager.restore(
            self.plan.snapshot.id,
            destination=str(Path.home()),
            categories=[category],
            overwrite=True,
            progress=self.progress,
        )
        result.errors.extend(restore.errors)
        if category == "config":
            result.config_files = restore.restored
        else:
            result.home_files = restore.restored

    def _restore_dconf(self, result: ExecutionResult) -> None:
        import os
        from datetime import datetime

        generated = [
            file
            for file in self.manager.db.files_for(self.plan.snapshot.id, category="generated")
            if Path(file["rel_path"]).name == "dconf.ini"
        ]
        if not generated:
            return
        desktop = (
            os.environ.get("XDG_CURRENT_DESKTOP", "")
            + " "
            + os.environ.get("XDG_SESSION_DESKTOP", "")
        ).lower()
        gnome_family = any(
            name in desktop
            for name in ("gnome", "unity", "cinnamon", "mate", "budgie", "pantheon", "cosmic")
        )
        if not gnome_family:
            return
        file = generated[0]
        try:
            data = self.manager.objects.read_bytes(file["object_hash"]).decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001
            result.errors.append(f"Could not read dconf settings: {exc}")
            return
        if not which("dconf"):
            result.errors.append("dconf is not installed; desktop settings were not loaded.")
            return
        result.commands.append("dconf load / < generated/dconf.ini")
        if self.options.dry_run:
            return
        _progress(self.progress, "dconf", 0, 0, "Loading dconf desktop settings")
        safety_dir = self.manager.root / "restore-safety" / datetime.now().strftime("%Y%m%d-%H%M%S")
        current = run(["dconf", "dump", "/"], timeout=30)
        if current.ok:
            safety_dir.mkdir(parents=True, exist_ok=True)
            (safety_dir / "dconf-before.ini").write_text(current.stdout, encoding="utf-8")
        loaded = run(["dconf", "load", "/"], timeout=60, input_text=data)
        if not loaded.ok:
            result.errors.append(f"dconf load failed: {loaded.stderr.strip()[:500]}")
        _progress(self.progress, "dconf", 1, 1, "Desktop settings loaded")

    # ------------------------------------------------------------------ #
    def _run_user(self, argv: list[str], result: ExecutionResult, *, timeout: float = 900) -> bool:
        command = " ".join(shlex.quote(part) for part in argv)
        result.commands.append(command)
        if self.options.dry_run:
            return True
        completed = self._execute(argv, timeout)
        if not completed.ok:
            result.errors.append(f"{command}: {completed.stderr.strip()[:500]}")
        return completed.ok

    def _run_root(self, script: str, result: ExecutionResult, *, timeout: float, detail: str) -> bool:
        result.commands.append(script)
        if self.options.dry_run:
            if "rpm-ostree" in script:
                result.reboot_required = True
            return True
        pkexec = which("pkexec")
        if pkexec:
            argv = [pkexec, "sh", "-c", script]
        elif os_geteuid() == 0:
            argv = ["sh", "-c", script]
        else:
            result.errors.append(
                "Privileged installation needs pkexec (PolicyKit) or running as root. "
                "The generated install script can still be run manually."
            )
            return False
        _progress(self.progress, "install", 0, 0, detail)
        completed = self._execute(argv, timeout)
        if not completed.ok:
            result.errors.append(f"{detail}: {completed.stderr.strip()[:500] or completed.stdout.strip()[:500]}")
        if "rpm-ostree" in script:
            result.reboot_required = True
        return completed.ok

    def _execute(self, argv: list[str], timeout: float) -> CommandResult:
        if self._runner is not None:
            return self._runner(argv, timeout)
        return run(argv, timeout=timeout)


def os_geteuid() -> int:
    try:
        import os

        return os.geteuid()
    except AttributeError:
        return 1


def current_target_id(system_info: dict | None) -> str | None:
    """Best target distribution ID for the machine DistroHopper is running on."""
    if not system_info:
        return None
    distro = system_info.get("distro", {})
    distro_id = (distro.get("id") or "").lower()
    from .pkgmap import distro_list

    for target in distro_list():
        if target["id"] == distro_id:
            return target["id"]
    family = distro.get("family")
    for target in distro_list():
        if target.get("family") == family:
            return target["id"]
    return None
