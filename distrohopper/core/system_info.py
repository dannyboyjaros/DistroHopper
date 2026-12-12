"""Detection of the running distribution, desktop session and hardware."""

from __future__ import annotations

import configparser
import os
import platform
import pwd
import re
import shutil
import socket
from pathlib import Path
from typing import Any

from .. import paths
from ..util import (
    host_access_description,
    now_iso,
    read_text,
    run,
    sandbox_kind,
    system_path_exists,
    system_read_text,
    which,
)

FAMILY_MAP = {
    "debian": "debian",
    "raspbian": "debian",
    "ubuntu": "debian",
    "linuxmint": "debian",
    "lmde": "debian",
    "pop": "debian",
    "neon": "debian",
    "elementary": "debian",
    "zorin": "debian",
    "kali": "debian",
    "parrot": "debian",
    "mx": "debian",
    "devuan": "debian",
    "arch": "arch",
    "archarm": "arch",
    "endeavouros": "arch",
    "manjaro": "arch",
    "garuda": "arch",
    "cachyos": "arch",
    "artix": "arch",
    "arcolinux": "arch",
    "fedora": "fedora",
    "nobara": "fedora",
    "rhel": "fedora",
    "centos": "fedora",
    "rocky": "fedora",
    "almalinux": "fedora",
    "ol": "fedora",
    "amzn": "fedora",
    "opensuse": "suse",
    "opensuse-leap": "suse",
    "opensuse-tumbleweed": "suse",
    "opensuse-slowroll": "suse",
    "sles": "suse",
    "suse": "suse",
    "gentoo": "gentoo",
    "funtoo": "gentoo",
    "void": "void",
    "alpine": "alpine",
    "nixos": "nixos",
    "org.freedesktop.platform": "flatpak-runtime",
}

DE_NAMES = {
    "kde": "KDE Plasma",
    "plasma": "KDE Plasma",
    "gnome": "GNOME",
    "unity": "Unity",
    "xfce": "Xfce",
    "x-cinnamon": "Cinnamon",
    "cinnamon": "Cinnamon",
    "mate": "MATE",
    "lxqt": "LXQt",
    "lxde": "LXDE",
    "budgie": "Budgie",
    "pantheon": "Pantheon",
    "cosmic": "COSMIC",
    "deepin": "Deepin",
    "sway": "Sway",
    "hyprland": "Hyprland",
    "i3": "i3",
    "niri": "niri",
    "river": "River",
    "awesome": "awesome",
    "bspwm": "bspwm",
    "openbox": "Openbox",
    "dwm": "dwm",
}

WM_PROCESS_NAMES = [
    "kwin_wayland",
    "kwin_x11",
    "mutter",
    "gnome-shell",
    "xfwm4",
    "muffin",
    "marco",
    "openbox",
    "i3",
    "sway",
    "hyprland",
    "river",
    "labwc",
    "niri",
    "bspwm",
    "awesome",
    "qtile",
    "dwm",
    "xmonad",
    "fluxbox",
    "icewm",
    "enlightenment",
    "weston",
    "wayfire",
    "cage",
    "kwin",
]


def parse_os_release(text: str) -> dict[str, str]:
    data: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        value = value.replace("\\n", "\n").replace('\\"', '"').replace("\\$", "$")
        data[key.strip()] = value
    return data


def _distro_info() -> dict[str, Any]:
    os_release = parse_os_release(
        system_read_text("/etc/os-release") or system_read_text("/usr/lib/os-release")
    )
    if not os_release:
        os_release = {"ID": "unknown", "NAME": platform.system(), "PRETTY_NAME": platform.platform()}
    distro_id = (os_release.get("ID") or "unknown").lower()
    id_like = [part.strip().lower() for part in os_release.get("ID_LIKE", "").split()]
    family = FAMILY_MAP.get(distro_id)
    if not family:
        for candidate in [distro_id, *id_like]:
            if candidate in FAMILY_MAP:
                family = FAMILY_MAP[candidate]
                break
    if not family:
        for candidate in [distro_id, *id_like]:
            for known in FAMILY_MAP:
                if known in candidate:
                    family = FAMILY_MAP[known]
                    break
            if family:
                break
    family = family or "unknown"
    manager = {
        "debian": "apt",
        "arch": "pacman",
        "fedora": "dnf",
        "suse": "zypper",
        "gentoo": "emerge",
        "void": "xbps",
        "alpine": "apk",
        "nixos": "nix",
    }.get(family, "")
    return {
        "id": distro_id,
        "name": os_release.get("NAME", distro_id),
        "pretty_name": os_release.get("PRETTY_NAME", os_release.get("NAME", distro_id)),
        "version": os_release.get("VERSION", ""),
        "version_id": os_release.get("VERSION_ID", ""),
        "build_id": os_release.get("BUILD_ID", ""),
        "id_like": " ".join(id_like),
        "family": family,
        "package_manager": manager,
        "home_url": os_release.get("HOME_URL", ""),
        "variant": os_release.get("VARIANT", ""),
        "logo": os_release.get("LOGO", ""),
        "os_release_file": next(
            (p for p in ("/etc/os-release", "/usr/lib/os-release") if system_path_exists(p)), ""
        ),
        "sandbox": sandbox_kind(),
        "host_access": host_access_description(),
    }


