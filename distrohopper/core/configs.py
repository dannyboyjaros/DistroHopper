"""Application and desktop configuration catalog + scanner."""

from __future__ import annotations

import glob
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from .. import paths
from ..util import iter_tree, read_json, slugify

Progress = Callable[[int, int, str], None]

CACHE_PATTERNS = [
    "**/Cache/**",
    "**/cache/**",
    "**/cache2/**",
    "**/CacheStorage/**",
    "**/GPUCache/**",
    "**/Code Cache/**",
    "**/ShaderCache/**",
    "**/GrShaderCache/**",
    "**/CachedData/**",
    "**/Crashpad/**",
    "**/startupCache/**",
    "**/shader-cache/**",
    "**/logs/**",
    "**/log/**",
    "**/tmp/**",
    "**/.git/**",
    "**/node_modules/**",
    "**/__pycache__/**",
]


@dataclass(frozen=True)
class ConfigEntry:
    id: str
    name: str
    category: str
    paths: tuple[str, ...]
    packages: tuple[str, ...] = ()
    sensitive: bool = False
    recommended: bool = True
    notes: str = ""
    excludes: tuple[str, ...] = ()
    exporters: tuple[str, ...] = ()

    @property
    def display_paths(self) -> list[str]:
        return [p.replace("~", "$HOME", 1) for p in self.paths]


@dataclass
class ConfigFile:
    path: Path
    rel_path: str
    size: int

    def as_dict(self) -> dict[str, Any]:
        return {"path": str(self.path), "rel_path": self.rel_path, "size": self.size}


@dataclass
class ConfigScan:
    entry: ConfigEntry
    files: list[ConfigFile] = field(default_factory=list)
    roots: list[Path] = field(default_factory=list)
    truncated: bool = False

    @property
    def present(self) -> bool:
        return bool(self.files) or bool(self.roots)

    @property
    def total_bytes(self) -> int:
        return sum(f.size for f in self.files)

    @property
    def total_files(self) -> int:
        return len(self.files)

    @property
    def id(self) -> str:
        return self.entry.id

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.entry.id,
            "name": self.entry.name,
            "category": self.entry.category,
            "present": self.present,
            "files": self.total_files,
            "bytes": self.total_bytes,
            "sensitive": self.entry.sensitive,
            "recommended": self.entry.recommended,
            "truncated": self.truncated,
        }


class ConfigCatalog:
    def __init__(self, payload: dict[str, Any]):
        self.categories: list[str] = list(payload.get("categories", []))
        for dynamic_category in ("Flatpak apps", "AppImage apps", "User installed apps"):
            if dynamic_category not in self.categories:
                self.categories.append(dynamic_category)
        self.entries: list[ConfigEntry] = []
        for raw in payload.get("entries", []):
            self.entries.append(
                ConfigEntry(
                    id=raw["id"],
                    name=raw["name"],
                    category=raw.get("category", "Other"),
                    paths=tuple(raw.get("paths", [])),
                    packages=tuple(raw.get("packages", [])),
                    sensitive=bool(raw.get("sensitive", False)),
                    recommended=bool(raw.get("recommended", True)),
                    notes=raw.get("notes", ""),
                    excludes=tuple(raw.get("excludes", [])),
                    exporters=tuple(raw.get("exporters", [])),
                )
            )
        self.by_id = {entry.id: entry for entry in self.entries}
        self._dynamic_ids: set[str] = set()

    def get(self, entry_id: str) -> ConfigEntry | None:
        return self.by_id.get(entry_id)

    def refresh_dynamic(self, home: Path | None = None) -> list[ConfigEntry]:
        """Rebuild per-app Flatpak and AppImage entries from the current host."""
        for entry_id in self._dynamic_ids:
            self.by_id.pop(entry_id, None)
        if self._dynamic_ids:
            self.entries = [entry for entry in self.entries if entry.id not in self._dynamic_ids]
            self._dynamic_ids.clear()
        dynamic = discover_dynamic_entries(home, existing=self.entries)
        for entry in dynamic:
            if entry.id in self.by_id:
                continue
            self.entries.append(entry)
            self.by_id[entry.id] = entry
            self._dynamic_ids.add(entry.id)
        return dynamic

    def category_rank(self, category: str) -> int:
        try:
            return self.categories.index(category)
        except ValueError:
            return len(self.categories)

    def recommended_ids(self) -> set[str]:
        return {entry.id for entry in self.entries if entry.recommended and not entry.sensitive}

    def sensitive_ids(self) -> set[str]:
        return {entry.id for entry in self.entries if entry.sensitive}

    def as_dict(self) -> dict[str, Any]:
        return {
            "categories": self.categories,
            "entries": [
                {
                    "id": entry.id,
                    "name": entry.name,
                    "category": entry.category,
                    "paths": list(entry.paths),
                    "packages": list(entry.packages),
                    "sensitive": entry.sensitive,
                    "recommended": entry.recommended,
                    "notes": entry.notes,
                    "excludes": list(entry.excludes),
                    "exporters": list(entry.exporters),
                }
                for entry in self.entries
            ],
        }


