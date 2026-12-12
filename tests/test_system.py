from __future__ import annotations

from distrohopper.core.system_info import parse_os_release, summary_rows


def test_parse_os_release() -> None:
    payload = parse_os_release(
        'NAME="Test Linux"\nID=testos\nID_LIKE="arch linux"\nPRETTY_NAME="Test Linux 1.0"\nVERSION_ID="1.0"\n'
    )
    assert payload["NAME"] == "Test Linux"
    assert payload["ID"] == "testos"
    assert payload["ID_LIKE"] == "arch linux"
    assert payload["VERSION_ID"] == "1.0"


def test_summary_rows_without_empty_values() -> None:
    info = {
        "distro": {"pretty_name": "Test Linux", "id": "test", "family": "arch", "package_manager": "pacman"},
        "system": {"hostname": "box", "kernel": "6.1", "architecture": "x86_64", "init": "systemd", "bootloader": "GRUB"},
        "desktop": {"desktop": "KDE Plasma", "session_type": "wayland", "window_manager": "KWin"},
        "hardware": {"cpu": "Test CPU", "cores": 8, "memory_bytes": 16 * 1024**3, "gpus": ["Test GPU"]},
    }
    rows = summary_rows(info)
    assert ("Distribution", "Name", "Test Linux") in rows
    assert all(value not in ("", None) for _section, _label, value in rows)
