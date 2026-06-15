# CLAUDE.md

Guidance for Claude / AI coding agents working in **SAGA Backup** — the backup & restore tool
for **SAGA** (*Self-organizing Archive for Generative Agents*). Read this before making any
change. Keep changes small, focused, typed, tested, and consistent with the conventions below.

## Project overview

A Python CLI that creates self-contained compressed archives of the SAGA **PostgreSQL**
database and **MinIO** object storage (no document re-analysis needed on restore), exports
originals in a human-readable folder hierarchy, and provides a full restore path with
integrity verification. It runs as a **Docker sidecar** alongside the main SAGA stack and
connects **directly to `postgres:5432` and `minio:9000` over the Docker network** — it does
**not** use the SAGA REST API.

Commands: `archive` · `export` · `restore` · `verify`. A built-in supercronic container runs
the daily archive at **02:00 UTC**; NAS pull scripts apply GFS retention (7 daily · 4 weekly
· 12 monthly).

## Tech stack & requirements

- **Python 3.12+**, fully typed (`uv run mypy`).
- **`uv`** for deps/env. Tools: `pg_dump`/`pg_restore` (postgresql-client-16) + MinIO client.
- Packaging: Docker (`python:3.12-slim` + postgresql-client-16). Distribution name
  **`saga-backup`**, import package **`saga_backup`**.

## Repository layout

```
src/saga_backup/        # CLI + logic: cli, archive, export, restore, verify, manifest, settings
cron/crontab            # supercronic schedule (daily 02:00 UTC)
nas/                    # pull-backup.sh (Linux/Synology) + pull-backup.ps1 (Windows) + GFS retention
Dockerfile              # python:3.12-slim + postgresql-client-16
docker-compose.yml      # attaches to the external `saga_default` network
tests/                  # pytest (mirrors src)
```

## Commands

```bash
uv sync
uv run pytest
uv run ruff check . ; uv run ruff format .
uv run mypy
uv run pre-commit install && uv run pre-commit install --hook-type commit-msg

# Run via Docker (stack `name: saga` must be running):
docker compose up -d                                              # scheduled runner
docker compose run --rm backup-runner saga-backup archive --output-dir /backups
docker compose run --rm backup-runner saga-backup verify /backups/saga_backup_saga_<ts>.tar.gz
```

Lint, type-check, and tests must be green before a change is done.

## Archive format

```
saga_backup_<store>_YYYYMMDD_HHMMSS.tar.gz
└── saga_backup_YYYYMMDD_HHMMSS/
    ├── postgres.dump      # pg_dump --format=custom (compressed)
    ├── minio/saga-originals/<doc_id>   # original bytes, keyed by document ID
    └── manifest.json      # SHA-256 checksums, Alembic revision, document count
```

## Key constraints (watch out for these)

- **Direct DB/S3 access, not the REST API.** This tool talks straight to PostgreSQL and MinIO.
  Schema changes in **saga-core** (new Alembic migrations) may require updating the SQL in
  `src/saga_backup/export.py`. Keep it in sync.
- **Restore is destructive and ordered.** Stop the SAGA `api`, `worker`, and `mcp` containers
  before restoring (keep `postgres` + `minio` running); restart them after. Don't change the
  restore sequence without updating docs/tests.
- **Integrity is non-negotiable.** Every archive carries a SHA-256 `manifest.json`; `verify`
  must validate it before any restore trusts the data. Don't weaken verification.
- **OpenSearch indices are intentionally excluded** (derived/rebuildable). Don't add them to
  the archive by default. The Postgres dump already contains all enrichment data.
- **Secrets only via env** (`POSTGRES_DSN`/password, `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY`).
  Never log or commit them. `SAGA_STORE_NAME` must match the main stack.
- **English only** — code, comments, identifiers, docs, commits.

## Configuration (env)

`POSTGRES_DSN` · `MINIO_ENDPOINT` · `MINIO_ACCESS_KEY` · `MINIO_SECRET_KEY` · `MINIO_SECURE` ·
`SAGA_STORE_NAME` (must match the main stack) · `BACKUP_RETENTION_DAYS`.

## Coding conventions

- Fully typed; Ruff lint+format; Pydantic/settings for config. New/changed logic ships with
  pytest tests (don't require a real Postgres/MinIO in unit tests — stub them).
- Add deps with `uv add <pkg>`; never hand-edit versions without updating `uv.lock`.

## Git workflow — branching, commits, PRs

**`main` and `develop` are protected**: pull requests are required, and only the repository
**admin/owner** may push directly (force-push and deletion are blocked). **Do not push
directly to `main`/`develop`** — always use a feature branch + PR.

- `main` — stable/release branch. `develop` — integration branch; feature work branches here.

```bash
git switch develop && git pull
git switch -c feature/<short-description>   # or fix/… , docs/… , chore/… , refactor/…
# …focused commits…
git push -u origin feature/<short-description>
gh pr create --base develop --fill          # PR targets develop
```

After review + green CI, **squash-merge** into `develop`. Promote to `main` via a
`develop → main` PR; tag `vX.Y.Z` on `main` for releases.

**Commits**
- Only commit or push **when the human explicitly asks.** If you're on `main`/`develop`,
  branch first.
- **Conventional Commits**, imperative, English (`feat:`, `fix:`, `docs:`, `refactor:`,
  `test:`, `chore:`, `ci:`). A `commit-msg` pre-commit hook enforces this.
- For Claude-authored commits, end the message with:
  ```
  Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>
  ```
- Never `--no-verify`, never commit secrets or build artifacts.

## CI

`.github/workflows/ci.yml` runs on push/PR to `main` and `develop`: lint + type-check + tests.
Keep it green; update the workflow in the same PR as the code it covers.

## Definition of done

Typed, linted, type-checked, tested. No secrets committed. Restore/verify paths intact;
`export.py` SQL consistent with the current saga-core schema. User-visible behavior documented
in `README.md`.
