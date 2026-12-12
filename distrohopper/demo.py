"""Create a realistic demo repository for screenshots and first-run exploration."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Callable

from .core.backup import BackupManager, BackupOptions
from .core.configs import load_catalog, scan_configs
from .core.homefiles import scan_home
from .core.packages import PackageScan

ProgressFn = Callable[[str, int, int, str], None]

DEMO_PACKAGES = [
    # name, version, manager, source, explicit, description
    ("plasma-desktop", "5.27.10-1", "apt", "native", 1, "KDE Plasma desktop"),
    ("kwin-wayland", "5.27.10-1", "apt", "native", 1, "KDE window manager"),
    ("sddm", "0.21.0-1", "apt", "native", 1, "QML based X11 and Wayland display manager"),
    ("dolphin", "23.08.4-1", "apt", "native", 1, "KDE file manager"),
    ("konsole", "23.08.4-1", "apt", "native", 1, "KDE terminal emulator"),
    ("kate", "23.08.4-1", "apt", "native", 1, "KDE advanced text editor"),
    ("firefox-esr", "115.8.0esr-1", "apt", "native", 1, "Mozilla Firefox web browser"),
    ("thunderbird", "115.8.0-1", "apt", "native", 1, "Mozilla Thunderbird mail client"),
    ("libreoffice", "7.4.7-1", "apt", "native", 1, "Office productivity suite"),
    ("gimp", "2.10.34-1", "apt", "native", 1, "GNU Image Manipulation Program"),
    ("inkscape", "1.2.2-2", "apt", "native", 1, "Vector graphics editor"),
    ("krita", "5.2.2-1", "apt", "native", 1, "Digital painting studio"),
    ("blender", "3.6.9-1", "apt", "native", 1, "3D creation suite"),
    ("obs-studio", "29.0.2-1", "apt", "native", 1, "Streaming and recording software"),
    ("mpv", "0.35.1-4", "apt", "native", 1, "Command line video player"),
    ("vlc", "3.0.20-1", "apt", "native", 1, "Multimedia player"),
    ("spotify-client", "1.2.31.1205", "apt", "native", 1, "Spotify music streaming"),
    ("code", "1.86.2-1", "apt", "native", 1, "Visual Studio Code"),
    ("git", "1:2.39.2-1", "apt", "native", 1, "Fast, scalable distributed revision control"),
    ("neovim", "0.9.5-1", "apt", "native", 1, "Vim-fork focused on extensibility"),
    ("tmux", "3.3a-3", "apt", "native", 1, "Terminal multiplexer"),
    ("zsh", "5.9-4", "apt", "native", 1, "Shell with many features"),
    ("fish", "3.6.0-1", "apt", "native", 1, "Friendly interactive shell"),
    ("starship", "1.16.0-1", "apt", "native", 1, "Cross-shell prompt"),
    ("kitty", "0.32.1-1", "apt", "native", 1, "GPU based terminal emulator"),
    ("alacritty", "0.13.1-1", "apt", "native", 1, "GPU-accelerated terminal emulator"),
    ("waybar", "0.9.24-1", "apt", "native", 1, "Highly customizable Wayland bar"),
    ("rofi", "1.7.5-1", "apt", "native", 1, "Window switcher and launcher"),
    ("dunst", "1.9.2-1", "apt", "native", 1, "Lightweight notification daemon"),
    ("pipewire", "1.0.3-1", "apt", "native", 1, "Multimedia framework"),
    ("wireplumber", "0.4.17-1", "apt", "native", 1, "Session manager for PipeWire"),
    ("pavucontrol", "5.0-2", "apt", "native", 1, "PulseAudio volume control"),
    ("blueman", "2.4.1-1", "apt", "native", 1, "Bluetooth manager"),
    ("timeshift", "22.11.2-1", "apt", "native", 1, "System restore utility"),
    ("gparted", "1.5.0-1", "apt", "native", 1, "Partition editor"),
    ("virt-manager", "1:4.1.0-1", "apt", "native", 1, "Virtual machine manager"),
    ("docker.io", "24.0.7-1", "apt", "native", 1, "Linux container runtime"),
    ("docker-compose-v2", "2.24.6-1", "apt", "native", 1, "Compose plugin for Docker"),
    ("keepassxc", "2.7.6-1", "apt", "native", 1, "KeePassXC password manager"),
    ("syncthing", "1.27.2-1", "apt", "native", 1, "Continuous file synchronization"),
    ("nextcloud-desktop", "3.11.0-1", "apt", "native", 1, "Nextcloud desktop client"),
    ("transmission", "4.0.5-1", "apt", "native", 1, "BitTorrent client"),
    ("qbittorrent", "4.6.2-1", "apt", "native", 1, "BitTorrent client"),
    ("steam-installer", "1:1.0.0.78", "apt", "native", 1, "Valve Steam launcher"),
    ("lutris", "0.5.16-1", "apt", "native", 1, "Game launcher"),
    ("mangohud", "0.7.0-1", "apt", "native", 1, "Vulkan/OpenGL overlay"),
    ("noto-fonts", "20201225-2", "apt", "native", 1, "Noto fonts"),
    ("papirus-icon-theme", "20231201-1", "apt", "native", 1, "Papirus icon theme"),
    ("build-essential", "12.9", "apt", "native", 1, "Informational list of build-essential packages"),
    ("curl", "8.5.0-2", "apt", "native", 1, "Command line tool for transferring data"),
    ("ripgrep", "14.1.0-1", "apt", "native", 1, "Fast recursive grep"),
    ("fd-find", "9.0.0-3", "apt", "native", 1, "Simple, fast alternative to find"),
    ("jq", "1.7.1-3", "apt", "native", 1, "Lightweight JSON processor"),
    ("flatpak", "1.14.4-1", "apt", "native", 1, "Application deployment framework"),
    ("org.mozilla.firefox", "121.0", "flatpak", "flatpak", 1, "Firefox (Flatpak)"),
    ("com.spotify.Client", "1.2.31", "flatpak", "flatpak", 1, "Spotify (Flatpak)"),
    ("com.discordapp.Discord", "0.0.47", "flatpak", "flatpak", 1, "Discord (Flatpak)"),
    ("org.keepassxc.KeePassXC", "2.7.6", "flatpak", "flatpak", 1, "KeePassXC (Flatpak)"),
    ("code", "1.86.2", "snap", "snap", 1, "Visual Studio Code (Snap)"),
    ("requests", "2.31.0", "pip", "language", 1, "Python HTTP library"),
    ("rich", "13.7.1", "pip", "language", 1, "Rich text terminal library"),
    ("black", "24.2.0", "pip", "language", 1, "Python code formatter"),
    ("poetry", "1.7.1", "pip", "language", 1, "Python dependency management"),
    ("typescript", "5.3.3", "npm", "language", 1, "TypeScript compiler"),
    ("pnpm", "8.15.1", "npm", "language", 1, "Fast package manager"),
]

DEMO_SYSTEM = {
    "distro": {
        "id": "debian",
        "name": "Debian GNU/Linux",
        "pretty_name": "Debian GNU/Linux 12 (bookworm)",
        "version": "12 (bookworm)",
        "version_id": "12",
        "family": "debian",
        "package_manager": "apt",
        "id_like": "",
    },
    "system": {
        "hostname": "aurora",
        "kernel": "6.1.0-18-amd64",
        "architecture": "x86_64",
        "init": "systemd",
        "bootloader": "GRUB (UEFI)",
        "locale": "en_US.UTF-8",
        "timezone": "Europe/Berlin",
        "user": "alex",
        "home": "/home/alex",
    },
    "desktop": {
        "desktop": "KDE Plasma",
        "desktop_id": "KDE",
        "session_type": "wayland",
        "window_manager": "KWin",
        "display_manager": "SDDM",
        "theme": "Breeze Dark",
        "icon_theme": "Papirus-Dark",
        "cursor_theme": "Breeze",
        "font": "Noto Sans 10",
        "monospace_font": "JetBrains Mono 11",
        "shell": "/usr/bin/zsh",
        "terminal": "konsole",
        "compositor": "Wayland compositor",
    },
    "hardware": {
        "cpu": "AMD Ryzen 7 5800X 8-Core Processor",
        "cores": 16,
        "architecture": "x86_64",
        "memory_bytes": 32 * 1024**3,
        "gpus": ["AMD GPU (amdgpu)"],
        "home_disk": {"total": 1024**4, "used": 412 * 1024**3, "free": 612 * 1024**3},
    },
    "package_managers": [
        {"id": "apt", "label": "APT", "available": True, "version": "apt 2.6.1 (amd64)"},
        {"id": "flatpak", "label": "Flatpak", "available": True, "version": "Flatpak 1.14.4"},
        {"id": "snap", "label": "Snap", "available": True, "version": "snap 2.61"},
        {"id": "pacman", "label": "pacman", "available": False},
    ],
    "flatpak_remotes": [{"name": "flathub", "url": "https://dl.flathub.org/repo/"}],
}


def seed_demo(repo_root: Path, *, force: bool = True, progress: ProgressFn | None = None) -> Path:
    repo_root = Path(repo_root).expanduser().resolve()
    if repo_root.exists() and any(repo_root.iterdir()):
        if not force:
            raise RuntimeError(f"Demo repository already exists: {repo_root}")
        shutil.rmtree(repo_root)
    repo_root.mkdir(parents=True, exist_ok=True)
    source_home = repo_root / "demo-home"
    _write_demo_home(source_home)

    catalog = load_catalog()
    config_ids = {
        "kde",
        "shell-bash",
        "shell-zsh",
        "shell-fish",
        "terminal-kitty",
        "terminal-alacritty",
        "editors-vscode",
        "editors-neovim",
        "media-mpv",
        "media-obs",
        "system-fonts",
        "system-themes",
        "dev-git",
        "system-applications",
        "system-user-dirs",
        "system-systemd-user",
        "rofi",
        "dunst",
        "waybar",
    }
    config_scans = scan_configs(only=config_ids, home=source_home, catalog=catalog)
    home_scan = scan_home(home=source_home, custom_paths=[])
    selected_home = [item for item in home_scan.items if item.name in ("Documents", "Pictures", "Projects")]

    packages = PackageScan()
    for name, version, manager, source, explicit, description in DEMO_PACKAGES:
        from .core.packages import Package

        packages.packages.append(
            Package(
                name=name,
                version=version,
                manager=manager,
                source=source,
                explicit=bool(explicit),
                description=description,
                origin="flathub" if source == "flatpak" else "",
            )
        )
    packages.managers = ["apt", "flatpak", "snap", "pip", "npm"]

    manager = BackupManager(repo_root)
    options = BackupOptions(
        label="Debian 12 · KDE Plasma",
        note="Baseline desktop configuration, package inventory and important home folders.",
        config_ids=config_ids,
        home_items=selected_home,
        excludes=[],
        home_dir=str(source_home),
        include_packages=True,
        include_system=True,
    )
    first = manager.create_snapshot(
        options,
        system_info=DEMO_SYSTEM,
        package_scan=packages,
        config_scans=config_scans,
        progress=progress,
    )

    # Second snapshot: a rolling update that changes a couple of files.
    (source_home / ".config/kitty/kitty.conf").write_text(
        "font_family JetBrains Mono\nfont_size 12.5\nbackground_opacity 0.94\nwindow_padding_width 10\n"
    )
    (source_home / "Documents/notes/distro-migration.md").write_text(
        "# Migration notes\n\n- Export Firefox bookmarks\n- Keep SSH keys in the encrypted vault\n- Reinstall Steam library on the secondary drive\n"
    )
    options2 = BackupOptions.from_dict(options.as_dict())
    options2.label = "Rolling update · terminal tweak"
    options2.note = "Rolling update after theme and terminal tweaks."
    manager.update_snapshot(
        first.snapshot.id,
        options=options2,
        system_info=DEMO_SYSTEM,
        package_scan=packages,
        config_scans=scan_configs(only=config_ids, home=source_home, catalog=catalog),
        progress=progress,
    )
    manager.close()
    return repo_root


def _write_demo_home(home: Path) -> None:
    files: dict[str, str] = {
        ".config/kdeglobals": "[General]\nColorScheme=BreezeDark\nfont=Noto Sans,10,-1,5,50,0,0,0,0,0\nfixed=JetBrains Mono,10,-1,5,50,0,0,0,0,0\n\n[Icons]\nTheme=Papirus-Dark\n",
        ".config/kwinrc": "[Plugins]\nblurEnabled=true\n\n[Effect-blur]\nblurstrength=8\nnoise=0\n",
        ".config/kglobalshortcutsrc": "[kwin]\nShow Desktop=Meta+D,none,Show Desktop\n",
        ".config/plasma-org.kde.plasma.desktop-appletsrc": "[Containments][1]\nplugin=org.kde.panel\nwallpaperplugin=org.kde.image\n",
        ".config/kscreenlockerrc": "[Daemon]\nAutolock=true\nTimeout=900\n",
        ".config/kdeconnect/config": "[General]\nEnabledPlugins=ping,clipboard,notification\n",
        ".config/kitty/kitty.conf": "font_family JetBrains Mono\nfont_size 12\nbackground_opacity 0.96\n",
        ".config/alacritty/alacritty.toml": "[window]\nopacity = 0.95\n\n[font]\nsize = 12\n",
        ".config/Code/User/settings.json": '{\n  "editor.fontFamily": "JetBrains Mono",\n  "editor.fontSize": 14,\n  "workbench.colorTheme": "Default Dark Modern",\n  "telemetry.telemetryLevel": "off"\n}\n',
        ".config/nvim/init.lua": 'vim.opt.number = true\nvim.opt.relativenumber = true\nvim.opt.tabstop = 2\nvim.opt.shiftwidth = 2\n',
        ".config/mpv/mpv.conf": "vo=gpu\nhwdec=auto-safe\nsave-position-on-quit=yes\n",
        ".config/obs-studio/basic/profiles/Default/basic.ini": "[Output]\nMode=Advanced\n\n[Video]\nBaseCX=2560\nBaseCY=1440\n",
        ".config/gtk-3.0/settings.ini": "[Settings]\ngtk-theme-name=Breeze-Dark\ngtk-icon-theme-name=Papirus-Dark\ngtk-font-name=Noto Sans 10\n",
        ".config/gtk-4.0/settings.ini": "[Settings]\ngtk-theme-name=Breeze-Dark\ngtk-icon-theme-name=Papirus-Dark\n",
        ".bashrc": "# ~/.bashrc\nexport EDITOR=nvim\ncase $- in *i*) ;; *) return;; esac\nalias ll='eza -la --group-directories-first'\nPS1='\\u@\\h \\w\\$ '\n",
        ".zshrc": "export EDITOR=nvim\nexport PATH=\"$HOME/.local/bin:$PATH\"\nalias ll='eza -la --group-directories-first'\nalias gs='git status --short'\neval \"$(starship init zsh)\"\n",
        ".config/fish/config.fish": "set -gx EDITOR nvim\nstarship init fish | source\n",
        ".config/starship.toml": "add_newline = false\n\n[character]\nsuccess_symbol = \"[➜](bold green)\"\nerror_symbol = \"[➜](bold red)\"\n",
        ".config/rofi/config.rasi": 'configuration {\n  modi: "drun,run,window";\n  font: "Noto Sans 11";\n}\n',
        ".config/dunst/dunstrc": "[global]\nfont = Noto Sans 10\nframe_width = 2\n\n[urgency_normal]\nbackground = \"#1e1e2e\"\nforeground = \"#cdd6f4\"\n",
        ".config/waybar/config": '{\n  "layer": "top",\n  "modules-left": ["hyprland/workspaces"],\n  "modules-right": ["pulseaudio", "network", "battery", "clock"]\n}\n',
        ".config/waybar/style.css": "* { font-family: \"JetBrains Mono\"; font-size: 12px; }\n",
        ".gitconfig": "[user]\n\tname = Alex Rivera\n\temail = alex@example.com\n[init]\n\tdefaultBranch = main\n[core]\n\teditor = nvim\n",
        ".config/systemd/user/syncthing.service": "[Unit]\nDescription=Syncthing\n[Service]\nExecStart=/usr/bin/syncthing serve --no-browser\n[Install]\nWantedBy=default.target\n",
        ".local/share/applications/org.example.Notes.desktop": "[Desktop Entry]\nType=Application\nName=Notes\nExec=code --new-window ~/Documents/notes\n",
        ".local/share/fonts/JetBrainsMonoNerdFont-Regular.ttf.README": "Demo placeholder for a user font.\n",
        ".themes/Demo-Dark/index.theme": "[Desktop Entry]\nType=X-GNOME-Metatheme\nName=Demo-Dark\n",
        ".config/user-dirs.dirs": 'XDG_DESKTOP_DIR="$HOME/Desktop"\nXDG_DOCUMENTS_DIR="$HOME/Documents"\nXDG_DOWNLOAD_DIR="$HOME/Downloads"\nXDG_PICTURES_DIR="$HOME/Pictures"\nXDG_PROJECTS_DIR="$HOME/Projects"\n',
        "Documents/notes/distro-migration.md": "# Migration notes\n\n- Export Firefox bookmarks\n- Keep SSH keys in the encrypted vault\n- Reinstall Steam library on the secondary drive\n",
        "Documents/notes/hardware.md": "CPU: Ryzen 7 5800X\nGPU: Radeon RX 6800 XT\nMonitor: 2560x1440 @ 165 Hz\n",
        "Documents/finance-2026.csv": "month,income,expenses\n2026-01,4200,3100\n2026-02,4200,2890\n",
        "Pictures/wallpapers/aurora.jpg.README": "Demo placeholder for a wallpaper.\n",
        "Projects/homelab/README.md": "# Homelab\n\n- Pi-hole on 10.0.0.2\n- Backup target: NAS\n",
        "Projects/homelab/compose.yaml": "services:\n  pihole:\n    image: pihole/pihole:latest\n    restart: unless-stopped\n",
    }
    for relative, content in files.items():
        path = home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    for directory in ("Downloads", "Music", "Videos", "Templates", "Public"):
        (home / directory).mkdir(parents=True, exist_ok=True)
    (home / "Downloads" / "distrohopper-reading-list.txt").write_text(
        "https://www.debian.org/\nhttps://archlinux.org/\nhttps://fedoraproject.org/\nhttps://www.gentoo.org/\n"
    )
