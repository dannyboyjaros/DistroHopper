"""Important home-directory data: sizing, selection rules and scanning."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from ..util import dir_stats, iter_tree, match_globs

Progress = Callable[[int, int, str], None]

DEFAULT_EXCLUDES: list[str] = [
    ".cache",
    ".local/share/Trash",
    ".local/share/baloo",
    ".local/share/RecentDocuments",
    ".thumbnails",
    "**/Cache",
    "**/cache",
    "**/GPUCache",
    "**/Code Cache",
    "**/node_modules",
    "**/.git",
    "**/.svn",
    "**/.hg",
    "**/__pycache__",
    "**/.venv",
    "**/venv",
    "**/.tox",
    "**/.mypy_cache",
    "**/.pytest_cache",
    "**/target",
    "**/dist",
    "**/build",
    "**/.gradle",
    "**/.m2/repository",
    "**/.cargo/registry",
    "**/.rustup",
    "**/.npm",
    "**/.yarn",
    "**/.pnpm-store",
    "**/Steam/steamapps",
    "**/.steam",
    "**/snap",
    "**/.var/app/*/cache",
    "**/.var/app/*/config/*/Cache",
    "**/Trash",
    "**/*.tmp",
    "**/*.part",
]

SENSITIVE_HIDDEN = {
    ".ssh",
    ".gnupg",
    ".aws",
    ".kube",
    ".docker",
    ".password-store",
    ".local",
    ".config",
}

RECOMMENDED_DIRS: dict[str, str] = {
    "Documents": "Documents",
    "Desktop": "Desktop",
    "Pictures": "Pictures",
    "Projects": "Projects",
    "project": "Projects",
    "Code": "Projects",
    "src": "Projects",
    "Templates": "Templates",
}

OPTIONAL_DIRS: dict[str, str] = {
    "Downloads": "Downloads",
    "Music": "Music",
    "Videos": "Videos",
    "Public": "Public",
}

HOME_DIR_LABELS = {
    "Documents": "Documents",
    "Desktop": "Desktop",
    "Pictures": "Pictures",
    "Downloads": "Downloads",
    "Music": "Music",
    "Videos": "Videos",
    "Templates": "Templates",
    "Public": "Public",
    "Projects": "Projects",
}


@dataclass
class HomeItem:
    path: Path
    name: str
    kind: str = "directory"
    files: int = 0
    bytes: int = 0
    recommended: bool = False
    category: str = ""
    is_custom: bool = False
    error: str = ""
    measured: bool = True
    sensitive: bool = False

    @property
    def selected_default(self) -> bool:
        return self.recommended

    def as_dict(self) -> dict[str, object]:
        return {
            "path": str(self.path),
            "name": self.name,
            "kind": self.kind,
            "files": self.files,
            "bytes": self.bytes,
            "recommended": self.recommended,
            "category": self.category,
            "measured": self.measured,
            "sensitive": self.sensitive,
        }


@dataclass
class HomeScan:
    items: list[HomeItem] = field(default_factory=list)
    home: Path = field(default_factory=Path.home)
    excludes: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDES))

    @property
    def total_bytes(self) -> int:
        return sum(item.bytes for item in self.items)

    @property
    def selected_bytes(self) -> int:
        return sum(item.bytes for item in self.items if item.selected_default)

    def selected(self) -> list[HomeItem]:
        return [item for item in self.items if item.selected_default]


def scan_home(
    home: Path | None = None,
    *,
    excludes: Iterable[str] | None = None,
    custom_paths: Iterable[str] = (),
    progress: Progress | None = None,
    max_files: int | None = None,
    measure_all: bool = False,
    measure_paths: Iterable[str] = (),
) -> HomeScan:
    home = Path(home or Path.home())
    exclude_list = list(excludes) if excludes is not None else list(DEFAULT_EXCLUDES)
    scan = HomeScan(home=home, excludes=exclude_list)
    requested = set()
    for raw in measure_paths:
        try:
            requested.add(str(Path(raw).expanduser()))
            requested.add(str(Path(raw).expanduser().resolve()))
        except OSError:
            requested.add(str(raw))

    candidates: list[tuple[Path, bool]] = []
    try:
        for child in sorted(home.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if child.is_symlink():
                continue
            # Show hidden folders too, but skip hidden files (handled by the
            # configuration catalog) and top-level cache directories.
            if child.name.startswith(".") and not child.is_dir():
                continue
            if child.name.startswith(".") and match_globs(child.name, exclude_list):
                continue
            candidates.append((child, False))
    except OSError:
        pass

    seen: set[str] = {str(path.resolve()) for path, _ in candidates}
    for raw in custom_paths:
        path = Path(os.path.expanduser(raw))
        if not path.is_absolute():
            path = home / path
        if not path.exists():
            continue
        key = str(path.resolve()) if not path.is_symlink() else str(path)
        if key in seen:
            continue
        seen.add(key)
        candidates.append((path, True))

    total = len(candidates)
    for index, (path, custom) in enumerate(candidates, start=1):
        if progress:
            try:
                progress(index, total, path.name)
            except Exception:
                pass
        item = HomeItem(
            path=path,
            name=path.name,
            kind="directory" if path.is_dir() else "file",
            is_custom=custom,
        )
        if custom:
            item.category = "Custom"
            item.recommended = True
        elif path.name in RECOMMENDED_DIRS:
            item.category = RECOMMENDED_DIRS[path.name]
            item.recommended = True
        elif path.name in OPTIONAL_DIRS:
            item.category = OPTIONAL_DIRS[path.name]
            item.recommended = False
        elif path.name.startswith("."):
            item.category = "Hidden"
            item.recommended = False
        else:
            item.category = "Other"
            item.recommended = False
        should_measure = (
            measure_all
            or custom
            or item.recommended
            or str(path) in requested
            or _resolved_str(path) in requested
        )
        item.measured = should_measure
        item.sensitive = path.name in SENSITIVE_HIDDEN
        if should_measure:
            if path.is_dir():
                def item_progress(
                    files: int, _bytes: int, *, _index=index, _name=path.name
                ) -> None:
                    if progress:
                        try:
                            progress(_index, total, f"Measuring {_name}: {files:,} files")
                        except Exception:
                            pass

                stats = dir_stats(path, exclude_list, progress=item_progress)
                item.files, item.bytes = stats.files, stats.bytes
            else:
                try:
                    item.files, item.bytes = 1, path.stat().st_size
                except OSError:
                    item.files, item.bytes = 0, 0
        scan.items.append(item)

    scan.items.sort(key=lambda item: (item.category == "Other", item.category == "Custom", item.name.lower()))
    return scan


def collect_home_files(
    items: Iterable[HomeItem],
    *,
    excludes: Iterable[str],
    progress: Callable[[int, int, str], None] | None = None,
) -> list[tuple[Path, str, int]]:
    """Return ``(absolute_path, relative_path, size)`` for selected home items."""
    excludes = list(excludes)
    files: list[tuple[Path, str, int]] = []
    selected = list(items)
    for index, item in enumerate(selected, start=1):
        if progress:
            try:
                progress(index, len(selected), item.name)
            except Exception:
                pass
        if not item.path.exists():
            continue
        if item.path.is_file():
            try:
                files.append((item.path, item.path.name, item.path.stat().st_size))
            except OSError:
                continue
            continue
        for path, size in iter_tree(item.path, excludes):
            try:
                rel = path.relative_to(item.path.parent)
            except ValueError:
                rel = Path(item.name) / path.name
            files.append((path, rel.as_posix(), size))
    return files


def resolve_custom_paths(values: Iterable[str], home: Path | None = None) -> list[str]:
    home = home or Path.home()
    resolved = []
    for value in values:
        value = value.strip()
        if not value:
            continue
        path = Path(os.path.expanduser(value))
        if not path.is_absolute():
            path = home / path
        resolved.append(str(path))
    return resolved


def _resolved_str(path: Path) -> str:
    try:
        return str(path.resolve())
    except OSError:
        return str(path)


def rules_to_text(excludes: Iterable[str]) -> str:
    return "\n".join(excludes)


def parse_rules(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]
