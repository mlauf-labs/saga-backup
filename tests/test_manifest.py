"""Unit tests for manifest creation and SHA-256 verification."""

from __future__ import annotations

from pathlib import Path

import pytest

from saga_backup.manifest import (
    IntegrityError,
    build_manifest,
    sha256_file,
    verify_manifest,
    write_manifest,
)


def test_sha256_file_is_deterministic(tmp_path: Path) -> None:
    f = tmp_path / "data.bin"
    f.write_bytes(b"hello world")
    assert sha256_file(f) == sha256_file(f)


def test_sha256_file_returns_64_hex_chars(tmp_path: Path) -> None:
    f = tmp_path / "data.bin"
    f.write_bytes(b"test")
    digest = sha256_file(f)
    assert len(digest) == 64
    assert all(c in "0123456789abcdef" for c in digest)


def test_sha256_changes_on_content_change(tmp_path: Path) -> None:
    f = tmp_path / "data.bin"
    f.write_bytes(b"version1")
    d1 = sha256_file(f)
    f.write_bytes(b"version2")
    d2 = sha256_file(f)
    assert d1 != d2


def test_build_manifest_excludes_manifest_json(tmp_path: Path) -> None:
    (tmp_path / "postgres.dump").write_bytes(b"PGDMP")
    (tmp_path / "manifest.json").write_bytes(b"{}")
    manifest = build_manifest(
        tmp_path, store_name="test", document_count=0, alembic_revision="rev1"
    )
    assert "postgres.dump" in manifest["files"]
    assert "manifest.json" not in manifest["files"]


def test_build_manifest_nested_files(tmp_path: Path) -> None:
    (tmp_path / "postgres.dump").write_bytes(b"PGDMP")
    minio_dir = tmp_path / "minio" / "saga-originals"
    minio_dir.mkdir(parents=True)
    (minio_dir / "abc123").write_bytes(b"file_content")

    manifest = build_manifest(
        tmp_path, store_name="mystore", document_count=1, alembic_revision="0003"
    )
    assert "minio/saga-originals/abc123" in manifest["files"]
    assert manifest["store_name"] == "mystore"
    assert manifest["document_count"] == 1
    assert manifest["alembic_revision"] == "0003"


def test_write_and_verify_manifest_round_trip(tmp_path: Path) -> None:
    (tmp_path / "postgres.dump").write_bytes(b"PGDMP_DATA")
    write_manifest(tmp_path, store_name="saga", document_count=5, alembic_revision="0003_merge")
    result = verify_manifest(tmp_path)
    assert result["document_count"] == 5
    assert result["alembic_revision"] == "0003_merge"


def test_verify_raises_on_missing_manifest(tmp_path: Path) -> None:
    with pytest.raises(IntegrityError, match=r"manifest\.json not found"):
        verify_manifest(tmp_path)


def test_verify_raises_on_corrupted_file(tmp_path: Path) -> None:
    (tmp_path / "postgres.dump").write_bytes(b"PGDMP_ORIGINAL")
    write_manifest(tmp_path, store_name="s", document_count=0, alembic_revision="r1")
    # Corrupt after manifest is written
    (tmp_path / "postgres.dump").write_bytes(b"CORRUPTED")
    with pytest.raises(IntegrityError, match="checksum mismatch"):
        verify_manifest(tmp_path)


def test_verify_raises_on_missing_file(tmp_path: Path) -> None:
    (tmp_path / "postgres.dump").write_bytes(b"PGDMP")
    write_manifest(tmp_path, store_name="s", document_count=0, alembic_revision="r1")
    (tmp_path / "postgres.dump").unlink()
    with pytest.raises(IntegrityError, match="missing"):
        verify_manifest(tmp_path)


def test_verify_raises_on_extra_corrupted_file_in_subdir(tmp_path: Path) -> None:
    sub = tmp_path / "minio" / "bucket"
    sub.mkdir(parents=True)
    (sub / "obj1").write_bytes(b"data")
    write_manifest(tmp_path, store_name="s", document_count=0, alembic_revision="r1")
    (sub / "obj1").write_bytes(b"tampered")
    with pytest.raises(IntegrityError, match="checksum mismatch"):
        verify_manifest(tmp_path)