def _init_system() -> str:
    if system_path_exists("/run/systemd/system"):
        return "systemd"
    if system_path_exists("/sbin/openrc"):
        return "OpenRC"
    if system_path_exists("/run/runit") or system_path_exists("/etc/runit"):
        return "runit"
    if system_path_exists("/sbin/s6-svscan"):
        return "s6"
    result = run(["ps", "-p", "1", "-o", "comm="], timeout=3)
    return result.stdout.strip() or "unknown"


def _bootloader() -> str:
    checks = [
        ("/sys/firmware/efi", "UEFI"),
        ("/boot/loader/loader.conf", "systemd-boot"),
        ("/boot/grub/grub.cfg", "GRUB"),
        ("/boot/grub2/grub.cfg", "GRUB 2"),
        ("/etc/default/grub", "GRUB"),
        ("/boot/limine.conf", "Limine"),
        ("/boot/refind_linux.conf", "rEFInd"),
        ("/etc/lilo.conf", "LILO"),
        ("/boot/extlinux/extlinux.conf", "extlinux"),
    ]
    found = []
    for path, name in checks:
        if system_path_exists(path) and name not in found:
            found.append(name)
    if not found:
        return "unknown"
    if "systemd-boot" in found:
        return "systemd-boot (UEFI)"
    if "GRUB" in found or "GRUB 2" in found:
        return "GRUB" + (" (UEFI)" if "UEFI" in found else " (BIOS)")
    return found[0] + (" (UEFI)" if "UEFI" in found else "")


def _desktop_info() -> dict[str, Any]:
    env = os.environ
    current = env.get("XDG_CURRENT_DESKTOP", "")
    session_desktop = env.get("XDG_SESSION_DESKTOP", "")
    desktop_session = env.get("DESKTOP_SESSION", "")
    combined = " ".join([current, session_desktop, desktop_session]).lower()
    desktop_id = current.split(":")[0] if current else (session_desktop or desktop_session)

    desktop_name = ""
    for key, label in DE_NAMES.items():
        if key in combined:
            desktop_name = label
            break
    if not desktop_name and desktop_id:
        desktop_name = desktop_id

    session_type = env.get("XDG_SESSION_TYPE", "")
    if not session_type:
        if env.get("WAYLAND_DISPLAY"):
            session_type = "wayland"
        elif env.get("DISPLAY"):
            session_type = "x11"
        else:
            session_type = "tty"
    session_type = session_type.lower()

    wm = _detect_window_manager(combined)
    dm = _display_manager()

    theme, icons, cursor = _desktop_theme(combined, desktop_name)
    fonts = _desktop_fonts()
    shell = _user_shell()
    terminal = _terminal(combined)
    return {
        "desktop": desktop_name or "Unknown",
        "desktop_id": desktop_id,
        "desktop_raw": current,
        "session_type": session_type,
        "window_manager": wm,
        "display_manager": dm,
        "theme": theme,
        "icon_theme": icons,
        "cursor_theme": cursor,
        "font": fonts.get("font", ""),
        "monospace_font": fonts.get("monospace", ""),
        "shell": shell,
        "terminal": terminal,
        "compositor": _compositor(session_type),
    }


