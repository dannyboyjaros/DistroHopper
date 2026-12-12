# DistroHopper

**A portable Linux desktop migration manager.** DistroHopper scans the machine you are using, keeps a rolling content-addressed backup of your configuration and important files, records every installed package and its version, and builds a migration plan that maps your software onto a completely different distribution's package manager.

<p align="center">
  <img src="docs/dashboard.png" alt="DistroHopper dashboard" width="900">
</p>

---

## Why

Changing distributions should not mean losing a decade of carefully tuned shell aliases, desktop shortcuts, editor settings, game overlays and package choices. DistroHopper treats your desktop as a **rolling configuration database**:

- Back up once, then keep adding **rolling checkpoints** that only store changed data.
- Scan **Debian/Ubuntu, Arch, Fedora/RHEL, openSUSE, Gentoo, Void, Alpine and NixOS** package inventories.
- Map package names across `apt`, `pacman`, `dnf`, `zypper`, Portage, XBPS, apk and Nix — with an explicit confidence level for every mapping.
- Restore configuration into a **staging folder** first, or in place with a safety copy of overwritten files.
- Export the whole plan as a shell script, Markdown report and JSON bundle.

Everything is local. No account, no telemetry, no cloud.

---

## Feature tour

### Dashboard
Live system summary, package/config/home statistics, migration readiness per target and the latest rolling checkpoint.

### System scan
Detects distribution family, native package manager, desktop environment, window manager, session type, display manager, bootloader, init system, kernel, architecture, CPU, GPU, memory, locale, timezone, fonts, cursor/icon themes and configured Flatpak remotes. The report includes the active host-access method and scans the host rather than a Flatpak sandbox whenever possible.

### Package inventory
Reads native databases (`dpkg`, `pacman`, `rpm`, `apk`, `xbps`, Portage, Nix profiles) plus Flatpak, Snap and user language ecosystems (`pip`, global `npm`, `cargo`, `gem`). Versions, explicit-install flags, descriptions and origins are stored per checkpoint.

When DistroHopper is launched from inside a Flatpak, it automatically uses `flatpak-spawn --host` so package and system scans read the real host distribution (for example Bazzite/Fedora) instead of the sandbox runtime. The Packages page shows the active inventory source. A live progress bar at the bottom of the window reports the current scan step and elapsed time.

### Software configs
A software-centric view covering **all installed Flatpak apps, all discovered AppImages and user configuration directories**, plus the curated groups. Each row shows installed versions, detected config files, sensitive status, and whether it is enabled for backup. Flatpak and AppImage rows are still shown when no config directory exists yet. Enable a group directly from the detail panel or open it in the catalog.

### System configs (curated catalog)
75 curated backup units plus dynamically discovered per-app Flatpak, AppImage and `~/.config` groups, covering:
- KDE Plasma, GNOME/dconf, Xfce, Cinnamon, MATE, LXQt
- i3, Sway, Hyprland, Waybar, Polybar, Rofi, dunst/mako, Picom
- Bash, Zsh, Fish, Starship, tmux
- kitty, Alacritty, WezTerm, foot, xterm
- Vim, Neovim, Emacs, VS Code/VSCodium, JetBrains, Sublime
- Firefox, Chromium/Chrome, Brave, Vivaldi, LibreWolf, Thunderbird
- Discord, Signal, Telegram, Slack, Element
- mpv, VLC, OBS, GIMP, Inkscape, Krita, Blender, Kdenlive
- LibreOffice, Calibre, Git, SSH, GnuPG, Docker/Podman, cloud CLIs, language tools
- fonts, themes, wallpapers, user `.desktop` files, systemd user units, XDG MIME defaults, PipeWire, input methods and Flatpak data

Sensitive groups (SSH keys, GPG, browser sessions, cloud credentials, keyrings, registry tokens) are marked and off by default.

### Rolling backups
Content-addressed object storage with SHA-256 verification and Zstandard compression:

