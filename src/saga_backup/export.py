"""Export documents to a human-readable folder-hierarchy layout.

Each document is written as:
  <output_dir>/<primary-folder-path>/<sanitized-title>__<doc_id><ext>
  <output_dir>/<primary-folder-path>/<sanitized-title>__<doc_id>.md
  <output_dir>/<primary-folder-path>/<sanitized-title>__<doc_id>.metadata.json

Documents without a primary folder are placed under ``_unfiled/``.
"""

from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath
from typing import Any

import asyncpg
import structlog
from minio import Minio

from saga_backup.settings import Settings

_log = structlog.get_logger("saga_backup.export")

_UNSAFE = re.compile(r'[/<>:"\\|?*\x00-\x1f]')


def _sanitize(name: str) -> str:
    """Replace filesystem-unsafe characters with underscores."""
    cleaned = _UNSAFE.sub("_", name).strip().strip(".")
    return cleaned or "_"


def _build_folder_paths(rows: list[Any]) -> dict[str, list[str]]:
    """Walk the adjacency list upward and return ``{folder_id: [root, …, leaf]}``."""
    folders: dict[str, dict[str, Any]] = {
        str(row["id"]): {
            "name": str(row["name"]),
            "parent_id": str(row["parent_id"]) if row["parent_id"] is not None else None,
        }
        for row in rows
    }

    def _walk(fid: str) -> list[str]:
        path: list[str] = []
        cur: str | None = fid
        while cur is not None:
            info = folders.get(cur)
            if info is None:
                break
            path.append(info["name"])
            cur = info["parent_id"]
        return list(reversed(path))

    return {fid: _walk(fid) for fid in folders}


async def run_export(output_dir: Path, settings: Settings) -> int:
    """Export all documents to *output_dir* using the primary folder tree as layout.

    Returns the number of documents written.
    """
    output_dir.mkdir(parents=True, exist_ok=True)

    minio_client = Minio(
        settings.minio_endpoint,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        secure=settings.minio_secure,
    )

    conn: asyncpg.Connection[asyncpg.Record] = await asyncpg.connect(settings.pg_dsn)
    try:
        folder_rows = await conn.fetch("SELECT id, name, parent_id FROM folders")
        paths = _build_folder_paths(list(folder_rows))

        doc_rows = await conn.fetch(
            """
            SELECT
                d.id,
                d.title,
                d.filename,
                d.mime_type,
                d.size_bytes,
                d.content_markdown,
                d.summary,
                d.extracted_values,
                d.minio_object,
                d.status,
                d.created_at,
                d.updated_at,
                df.folder_id AS primary_folder_id
            FROM documents d
            LEFT JOIN document_folders df
                ON df.document_id = d.id AND df.is_primary = true
            ORDER BY d.created_at
            """
        )
    finally:
        await conn.close()

    count = 0
    for row in doc_rows:
        doc_id = str(row["id"])
        title: str = str(row["title"]) if row["title"] else doc_id
        primary_fid: str | None = (
            str(row["primary_folder_id"]) if row["primary_folder_id"] else None
        )

        folder_path = paths.get(primary_fid, []) if primary_fid else []
        parts = [_sanitize(p) for p in folder_path if p.strip()] or ["_unfiled"]
        rel_dir = output_dir.joinpath(*parts)
        rel_dir.mkdir(parents=True, exist_ok=True)

        # Collision-resistant base name: <sanitized-stem>__<doc_id>
        suffix = PurePosixPath(title).suffix
        stem = _sanitize(PurePosixPath(title).stem) if title else "document"
        base = f"{stem}__{doc_id}"

        # Original binary from MinIO
        minio_obj: str | None = str(row["minio_object"]) if row["minio_object"] else None
        if minio_obj and "/" in minio_obj:
            bucket, obj_name = minio_obj.split("/", 1)
            try:
                minio_client.fget_object(bucket, obj_name, str(rel_dir / f"{base}{suffix}"))
            except Exception as exc:
                _log.warning("minio_download_failed", doc_id=doc_id, error=str(exc))

        # Markdown sidecar
        content_md: str | None = str(row["content_markdown"]) if row["content_markdown"] else None
        if content_md:
            (rel_dir / f"{base}.md").write_text(content_md, encoding="utf-8")

        # Metadata sidecar (all structured fields)
        created_at = row["created_at"]
        updated_at = row["updated_at"]
        meta: dict[str, Any] = {
            "document_id": doc_id,
            "title": title,
            "filename": row["filename"],
            "mime_type": row["mime_type"],
            "size_bytes": row["size_bytes"],
            "summary": row["summary"],
            "extracted_values": row["extracted_values"],
            "status": row["status"],
            "created_at": created_at.isoformat() if created_at is not None else None,
            "updated_at": updated_at.isoformat() if updated_at is not None else None,
            "primary_folder_path": folder_path,
        }
        (rel_dir / f"{base}.metadata.json").write_text(
            json.dumps(meta, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        _log.info("exported", doc_id=doc_id, path=str(rel_dir))
        count += 1

    _log.info("export_complete", documents=count, output=str(output_dir))
    return count