def _detect_window_manager(combined: str) -> str:
    wmctrl = which("wmctrl")
    if wmctrl and os.environ.get("DISPLAY"):
        result = run([wmctrl, "-m"], timeout=3)
        if result.ok:
            for line in result.stdout.splitlines():
                if line.lower().startswith("name:"):
                    return line.split(":", 1)[1].strip()
    result = run(["ps", "-eo", "comm="], timeout=4)
    if result.ok:
        processes = {line.strip() for line in result.stdout.splitlines()}
        for name in WM_PROCESS_NAMES:
            if name in processes:
                pretty = DE_NAMES.get(name, name)
                return pretty if pretty != name else name
    for key, label in DE_NAMES.items():
        if key in combined and key in ("sway", "hyprland", "i3", "niri", "river", "awesome", "bspwm"):
            return label
    if "kde" in combined or "plasma" in combined:
        return "KWin"
    if "gnome" in combined:
        return "Mutter"
    if "xfce" in combined:
        return "Xfwm4"
    if "cinnamon" in combined:
        return "Muffin"
    if "mate" in combined:
        return "Marco"
    return "Unknown"


def _display_manager() -> str:
    candidates = {
        "gdm": "GDM",
        "gdm3": "GDM",
        "sddm": "SDDM",
        "lightdm": "LightDM",
        "greetd": "greetd",
        "cosmic-greeter": "COSMIC Greeter",
        "ly": "Ly",
        "lxdm": "LXDM",
        "slim": "SLiM",
    }
    default_file = system_read_text("/etc/X11/default-display-manager").strip()
    if default_file:
        base = Path(default_file).name
        if base in candidates:
            return candidates[base]
    result = run(["ps", "-eo", "comm="], timeout=4)
    if result.ok:
        processes = {line.strip() for line in result.stdout.splitlines()}
        for name, label in candidates.items():
            if name in processes:
                return label
    for name, label in candidates.items():
        if system_path_exists(f"/usr/bin/{name}") or system_path_exists(f"/usr/sbin/{name}"):
            return label
    return "Unknown"


def _read_kde_config() -> dict[str, str]:
    config = configparser.ConfigParser(strict=False, interpolation=None)
    try:
        text = read_text(Path.home() / ".config" / "kdeglobals")
        if text:
            config.read_string(text, source="kdeglobals")
    except (configparser.Error, OSError, ValueError):
        return {}
    values: dict[str, str] = {}
    for section in ("General", "Icons", "KDE"):
        if config.has_section(section):
            for key, value in config.items(section):
                values[f"{section}/{key}"] = value
    return values


def _desktop_theme(combined: str, desktop_name: str) -> tuple[str, str, str]:
    kde = _read_kde_config()
    theme = kde.get("General/ColorScheme", "")
    icons = kde.get("Icons/Theme", "")
    cursor = kde.get("General/CursorTheme", "")
    gsettings = which("gsettings")
    if gsettings:
        for schema, key, slot in (
            ("org.gnome.desktop.interface", "gtk-theme", "theme"),
            ("org.gnome.desktop.interface", "icon-theme", "icons"),
            ("org.gnome.desktop.interface", "cursor-theme", "cursor"),
        ):
            result = run([gsettings, "get", schema, key], timeout=3)
            if result.ok:
                value = result.stdout.strip().strip("'")
                if value:
                    if slot == "theme" and not theme:
                        theme = value
                    elif slot == "icons" and not icons:
                        icons = value
                    elif slot == "cursor" and not cursor:
                        cursor = value
    return theme or "Default", icons or "Default", cursor or "Default"


def _desktop_fonts() -> dict[str, str]:
    gsettings = which("gsettings")
    fonts = {"font": "", "monospace": ""}
    if gsettings:
        for key, slot in (("font-name", "font"), ("monospace-font-name", "monospace")):
            result = run([gsettings, "get", "org.gnome.desktop.interface", key], timeout=3)
            if result.ok:
                fonts[slot] = result.stdout.strip().strip("'")
    kde = _read_kde_config()
    if not fonts["font"]:
        fonts["font"] = kde.get("General/font", "")
    if not fonts["monospace"]:
        fonts["monospace"] = kde.get("General/fixed", "")
    return fonts


def _user_shell() -> str:
    try:
        return pwd.getpwuid(os.getuid()).pw_shell or os.environ.get("SHELL", "")
    except (KeyError, OSError):
        return os.environ.get("SHELL", "")


def _terminal(combined: str) -> str:
    env_terminal = os.environ.get("TERMINAL", "")
    if env_terminal:
        return env_terminal
    for name in ("kitty", "alacritty", "wezterm", "foot", "konsole", "gnome-terminal", "xfce4-terminal", "xterm"):
        if which(name):
            return name
    return "Unknown"


