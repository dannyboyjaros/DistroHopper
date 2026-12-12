"""Cross-distribution package name mapping.

The mapping is intentionally data driven (``data/package_map.json``) so users
can grow the knowledge base without touching code.  Every mapping records a
confidence level and the method that produced it, because guessing package
names silently is worse than admitting uncertainty.
"""

from __future__ import annotations

import difflib
import functools
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .. import paths
from ..util import read_json

NATIVE_MANAGERS = ("apt", "pacman", "dnf", "zypper", "emerge", "xbps", "apk", "nix")
ALL_MANAGERS = NATIVE_MANAGERS + ("flatpak", "snap")
LANGUAGE_MANAGERS = ("pip", "npm", "cargo", "gem", "go")

CONFIDENCE_ORDER = {
    "exact": 0,
    "alias": 1,
    "native": 2,
    "verified": 3,
    "fuzzy": 4,
    "same-name": 5,
    "unknown": 6,
    "skipped": 7,
}

CONFIDENCE_LABEL = {
    "exact": "Exact",
    "alias": "Mapped",
    "native": "Same distro",
    "verified": "Verified",
    "fuzzy": "Fuzzy",
    "same-name": "Same name?",
    "unknown": "Unknown",
    "skipped": "Skipped",
}


@dataclass
class PackageDefinition:
    id: str
    name: str
    category: str = ""
    names: dict[str, str] = field(default_factory=dict)
    note: str = ""

    def target(self, manager: str) -> str | None:
        value = self.names.get(manager)
        return value.strip() if value else None


@dataclass
class Mapping:
    source_name: str
    source_version: str
    source_manager: str
    target_manager: str
    target_name: str | None = None
    confidence: str = "unknown"
    method: str = ""
    note: str = ""
    category: str = ""
    canonical: str = ""
    alternatives: list[str] = field(default_factory=list)

    @property
    def mapped(self) -> bool:
        return bool(self.target_name) and self.confidence not in ("unknown", "skipped")

    def as_dict(self) -> dict[str, Any]:
        return {
            "source_name": self.source_name,
            "source_version": self.source_version,
            "source_manager": self.source_manager,
            "target_manager": self.target_manager,
            "target_name": self.target_name,
            "confidence": self.confidence,
            "method": self.method,
            "note": self.note,
            "category": self.category,
            "canonical": self.canonical,
            "alternatives": self.alternatives,
            "mapped": self.mapped,
        }