- Each file is stored once per unique content.
- Every checkpoint is a manifest referencing those objects.
- `Rolling update` only adds changed objects and reports the new bytes.
- Integrity verification decompresses every object and checks its hash.
- Garbage collection removes objects no checkpoint references.
- Snapshots can be exported as portable `tar.zst` archives.
- Restores can be dry-run, scoped to selected config groups/home folders and written to a staging directory.
- **Storage location** is selectable from Backups → Storage… or Settings: point the repository at a mounted USB drive, optionally copying the existing checkpoints/objects, then reopen the same folder on the new machine.

### Migration planner
For a chosen target distribution, DistroHopper produces:

| Output | Contents |
| --- | --- |
| Install script | Reviewable Bash with `DRY_RUN=1` support, split by manager |
| Markdown report | Summary, install commands, unknown packages, config plan, warnings |
| JSON plan | Machine-readable mapping with confidence and methods |
| Language exports | `requirements.txt`, `npm-global.txt`, `cargo-installed.txt`, `gems.txt` |
| Generated files | `packages.json`, `system-report.json`, `dconf.ini` when available |

The **Migrate now** action can apply the plan on the current machine: install native packages with PolicyKit (`pkexec`), install Flatpak/Snap/language packages, then restore selected configuration and home files with safety copies. It refuses to run when the plan targets a different package manager than the machine; use **This machine** to rebuild the plan for the running distribution. A dry-run mode lists the commands and file counts without changing anything.

Confidence levels are explicit:

- **Exact / Mapped** — knowledge-base mapping.
- **Verified** — present in a target package index you supplied.
- **Same distro** — source and target use the same manager.
- **Same name? / Fuzzy** — heuristic; included but flagged.
- **Unknown** — not installed automatically; search command provided.
- **Skipped** — development/documentation packages excluded by default.

Automatically installed dependencies are omitted from the plan by default (the target package manager resolves them). Use the **Deps** option or `--include-dependencies` when you really want to pin them.

<p align="center">
  <img src="docs/migration.png" alt="DistroHopper migration planner" width="900">
</p>

---

## Supported targets

22 target distributions with family-specific notes, install/update/search commands:

| Family | Package manager | Examples |
| --- | --- | --- |
| Debian | `apt` | Debian, Ubuntu, Linux Mint, Pop!_OS, elementary, Kali |
| Arch | `pacman` | Arch, EndeavourOS, Manjaro, Garuda |
| Fedora | `dnf` | Fedora, Nobara, RHEL, Rocky, AlmaLinux |
| SUSE | `zypper` | openSUSE Tumbleweed, openSUSE Leap |
| Gentoo | `emerge` | Gentoo, Funtoo |
| Void | `xbps` | Void Linux |
| Alpine | `apk` | Alpine Linux |
| Nix | `nix` | NixOS |

Flatpak and Snap applications are preserved by application ID on any target. Language packages are exported to ecosystem-native files rather than guessed.

The bundled knowledge base contains 177 common applications and aliases (Debian `docker.io`, `build-essential`, `firefox-esr`, Arch `base-devel`, `ttf-dejavu`, Fedora `akmod-nvidia`, Gentoo `www-client/firefox`, and more). It is plain JSON in `distrohopper/data/package_map.json` — easy to extend.

---

## Install

### Portable launcher (recommended for a checkout)

```bash
./run.sh gui
```

The first run creates `.venv` and installs PySide6. Python 3.11+ is required; Python 3.14+ ships the standard-library Zstandard module used for the smallest archives (older Pythons transparently fall back to gzip).

