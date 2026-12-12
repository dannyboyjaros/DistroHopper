# Changelog

## 1.0.0

Production release.

- Host-aware scanning from inside Flatpak via `flatpak-spawn --host`.
- Rolling content-addressed backups with SHA-256 verification, deduplication,
  safety copies and portable `tar.zst` export.
- Configurable backup storage (portable repository / USB drive), including
  copying existing checkpoints.
- Curated system configuration catalog plus dynamic Flatpak, AppImage and
  user `~/.config` discovery.
- Software configs view for all installed Flatpaks, AppImages and discovered
  native application settings, with per-group backup toggles.
- Cross-distribution migration planning for 22 distributions and 8 native
  package managers, plus Flatpak, Snap and language ecosystems.
- Automated **Migrate now** execution with PolicyKit, dry-run mode, safety
  copies and rpm-ostree awareness.
- Hidden home folders in the data chart, with lazy measurement.
- Bottom scan progress with stage, counters and elapsed time.
- Rotating diagnostic logs, schema checks, path-traversal protection and
  repository relocation safeguards.
- 36 automated tests and GitHub Actions CI.