_CATALOG: ConfigCatalog | None = None


def load_catalog() -> ConfigCatalog:
    global _CATALOG
    if _CATALOG is None:
        payload = read_json(paths.data_file("config_catalog.json"), default={})
        _CATALOG = ConfigCatalog(payload)
    return _CATALOG


FLATPAK_CACHE_EXCLUDES = [
    "**/cache/**",
    "**/Cache/**",
    "**/GPUCache/**",
    "**/Code Cache/**",
    "**/CacheStorage/**",
    "**/tmp/**",
    "**/logs/**",
    "**/Crashpad/**",
]

APPIMAGE_DIRS = ("Applications", "AppImages", "Downloads", "bin", ".local/bin")


def discover_appimages(home: Path | None = None) -> list[dict[str, Any]]:
    """Find AppImage files in common user locations (top level only)."""
    home = Path(home or Path.home())
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    for name in APPIMAGE_DIRS:
        directory = home / name
        if not directory.is_dir():
            continue
        for path in sorted(directory.iterdir()):
            if not path.name.lower().endswith(".appimage"):
                continue
            key = str(path)
            if key in seen or not path.is_file():
                continue
            seen.add(key)
            stem = path.stem
            display = re.sub(
                r"[-_.]?(x86_64|amd64|aarch64|arm64|v?\d+(?:\.\d+)+).*$",
                "",
                stem,
                flags=re.IGNORECASE,
            ).strip("-_ .") or stem
            slug = slugify(display)
            candidates = []
            for variant in {display, display.lower(), stem, stem.lower(), slug}:
                candidates.extend(
                    [
                        home / ".config" / variant,
                        home / ".local" / "share" / variant,
                        home / f".{variant}",
                    ]
                )
            existing: list[str] = []
            for candidate in candidates:
                if candidate.exists() and str(candidate) not in existing:
                    existing.append(str(candidate))
            # Match case variants such as ~/.config/VeraCrypt for veracrypt.appimage.
            variants = {display.lower(), stem.lower(), slug.lower()}
            for root_name in (".config", ".local/share", ".local/state"):
                root = home / root_name
                if not root.is_dir():
                    continue
                try:
                    children = root.iterdir()
                except OSError:
                    continue
                for child in children:
                    if child.name.lower() in variants and str(child) not in existing:
                        existing.append(str(child))
            found.append(
                {
                    "path": key,
                    "name": display,
                    "slug": slug,
                    "config_paths": existing,
                }
            )
    return found


GENERIC_CONFIG_DIRS = {
    "autostart",
    "containers",
    "dconf",
    "environment.d",
    "fontconfig",
    "gtk-2.0",
    "gtk-3.0",
    "gtk-4.0",
    "ibus",
    "kde",
    "kde.org",
    "kdedefaults",
    "libaccounts-glib",
    "mozilla",
    "qtvirtualkeyboard",
    "xsettingsd",
    "pulse",
    "session",
    "systemd",
    "toolbox",
    "user-tmpfiles.d",
}

SYSTEM_PACKAGE_HINTS = (
    "glibc",
    "systemd",
    "filesystem",
    "kernel",
    "selinux",
    "flatpak",
    "rpm-ostree",
    "dnf",
    "pipewire",
    "wireplumber",
    "pulseaudio",
    "fontconfig",
    "mesa",
    "vulkan",
    "nvidia",
)


