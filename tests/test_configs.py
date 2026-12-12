from __future__ import annotations

from pathlib import Path

from distrohopper.core.configs import (
    discover_appimages,
    discover_dynamic_entries,
    expand_entry_paths,
    load_catalog,
    scan_entry,
    scan_configs,
)
from distrohopper.core.homefiles import DEFAULT_EXCLUDES, scan_home
from distrohopper.util import iter_tree, match_globs


def test_glob_matching() -> None:
    assert match_globs("node_modules/pkg/index.js", ["**/node_modules"])
    assert match_globs("node_modules/pkg/index.js", ["node_modules"])
    assert match_globs("a/b/Cache/file", ["**/Cache/**"])
    assert match_globs("Cache/file", ["**/Cache/**"])
    assert not match_globs("Documents/file.txt", ["**/node_modules"])
    assert match_globs("venv/lib/file", ["**/venv"])


def test_home_excludes(tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / "Documents").mkdir(parents=True)
    (home / "Documents" / "keep.txt").write_text("keep")
    (home / "Documents" / "node_modules").mkdir()
    (home / "Documents" / "node_modules" / "drop.js").write_text("drop")
    (home / ".hiddenapp").mkdir()
    (home / ".hiddenapp" / "settings.ini").write_text("x=1")
    (home / ".cache").mkdir()
    (home / ".cache" / "junk.bin").write_text("junk")
    (home / ".bashrc").write_text("secret")
    files = list(iter_tree(home / "Documents", DEFAULT_EXCLUDES))
    assert [path.name for path, _ in files] == ["keep.txt"]
    scan = scan_home(home=home)
    documents = next(item for item in scan.items if item.name == "Documents")
    assert documents.files == 1
    assert documents.bytes == 4
    hidden = next(item for item in scan.items if item.name == ".hiddenapp")
    assert hidden.category == "Hidden"
    assert not hidden.measured
    assert all(item.name != ".cache" for item in scan.items)
    assert all(item.name != ".bashrc" for item in scan.items)


def test_catalog_scan(tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / ".config" / "kitty").mkdir(parents=True)
    (home / ".config" / "kitty" / "kitty.conf").write_text("font_size 12\n")
    (home / ".bashrc").write_text("alias ll='ls -l'\n")
    catalog = load_catalog()
    kitty = catalog.get("terminal-kitty")
    assert kitty is not None
    scan = scan_entry(kitty, home)
    assert scan.present
    assert scan.total_files == 1
    scans = scan_configs(only=["terminal-kitty", "shell-bash", "dconf"], home=home)
    assert len(scans) == 3
    assert {scan.id for scan in scans if scan.present} == {"terminal-kitty", "shell-bash"}
    assert catalog.recommended_ids()
    assert catalog.get("dev-ssh").sensitive  # type: ignore[union-attr]


def test_dynamic_app_discovery(tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / ".config" / "myapp").mkdir(parents=True)
    (home / ".config" / "myapp" / "settings.ini").write_text("x=1\n")
    (home / ".config" / "othernative").mkdir(parents=True)
    (home / ".config" / "othernative" / "settings.ini").write_text("x=1\n")
    (home / ".var" / "app" / "org.example.App" / "config").mkdir(parents=True)
    (home / ".var" / "app" / "org.example.App" / "config" / "app.conf").write_text("yes\n")
    (home / "AppImages").mkdir()
    appimage = home / "AppImages" / "myapp.appimage"
    appimage.write_bytes(b"not a real appimage")

    appimages = discover_appimages(home)
    assert len(appimages) == 1
    assert appimages[0]["name"] == "myapp"

    entries = discover_dynamic_entries(home, existing=[])
    ids = {entry.id for entry in entries}
    assert "flatpak:org.example.App" in ids
    assert "appimage:myapp" in ids
    assert "userconfig:othernative" in ids
    assert "userconfig:myapp" not in ids

    catalog = load_catalog()
    catalog.refresh_dynamic(home)
    assert catalog.get("flatpak:org.example.App") is not None
    assert catalog.get("appimage:myapp") is not None
    assert "appimage:myapp" in catalog.recommended_ids()
    scans = scan_configs(only=["flatpak:org.example.App", "appimage:myapp"], home=home)
    assert all(scan.present for scan in scans)


def test_expand_missing_paths(tmp_path: Path) -> None:
    catalog = load_catalog()
    entry = catalog.get("dconf")
    assert entry is not None
    assert expand_entry_paths(entry, tmp_path / "empty") == []
