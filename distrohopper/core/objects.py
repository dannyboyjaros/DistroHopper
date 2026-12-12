"""Content-addressed, compressed object store.

Every backed up file is stored once, keyed by the SHA-256 of its uncompressed
content.  Rolling backups reference the same objects, which makes repeated
"update backup" runs cheap and provides deduplication across snapshots.
"""

from __future__ import annotations

import gzip
import hashlib
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator

from ..util import CHUNK

try:  # Python 3.14+ ships zstd in the standard library.
    from compression import zstd as _zstd
except ImportError:  # pragma: no cover - older Pythons
    _zstd = None

MAGIC_ZSTD = "zst"
MAGIC_GZIP = "gz"
_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")


def _valid_digest(digest: str) -> str:
    if not _DIGEST_RE.fullmatch(digest or ""):
        raise ValueError(f"Invalid object hash: {digest!r}")
    return digest


@dataclass
class ObjectStats:
    objects: int = 0
    stored_bytes: int = 0
    logical_bytes: int = 0

    @property
    def ratio(self) -> float:
        if self.stored_bytes <= 0:
            return 0.0
        return self.logical_bytes / self.stored_bytes


class ObjectStore:
    def __init__(self, root: Path, *, compression: str = "auto", level: int = 3):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        if compression == "auto":
            compression = "zstd" if _zstd is not None else "gzip"
        if compression == "zstd" and _zstd is None:
            compression = "gzip"
        self.compression = compression
        self.level = max(1, min(int(level), 19))

    # ------------------------------------------------------------------ #
    @property
    def extension(self) -> str:
        return MAGIC_ZSTD if self.compression == "zstd" else MAGIC_GZIP

    def _path_for(self, digest: str, extension: str | None = None) -> Path:
        _valid_digest(digest)
        ext = extension or self.extension
        return self.root / digest[:2] / f"{digest}.{ext}"

    def existing_path(self, digest: str) -> Path | None:
        _valid_digest(digest)
        for ext in (MAGIC_ZSTD, MAGIC_GZIP):
            path = self._path_for(digest, ext)
            if path.is_file():
                return path
        return None

    def has(self, digest: str) -> bool:
        try:
            return self.existing_path(digest) is not None
        except ValueError:
            return False

    # ------------------------------------------------------------------ #
    def put_file(self, source: Path, *, known_hash: str | None = None) -> tuple[str, int, bool]:
        """Store a file.

        Returns ``(sha256, stored_bytes, was_new)``.  If ``known_hash`` is given
        and already present, no read occurs at all.
        """
        source = Path(source)
        if known_hash and self.has(known_hash):
            return known_hash, 0, False
        digest = hashlib.sha256()
        temp_dir = self.root / ".tmp"
        temp_dir.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(dir=str(temp_dir), prefix="obj-", suffix=f".{self.extension}")
        os.close(fd)
        temp = Path(temp_name)
        try:
            if self.compression == "zstd" and _zstd is not None:
                compressed = _zstd.ZstdFile(str(temp), "wb", level=self.level)
            else:
                compressed = gzip.open(temp, "wb", compresslevel=min(self.level + 3, 9))
            with open(source, "rb") as handle, compressed:
                while True:
                    block = handle.read(CHUNK)
                    if not block:
                        break
                    digest.update(block)
                    compressed.write(block)
            final_digest = digest.hexdigest()
            final_path = self._path_for(final_digest)
            if final_path.exists() or self.existing_path(final_digest):
                temp.unlink(missing_ok=True)
                return final_digest, 0, False
            final_path.parent.mkdir(parents=True, exist_ok=True)
            os.replace(temp, final_path)
            try:
                size = final_path.stat().st_size
            except OSError:
                size = 0
            return final_digest, size, True
        finally:
            if temp.exists():
                try:
                    temp.unlink()
                except OSError:
                    pass

    def put_bytes(self, data: bytes, *, level: int | None = None) -> tuple[str, int, bool]:
        """Store generated content (dconf dump, reports, ...)."""
        digest = hashlib.sha256(data).hexdigest()
        if self.has(digest):
            return digest, 0, False
        temp_dir = self.root / ".tmp"
        temp_dir.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(dir=str(temp_dir), prefix="obj-", suffix=f".{self.extension}")
        os.close(fd)
        temp = Path(temp_name)
        try:
            if self.compression == "zstd" and _zstd is not None:
                with _zstd.ZstdFile(str(temp), "wb", level=level or self.level) as compressed:
                    compressed.write(data)
            else:
                with gzip.open(temp, "wb", compresslevel=min((level or self.level) + 3, 9)) as compressed:
                    compressed.write(data)
            final_path = self._path_for(digest)
            final_path.parent.mkdir(parents=True, exist_ok=True)
            os.replace(temp, final_path)
            return digest, final_path.stat().st_size, True
        finally:
            if temp.exists():
                try:
                    temp.unlink()
                except OSError:
                    pass

    # ------------------------------------------------------------------ #
    def open(self, digest: str):
        path = self.existing_path(digest)

        if path is None:
            raise FileNotFoundError(f"Backup object missing: {digest}")
        if path.suffix == f".{MAGIC_ZSTD}" and _zstd is not None:
            return _zstd.ZstdFile(str(path), "rb")
        if path.suffix == f".{MAGIC_GZIP}":
            return gzip.open(path, "rb")
        raise RuntimeError(f"Unsupported object codec: {path.suffix}")

    def read_bytes(self, digest: str) -> bytes:
        with self.open(digest) as handle:
            return handle.read()

    def get_to(self, digest: str, destination: Path, *, mode: int | None = None, mtime: float | None = None) -> None:
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with self.open(digest) as source, open(destination, "wb") as target:
            shutil.copyfileobj(source, target, CHUNK)
        if mode is not None:
            try:
                os.chmod(destination, mode & 0o7777)
            except OSError:
                pass
        if mtime is not None:
            try:
                os.utime(destination, (mtime, mtime))
            except OSError:
                pass

    def verify(self, digest: str) -> tuple[bool, str]:
        try:
            path = self.existing_path(digest)
        except ValueError as exc:
            return False, str(exc)
        if path is None:
            return False, "missing"
        hasher = hashlib.sha256()
        try:
            with self.open(digest) as handle:
                while True:
                    block = handle.read(CHUNK)
                    if not block:
                        break
                    hasher.update(block)
        except Exception as exc:  # noqa: BLE001 - zstd raises its own error type
            return False, f"unreadable: {exc}"
        if hasher.hexdigest() != digest:
            return False, "hash mismatch"
        return True, "ok"

    # ------------------------------------------------------------------ #
    def iter_objects(self) -> Iterator[tuple[str, Path, int]]:
        if not self.root.is_dir():
            return
        for prefix in sorted(self.root.iterdir()):
            if not prefix.is_dir() or prefix.name == ".tmp":
                continue
            for path in prefix.iterdir():
                if not path.is_file() or path.suffix not in (".zst", ".gz"):
                    continue
                try:
                    size = path.stat().st_size
                except OSError:
                    continue
                yield path.stem, path, size

    def stats(self) -> ObjectStats:
        stats = ObjectStats()
        for _digest, _path, size in self.iter_objects():
            stats.objects += 1
            stats.stored_bytes += size
        return stats

    def delete(self, digest: str) -> int:
        try:
            _valid_digest(digest)
        except ValueError:
            return 0
        removed = 0
        for ext in (MAGIC_ZSTD, MAGIC_GZIP):
            path = self._path_for(digest, ext)
            try:
                size = path.stat().st_size
                path.unlink()
                removed += size
            except OSError:
                pass
        return removed

    def garbage_collect(self, referenced: Iterable[str], *, dry_run: bool = False) -> tuple[int, int]:
        """Delete unreferenced objects. Returns ``(count, bytes)``."""
        keep = set(referenced)
        count = 0
        freed = 0
        for digest, path, size in list(self.iter_objects()):
            if digest in keep:
                continue
            count += 1
            freed += size
            if not dry_run:
                try:
                    path.unlink()
                except OSError:
                    pass
        # Remove empty prefix directories.
        if not dry_run and self.root.is_dir():
            for prefix in self.root.iterdir():
                if prefix.is_dir() and prefix.name != ".tmp":
                    try:
                        prefix.rmdir()
                    except OSError:
                        pass
        return count, freed

    def integrity_report(
        self,
        hashes: Iterable[str] | None = None,
        progress=None,
    ) -> dict[str, object]:
        targets = list(hashes) if hashes is not None else [digest for digest, _, _ in self.iter_objects()]
        bad: list[dict[str, str]] = []
        missing = 0
        checked = 0
        for index, digest in enumerate(targets, start=1):
            ok, reason = self.verify(digest)
            checked += 1
            if not ok:
                if reason == "missing":
                    missing += 1
                bad.append({"hash": digest, "reason": reason})
            if progress:
                try:
                    progress(index, len(targets), digest)
                except Exception:
                    pass
        return {"checked": checked, "missing": missing, "corrupt": len(bad) - missing, "errors": bad}
