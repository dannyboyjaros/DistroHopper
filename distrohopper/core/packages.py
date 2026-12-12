"""Inventory of installed packages across native, Flatpak, Snap and language package managers."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..util import now_iso, read_text, run, system_path_exists, which

Progress = Callable[[str, str], None]

NATIVE_SOURCES = {
    "apt": "native",
    "pacman": "native",
    "dnf": "native",
    "zypper": "native",
    "emerge": "native",
    "xbps": "native",
    "apk": "native",
    "nix": "native",
}


@dataclass
class Package:
    name: str
    version: str = ""
    manager: str = ""
    source: str = "native"
    arch: str = ""
    explicit: bool = False
    description: str = ""
    origin: str = ""
    size: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "manager": self.manager,
            "source": self.source,
            "arch": self.arch,
            "explicit": int(self.explicit),
            "description": self.description,
            "origin": self.origin,
            "size": self.size,
        }


@dataclass
class PackageScan:
    packages: list[Package] = field(default_factory=list)
    managers: list[str] = field(default_factory=list)
    generated_at: str = field(default_factory=now_iso)
    errors: list[str] = field(default_factory=list)
    duration_seconds: float = 0.0

    @property
    def counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for package in self.packages:
            key = package.manager if package.source == "native" else package.source
            counts[key] = counts.get(key, 0) + 1
        return counts

    @property
    def native(self) -> list[Package]:
        return [p for p in self.packages if p.source == "native"]

    @property
    def language(self) -> list[Package]:
        return [p for p in self.packages if p.source == "language"]

    def as_payload(self) -> dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "managers": self.managers,
            "counts": self.counts,
            "errors": self.errors,
            "packages": [p.as_dict() for p in self.packages],
        }

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "PackageScan":
        scan = cls(
            managers=list(payload.get("managers", [])),
            generated_at=payload.get("generated_at", now_iso()),
            errors=list(payload.get("errors", [])),
        )
        for raw in payload.get("packages", []):
            scan.packages.append(
                Package(
                    name=raw.get("name", ""),
                    version=str(raw.get("version", "")),
                    manager=raw.get("manager", ""),
                    source=raw.get("source", "native"),
                    arch=raw.get("arch", ""),
                    explicit=bool(raw.get("explicit", 0)),
                    description=raw.get("description", ""),
                    origin=raw.get("origin", ""),
                    size=int(raw.get("size", 0) or 0),
                )
            )
        return scan


def _notify(progress: Progress | None, stage: str, message: str) -> None:
    if progress:
        try:
            progress(stage, message)
        except Exception:
            pass


def available_managers() -> list[str]:
    checks = {
        "apt": ("dpkg-query",),
        "pacman": ("pacman",),
        "dnf": ("rpm",),
        "zypper": ("rpm",),
        "emerge": ("emerge",),
        "xbps": ("xbps-query",),
        "apk": ("apk",),
        "nix": ("nix-env", "nix"),
        "flatpak": ("flatpak",),
        "snap": ("snap",),
        "pip": ("pip", "pip3"),
        "npm": ("npm",),
        "cargo": ("cargo",),
        "gem": ("gem",),
    }
    found = []
    for manager, binaries in checks.items():
        if any(which(binary) for binary in binaries):
            if manager == "dnf" and system_path_exists("/var/lib/dpkg/status"):
                continue
            if manager == "zypper" and not which("zypper"):
                continue
            if manager in ("dnf", "zypper") and not which("rpm"):
                continue
            found.append(manager)
    return found


def scan_packages(
    *,
    include_language: bool = True,
    progress: Progress | None = None,
    timeout: float = 60,
) -> PackageScan:
    import time

    started = time.monotonic()
    scan = PackageScan()
    managers = available_managers()
    scan.managers = managers

    if "apt" in managers or system_path_exists("/var/lib/dpkg/status"):
        _notify(progress, "apt", "Reading dpkg database")
        _scan_apt(scan, timeout)
    if "pacman" in managers:
        _notify(progress, "pacman", "Reading pacman database")
        _scan_pacman(scan, timeout)
    if which("rpm") and (
        which("dnf") or which("zypper") or system_path_exists("/var/lib/rpm")
    ):
        _notify(progress, "rpm", "Reading RPM database")
        _scan_rpm(scan, timeout)
    if "apk" in managers:
        _notify(progress, "apk", "Reading APK database")
        _scan_apk(scan, timeout)
    if "xbps" in managers:
        _notify(progress, "xbps", "Reading XBPS database")
        _scan_xbps(scan, timeout)
    if which("emerge") or system_path_exists("/var/db/pkg"):
        _notify(progress, "emerge", "Reading Portage database")
        _scan_portage(scan)
    if "nix" in managers:
        _notify(progress, "nix", "Reading Nix profiles")
        _scan_nix(scan, timeout)
    if "flatpak" in managers:
        _notify(progress, "flatpak", "Reading Flatpak applications")
        _scan_flatpak(scan, timeout)
    if "snap" in managers:
        _notify(progress, "snap", "Reading Snap applications")
        _scan_snap(scan, timeout)
    if include_language:
        if "pip" in managers:
            _notify(progress, "pip", "Reading user pip packages")
            _scan_pip(scan, timeout)
        if "npm" in managers:
            _notify(progress, "npm", "Reading global npm packages")
            _scan_npm(scan, timeout)
        if "cargo" in managers:
            _notify(progress, "cargo", "Reading cargo packages")
            _scan_cargo(scan, timeout)
        if "gem" in managers:
            _notify(progress, "gem", "Reading gem packages")
            _scan_gem(scan, timeout)

    scan.duration_seconds = round(time.monotonic() - started, 2)
    scan.packages.sort(key=lambda p: (p.source != "native", p.manager, p.name.lower()))
    return scan


# --------------------------------------------------------------------------- #
# Native package managers
# --------------------------------------------------------------------------- #
def _scan_apt(scan: PackageScan, timeout: float) -> None:
    explicit: set[str] = set()
    if which("apt-mark"):
        result = run(["apt-mark", "showmanual"], timeout=min(timeout, 30))
        if result.ok:
            explicit = {line.strip() for line in result.stdout.splitlines() if line.strip()}
    fmt = "${Package}\\t${Version}\\t${Architecture}\\t${Status}\\t${Section}\\t${binary:Summary}\\n"
    result = run(["dpkg-query", "-W", f"-f={fmt}"], timeout=timeout)
    if not result.ok:
        result = run(["dpkg-query", "-W"], timeout=timeout)
        if not result.ok:
            scan.errors.append(f"dpkg-query: {result.stderr.strip()}")
            return
        for line in result.stdout.splitlines():
            parts = line.split(None, 1)
            if len(parts) == 2:
                scan.packages.append(
                    Package(name=parts[0], version=parts[1].strip(), manager="apt", source="native")
                )
        return
    for line in result.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 4:
            continue
        name, version, arch, status = parts[0], parts[1], parts[2], parts[3]
        if "installed" not in status:
            continue
        section = parts[4] if len(parts) > 4 else ""
        summary = parts[5] if len(parts) > 5 else ""
        scan.packages.append(
            Package(
                name=name,
                version=version,
                manager="apt",
                source="native",
                arch=arch,
                explicit=name in explicit,
                description=summary,
                origin=section,
            )
        )


def _scan_pacman(scan: PackageScan, timeout: float) -> None:
    explicit: set[str] = set()
    foreign: set[str] = set()
    result = run(["pacman", "-Qeq"], timeout=timeout)
    if result.ok:
        explicit = {line.strip() for line in result.stdout.splitlines() if line.strip()}
    result = run(["pacman", "-Qmq"], timeout=timeout)
    if result.ok:
        foreign = {line.strip() for line in result.stdout.splitlines() if line.strip()}
    result = run(["pacman", "-Q"], timeout=timeout)
    if not result.ok:
        scan.errors.append(f"pacman -Q: {result.stderr.strip()}")
        return
    versions = {}
    for line in result.stdout.splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2:
            versions[parts[0]] = parts[1].strip()
    descriptions: dict[str, str] = {}
    info = run(["pacman", "-Qi"], timeout=max(timeout, 90))
    if info.ok:
        current: dict[str, str] = {}
        last_key = ""
        for line in info.stdout.splitlines():
            if not line.strip():
                name = current.get("Name")
                if name:
                    descriptions[name] = current.get("Description", "")
                current = {}
                last_key = ""
                continue
            if line.startswith(" ") or line.startswith("\t"):
                if last_key:
                    current[last_key] = (current.get(last_key, "") + " " + line.strip()).strip()
                continue
            if ":" in line:
                key, value = line.split(":", 1)
                last_key = key.strip()
                current[last_key] = value.strip()
        if current.get("Name"):
            descriptions[current["Name"]] = current.get("Description", "")
    for name, version in versions.items():
        scan.packages.append(
            Package(
                name=name,
                version=version,
                manager="pacman",
                source="native",
                explicit=name in explicit,
                description=descriptions.get(name, ""),
                origin="AUR/foreign" if name in foreign else "official",
            )
        )


def _scan_rpm(scan: PackageScan, timeout: float) -> None:
    manager = "dnf" if which("dnf") else ("zypper" if which("zypper") else "rpm")
    explicit: set[str] = set()
    ostree = bool(which("rpm-ostree")) and system_path_exists("/run/ostree-booted")
    if ostree:
        # On rpm-ostree systems only layered packages are user-installed; the
        # base image should not be reinstalled as hundreds of individual RPMs.
        result = run(["rpm-ostree", "status", "--json"], timeout=min(timeout, 30))
        if result.ok:
            try:
                payload = json.loads(result.stdout)
            except ValueError:
                payload = {}
            deployments = payload.get("deployments") if isinstance(payload, dict) else None
            if isinstance(deployments, list) and deployments:
                deployment = deployments[0]
                for key in ("packages", "requested-local-packages", "requested-packages"):
                    for name in deployment.get(key, []) or []:
                        if isinstance(name, str) and name.strip():
                            explicit.add(name.strip())
    elif manager == "dnf" and which("dnf"):
        result = run(["dnf", "repoquery", "--userinstalled", "--qf", "%{name}\\n"], timeout=min(timeout, 40))
        if result.ok:
            explicit = {line.strip() for line in result.stdout.splitlines() if line.strip()}
    fmt = "%{NAME}\\t%{VERSION}-%{RELEASE}\\t%{ARCH}\\t%{SUMMARY}\\t%{GROUP}\\t%{SIZE}\\n"
    result = run(["rpm", "-qa", "--qf", fmt], timeout=max(timeout, 90))
    if not result.ok:
        result = run(["rpm", "-qa"], timeout=timeout)
        if not result.ok:
            scan.errors.append(f"rpm: {result.stderr.strip()}")
            return
        for line in result.stdout.splitlines():
            parts = line.rsplit("-", 2)
            if len(parts) == 3:
                scan.packages.append(
                    Package(name=parts[0], version=f"{parts[1]}-{parts[2]}", manager=manager, source="native")
                )
        return
    for line in result.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        name, version, arch = parts[0], parts[1], parts[2]
        summary = parts[3] if len(parts) > 3 else ""
        group = parts[4] if len(parts) > 4 else ""
        try:
            size = int(parts[5]) if len(parts) > 5 else 0
        except ValueError:
            size = 0
        scan.packages.append(
            Package(
                name=name,
                version=version,
                manager=manager,
                source="native",
                arch=arch,
                explicit=name in explicit,
                description=summary,
                origin=group,
                size=size,
            )
        )


def _scan_apk(scan: PackageScan, timeout: float) -> None:
    result = run(["apk", "info", "-v"], timeout=timeout)
    if not result.ok:
        scan.errors.append(f"apk: {result.stderr.strip()}")
        return
    for line in result.stdout.splitlines():
        line = line.strip()
        match = re.match(r"^(.+)-([0-9][^-]*)-r\d+$", line)
        if match:
            scan.packages.append(
                Package(name=match.group(1), version=match.group(2), manager="apk", source="native", explicit=True)
            )
        elif line:
            scan.packages.append(Package(name=line, manager="apk", source="native", explicit=True))


def _scan_xbps(scan: PackageScan, timeout: float) -> None:
    result = run(["xbps-query", "-l"], timeout=timeout)
    if not result.ok:
        scan.errors.append(f"xbps: {result.stderr.strip()}")
        return
    for line in result.stdout.splitlines():
        parts = line.split(None, 3)
        if len(parts) < 3 or parts[0] != "ii":
            continue
        name_version = parts[1]
        description = parts[3] if len(parts) > 3 else ""
        match = re.match(r"^(.+)-([^-]+)_\d+$", name_version)
        if match:
            scan.packages.append(
                Package(
                    name=match.group(1),
                    version=match.group(2),
                    manager="xbps",
                    source="native",
                    explicit=True,
                    description=description,
                )
            )


def _scan_portage(scan: PackageScan) -> None:
    root = Path("/var/db/pkg")
    if not root.is_dir():
        if system_path_exists("/var/db/pkg"):
            scan.errors.append(
                "Portage database exists on the host but its files are not visible inside this sandbox."
            )
        else:
            scan.errors.append("Portage database not found")
        return
    world: set[str] = set()
    for line in read_text("/var/lib/portage/world").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            world.add(line.split()[0])
    for category in root.iterdir():
        if not category.is_dir():
            continue
        for pkgdir in category.iterdir():
            if not pkgdir.is_dir():
                continue
            pf = pkgdir.name
            match = re.match(r"^(.+?)-(\d.*)$", pf)
            if not match:
                continue
            name = match.group(1)
            version = match.group(2)
            full = f"{category.name}/{name}"
            description = read_text(pkgdir / "DESCRIPTION").strip()
            scan.packages.append(
                Package(
                    name=full,
                    version=version,
                    manager="emerge",
                    source="native",
                    explicit=full in world or name in world,
                    description=description,
                    origin=category.name,
                )
            )


def _scan_nix(scan: PackageScan, timeout: float) -> None:
    result = run(["nix", "profile", "list", "--json"], timeout=timeout)
    if result.ok:
        try:
            payload = json.loads(result.stdout)
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            for name, entries in payload.items():
                for entry in entries if isinstance(entries, list) else []:
                    attr = entry.get("attrPath") or entry.get("name") or name
                    version = entry.get("version") or entry.get("originalUrl", "")
                    scan.packages.append(
                        Package(name=str(attr), version=str(version), manager="nix", source="native", explicit=True)
                    )
            return
        if isinstance(payload, list):
            for entry in payload:
                scan.packages.append(
                    Package(
                        name=str(entry.get("name", entry.get("attrPath", ""))),
                        version=str(entry.get("version", "")),
                        manager="nix",
                        source="native",
                        explicit=True,
                    )
                )
            return
    result = run(["nix-env", "-q"], timeout=timeout)
    if not result.ok:
        scan.errors.append(f"nix: {result.stderr.strip()}")
        return
    for line in result.stdout.splitlines():
        parts = line.split()
        if parts:
            scan.packages.append(
                Package(name=parts[0], version=parts[1] if len(parts) > 1 else "", manager="nix", source="native")
            )


# --------------------------------------------------------------------------- #
# Flatpak / Snap
# --------------------------------------------------------------------------- #
def _scan_flatpak(scan: PackageScan, timeout: float) -> None:
    result = run(
        ["flatpak", "list", "--app", "--columns=application,name,version,origin,installation"],
        timeout=max(timeout, 40),
    )
    if not result.ok:
        scan.errors.append(f"flatpak: {result.stderr.strip()}")
        return
    for line in result.stdout.splitlines():
        parts = line.split("\t")
        if not parts or not parts[0].strip():
            continue
        name = parts[0].strip()
        label = parts[1].strip() if len(parts) > 1 else name
        version = parts[2].strip() if len(parts) > 2 else ""
        origin = parts[3].strip() if len(parts) > 3 else ""
        install = parts[4].strip() if len(parts) > 4 else ""
        scan.packages.append(
            Package(
                name=name,
                version=version,
                manager="flatpak",
                source="flatpak",
                explicit=True,
                description=label,
                origin=f"{origin} ({install})".strip(),
            )
        )


def _scan_snap(scan: PackageScan, timeout: float) -> None:
    result = run(["snap", "list"], timeout=max(timeout, 40))
    if not result.ok:
        scan.errors.append(f"snap: {result.stderr.strip()}")
        return
    lines = result.stdout.splitlines()
    for line in lines[1:]:
        parts = re.split(r"\s{2,}", line.strip())
        if len(parts) < 2 or parts[0] == "Name":
            continue
        scan.packages.append(
            Package(
                name=parts[0],
                version=parts[1],
                manager="snap",
                source="snap",
                explicit=True,
                description="",
                origin=parts[4] if len(parts) > 4 else "",
            )
        )


# --------------------------------------------------------------------------- #
# Language ecosystems
# --------------------------------------------------------------------------- #
def _scan_pip(scan: PackageScan, timeout: float) -> None:
    candidates = []
    if which("python3"):
        candidates.append(["python3", "-m", "pip"])
    if which("pip"):
        candidates.append(["pip"])
    seen: set[str] = set()
    for base in candidates:
        result = run(
            [*base, "list", "--user", "--format=json", "--disable-pip-version-check"],
            timeout=min(timeout, 45),
        )
        if not result.ok:
            continue
        try:
            payload = json.loads(result.stdout)
        except ValueError:
            continue
        for item in payload if isinstance(payload, list) else []:
            name = item.get("name", "")
            if name and name not in seen:
                seen.add(name)
                scan.packages.append(
                    Package(
                        name=name,
                        version=str(item.get("version", "")),
                        manager="pip",
                        source="language",
                        explicit=True,
                    )
                )
        if seen:
            break


def _scan_npm(scan: PackageScan, timeout: float) -> None:
    result = run(["npm", "ls", "-g", "--depth=0", "--json"], timeout=min(timeout, 45))
    if not result.ok and not result.stdout.strip():
        scan.errors.append(f"npm: {result.stderr.strip()}")
        return
    try:
        payload = json.loads(result.stdout or "{}")
    except ValueError:
        return
    for name, data in (payload.get("dependencies") or {}).items():
        scan.packages.append(
            Package(
                name=name,
                version=str((data or {}).get("version", "")),
                manager="npm",
                source="language",
                explicit=True,
            )
        )


def _scan_cargo(scan: PackageScan, timeout: float) -> None:
    result = run(["cargo", "install", "--list"], timeout=min(timeout, 30))
    if not result.ok:
        scan.errors.append(f"cargo: {result.stderr.strip()}")
        return
    for line in result.stdout.splitlines():
        match = re.match(r"^(\S+)\s+v?(\S+?):?$", line.strip())
        if match:
            scan.packages.append(
                Package(
                    name=match.group(1),
                    version=match.group(2),
                    manager="cargo",
                    source="language",
                    explicit=True,
                )
            )


def _scan_gem(scan: PackageScan, timeout: float) -> None:
    result = run(["gem", "list", "--local"], timeout=min(timeout, 30))
    if not result.ok:
        return
    for line in result.stdout.splitlines():
        match = re.match(r"^(\S+)\s+\(([^)]+)\)", line.strip())
        if match:
            scan.packages.append(
                Package(
                    name=match.group(1),
                    version=match.group(2).split(",")[0].strip(),
                    manager="gem",
                    source="language",
                    explicit=True,
                )
            )


def language_export(scan: PackageScan) -> dict[str, str]:
    """Render language package sets into files a target machine can consume."""
    exports: dict[str, str] = {}
    for manager, filename in (("pip", "requirements.txt"), ("npm", "npm-global.txt"), ("cargo", "cargo-installed.txt"), ("gem", "gems.txt")):
        items = [p for p in scan.packages if p.manager == manager]
        if not items:
            continue
        if manager == "pip":
            exports[filename] = "\n".join(f"{p.name}=={p.version}" if p.version else p.name for p in sorted(items, key=lambda p: p.name)) + "\n"
        elif manager == "npm":
            exports[filename] = "\n".join(sorted(p.name for p in items)) + "\n"
        elif manager == "cargo":
            exports[filename] = "\n".join(f"{p.name}" for p in sorted(items, key=lambda p: p.name)) + "\n"
        else:
            exports[filename] = "\n".join(sorted(p.name for p in items)) + "\n"
    return exports
