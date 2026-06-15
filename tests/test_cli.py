"""Smoke tests for the CLI commands that do not require live services."""

from __future__ import annotations

import tarfile
from pathlib import Path

from click.testing import CliRunner

from saga_backup.cli import main
from saga_backup.manifest import write_manifest


def _make_valid_archive(tmp_path: Path, name: str = "saga_backup_20260101_000000") -> Path:
    """Build a minimal well-formed archive for CLI testing."""
    backup_dir = tmp_path / name
    backup_dir.mkdir()
    (backup_dir / "postgres.dump").write_bytes(b"PGDMP_STUB")
    minio_dir = backup_dir / "minio" / "saga-originals"
    minio_dir.mkdir(parents=True)
    (minio_dir / "abc123def456").write_bytes(b"binary_content")
    write_manifest(
        backup_dir,
        store_name="saga",
        document_count=1,
        alembic_revision="0003_merge_branches",
    )
    archive_path = tmp_path / f"{name}.tar.gz"
    with tarfile.open(archive_path, "w:gz") as tar:
        tar.add(backup_dir, arcname=name)
    return archive_path


def test_verify_valid_archive(tmp_path: Path) -> None:
    runner = CliRunner()
    archive = _make_valid_archive(tmp_path)
    result = runner.invoke(main, ["verify", str(archive)])
    assert result.exit_code == 0, result.output
    assert "Integrity OK" in result.output
    assert "0003_merge_branches" in result.output
    assert "1" in result.output  # document count


def test_verify_nonexistent_file_fails() -> None:
    runner = CliRunner()
    result = runner.invoke(main, ["verify", "/nonexistent/path.tar.gz"])
    assert result.exit_code != 0


def test_verify_corrupted_archive_fails(tmp_path: Path) -> None:
    runner = CliRunner()
    archive = tmp_path / "bad.tar.gz"
    archive.write_bytes(b"this is not a valid tar archive")
    result = runner.invoke(main, ["verify", str(archive)])
    assert result.exit_code != 0


def test_verify_tampered_content_fails(tmp_path: Path) -> None:
    """Archive with a file that doesn't match its manifest checksum."""
    archive = _make_valid_archive(tmp_path)

    # Re-open and tamper with postgres.dump
    extract_dir = tmp_path / "extract"
    extract_dir.mkdir()
    with tarfile.open(archive, "r:gz") as tar:
        tar.extractall(extract_dir, filter="data")

    # Find and corrupt the dump
    dumps = list(extract_dir.rglob("postgres.dump"))
    assert dumps, "postgres.dump not found in archive"
    dumps[0].write_bytes(b"TAMPERED")

    # Repack
    tampered = tmp_path / "tampered.tar.gz"
    backup_dir = dumps[0].parent
    with tarfile.open(tampered, "w:gz") as tar:
        tar.add(backup_dir, arcname=backup_dir.name)

    runner = CliRunner()
    result = runner.invoke(main, ["verify", str(tampered)])
    assert result.exit_code != 0
    assert "Integrity FAILED" in result.output


def test_version_flag() -> None:
    runner = CliRunner()
    result = runner.invoke(main, ["--version"])
    assert result.exit_code == 0
    assert "0.1.0" in result.output


def test_help_shows_all_commands() -> None:
    runner = CliRunner()
    result = runner.invoke(main, ["--help"])
    assert result.exit_code == 0
    for cmd in ("archive", "export", "restore", "verify"):
        assert cmd in result.output
