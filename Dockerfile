# syntax=docker/dockerfile:1
#
# Saga Backup — single-stage image.
#
# Provides:
#   - python:3.12-slim base
#   - postgresql-client-16 (pg_dump / pg_restore)
#   - supercronic (cron scheduler)
#   - saga-backup CLI (via uv)
#
# Default CMD: run supercronic with /app/cron/crontab.
# Override CMD to run one-off commands:
#   docker compose run --rm backup-runner saga-backup archive --output-dir /backups

# Pinned to the Debian 12 "bookworm" variant: the PGDG apt repo line below targets
# `bookworm-pgdg`, and the floating `python:3.12-slim` tag has since moved to Debian 13
# "trixie", which broke `apt-get install postgresql-client-16`. Pinning keeps the base and
# the PGDG suite in sync and makes the image reproducible.
FROM python:3.12-slim-bookworm

# ── System packages ───────────────────────────────────────────────────────────
# Install PostgreSQL 16 client tools from the official PGDG apt repository.
RUN apt-get update \
    && apt-get install -y --no-install-recommends gnupg curl ca-certificates \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc \
       -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] \
       https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" \
       > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-16 \
    && apt-get purge -y gnupg \
    && rm -rf /var/lib/apt/lists/*

# ── Supercronic ───────────────────────────────────────────────────────────────
ARG SUPERCRONIC_VERSION=0.2.33
RUN curl -fsSL \
    "https://github.com/aptible/supercronic/releases/download/v${SUPERCRONIC_VERSION}/supercronic-linux-amd64" \
    -o /usr/local/bin/supercronic \
    && chmod +x /usr/local/bin/supercronic

# ── Python environment (uv) ───────────────────────────────────────────────────
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

# Copy dependency manifest first for better layer caching.
# Run `uv lock` locally and commit uv.lock for reproducible builds.
COPY pyproject.toml ./
# Optional lockfile — present after `uv lock` is run.
COPY uv.lock* ./
RUN uv sync --no-dev --no-install-project

COPY src ./src
# README.md is referenced by pyproject ([project].readme); uv needs it to build the project.
COPY README.md ./README.md
RUN uv sync --no-dev

COPY cron/crontab /app/cron/crontab

# Backups and exports are written to mounted volumes.
VOLUME ["/backups", "/exports"]

CMD ["supercronic", "/app/cron/crontab"]
