# SAGA Backup

> Backup & restore for **SAGA** (*Self-organizing Archive for Generative Agents*).

[![CI](https://github.com/mlauf-labs/saga-backup/actions/workflows/ci.yml/badge.svg)](https://github.com/mlauf-labs/saga-backup/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/)

Backup and restore tool for [SAGA](https://github.com/mlauf-labs/saga-core).

Creates self-contained compressed archives of the PostgreSQL database and MinIO
object storage — no re-analysis of documents required on restore.  Also exports
all original files in a human-readable folder hierarchy derived from the logical
folder tree in the database.

---

## Features

| Command | Description |
|---------|-------------|
| `archive` | Compressed `.tar.gz` with `pg_dump` + MinIO mirror + SHA-256 manifest |
| `export` | Original files in logical folder structure (human-readable) |
| `restore` | Full restore from archive: `pg_restore` + MinIO re-upload |
| `verify` | Check archive integrity without restoring |

**Scheduling:** built-in supercronic container runs the daily archive job at 02:00 UTC.

**NAS pull scripts:** `nas/pull-backup.sh` (Linux/Synology) and `nas/pull-backup.ps1`
(Windows) pull archives via rsync/robocopy and apply Grandfather-Father-Son (GFS)
retention (7 daily · 4 weekly · 12 monthly).

---

## Architecture

```
Docker Host
├── backup-runner container (this project)
│   ├── connects to postgres:5432 via Docker network  → pg_dump
│   ├── connects to minio:9000   via Docker network  → mc mirror
│   └── writes archives to /backups volume (daily 02:00 UTC)
│
└── /backups volume  ←── NAS pulls from here ──→  NAS
                                                  └── GFS retention
```

The PostgreSQL dump includes **all** enrichment data (summaries, embeddings,
extracted values, converted Markdown) — no documents need to be re-analysed
after a restore.  OpenSearch indices are derived/rebuildable and are **not**
included in the backup by default.

---

## Quick Start

### 1. Prerequisites

- Docker Compose stack for Saga must be running (`name: saga`).
- Copy `.env.example` to `.env` and fill in credentials.

```bash
cp .env.example .env
# Edit .env: set POSTGRES_PASSWORD, MINIO_ACCESS_KEY, MINIO_SECRET_KEY
```

### 2. Start the scheduled backup runner

```bash
docker compose up -d
```

The container runs daily at 02:00 UTC and writes archives to the `backup-store`
Docker volume.

### 3. Run a one-off backup immediately

```bash
docker compose run --rm backup-runner saga-backup archive --output-dir /backups
```

### 4. Export documents in folder-hierarchy layout

```bash
docker compose run --rm backup-runner saga-backup export --output-dir /exports
```

### 5. Verify an archive

```bash
docker compose run --rm backup-runner \
    saga-backup verify /backups/saga_backup_saga_20260610_020000.tar.gz
```

---

## Archive Format

```
saga_backup_<store>_YYYYMMDD_HHMMSS.tar.gz
└── saga_backup_YYYYMMDD_HHMMSS/
    ├── postgres.dump          # pg_dump --format=custom (compressed)
    ├── minio/
    │   └── saga-originals/
    │       ├── <doc_id_1>    # original file bytes (flat, keyed by document ID)
    │       └── <doc_id_2>
    └── manifest.json          # SHA-256 checksums, Alembic revision, document count
```

`postgres.dump` is a **whole-database** dump (no table filter), so it captures *every*
table — including the timeline **`events`** table (audit + content/timeline) added in
saga-core — and `restore` brings them all back verbatim. No timeline-specific handling is
needed here.

> **OKF export vs. this tool.** SAGA's OKF interchange (`GET /export/okf` / `POST /import/okf`)
> lives in **saga-core** (over the REST API). It is *complementary* to this tool — the binary
> `archive`/`restore` path and the human-readable `export` command remain the canonical backup
> mechanism (direct DB/MinIO access, no re-analysis on restore). `export.py`'s SQL stays in sync
> with the current saga-core schema; the `events` table is additive and does not affect it.

---

## Restore

> **Stop the api and worker containers before restoring.**

```bash
# 1. Stop application services (keep postgres + minio running)
docker compose -f ../saga-core/docker-compose.yml stop api worker mcp

# 2. Copy the archive from NAS to the Docker host backup volume (if needed)
#    e.g. scp user@nas:/volume1/backups/saga/saga_backup_….tar.gz /tmp/

# 3. Restore
docker compose run --rm backup-runner \
    saga-backup restore /backups/saga_backup_saga_20260610_020000.tar.gz

# 4. Restart application services
docker compose -f ../saga-core/docker-compose.yml start api worker mcp
# Alembic migrations run automatically on API startup.

# 5. (Optional) Re-index OpenSearch
curl -X POST http://localhost:8000/admin/reindex
```

---

## NAS Pull Setup

### Linux / Synology NAS

```bash
# 1. Copy the script to the NAS
scp nas/pull-backup.sh user@nas:/usr/local/bin/saga-pull-backup
ssh user@nas "chmod +x /usr/local/bin/saga-pull-backup"

# 2. Set environment variables (or edit defaults in the script)
export SAGA_DOCKER_HOST=192.168.1.100
export SAGA_SSH_USER=backup
export SAGA_BACKUP_PATH=/var/lib/docker/volumes/saga-backup_backup-store/_data
export SAGA_NAS_DIR=/volume1/backups/saga

# 3. Add to cron (Synology: Control Panel → Task Scheduler)
# Run daily at 03:00 (after the 02:00 UTC backup finishes):
# 0 3 * * * /usr/local/bin/saga-pull-backup
```

### Windows NAS (or Windows with mapped drive)

```powershell
# Run once manually to test:
.\nas\pull-backup.ps1 `
    -DockerHostShare "\\192.168.1.100\saga-backups" `
    -LocalBackupDir  "D:\Backups\Saga"

# Schedule via Task Scheduler:
schtasks /create /tn "Saga NAS Pull" `
    /tr "pwsh -NonInteractive -File C:\Scripts\pull-backup.ps1" `
    /sc daily /st 03:00 /ru SYSTEM
```

---

## Backup Strategy (3-2-1 Rule)

| Tier | Location | Frequency | Retention |
|------|----------|-----------|-----------|
| Local puffer | Docker host volume | Daily 02:00 UTC | 3 days (`BACKUP_RETENTION_DAYS`) |
| NAS (primary) | Home NAS | Pulled daily after backup | 7 daily · 4 weekly · 12 monthly |
| Offsite (optional) | Cloud S3 / ext. drive | Weekly from NAS | 6 months |

**Test your restore** at least monthly in an isolated environment to validate that
backups are actually usable.

---

## Development

```bash
# Install dependencies
uv sync

# Run tests
uv run pytest

# Lint & format
uv run ruff check .
uv run ruff format .

# Type check
uv run mypy

# Install pre-commit hooks
uv run pre-commit install
uv run pre-commit install --hook-type commit-msg
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the full workflow.

---

## Configuration Reference

| Variable | Default | Description |
|----------|---------|-------------|
| `POSTGRES_DSN` | `postgresql://saga:saga@postgres:5432/saga` | PostgreSQL DSN (SQLAlchemy format accepted) |
| `MINIO_ENDPOINT` | `minio:9000` | MinIO / S3-compatible endpoint |
| `MINIO_ACCESS_KEY` | — | MinIO access key |
| `MINIO_SECRET_KEY` | — | MinIO secret key |
| `MINIO_SECURE` | `false` | Use HTTPS for MinIO |
| `SAGA_STORE_NAME` | `saga` | Must match the main stack's `SAGA_STORE_NAME` |
| `BACKUP_RETENTION_DAYS` | `3` | Days to keep archives locally on Docker host |

---

## License

Apache 2.0 — see [LICENSE](LICENSE).
