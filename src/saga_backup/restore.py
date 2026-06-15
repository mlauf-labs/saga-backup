"""Restore PostgreSQL and MinIO from a backup archive created by ``archive``."""

from __future__ import annotations

import subprocess
import tarfile
import tempfile
from pathlib import Path
from typing import Any

import structlog
from minio import Minio

from saga_backup.manifest import IntegrityError, verify_manifest
from saga_backup.settings import Settings

_log = structlog.get_logger("saga_backup.restore")


def _run_pg_restore(dsn: str, dump_file: Path) -> None:
    """Restore *dump_file* (custom format) into the database at *dsn*.

    Uses ``--clean --if-exists`` so existing objects are dropped first.
    Exit code 1 from pg_restore is treated as a warning (missing objects during
    ``--clean`` are non-fatal); exit code > 1 is a hard failure.
    """
    result = subprocess.run(
        [
            "pg_restore",
            "--clean",
            "--if-exists",
            "--no-owner",
            "--no-privileges",
            f"--dbname={dsn}",
            str(dump_file),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode > 1:
        raise RuntimeError(
            f"pg_restore failed (exit {result.returncode}):\n{result.stderr.strip()}"
        )
    if result.stderr:
        _log.warning("pg_restore_warnings", excerpt=result.stderr[:500])
    _log.info("pg_restore_complete")


def _restore_minio(settings: Settings, minio_dir: Path) -> int:
    """Re-upload all objects from *minio_dir* into the MinIO bucket."""
    client = Minio(
        settings.minio_endpoint,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        secure=settings.minio_secure,
    )
    if not client.bucket_exists(settings.bucket_name):
        client.make_bucket(settings.bucket_name)
        _log.info("bucket_created", bucket=settings.bucket_name)

    count = 0
    for obj_file in sorted(minio_dir.rglob("*")):
        if not obj_file.is_file():
            continue
        obj_name = obj_file.relative_to(minio_dir).as_posix()
        client.fput_object(settings.bucket_name, obj_name, str(obj_file))
        count += 1

    _log.info("minio_restore_complete", objects=count, bucket=settings.bucket_name)
    return count


def run_restore(
    archive_path: Path,
    settings: Settings,
    *,
    skip_verify: bool = False,
) -> dict[str, Any]:
    """Restore PostgreSQL and MinIO from *archive_path*.

    Steps:
    1. Extract archive to a temporary directory.
    2. Verify SHA-256 checksums (skipped when *skip_verify* is True).
    3. Run ``pg_restore --clean --if-exists`` against the configured database.
    4. Re-upload all MinIO objects from the archive.

    Returns the manifest dict on success.

    .. warning::
       Stop API and worker containers before calling this function.
       Alembic migrations run automatically on the next API startup.
    """
    _log.info(
        "restore_start",
        archive=str(archive_path),
        postgres=settings.pg_dsn_redacted,
        bucket=settings.bucket_name,
    )

    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)

        # Extract — archive is trusted (created by this tool on a controlled host)
        with tarfile.open(archive_path, "r:gz") as tar:
            tar.extractall(tmpdir, filter="data")

        entries = [e for e in tmpdir.iterdir() if e.is_dir()]
        if len(entries) != 1:
            raise ValueError(
                f"Expected exactly one top-level directory in the archive, got {len(entries)}."
            )
        backup_dir = entries[0]

        # Integrity check
        manifest: dict[str, Any]
        if skip_verify:
            _log.warning("integrity_check_skipped")
            manifest = {}
        else:
            try:
                manifest = verify_manifest(backup_dir)
                _log.info(
                    "integrity_ok",
                    documents=manifest.get("document_count"),
                    alembic_revision=manifest.get("alembic_revision"),
                )
            except IntegrityError as exc:
                raise RuntimeError(str(exc)) from exc

        # PostgreSQL
        dump_file = backup_dir / "postgres.dump"
        if not dump_file.exists():
            raise FileNotFoundError(f"postgres.dump not found in archive ({dump_file})")
        _run_pg_restore(settings.pg_dsn, dump_file)

        # MinIO
        minio_dir = backup_dir / "minio" / settings.bucket_name
        if minio_dir.exists():
            _restore_minio(settings, minio_dir)
        else:
            _log.warning(
                "minio_dir_missing",
                expected=str(minio_dir),
                note="Archive may not contain MinIO objects.",
            )

    _log.info(
        "restore_complete",
        next_steps=[
            "Restart api and worker — Alembic migrations run automatically.",
            "Optionally re-index OpenSearch: POST /admin/reindex",
        ],
    )
    return manifest