### pip

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[gui]"
.venv/bin/distrohopper gui
```

### Portable build / AppImage

Build prerequisites: Python 3.11+, `binutils` (PyInstaller needs `objdump`), and optionally `appimagetool`.

```bash
./build-appimage.sh
```

Produces:

- `dist/DistroHopper-portable-<arch>.tar.gz` — self-contained PyInstaller folder with a `portable.flag`, so its repository lives next to the executable.
- `dist/DistroHopper-<arch>.AppImage` when `appimagetool` is installed. Create an empty `portable.flag` next to the AppImage to keep data beside it; otherwise data goes to `~/.local/share/distrohopper`.

No root daemon is installed. Only package installation commands generated by the migration script use `sudo`.

---

## Quick start

1. Launch the app. The dashboard scans your system in the background.
2. Open **System configs**, review the catalog, keep or change the recommended selection. **Software configs** shows the same data grouped by installed application, including Flatpaks and AppImages.
3. Open **Home data**, choose documents/projects and tune exclusions. Recommended folders are measured automatically; optional folders are measured when selected or via **Measure all**.
4. Create a **checkpoint** from the dashboard or Backups page.
5. Later, use **Rolling update** to add changed files without duplicating data.
6. Open **Migration**, choose a target distro and press **Analyze**.
7. Review confidence and warnings, then export the bundle or keep the repository on a USB drive.
8. On the new distro, open **Backups → Storage…** and select the USB repository. **Migration** detects that the checkpoint came from another distribution, targets this machine automatically, and **Migrate now** installs packages and restores configuration/home data after confirmation. Review with dry-run first.
9. Log out or reboot so desktop settings take effect. Safety copies of overwritten files remain in the repository.

A self-contained demo is available in **Settings → Demo workspace** (or `distrohopper demo`). It creates a Debian 12 + KDE checkpoint with 65 packages, desktop configs and sample documents, plus a rolling update.

---

## CLI

The GUI is a front-end for the same core. Common commands:

```bash
# scan and inspect
distrohopper scan --packages --configs --home
distrohopper targets
distrohopper configs list --scan

# repository
distrohopper backup create --label "Fresh Debian" --configs recommended --home-selection recommended
distrohopper backup list
distrohopper backup update --note "One week later"
distrohopper backup show
distrohopper backup verify
distrohopper backup restore <snapshot> --dest ~/distrohopper-restore --dry-run
distrohopper backup restore <snapshot> --dest ~/distrohopper-restore
distrohopper backup export <snapshot> --out backup.tar.zst
distrohopper repo info

# migration
distrohopper migrate plan --target arch --out-dir ./migration-arch
distrohopper migrate plan --target fedora --index ./fedora-packages.txt