def _compositor(session_type: str) -> str:
    if session_type == "wayland":
        return "Wayland compositor"
    if os.environ.get("DISPLAY"):
        result = run(["ps", "-eo", "comm="], timeout=4)
        if result.ok:
            processes = {line.strip() for line in result.stdout.splitlines()}
            for name, label in (("picom", "Picom"), ("compton", "Compton"), ("compiz", "Compiz")):
                if name in processes:
                    return label
        return "X11 compositor"
    return "None"


def _hardware() -> dict[str, Any]:
    cpu_model = ""
    cpuinfo = read_text("/proc/cpuinfo")
    for line in cpuinfo.splitlines():
        if line.lower().startswith("model name"):
            cpu_model = line.split(":", 1)[1].strip()
            break
    if not cpu_model and platform.processor():
        cpu_model = platform.processor()
    memory_kib = 0
    for line in read_text("/proc/meminfo").splitlines():
        if line.startswith("MemTotal:"):
            try:
                memory_kib = int(line.split()[1])
            except (IndexError, ValueError):
                pass
            break
    gpus = _gpus()
    try:
        usage = shutil.disk_usage(Path.home())
        home_disk = {"total": usage.total, "used": usage.used, "free": usage.free}
    except OSError:
        home_disk = {}
    return {
        "cpu": cpu_model or "Unknown CPU",
        "cores": os.cpu_count() or 0,
        "architecture": platform.machine(),
        "memory_bytes": memory_kib * 1024,
        "gpus": gpus,
        "home_disk": home_disk,
    }


def _gpus() -> list[str]:
    found: list[str] = []
    drm = Path("/sys/class/drm")
    if drm.is_dir():
        for card in sorted(drm.glob("card[0-9]*")):
            uevent = read_text(card / "device" / "uevent")
            driver = ""
            for line in uevent.splitlines():
                if line.startswith("DRIVER="):
                    driver = line.split("=", 1)[1]
                    break
            if not driver:
                continue
            name = {
                "amdgpu": "AMD GPU (amdgpu)",
                "radeon": "AMD GPU (radeon)",
                "i915": "Intel GPU (i915)",
                "xe": "Intel GPU (xe)",
                "nouveau": "NVIDIA GPU (nouveau)",
                "nvidia": "NVIDIA GPU (nvidia)",
                "vmwgfx": "VMware GPU",
                "virtio_gpu": "VirtIO GPU",
                "vboxvideo": "VirtualBox GPU",
            }.get(driver, driver)
            if name not in found:
                found.append(name)
    if not found:
        lspci = which("lspci")
        if lspci:
            result = run([lspci, "-nn"], timeout=4)
            for line in result.stdout.splitlines():
                if re.search(r"(VGA compatible|3D controller|Display controller)", line, re.I):
                    found.append(line.split(": ", 1)[-1].strip())
    return found or ["Unknown GPU"]


def _package_managers() -> list[dict[str, Any]]:
    from .pkgmap import load_package_map

    managers = load_package_map().managers
    checks = {
        "apt": ("apt", "/var/lib/dpkg/status"),
        "pacman": ("pacman", "/var/lib/pacman/local"),
        "dnf": ("dnf", "/var/lib/rpm"),
        "zypper": ("zypper", "/var/lib/zypp"),
        "emerge": ("emerge", "/var/db/repos"),
        "xbps": ("xbps-install", "/var/db/xbps"),
        "apk": ("apk", "/lib/apk/db/installed"),
        "nix": ("nix", "/nix/store"),
        "flatpak": ("flatpak", None),
        "snap": ("snap", "/snap"),
    }
    result = []
    for manager, meta in managers.items():
        binary, marker = checks.get(manager, (manager, None))
        available = bool(which(binary)) or bool(marker and system_path_exists(marker))
        entry = {
            "id": manager,
            "label": meta.get("label", manager),
            "available": available,
        }
        if available:
            version = run([binary, "--version"], timeout=4)
            if version.ok:
                entry["version"] = version.stdout.splitlines()[0][:120]
        result.append(entry)
    return result


def _flatpak_remotes() -> list[dict[str, str]]:
    flatpak = which("flatpak")
    if not flatpak:
        return []
    result = run([flatpak, "remotes", "--columns=name,url"], timeout=8)
    remotes = []
    if result.ok:
        for line in result.stdout.splitlines():
            parts = line.split("\t")
            if parts and parts[0].strip():
                remotes.append({"name": parts[0].strip(), "url": parts[1].strip() if len(parts) > 1 else ""})
    return remotes


