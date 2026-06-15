#!/usr/bin/env bash
# pull-backup.sh — Pull Saga backup archives from the Docker host to a
# Linux / Synology NAS and apply Grandfather-Father-Son (GFS) retention.
#
# ── What it does ──────────────────────────────────────────────────────────────
#  1. rsync: pull all *.tar.gz archives from the Docker host backup volume.
#  2. GFS retention: keep the last N daily, M weekly (Sunday), and K monthly
#     (1st of month) archives; delete everything else.
#
# ── Prerequisites ─────────────────────────────────────────────────────────────
#  - rsync installed on NAS (Synology: install via Package Center or ipkg/opkg)
#  - SSH key-based auth to DOCKER_HOST (no password prompt)
#  - The backup volume path on the Docker host must be accessible via SSH.
#    Typical Docker volume path:
#      /var/lib/docker/volumes/<compose-project>_backup-store/_data
#    Or use a host-path bind mount and point DOCKER_BACKUP_PATH there.
#
# ── Configuration ────────────────────────────────────────────────────────────
#  Set variables here or export them from your environment / cron job.

set -euo pipefail

DOCKER_HOST="${SAGA_DOCKER_HOST:-dockerhost}"
DOCKER_SSH_USER="${SAGA_SSH_USER:-backup}"
# Path on the Docker host where backup archives are stored.
DOCKER_BACKUP_PATH="${SAGA_BACKUP_PATH:-/var/lib/docker/volumes/saga-backup_backup-store/_data}"
# Local directory on the NAS to store backups.
NAS_BACKUP_DIR="${SAGA_NAS_DIR:-/volume1/backups/saga}"

# GFS retention
KEEP_DAILY="${KEEP_DAILY:-7}"     # last N daily backups
KEEP_WEEKLY="${KEEP_WEEKLY:-4}"   # last M Sunday backups
KEEP_MONTHLY="${KEEP_MONTHLY:-12}" # last K 1st-of-month backups

# Archive filename pattern — must match what the Python tool produces.
ARCHIVE_GLOB="saga_backup_*.tar.gz"

# ── Logging ───────────────────────────────────────────────────────────────────
_ts() { date -u +"%Y-%m-%dT%H:%M:%SZ"; }
_log() { echo "[$(_ts)] $*"; }
_err() { echo "[$(_ts)] ERROR: $*" >&2; }

# ── Pull ──────────────────────────────────────────────────────────────────────
_log "Pulling backups from ${DOCKER_SSH_USER}@${DOCKER_HOST}:${DOCKER_BACKUP_PATH}"
mkdir -p "${NAS_BACKUP_DIR}"

rsync \
    --archive \
    --compress \
    --checksum \
    --human-readable \
    --progress \
    --exclude="*.tmp" \
    "${DOCKER_SSH_USER}@${DOCKER_HOST}:${DOCKER_BACKUP_PATH}/" \
    "${NAS_BACKUP_DIR}/"

_log "rsync complete."

# ── GFS Retention ─────────────────────────────────────────────────────────────
# Extract the date portion (YYYYMMDD) from:
#   saga_backup_<store>_YYYYMMDD_HHMMSS.tar.gz
_extract_date() {
    # Returns YYYYMMDD from the archive filename, or empty string if not parseable.
    local filename
    filename=$(basename "$1")
    echo "$filename" | grep -oP '\d{8}(?=_\d{6}\.tar\.gz$)' || true
}

_extract_dow() {
    # Day of week: 0 = Sunday, 1 = Monday, …, 6 = Saturday
    local datestr="$1"
    date -d "${datestr}" +%w 2>/dev/null || echo ""
}

_extract_dom() {
    # Day of month: 01..31
    local datestr="$1"
    echo "${datestr:6:2}"
}

_log "Applying GFS retention (daily=${KEEP_DAILY}, weekly=${KEEP_WEEKLY}, monthly=${KEEP_MONTHLY})"

# Collect all archives sorted oldest → newest
mapfile -t ALL_ARCHIVES < <(
    find "${NAS_BACKUP_DIR}" -maxdepth 1 -name "${ARCHIVE_GLOB}" | sort
)
_log "Found ${#ALL_ARCHIVES[@]} archive(s)."

if [[ ${#ALL_ARCHIVES[@]} -eq 0 ]]; then
    _log "Nothing to do."
    exit 0
fi

# Build the keep-set using an associative array
declare -A KEEP

# ── Daily: keep the most recent KEEP_DAILY archives ──────────────────────────
daily_kept=0
for (( i=${#ALL_ARCHIVES[@]}-1; i>=0; i-- )); do
    if [[ $daily_kept -lt $KEEP_DAILY ]]; then
        KEEP["${ALL_ARCHIVES[$i]}"]=daily
        (( daily_kept++ )) || true
    fi
done

# ── Weekly: keep the most recent KEEP_WEEKLY Sunday archives ─────────────────
weekly_kept=0
for (( i=${#ALL_ARCHIVES[@]}-1; i>=0; i-- )); do
    [[ $weekly_kept -ge $KEEP_WEEKLY ]] && break
    f="${ALL_ARCHIVES[$i]}"
    datestr=$(_extract_date "$f")
    [[ -z "$datestr" ]] && continue
    dow=$(_extract_dow "$datestr")
    if [[ "$dow" == "0" ]]; then
        KEEP["$f"]=weekly
        (( weekly_kept++ )) || true
    fi
done

# ── Monthly: keep the most recent KEEP_MONTHLY 1st-of-month archives ─────────
monthly_kept=0
for (( i=${#ALL_ARCHIVES[@]}-1; i>=0; i-- )); do
    [[ $monthly_kept -ge $KEEP_MONTHLY ]] && break
    f="${ALL_ARCHIVES[$i]}"
    datestr=$(_extract_date "$f")
    [[ -z "$datestr" ]] && continue
    dom=$(_extract_dom "$datestr")
    if [[ "$dom" == "01" ]]; then
        KEEP["$f"]=monthly
        (( monthly_kept++ )) || true
    fi
done

# ── Delete archives not in the keep set ──────────────────────────────────────
deleted=0
for f in "${ALL_ARCHIVES[@]}"; do
    if [[ -z "${KEEP[$f]+x}" ]]; then
        _log "  Deleting (retention): $(basename "$f")"
        rm -f "$f"
        (( deleted++ )) || true
    else
        _log "  Keeping  (${KEEP[$f]}):   $(basename "$f")"
    fi
done

_log "Retention complete: kept $((${#ALL_ARCHIVES[@]} - deleted)), deleted ${deleted}."
_log "Done."
