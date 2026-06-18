"""Create a compressed backup archive: PostgreSQL dump + MinIO objects."""

from __future__ import annotations

import subprocess
import tarfile
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import asyncpg
import structlog
from minio import Minio

from saga_backup.manifest import write_manifest
from saga_backup.settings import Settings

_log = structlog.get_logger("saga_backup.archive")


async def _get_alembic_revision(dsn: str) -> str:
    conn: asyncpg.Connection[asyncpg.Record] = await asyncpg.connect(dsn)
    try:
        row = await conn.fetchrow("SELECT version_num FROM alembic_version LIMIT 1")
        return str(row[0]) if row else "unknown"
    finally:
        await conn.close()


async def _get_document_count(dsn: str) -> int:
    conn: asyncpg.Connection[asyncpg.Record] = await asyncpg.connect(dsn)
    try:
        row = await conn.fetchrow("SELECT COUNT(*) FROM documents")
        return int(row[0]) if row else 0
    finally:
        await conn.close()


def _pg_dump_command(dsn: str, output_file: Path) -> list[str]:
    """Build the ``pg_dump`` argv.

    A **whole-database** custom-format dump — deliberately no ``-t``/``--table`` or
    ``-n``/``--schema`` restriction — so every table is captured, including the timeline
    ``events`` table (saga-core migration 0004) and any future tables. ``pg_restore``
    restores them verbatim, so the audit/content timeline survives a backup→restore cycle
    with no extra work here. Do not add table/schema filters.
    """
    return ["pg_dump", "--format=custom", f"--file={output_file}", dsn]


def _run_pg_dump(dsn: str, output_file: Path) -> None:
    """Run ``pg_dump --format=custom`` and write to *output_file*."""
    result = subprocess.run(
        _pg_dump_command(dsn, output_file),
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"pg_dump failed (exit {result.returncode}):\n{result.stderr.strip()}")
    _log.info("pg_dump_complete", size_bytes=output_file.stat().st_size)


def _mirror_minio(settings: Settings, dest_dir: Path) -> int:
    """Download every object from the MinIO bucket to *dest_dir*."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    client = Minio(
        settings.minio_endpoint,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        secure=settings.minio_secure,
    )
    count = 0
    for obj in client.list_objects(settings.bucket_name, recursive=True):
        if obj.object_name is None:
            continue
        local_path = dest_dir / obj.object_name
        local_path.parent.mkdir(parents=True, exist_ok=True)
        client.fget_object(settings.bucket_name, obj.object_name, str(local_path))
        count += 1
    _log.info("minio_mirror_complete", objects=count, bucket=settings.bucket_name)
    return count


def _apply_retention(output_dir: Path, retention_days: int) -> None:
    """Delete archives older than *retention_days* from *output_dir*."""
    if retention_days <= 0:
        return
    cutoff = datetime.now(UTC).timestamp() - retention_days * 86_400
    for archive in sorted(output_dir.glob("saga_backup_*.tar.gz")):
        if archive.stat().st_mtime < cutoff:
            archive.unlink()
            _log.info("retention_deleted", archive=archive.name)


async def run_archive(output_dir: Path, settings: Settings) -> Path:
    """Create a timestamped ``.tar.gz`` backup archive.

    The archive contains:
    - ``postgres.dump``     — pg_dump custom-format dump
    - ``minio/<bucket>/``   — all original files (flat, keyed by document ID)
    - ``manifest.json``     — SHA-256 checksums + schema version

    Returns the path to the created archive.
    """
    timestamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    archive_name = f"saga_backup_{settings.saga_store_name}_{timestamp}.tar.gz"
    output_dir.mkdir(parents=True, exist_ok=True)
    archive_path = output_dir / archive_name

    _log.info(
        "archive_start",
        name=archive_name,
        postgres=settings.pg_dsn_redacted,
        bucket=settings.bucket_name,
    )

    alembic_rev = await _get_alembic_revision(settings.pg_dsn)
    doc_count = await _get_document_count(settings.pg_dsn)

    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)

        # 1. PostgreSQL dump
        dump_file = tmpdir / "postgres.dump"
        _run_pg_dump(settings.pg_dsn, dump_file)

        # 2. MinIO bucket mirror
        minio_dir = tmpdir / "minio" / settings.bucket_name
        _mirror_minio(settings, minio_dir)

        # 3. Write manifest (after all data files exist)
        write_manifest(
            tmpdir,
            store_name=settings.saga_store_name,
            document_count=doc_count,
            alembic_revision=alembic_rev,
        )

        # 4. Pack everything into a single .tar.gz
        with tarfile.open(archive_path, "w:gz", compresslevel=6) as tar:
            tar.add(tmpdir, arcname=f"saga_backup_{timestamp}")

    _apply_retention(output_dir, settings.backup_retention_days)
    _log.info(
        "archive_complete",
        path=str(archive_path),
        documents=doc_count,
        alembic_revision=alembic_rev,
        size_bytes=archive_path.stat().st_size,
    )
    return archive_path