class PackageMap:
    def __init__(self, payload: dict[str, Any]):
        self.payload = payload
        self.managers: dict[str, dict[str, Any]] = payload.get("managers", {})
        self.aliases: dict[str, dict[str, str]] = payload.get("aliases", {})
        self.skip_suffixes = tuple(payload.get("skip_suffixes", ()))
        self.definitions: dict[str, PackageDefinition] = {}
        self._by_source: dict[tuple[str, str], str] = {}
        self._build()

    def _build(self) -> None:
        for raw in self.payload.get("packages", []):
            names = {
                manager: str(raw[manager])
                for manager in ALL_MANAGERS
                if raw.get(manager)
            }
            definition = PackageDefinition(
                id=raw["id"],
                name=raw.get("name") or raw["id"],
                category=raw.get("category", ""),
                names=names,
                note=raw.get("note", ""),
            )
            self.definitions[definition.id] = definition
            for manager, value in names.items():
                for token in _split_packages(value):
                    self._by_source[(manager, normalize_name(manager, token))] = definition.id
        for manager, alias_map in self.aliases.items():
            for alias, canonical in alias_map.items():
                if canonical in self.definitions:
                    self._by_source[(manager, normalize_name(manager, alias))] = canonical

    # ------------------------------------------------------------------ #
    def definition(self, canonical: str) -> PackageDefinition | None:
        return self.definitions.get(canonical)

    def canonical_for(self, name: str, manager: str) -> str | None:
        key = normalize_name(manager, name)
        if (manager, key) in self._by_source:
            return self._by_source[(manager, key)]
        # Slight cleanups used by distro packaging conventions.
        for candidate in _candidate_names(manager, key):
            found = self._by_source.get((manager, candidate))
            if found:
                return found
        return None

    def target_for(self, canonical: str, manager: str) -> str | None:
        definition = self.definitions.get(canonical)
        if not definition:
            return None
        return definition.target(manager)

    def search(self, query: str) -> list[PackageDefinition]:
        q = query.strip().lower()
        if not q:
            return []
        results = []
        for definition in self.definitions.values():
            haystack = " ".join([definition.id, definition.name, *definition.names.values()]).lower()
            if q in haystack:
                results.append(definition)
        return sorted(results, key=lambda d: (not d.name.lower().startswith(q), d.name))[:50]

    # ------------------------------------------------------------------ #
    def map_package(
        self,
        name: str,
        source_manager: str,
        target_manager: str,
        *,
        target_index: set[str] | None = None,
        include_dev: bool = False,
        version: str = "",
    ) -> Mapping:
        normalized = normalize_name(source_manager, name)
        source_is_skipped = self.is_skipped(normalized, include_dev=include_dev)
        mapping = Mapping(
            source_name=name,
            source_version=version,
            source_manager=source_manager,
            target_manager=target_manager,
        )

        # Same-manager transfers are lossless.
        if source_manager == target_manager and target_manager in NATIVE_MANAGERS:
            if not source_is_skipped:
                mapping.target_name = normalized
                mapping.confidence = "native"
                mapping.method = "same package manager"
                definition = self.definition(self.canonical_for(name, source_manager) or "")
                if definition:
                    mapping.category = definition.category
                return mapping

        canonical = self.canonical_for(name, source_manager)
        if canonical:
            definition = self.definitions[canonical]
            mapping.canonical = canonical
            mapping.category = definition.category
            mapping.note = definition.note
            target = definition.target(target_manager)
            if target and not source_is_skipped:
                mapping.target_name = target.split()[0]
                mapping.confidence = "exact"
                mapping.method = f"knowledge base ({canonical})"
                mapping.alternatives = target.split()[1:]
                return mapping
            if target_manager in ("flatpak", "snap") or source_manager in ("flatpak", "snap"):
                if target and not source_is_skipped:
                    mapping.target_name = target.split()[0]
                    mapping.confidence = "exact"
                    mapping.method = f"knowledge base ({canonical})"
                    return mapping

        if source_is_skipped:
            mapping.confidence = "skipped"
            mapping.method = "development/documentation package"
            mapping.note = "Excluded by default; enable 'development packages' to migrate."
            return mapping

        # Some targets (notably Nix, XBPS and apk) use the canonical upstream
        # name rather than the source distro's package name. When the knowledge
        # base has no explicit value, fall back to the canonical id and mark it
        # as unverified instead of suggesting a Debian/Arch-specific name.
        if canonical and target_manager in NATIVE_MANAGERS and target_manager != "emerge":
            definition = self.definitions[canonical]
            candidate = normalize_name(target_manager, definition.id)
            if target_index is not None:
                if candidate in target_index:
                    mapping.target_name = candidate
                    mapping.confidence = "verified"
                    mapping.method = f"canonical id ({canonical}) present in target index"
                    return mapping
            else:
                mapping.target_name = candidate
                mapping.confidence = "same-name"
                mapping.method = f"canonical id ({canonical})"
                mapping.note = (
                    mapping.note
                    or "Unverified: derived from the canonical app name; check the target repositories."
                )
                return mapping

        # Flatpak <-> native only works through the knowledge base, never by name.
        if source_manager in ("flatpak", "snap") or target_manager in ("flatpak", "snap"):
            mapping.confidence = "unknown"
            mapping.method = "no cross-format mapping"
            mapping.note = "Not in the knowledge base; install manually or search Flathub."
            return mapping

        same_name = _target_same_name_candidate(normalized, target_manager)
        if target_index is not None:
            if same_name and same_name in target_index:
                mapping.target_name = same_name
                mapping.confidence = "verified"
                mapping.method = "present in target package index"
                return mapping
            close = difflib.get_close_matches(normalized, target_index, n=1, cutoff=0.88)
            if close:
                mapping.target_name = close[0]
                mapping.confidence = "fuzzy"
                mapping.method = "similar name in target index"
                return mapping
        elif same_name:
            mapping.target_name = same_name
            mapping.confidence = "same-name"
            mapping.method = "normalized source name"
            mapping.note = mapping.note or "Unverified: package not in the knowledge base; check before installing."
            return mapping

        mapping.target_name = normalized if target_manager in NATIVE_MANAGERS else None
        mapping.confidence = "unknown"
        mapping.method = "no reliable mapping"
        mapping.note = mapping.note or "Search the target repositories manually."
        return mapping

    def is_skipped(self, normalized: str, include_dev: bool = False) -> bool:
        if include_dev or not self.skip_suffixes:
            return False
        return any(normalized.endswith(suffix) for suffix in self.skip_suffixes)

    def stats(self) -> dict[str, int]:
        return {
            "definitions": len(self.definitions),
            "managers": len(self.managers),
            "aliases": sum(len(v) for v in self.aliases.values()),
        }


