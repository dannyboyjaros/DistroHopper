from __future__ import annotations

import json
from pathlib import Path

import pytest

from distrohopper.core.pkgmap import PackageMap, load_package_map, normalize_name


@pytest.fixture(scope="module")
def pmap() -> PackageMap:
    return load_package_map()


def test_catalog_loads(pmap: PackageMap) -> None:
    assert len(pmap.definitions) > 100
    assert "firefox" in pmap.definitions
    assert pmap.definitions["firefox"].target("pacman") == "firefox"


def test_alias_to_arch(pmap: PackageMap) -> None:
    mapping = pmap.map_package("firefox-esr", "apt", "pacman")
    assert mapping.mapped
    assert mapping.target_name == "firefox"
    assert mapping.confidence == "exact"
    assert mapping.canonical == "firefox"


def test_debian_rename(pmap: PackageMap) -> None:
    assert pmap.map_package("docker.io", "apt", "pacman").target_name == "docker"
    assert pmap.map_package("build-essential", "apt", "pacman").target_name == "base-devel"
    assert pmap.map_package("python3", "apt", "pacman").target_name == "python"
    assert pmap.map_package("fonts-noto", "apt", "pacman").target_name == "noto-fonts"


def test_same_manager_is_native(pmap: PackageMap) -> None:
    mapping = pmap.map_package("vim", "apt", "apt")
    assert mapping.confidence == "native"
    assert mapping.target_name == "vim"


def test_dev_packages_skipped(pmap: PackageMap) -> None:
    mapping = pmap.map_package("libssl-dev", "apt", "pacman")
    assert mapping.confidence == "skipped"
    assert mapping.target_name is None
    included = pmap.map_package("libssl-dev", "apt", "pacman", include_dev=True)
    assert included.confidence != "skipped"


def test_same_name_unverified(pmap: PackageMap) -> None:
    mapping = pmap.map_package("some-tiny-tool", "apt", "pacman")
    assert mapping.confidence == "same-name"
    assert mapping.target_name == "some-tiny-tool"


def test_verified_with_target_index(pmap: PackageMap) -> None:
    mapping = pmap.map_package(
        "some-tiny-tool", "apt", "pacman", target_index={"some-tiny-tool", "firefox"}
    )
    assert mapping.confidence == "verified"


def test_fuzzy_target_index(pmap: PackageMap) -> None:
    mapping = pmap.map_package("chromum", "apt", "pacman", target_index={"chromium", "firefox"})
    assert mapping.confidence == "fuzzy"
    assert mapping.target_name == "chromium"


def test_flatpak_id_preserved(pmap: PackageMap) -> None:
    mapping = pmap.map_package("org.mozilla.firefox", "flatpak", "flatpak")
    assert mapping.confidence == "exact"
    assert mapping.target_name == "org.mozilla.firefox"


def test_flatpak_to_native_uses_knowledge_base(pmap: PackageMap) -> None:
    mapping = pmap.map_package("org.mozilla.firefox", "flatpak", "pacman")
    assert mapping.confidence == "exact"
    assert mapping.target_name == "firefox"


def test_unknown_cross_format(pmap: PackageMap) -> None:
    mapping = pmap.map_package("com.example.UnknownApp", "flatpak", "pacman")
    assert mapping.confidence == "unknown"
    assert mapping.target_name is None


def test_normalize_names() -> None:
    assert normalize_name("apt", "firefox:amd64") == "firefox"
    assert normalize_name("apt", "1:2.39.2-1") == "2.39.2-1"
    assert normalize_name("apt", "libfoo:arm64") == "libfoo"
    assert normalize_name("pacman", "lib32-mesa") == "mesa"
