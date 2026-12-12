from __future__ import annotations

from pathlib import Path

from distrohopper.core.objects import ObjectStore


def test_put_read_verify(tmp_path: Path) -> None:
    store = ObjectStore(tmp_path / "objects", compression="zstd", level=3)
    source = tmp_path / "hello.txt"
    source.write_text("hello distrohopper\n" * 1000)
    digest, stored, created = store.put_file(source)
    assert created
    assert stored > 0
    assert store.has(digest)
    assert store.read_bytes(digest) == source.read_bytes()
    ok, reason = store.verify(digest)
    assert ok, reason


def test_dedupe(tmp_path: Path) -> None:
    store = ObjectStore(tmp_path / "objects")
    source = tmp_path / "same.bin"
    source.write_bytes(b"x" * 100_000)
    digest, stored, created = store.put_file(source)
    assert created
    digest2, stored2, created2 = store.put_file(source)
    assert digest2 == digest
    assert stored2 == 0
    assert not created2
    assert store.stats().objects == 1


def test_get_to_restores_mode(tmp_path: Path) -> None:
    store = ObjectStore(tmp_path / "objects")
    source = tmp_path / "script.sh"
    source.write_text("#!/bin/sh\necho hi\n")
    source.chmod(0o750)
    digest, _, _ = store.put_file(source)
    target = tmp_path / "out" / "script.sh"
    store.get_to(digest, target, mode=source.stat().st_mode)
    assert target.read_text().startswith("#!/bin/sh")
    assert target.stat().st_mode & 0o777 == 0o750


def test_garbage_collect(tmp_path: Path) -> None:
    store = ObjectStore(tmp_path / "objects")
    keep = tmp_path / "keep.txt"
    keep.write_text("keep")
    drop = tmp_path / "drop.txt"
    drop.write_text("drop")
    keep_hash, _, _ = store.put_file(keep)
    store.put_file(drop)
    deleted, freed = store.garbage_collect({keep_hash})
    assert deleted == 1
    assert freed > 0
    assert store.has(keep_hash)


def test_invalid_hash_is_rejected(tmp_path: Path) -> None:
    store = ObjectStore(tmp_path / "objects")
    ok, reason = store.verify("../../etc/passwd")
    assert not ok
    assert "Invalid object hash" in reason
    assert not store.has("garbage")


def test_corruption_detected(tmp_path: Path) -> None:
    store = ObjectStore(tmp_path / "objects")
    source = tmp_path / "data.bin"
    source.write_bytes(b"important")
    digest, _, _ = store.put_file(source)
    path = store.existing_path(digest)
    assert path is not None
    path.write_bytes(b"not a zstd frame")
    ok, reason = store.verify(digest)
    assert not ok
