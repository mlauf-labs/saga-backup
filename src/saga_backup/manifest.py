"""Manifest creation and SHA-256 integrity verification for backup archives."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class IntegrityError(Exception):
    """Raised when a backup archive fails checksum verification."""


def sha256_file(path: Path) -> str:
    """Return the hex-encoded SHA-256 digest of *path*."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65_536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_manifest(
    backup_dir: Path,
    *,
    store_name: str,
    document_count: int,
    alembic_revision: str,
) -> dict[str, Any]:
    """Build a manifest dict for every file under *backup_dir* (excluding manifest.json itself).

    The ``files`` map contains ``posix-relative-path → sha256`` pairs so the
    manifest is portable across operating systems.
    """
    file_hashes: dict[str, str] = {}
    for entry in sorted(backup_dir.rglob("*")):
        if entry.is_file() and entry.name != "manifest.json":
            rel = entry.relative_to(backup_dir).as_posix()
            file_hashes[rel] = sha256_file(entry)

    return {
        "version": "1",
        "created_at": datetime.now(UTC).isoformat(),
        "store_name": store_name,
        "document_count": document_count,
        "alembic_revision": alembic_revision,
        "files": file_hashes,
    }


def write_manifest(
    backup_dir: Path,
    *,
    store_name: str,
    document_count: int,
    alembic_revision: str,
) -> None:
    """Write ``manifest.json`` to *backup_dir*."""
    manifest = build_manifest(
        backup_dir,
        store_name=store_name,
        document_count=document_count,
        alembic_revision=alembic_revision,
    )
    (backup_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def verify_manifest(backup_dir: Path) -> dict[str, Any]:
    """Verify all file checksums in *backup_dir* against ``manifest.json``.

    Returns the manifest dict on success.
    Raises :exc:`IntegrityError` on missing manifest, missing files, or checksum mismatches.
    """
    manifest_path = backup_dir / "manifest.json"
    if not manifest_path.exists():
        raise IntegrityError(f"manifest.json not found in {backup_dir}")

    manifest: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
    errors: list[str] = []

    for rel_path, expected_sha in manifest.get("files", {}).items():
        file_path = backup_dir / rel_path
        if not file_path.exists():
            errors.append(f"missing: {rel_path}")
            continue
        actual = sha256_file(file_path)
        if actual != expected_sha:
            errors.append(
                f"checksum mismatch: {rel_path} (expected {expected_sha[:8]}…, got {actual[:8]}…)"
            )

    if errors:
        raise IntegrityError("Archive integrity check failed:\n  " + "\n  ".join(errors))

    return manifest
