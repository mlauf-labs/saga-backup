# Changelog

All notable changes to this project are documented here. This project follows
[Conventional Commits](https://www.conventionalcommits.org/); release notes are
generated from the commit history (see `cliff.toml` and the release workflow).

## [Unreleased]

### Features

- **archive**: create compressed `.tar.gz` backup archives containing a
  `pg_dump --format=custom` PostgreSQL dump and a full MinIO bucket mirror,
  packaged with a `manifest.json` for SHA-256 integrity verification.
- **export**: export all documents to a human-readable folder-hierarchy layout
  mirroring the logical folder tree stored in PostgreSQL; writes the original
  binary, a Markdown sidecar, and a metadata JSON per document.
- **restore**: restore PostgreSQL and MinIO from a backup archive with
  `pg_restore --clean --if-exists`; verifies checksums and schema version before
  applying changes.
- **verify**: verify the SHA-256 integrity of any backup archive without
  performing a restore.
- **retention**: configurable local retention (`BACKUP_RETENTION_DAYS`) deletes
  archives older than N days from the Docker host backup volume.
- **nas**: `pull-backup.sh` (Linux / Synology) and `pull-backup.ps1` (Windows)
  pull archives via rsync / robocopy and apply Grandfather-Father-Son (GFS)
  retention (7 daily · 4 weekly · 12 monthly).
- **scheduling**: supercronic-based cron container runs the daily archive job
  at 02:00 UTC without requiring host-level cron access.
