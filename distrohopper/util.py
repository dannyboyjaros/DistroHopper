"""Small, dependency-free helpers shared by the core and the GUI."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

CHUNK = 1024 * 1024


# --------------------------------------------------------------------------- #
# Time / formatting
# --------------------------------------------------------------------------- #
def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def parse_iso(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return datetime.now(timezone.utc)


def human_time(value: str | datetime) -> str:
    dt = parse_iso(value) if isinstance(value, str) else value
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    delta = datetime.now(timezone.utc) - dt
    seconds = int(delta.total_seconds())
    if seconds < 0:
        return dt.astimezone().strftime("%Y-%m-%d %H:%M")
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    if seconds < 86400:
        return f"{seconds // 3600} h ago"
    if seconds < 86400 * 7:
        return f"{seconds // 86400} d ago"
    return dt.astimezone().strftime("%Y-%m-%d")


def human_size(num: float | int | None) -> str:
    if num is None:
        return "—"
    num = float(num)
    if num < 1024:
        return f"{int(num)} B"
    for unit in ("KiB", "MiB", "GiB", "TiB", "PiB"):
        num /= 1024.0
        if num < 1024 or unit == "PiB":
            return f"{num:.1f} {unit}" if num < 10 else f"{num:.0f} {unit}"
    return f"{num:.0f} B"


def human_count(num: int | None) -> str:
    if num is None:
        return "—"
    if num < 1000:
        return str(num)
    if num < 1_000_000:
        return f"{num / 1000:.1f}k"
    return f"{num / 1_000_000:.1f}M"


def slugify(text: str) -> str:
    text = text.strip().lower()
    text = re.sub(r"[^a-z0-9._-]+", "-", text)
    return re.sub(r"-{2,}", "-", text).strip("-") or "snapshot"


def short_id(length: int = 8) -> str:
    return os.urandom(16).hex()[:length]


# --------------------------------------------------------------------------- #
# Files
# --------------------------------------------------------------------------- #
def sha256_file(path: Path | str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(CHUNK)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def expanduser(path: str | Path, home: Path | None = None) -> Path:
    text = str(path)
    base = home or Path.home()
    if text == "~":
        return base
    if text.startswith("~/"):
        return base / text[2:]
    return Path(text).expanduser()


def is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except (ValueError, OSError):
        return False


def safe_relative(path: Path, root: Path) -> Path:
    """Return *path* relative to *root*, refusing traversal."""
    rel = path.relative_to(root)
    if rel.is_absolute() or any(part == ".." for part in rel.parts):
        raise ValueError(f"Unsafe relative path: {rel}")
    return rel


def normalize_globs(globs: Iterable[str]) -> list[str]:
    return [g.strip() for g in globs if g and g.strip() and not g.strip().startswith("#")]


def match_globs(rel_path: str, globs: Iterable[str]) -> bool:
    """Match a POSIX relative path against a list of glob patterns.

    Patterns without a slash match any path component (``node_modules``),
    patterns with a slash match the whole relative path, and a trailing
    ``/`` means "directory and everything below".
    """
    rel = rel_path.replace(os.sep, "/")
    while rel.startswith("./"):
        rel = rel[2:]
    parts = rel.split("/")
    for raw in globs:
        pattern = raw.replace(os.sep, "/").strip()
        if not pattern:
            continue
        dir_only = pattern.endswith("/")
        pattern = pattern.rstrip("/")
        variants = [pattern]
        # A leading **/ must also match the top level (fnmatch needs a slash).
        if pattern.startswith("**/"):
            variants.append(pattern[3:])
        if "/" in pattern:
            for variant in variants:
                if fnmatch.fnmatch(rel, variant) or fnmatch.fnmatch(rel, variant + "/*"):
                    return True
            # Prefix-less suffixes still match nested files.
            for variant in variants:
                if variant.startswith("*/") and fnmatch.fnmatch(rel, variant[2:]):
                    return True
        else:
            if dir_only:
                if any(fnmatch.fnmatch(part, pattern) for part in parts[:-1]):
                    return True
            elif any(fnmatch.fnmatch(part, pattern) for part in parts):
                return True
    return False


def iter_tree(
    root: Path,
    excludes: Iterable[str] = (),
    ignore_symlinks: bool = True,
    max_entries: int | None = None,
) -> Iterator[tuple[Path, int]]:
    """Yield ``(file_path, size)`` for regular files below *root*."""
    root = Path(root)
    if root.is_file():
        try:
            if not root.is_symlink() or not ignore_symlinks:
                yield root, root.stat().st_size
        except OSError:
            return
        return
    if not root.exists() or not root.is_dir():
        return
    excludes = list(excludes)
    count = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(dirpath)
        try:
            rel_dir = current.relative_to(root).as_posix()
        except ValueError:
            rel_dir = ""
        keep = []
        for name in dirnames:
            rel = f"{rel_dir}/{name}" if rel_dir else name
            if match_globs(rel, excludes):
                continue
            keep.append(name)
        dirnames[:] = keep
        for name in filenames:
            path = current / name
            rel = f"{rel_dir}/{name}" if rel_dir else name
            if match_globs(rel, excludes):
                continue
            try:
                if path.is_symlink() and ignore_symlinks:
                    continue
                if not path.is_file():
                    continue
                yield path, path.stat().st_size
            except OSError:
                continue
            count += 1
            if max_entries is not None and count >= max_entries:
                return


@dataclass
class DirStats:
    files: int = 0
    bytes: int = 0


def dir_stats(
    root: Path,
    excludes: Iterable[str] = (),
    progress: Callable[[int, int], None] | None = None,
) -> DirStats:
    stats = DirStats()
    for _path, size in iter_tree(root, excludes):
        stats.files += 1
        stats.bytes += size
        if progress and stats.files % 250 == 0:
            progress(stats.files, stats.bytes)
    return stats


def atomic_write_json(path: Path | str, payload: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False, default=str)
            handle.write("\n")
        os.replace(temp, path)
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise


def read_json(path: Path | str, default: Any = None) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def ensure_dir(path: Path | str) -> Path:
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    return path


# --------------------------------------------------------------------------- #
# Processes
# --------------------------------------------------------------------------- #
@dataclass
class CommandResult:
    argv: list[str]
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    @property
    def text(self) -> str:
        return self.stdout if self.stdout.strip() else self.stderr


def _run_local(
    argv: Iterable[str],
    *,
    timeout: float = 60,
    check: bool = False,
    env: dict[str, str] | None = None,
    input_text: str | None = None,
) -> CommandResult:
    argv = [str(a) for a in argv]
    merged_env = dict(os.environ)
    merged_env.update({"LC_ALL": "C", "LANG": "C", "LANGUAGE": "C"})
    if env:
        merged_env.update(env)
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
            env=merged_env,
            input=input_text,
        )
    except FileNotFoundError:
        return CommandResult(argv, 127, "", f"{argv[0]}: command not found")
    except subprocess.TimeoutExpired:
        return CommandResult(argv, 124, "", f"{argv[0]}: timed out after {timeout:.0f}s")
    except OSError as exc:
        return CommandResult(argv, 126, "", str(exc))
    if check and proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({proc.returncode}): {' '.join(argv)}\n{proc.stderr.strip()}"
        )
    return CommandResult(argv, proc.returncode, proc.stdout, proc.stderr)


# --------------------------------------------------------------------------- #
# Sandbox / host bridge
#
# DistroHopper is often started from inside a Flatpak (for example when it is
# launched by an AI coding harness). The Flatpak runtime is not the user's
# distribution, so package and system scans would only see the sandbox. When
# `flatpak-spawn --host` is available, route introspection commands to the
# host session instead. Home directories are shared, so config/home backups
# remain unchanged.
# --------------------------------------------------------------------------- #
_HOST_BRIDGE_UNSET = object()
_HOST_BRIDGE: str | None | object = _HOST_BRIDGE_UNSET


def sandbox_kind() -> str:
    if os.environ.get("FLATPAK_ID") or os.environ.get("container") == "flatpak":
        return "flatpak"
    try:
        marker = Path("/run/host/container-manager").read_text(encoding="utf-8").strip()
    except OSError:
        marker = ""
    if marker:
        return marker
    if os.environ.get("SNAP"):
        return "snap"
    return ""


def host_bridge() -> str | None:
    """Return the flatpak-spawn path when host access is usable."""
    global _HOST_BRIDGE
    if _HOST_BRIDGE is not _HOST_BRIDGE_UNSET:
        return _HOST_BRIDGE  # type: ignore[return-value]
    _HOST_BRIDGE = None
    if sandbox_kind() != "flatpak":
        return None
    spawn = shutil.which("flatpak-spawn")
    if not spawn:
        return None
    result = _run_local(
        [spawn, "--host", "--env=LC_ALL=C", "--env=LANG=C", "sh", "-c", "test -f /etc/os-release"],
        timeout=8,
    )
    if result.returncode == 0:
        _HOST_BRIDGE = spawn
    return _HOST_BRIDGE  # type: ignore[return-value]


def host_access_description() -> str:
    if host_bridge():
        return "host (flatpak-spawn)"
    kind = sandbox_kind()
    return f"{kind} sandbox (host access unavailable)" if kind else "local system"


_HOST_WHICH_CACHE: dict[str, str | None] = {}


def run(
    argv: Iterable[str],
    *,
    timeout: float = 60,
    check: bool = False,
    env: dict[str, str] | None = None,
    input_text: str | None = None,
    host: bool | None = None,
) -> CommandResult:
    argv = [str(a) for a in argv]
    bridge = host_bridge()
    if host is None:
        host = bridge is not None
    if host and bridge:
        prefix = [bridge, "--host", "--env=LC_ALL=C", "--env=LANG=C"]
        if env:
            prefix.extend(f"--env={key}={value}" for key, value in env.items())
        argv = prefix + argv
        env = None
    return _run_local(
        argv,
        timeout=timeout,
        check=check,
        env=env,
        input_text=input_text,
    )


def which(*names: str, host: bool | None = None) -> str | None:
    bridge = host_bridge()
    if host is None:
        host = bridge is not None
    if host and bridge:
        for name in names:
            if name in _HOST_WHICH_CACHE:
                found = _HOST_WHICH_CACHE[name]
            else:
                result = _run_local(
                    [
                        bridge,
                        "--host",
                        "--env=LC_ALL=C",
                        "sh",
                        "-c",
                        'command -v "$1" 2>/dev/null',
                        "sh",
                        name,
                    ],
                    timeout=6,
                )
                value = result.stdout.strip().splitlines()
                found = value[0] if result.returncode == 0 and value else None
                _HOST_WHICH_CACHE[name] = found
            if found:
                return found
        return None
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


def system_path_exists(path: Path | str, *, host: bool | None = None) -> bool:
    bridge = host_bridge()
    if host is None:
        host = bridge is not None
    if host and bridge:
        result = _run_local(
            [bridge, "--host", "--env=LC_ALL=C", "sh", "-c", 'test -e "$1"', "sh", str(path)],
            timeout=6,
        )
        return result.returncode == 0
    try:
        return Path(path).exists()
    except OSError:
        return False


def system_read_text(path: Path | str, default: str = "", *, host: bool | None = None) -> str:
    bridge = host_bridge()
    if host is None:
        host = bridge is not None
    if host and bridge:
        result = _run_local(
            [bridge, "--host", "--env=LC_ALL=C", "sh", "-c", 'cat "$1" 2>/dev/null', "sh", str(path)],
            timeout=10,
        )
        return result.stdout if result.returncode == 0 else default
    return read_text(path, default)


def read_text(path: Path | str, default: str = "") -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return default


def copy_with_metadata(src: Path, dst: Path, mode: int | None = None) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    if mode is not None:
        try:
            os.chmod(dst, mode & 0o7777)
        except OSError:
            pass


def format_command(argv: Iterable[str]) -> str:
    import shlex

    return " ".join(shlex.quote(str(part)) for part in argv)