# GUI / demo
distrohopper gui
distrohopper demo
```

Global flags: `--repo PATH`, `--json`, `--quiet`, `--level 1..19`.

`restore` with no `--dest` restores in place. Existing files are skipped unless `--overwrite` is passed; overwritten originals are copied to `restore-safety/<timestamp>/` inside the repository first.

---

## Repository layout

```
~/.local/share/distrohopper/
├── distrohopper.json          # format marker
├── db.sqlite3                 # snapshots, packages, files, configs
├── objects/ab/cdef….zst       # content-addressed, compressed file blobs
├── snapshots/<id>/manifest.json
├── exports/                   # migration bundles and archives
├── restore-safety/            # originals replaced by in-place restores
└── .lock                      # prevents concurrent writers
```

The repository is portable: copy it, put it on a USB disk, or point the app at a mounted `/home` from another machine with `--repo`.

### Backup selection semantics

- **System configs** are scanned from the curated catalog plus dynamic Flatpak/AppImage/user config discovery. Absent entries are shown but not backed up.
- **Home data** covers top-level personal folders, custom paths and hidden folders. Hidden top-level cache entries (`.cache`, `.npm`, `.thumbnails`, etc.) are skipped by the rules; hidden data folders such as `.ssh`, `.gnupg`, `.var`, `.mozilla` and `.config` are listed and can be measured/selected. Caches, VCS metadata, `node_modules`, virtualenvs, package caches, Steam libraries and Trash are excluded by default. Rules are editable.
- Application configs under `~/.config` belong to the catalog, not the home section, so they are not duplicated accidentally.
- Hooks capture a readable `dconf dump`, a GSettings dump when available, the full package inventory and a system report alongside binary configs.

---

## Security and safety

- Sensitive entries are marked with a shield and are **not** selected by default.
- Nothing leaves the machine. The repository itself is **not encrypted**; keep it on an encrypted disk if it contains keys, sessions or credentials.
- Diagnostics are written to `~/.local/state/distrohopper/distrohopper.log` (rotating). Set `DISTROHOPPER_DEBUG=1` to re-raise CLI errors for development.
- Restoring browser profiles, SSH keys, GPG keys or keyrings is explicitly warned about. Prefer regenerating credentials or transferring them encrypted.
- In-place restore requires an explicit confirmation and creates a safety copy of overwritten files.
- Migration scripts install packages; they do not touch system configuration blindly. Review them and use `DRY_RUN=1` first. **Migrate now** shows a confirmation and supports a dry run.
- Automated package installs use `pkexec` for administrator privileges. On immutable rpm-ostree systems packages are layered and require a reboot.
- DistroHopper cannot back up system-only configuration that requires root (`/etc`, `/var/lib/bluetooth`, CUPS queues, NetworkManager connections). Recreate those on the target.

---

## Scope and limitations

- Hardware-specific settings (GPU drivers, monitor layouts, audio device profiles, input device IDs) often need adjustment after migration. DistroHopper flags this in the plan.
- Desktop configuration is generally tied to the desktop environment and major version. Restoring KDE config on GNOME is not meaningful.
- AUR/foreign Arch packages are identified but not installed automatically; use an AUR helper on the target.
- NixOS is declarative: the generated `nix profile install` commands are an imperative convenience, not a replacement for `configuration.nix`.
- Proprietary codecs and drivers may require target-specific repositories (RPM Fusion, Packman, Debian non-free, AUR).
- GUI config support is a curated catalog, not every application in existence. Adding an entry is a small JSON edit.
- Configuration symlinks (for example, dotfile-manager links) are read through and their content is backed up. A staging restore writes regular files; an in-place restore writes through the existing symlink. Home-file symlinks are skipped to avoid loops.
- Package mapping is best-effort; “Same name?” and “Fuzzy” results intentionally demand review.
- Package versions are recorded for reference and reporting. Cross-distro installs use the target repository's current version; pinning exact versions across distros is generally not meaningful.

---

## Development

```
distrohopper/
├── core/
│   ├── system_info.py     # distro, desktop, hardware detection
│   ├── packages.py        # native/flatpak/snap/language inventory
│   ├── pkgmap.py          # cross-distro package mapping
│   ├── configs.py         # curated config catalog + scanner
│   ├── homefiles.py       # home data sizing/exclusion rules
│   ├── objects.py         # content-addressed compressed store
│   ├── database.py        # SQLite schema + repository
│   ├── backup.py          # checkpoint/rolling/restore/export/verify
│   └── migrate.py         # plan generation, scripts, reports
├── gui/                   # PySide6 application
├── data/                  # package map, config catalog, distro database
└── assets/                # SVG icons
```

Run the tests:

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest -q
```

36 tests cover mapping, content-addressed storage, rolling checkpoints, deduplication, restore, archive export, integrity verification, path-traversal protection, config/Flatpak/AppImage discovery, hidden home folders, home exclusions, migration scripts and dry-run execution.

### Extending the knowledge base

Add an entry to `distrohopper/data/package_map.json`:

```json
{
  "id": "my-app",
  "name": "My App",
  "category": "Utilities",
  "apt": "my-app",
  "pacman": "my-app",
  "dnf": "my-app",
  "zypper": "my-app",
  "emerge": "app-misc/my-app",
  "flatpak": "org.example.MyApp"
}
```

Add source-name aliases under `"aliases"` when a distro renames the package. Add configuration groups in `distrohopper/data/config_catalog.json`.

---

## License

MIT. See `LICENSE`.
