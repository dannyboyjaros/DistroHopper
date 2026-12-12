"""Core scanning, backup and migration engine."""

from .backup import BackupManager, BackupResult, RestoreResult
from .configs import ConfigCatalog, ConfigEntry, scan_configs
from .database import RepositoryDB, SnapshotRecord
from .migrate import MigrationPlan, build_plan, plan_markdown, plan_script
from .objects import ObjectStore
from .packages import PackageScan, scan_packages
from .pkgmap import PackageMap, load_package_map
from .system_info import detect_system

__all__ = [
    "BackupManager",
    "BackupResult",
    "ConfigCatalog",
    "ConfigEntry",
    "MigrationPlan",
    "ObjectStore",
    "PackageMap",
    "PackageScan",
    "RepositoryDB",
    "RestoreResult",
    "SnapshotRecord",
    "build_plan",
    "detect_system",
    "load_package_map",
    "plan_markdown",
    "plan_script",
    "scan_configs",
    "scan_packages",
]