def _expanded(path_text: str, home: Path) -> str:
    expanded = os.path.expanduser(path_text)
    if str(Path.home()) != str(home) and expanded.startswith(str(Path.home())):
        expanded = str(home) + expanded[len(str(Path.home())):]
    return expanded


def _covered_directories(entries: list[ConfigEntry], home: Path) -> list[str]:
    covered: list[str] = []
    for entry in entries:
        for pattern in entry.paths:
            expanded = _expanded(pattern, home)
            try:
                matches = glob.glob(expanded, recursive=True)
            except OSError:
                matches = []
            if not matches and Path(expanded).exists():
                matches = [expanded]
            for match in matches:
                path = Path(match)
                if path.is_dir():
                    covered.append(str(path))
    return covered


def discover_dynamic_entries(
    home: Path | None = None,
    *,
    existing: list[ConfigEntry] | None = None,
) -> list[ConfigEntry]:
    home = Path(home or Path.home())
    entries: list[ConfigEntry] = []

    # One config unit per Flatpak application data directory. This replaces the
    # old single "~/.var/app" bucket and lets users select apps individually.
    var_app = home / ".var" / "app"
    if var_app.is_dir():
        try:
            app_dirs = sorted(
                (path for path in var_app.iterdir() if path.is_dir() and not path.name.startswith(".")),
                key=lambda path: path.name.lower(),
            )
        except OSError:
            app_dirs = []
        for app_dir in app_dirs:
            app_id = app_dir.name
            entries.append(
                ConfigEntry(
                    id=f"flatpak:{app_id}",
                    name=f"{app_id} (Flatpak)",
                    category="Flatpak apps",
                    paths=(f"~/.var/app/{app_id}",),
                    packages=(app_id,),
                    recommended=False,
                    notes=(
                        "Flatpak application data and settings. Caches, logs and crash reports are skipped. "
                        "Applications themselves are reinstalled by Flatpak ID during migration."
                    ),
                    excludes=tuple(FLATPAK_CACHE_EXCLUDES),
                )
            )

    # AppImages have no standard config location; inspect the common spots and
    # keep the AppImage file itself out of the backup.
    for appimage in discover_appimages(home):
        display = appimage["name"]
        slug = appimage["slug"] or "appimage"
        entry_id = f"appimage:{slug}"
        config_paths = appimage["config_paths"]
        entries.append(
            ConfigEntry(
                id=entry_id,
                name=f"{display} (AppImage)",
                category="AppImage apps",
                paths=tuple(config_paths),
                packages=(),
                recommended=bool(config_paths),
                notes=(
                    f"AppImage: {appimage['path']}\\n"
                    "Configuration candidates: ~/.config and ~/.local/share variants. "
                    "The AppImage binary itself is not backed up."
                ),
                excludes=tuple(FLATPAK_CACHE_EXCLUDES),
            )
        )

    # Per-application ~/.config directories not already covered by the curated
    # catalog. This catches user-installed native apps, AppImage settings and
    # anything else that follows the XDG config convention.
    covered = _covered_directories([*(existing or []), *entries], home)
    config_root = home / ".config"
    if config_root.is_dir():
        seen_ids = {entry.id for entry in entries}
        for directory in sorted(config_root.iterdir(), key=lambda path: path.name.lower()):
            if not directory.is_dir():
                continue
            name = directory.name
            if name in GENERIC_CONFIG_DIRS or name.startswith("."):
                continue
            if name.lower() in {hint.lower() for hint in SYSTEM_PACKAGE_HINTS}:
                continue
            if any(
                str(directory) == parent or str(directory).startswith(parent + os.sep)
                for parent in covered
            ):
                continue
            slug = slugify(name)
            entry_id = f"userconfig:{slug}"
            if entry_id in seen_ids:
                continue
            seen_ids.add(entry_id)
            entries.append(
                ConfigEntry(
                    id=entry_id,
                    name=f"{name} (user config)",
                    category="User installed apps",
                    paths=(f"~/.config/{name}",),
                    packages=(name,),
                    recommended=False,
                    notes=(
                        "Configuration directory discovered for an installed or portable application. "
                        "Enable it in Software configs if you want it in your rolling backup."
                    ),
                    excludes=tuple(FLATPAK_CACHE_EXCLUDES),
                )
            )
    return entries