def detect_system() -> dict[str, Any]:
    """Return a nested snapshot of the current machine."""
    distro = _distro_info()
    desktop = _desktop_info()
    hardware = _hardware()
    managers = _package_managers()
    system = {
        "hostname": socket.gethostname(),
        "kernel": platform.release(),
        "kernel_version": platform.version(),
        "architecture": platform.machine(),
        "init": _init_system(),
        "bootloader": _bootloader(),
        "locale": os.environ.get("LANG", ""),
        "timezone": _timezone(),
        "keyboard": os.environ.get("XKB_DEFAULT_LAYOUT", ""),
        "user": pwd.getpwuid(os.getuid()).pw_name if hasattr(pwd, "getpwuid") else os.environ.get("USER", ""),
        "home": str(Path.home()),
        "uid": os.getuid(),
        "session": os.environ.get("XDG_SESSION_TYPE", ""),
    }
    return {
        "generated_at": now_iso(),
        "distro": distro,
        "system": system,
        "desktop": desktop,
        "hardware": hardware,
        "package_managers": managers,
        "flatpak_remotes": _flatpak_remotes(),
        "distrohopper": {
            "repo": str(paths.default_repo_root()),
            "package_map": "bundled",
        },
    }


def _timezone() -> str:
    tz = system_read_text("/etc/timezone").strip()
    if tz:
        return tz
    result = run(["sh", "-c", "readlink -f /etc/localtime"], timeout=5)
    target = result.stdout.strip() if result.ok else ""
    marker = "zoneinfo/"
    if marker in target:
        return target.split(marker, 1)[1]
    return os.environ.get("TZ", "")


def summary_rows(info: dict[str, Any]) -> list[tuple[str, str, str]]:
    """Flatten detection output into (section, label, value) rows for tables."""
    distro = info.get("distro", {})
    system = info.get("system", {})
    desktop = info.get("desktop", {})
    hardware = info.get("hardware", {})
    rows = [
        ("Distribution", "Name", distro.get("pretty_name", "")),
        ("Distribution", "ID", distro.get("id", "")),
        ("Distribution", "Version", distro.get("version") or distro.get("version_id", "")),
        ("Distribution", "Family", distro.get("family", "")),
        ("Distribution", "Native package manager", distro.get("package_manager", "")),
        ("System", "Hostname", system.get("hostname", "")),
        ("System", "Kernel", system.get("kernel", "")),
        ("System", "Architecture", system.get("architecture", "")),
        ("System", "Init system", system.get("init", "")),
        ("System", "Bootloader", system.get("bootloader", "")),
        ("System", "Locale", system.get("locale", "")),
        ("System", "Timezone", system.get("timezone", "")),
        ("System", "User", system.get("user", "")),
        ("System", "Host access", distro.get("host_access", "")),
        ("Desktop", "Desktop environment", desktop.get("desktop", "")),
        ("Desktop", "Session type", desktop.get("session_type", "")),
        ("Desktop", "Window manager", desktop.get("window_manager", "")),
        ("Desktop", "Display manager", desktop.get("display_manager", "")),
        ("Desktop", "GTK/Plasma theme", desktop.get("theme", "")),
        ("Desktop", "Icon theme", desktop.get("icon_theme", "")),
        ("Desktop", "Cursor theme", desktop.get("cursor_theme", "")),
        ("Desktop", "UI font", desktop.get("font", "")),
        ("Desktop", "Monospace font", desktop.get("monospace_font", "")),
        ("Desktop", "Login shell", desktop.get("shell", "")),
        ("Desktop", "Terminal", desktop.get("terminal", "")),
        ("Hardware", "CPU", f"{hardware.get('cpu', '')} ({hardware.get('cores', 0)} threads)"),
        ("Hardware", "Memory", _human(hardware.get("memory_bytes", 0))),
        ("Hardware", "GPU", ", ".join(hardware.get("gpus", []))),
    ]
    disk = hardware.get("home_disk") or {}
    if disk:
        rows.append(
            (
                "Hardware",
                "Home filesystem",
                f"{_human(disk.get('used', 0))} used of {_human(disk.get('total', 0))}",
            )
        )
    return [(section, label, value) for section, label, value in rows if value not in (None, "")]


def _human(num: int | float) -> str:
    value = float(num or 0)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TiB"
