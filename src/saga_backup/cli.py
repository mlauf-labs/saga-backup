"""Command-line interface — ``saga-backup``."""

from __future__ import annotations

import asyncio
import sys
import tarfile
import tempfile
from pathlib import Path

import click
import structlog
from rich.console import Console

from saga_backup import __version__
from saga_backup.settings import Settings

_err = Console(stderr=True)


def _configure_logging() -> None:
    structlog.configure(
        processors=[
            structlog.stdlib.add_log_level,
            structlog.dev.ConsoleRenderer(colors=True),
        ],
        wrapper_class=structlog.stdlib.BoundLogger,
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
    )


def _settings() -> Settings:
    return Settings()


# ---------------------------------------------------------------------------
# CLI group
# ---------------------------------------------------------------------------


@click.group()
@click.version_option(version=__version__)
def main() -> None:
    """Backup and restore tool for Saga (PostgreSQL + MinIO)."""
    _configure_logging()


# ---------------------------------------------------------------------------
# archive
# ---------------------------------------------------------------------------


@main.command()
@click.option(
    "--output-dir",
    type=click.Path(path_type=Path),
    default=Path("/backups"),
    show_default=True,
    help="Directory to write the .tar.gz archive to.",
)
def archive(output_dir: Path) -> None:
    """Create a compressed backup archive (PostgreSQL dump + MinIO objects).

    The archive name encodes a UTC timestamp:
    ``saga_backup_<store>_YYYYMMDD_HHMMSS.tar.gz``
    """
    from saga_backup.archive import run_archive

    s = _settings()
    _err.print(f"[bold]Creating backup archive[/bold] → {output_dir}")
    path = asyncio.run(run_archive(output_dir, s))
    _err.print(f"[green]✓ Archive created:[/green] {path}")


# ---------------------------------------------------------------------------
# export
# ---------------------------------------------------------------------------


@main.command()
@click.option(
    "--output-dir",
    type=click.Path(path_type=Path),
    default=Path("/exports"),
    show_default=True,
    help="Root directory for the exported folder hierarchy.",
)
def export(output_dir: Path) -> None:
    """Export all documents in human-readable folder-hierarchy layout.

    Mirrors the logical folder tree from PostgreSQL into ``output_dir``,
    writing the original binary, a Markdown sidecar, and a metadata JSON
    for every document.
    """
    from saga_backup.export import run_export

    s = _settings()
    _err.print(f"[bold]Exporting documents[/bold] → {output_dir}")
    count = asyncio.run(run_export(output_dir, s))
    _err.print(f"[green]✓ Exported {count} document(s)[/green] to {output_dir}")


# ---------------------------------------------------------------------------
# restore
# ---------------------------------------------------------------------------


@main.command()
@click.argument("archive_path", metavar="ARCHIVE", type=click.Path(exists=True, path_type=Path))
@click.option(
    "--skip-verify",
    is_flag=True,
    default=False,
    help="Skip SHA-256 checksum verification before restoring.",
)
def restore(archive_path: Path, skip_verify: bool) -> None:
    """Restore PostgreSQL and MinIO from ARCHIVE.

    \b
    Steps performed:
      1. Verify archive integrity (checksums + schema version).
      2. pg_restore --clean --if-exists  (overwrites the database).
      3. Re-upload all MinIO objects from the archive.

    \b
    WARNING: This OVERWRITES the current database and bucket contents.
    Stop the api and worker containers before running this command.
    """
    from saga_backup.restore import run_restore

    s = _settings()
    if not skip_verify:
        _err.print("[yellow]Verifying archive integrity…[/yellow]")
    _err.print(f"[bold red]Restoring from:[/bold red] {archive_path}")

    run_restore(archive_path, s, skip_verify=skip_verify)

    _err.print("[green]✓ Restore complete.[/green]")
    _err.print("[dim]→ Restart api + worker — Alembic migrations run automatically.[/dim]")
    _err.print("[dim]→ Optionally re-index OpenSearch: POST /admin/reindex[/dim]")


# ---------------------------------------------------------------------------
# verify
# ---------------------------------------------------------------------------


@main.command()
@click.argument("archive_path", metavar="ARCHIVE", type=click.Path(exists=True, path_type=Path))
def verify(archive_path: Path) -> None:
    """Verify the integrity of a backup archive using SHA-256 checksums."""
    from saga_backup.manifest import IntegrityError, verify_manifest

    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        try:
            with tarfile.open(archive_path, "r:gz") as tar:
                tar.extractall(tmpdir, filter="data")
        except (tarfile.TarError, OSError) as exc:
            _err.print(f"[red]Failed to open archive:[/red] {exc}")
            sys.exit(1)

        entries = [e for e in tmpdir.iterdir() if e.is_dir()]
        if not entries:
            _err.print("[red]Archive appears to be empty.[/red]")
            sys.exit(1)

        backup_dir = entries[0]
        try:
            manifest = verify_manifest(backup_dir)
        except IntegrityError as exc:
            _err.print(f"[red]✗ Integrity FAILED:[/red] {exc}")
            sys.exit(1)

    _err.print("[green]✓ Integrity OK[/green]")
    _err.print(f"  Store:            {manifest.get('store_name', '—')}")
    _err.print(f"  Created:          {manifest.get('created_at', '—')}")
    _err.print(f"  Documents:        {manifest.get('document_count', '—')}")
    _err.print(f"  Schema revision:  {manifest.get('alembic_revision', '—')}")
    _err.print(f"  Files checksummed: {len(manifest.get('files', {}))}")