def expand_entry_paths(entry: ConfigEntry, home: Path | None = None) -> list[Path]:
    """Expand a catalog entry's globs to existing paths (deduplicated)."""
    home = home or Path.home()
    found: list[Path] = []
    seen: set[str] = set()
    for pattern in entry.paths:
        expanded = os.path.expanduser(pattern)
        if home != Path.home() and expanded.startswith(str(Path.home())):
            expanded = str(home) + expanded[len(str(Path.home())):]
        matches = glob.glob(expanded, recursive=True)
        if not matches and Path(expanded).exists():
            matches = [expanded]
        for match in matches:
            path = Path(match)
            if not path.exists():
                continue
            key = str(path.resolve()) if not path.is_symlink() else str(path)
            if key in seen:
                continue
            seen.add(key)
            found.append(path)
    return found


def _relative_to_home(path: Path, home: Path) -> str:
    try:
        return path.relative_to(home).as_posix()
    except ValueError:
        return str(path)


def scan_entry(
    entry: ConfigEntry,
    home: Path | None = None,
    *,
    max_files: int = 60000,
) -> ConfigScan:
    home = home or Path.home()
    result = ConfigScan(entry=entry)
    excludes = [*CACHE_PATTERNS, *entry.excludes]
    seen_files: set[str] = set()
    for root in expand_entry_paths(entry, home):
        result.roots.append(root)
        if root.is_file():
            rel = _relative_to_home(root, home)
            try:
                size = root.stat().st_size
            except OSError:
                continue
            if rel not in seen_files:
                seen_files.add(rel)
                result.files.append(ConfigFile(root, rel, size))
            continue
        if root.is_dir():
            # Follow symlinked files (common with dotfile managers) but never
            # traverse symlinked directories, which could create loops.
            for file_path, size in iter_tree(root, excludes, ignore_symlinks=False):
                rel = _relative_to_home(file_path, home)
                if rel in seen_files:
                    continue
                seen_files.add(rel)
                result.files.append(ConfigFile(file_path, rel, size))
                if len(result.files) >= max_files:
                    result.truncated = True
                    break
        if result.truncated:
            break
    result.files.sort(key=lambda f: f.rel_path)
    return result


def scan_configs(
    *,
    only: Iterable[str] | None = None,
    home: Path | None = None,
    progress: Progress | None = None,
    catalog: ConfigCatalog | None = None,
    max_files_per_entry: int = 60000,
) -> list[ConfigScan]:
    catalog = catalog or load_catalog()
    catalog.refresh_dynamic(home)
    wanted = set(only) if only else None
    entries = [e for e in catalog.entries if wanted is None or e.id in wanted]
    results: list[ConfigScan] = []
    total = len(entries)
    for index, entry in enumerate(entries, start=1):
        if progress:
            try:
                progress(index, total, entry.name)
            except Exception:
                pass
        results.append(scan_entry(entry, home, max_files=max_files_per_entry))
    results.sort(key=lambda scan: (catalog.category_rank(scan.entry.category), scan.entry.name.lower()))
    return results


def total_scan_size(scans: Iterable[ConfigScan]) -> tuple[int, int]:
    files = 0
    size = 0
    for scan in scans:
        files += scan.total_files
        size += scan.total_bytes
    return files, size


def generate_dconf_dump() -> str:
    """Export a readable dconf dump for cross-desktop migration."""
    from ..util import run

    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS") or not _which("dconf"):
        return ""
    result = run(["dconf", "dump", "/"], timeout=30)
    return result.stdout if result.ok else ""


def generate_gsettings_dump() -> str:
    from ..util import run

    if not _which("gsettings"):
        return ""
    result = run(["gsettings", "list-recursively"], timeout=30)
    return result.stdout if result.ok else ""


def _which(name: str) -> str | None:
    from ..util import which

    return which(name)


# --------------------------------------------------------------------------- #
# Generated artefacts captured alongside configuration
# --------------------------------------------------------------------------- #
GENERATED_FILES = {
    "dconf.ini": "Readable dconf dump (dconf load / < dconf.ini)",
    "gsettings.txt": "Human readable GSettings dump",
    "packages.json": "Full package inventory with versions",
    "package-map.json": "Resolved cross-distro package mapping",
    "system-report.json": "Distro, desktop, hardware and bootloader report",
    "README.txt": "Restore instructions generated by DistroHopper",
}