def _split_packages(value: str) -> list[str]:
    return [token for token in re.split(r"[\s,]+", value.strip()) if token]


def normalize_name(manager: str, name: str) -> str:
    value = name.strip().lower()
    if ":" in value and manager in ("apt", "dpkg"):
        # Debian architecture qualifiers look like pkg:amd64. Do not confuse
        # them with the epoch prefix (1:pkg).
        match = re.match(
            r"^(.+?):(amd64|i386|arm64|armhf|armel|ppc64el|s390x|riscv64|all)$",
            value,
        )
        if match:
            value = match.group(1)
    value = re.sub(r"^[0-9]+:", "", value)  # dpkg epoch
    value = re.sub(r"\.(x86_64|amd64|aarch64|arm64|noarch)$", "", value)
    if manager == "pacman" and value.startswith("lib32-"):
        value = value[len("lib32-"):]
    if manager == "emerge":
        value = value.strip("/")
        if "/" in value:
            return value
        return value
    return value


def _candidate_names(manager: str, normalized: str) -> list[str]:
    candidates: list[str] = []
    if manager == "pacman":
        for suffix in ("-bin", "-git", "-appimage", "-stable"):
            if normalized.endswith(suffix):
                candidates.append(normalized[: -len(suffix)])
            candidates.append(normalized + suffix)
    if manager == "apt":
        if normalized.startswith("python3-"):
            candidates.append("python-" + normalized[len("python3-"):])
        if normalized.startswith("lib"):
            candidates.append(normalized[3:])
    if manager == "emerge" and "/" not in normalized:
        candidates.extend(
            [
                f"app-misc/{normalized}",
                f"app-editors/{normalized}",
                f"net-misc/{normalized}",
                f"sys-apps/{normalized}",
            ]
        )
    return candidates


def _target_same_name_candidate(normalized: str, manager: str) -> str | None:
    if manager == "emerge":
        return None
    if manager in ("apt", "dnf", "zypper", "xbps", "apk", "nix"):
        return normalized
    if manager == "pacman":
        return normalized
    return None


@functools.lru_cache(maxsize=1)
def load_package_map() -> PackageMap:
    payload = read_json(paths.data_file("package_map.json"), default={})
    if not payload:
        raise RuntimeError("Could not load the bundled package map.")
    return PackageMap(payload)


@functools.lru_cache(maxsize=1)
def load_distros() -> dict[str, Any]:
    return read_json(paths.data_file("distros.json"), default={"distros": [], "families": {}})


def distro_list() -> list[dict[str, Any]]:
    return list(load_distros().get("distros", []))


def distro_by_id(distro_id: str) -> dict[str, Any] | None:
    for distro in distro_list():
        if distro["id"] == distro_id:
            return distro
    return None


def manager_for_distro(distro_id: str) -> str:
    distro = distro_by_id(distro_id)
    if distro:
        return distro.get("manager", "")
    for family in load_distros().get("families", {}).values():
        if family.get("id") == distro_id:
            return family.get("manager", "")
    return ""


def distro_name(distro_id: str) -> str:
    distro = distro_by_id(distro_id)
    return distro["name"] if distro else distro_id


def install_command(distro_id: str, packages: Iterable[str]) -> str:
    distro = distro_by_id(distro_id) or {}
    template = distro.get("install", "sudo {manager} install {pkgs}")
    pkgs = " ".join(sorted(set(p for p in packages if p)))
    return template.replace("{pkgs}", pkgs).replace("{manager}", distro.get("manager", ""))


def search_command(distro_id: str, query: str) -> str:
    distro = distro_by_id(distro_id) or {}
    template = distro.get("search", "{query}")
    return template.replace("{query}", query)


def load_target_index(path: str | Path) -> set[str]:
    """Load a plain-text package list (one name per line) or JSON list."""
    payload = read_json(path, default=None)
    if isinstance(payload, list):
        return {normalize_name("apt", str(item)) for item in payload}
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    return {normalize_name("apt", line.strip()) for line in text.splitlines() if line.strip()}
