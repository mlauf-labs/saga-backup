#Requires -Version 5.1
<#
.SYNOPSIS
    Pull Saga backup archives from the Docker host and apply
    Grandfather-Father-Son (GFS) retention.

.DESCRIPTION
    1. Uses robocopy (or SCP/WinSCP if preferred) to mirror the backup
       directory from the Docker host to a local NAS path.
    2. Applies GFS retention:
         - Daily  : last $KeepDaily archives
         - Weekly : last $KeepWeekly archives created on a Sunday
         - Monthly: last $KeepMonthly archives created on the 1st of a month

    Archives are identified by the naming pattern:
        saga_backup_<store>_YYYYMMDD_HHMMSS.tar.gz

.NOTES
    Prerequisites
    - Robocopy (built-in since Windows Vista / Server 2008).
    - The Docker host's backup directory must be accessible as a UNC path
      (e.g. \\dockerhost\backups) or mapped drive.
    - Alternatively, replace the Robocopy section with WinSCP / SFTP if the
      host is Linux-only.

.EXAMPLE
    .\pull-backup.ps1

.EXAMPLE
    .\pull-backup.ps1 -DockerHostShare "\\192.168.1.100\saga-backups" `
                      -LocalBackupDir  "D:\Backups\Saga" `
                      -KeepDaily 14
#>
[CmdletBinding()]
param (
    # UNC path to the backup share on the Docker host.
    # On Linux hosts expose the Docker volume via Samba or use WinSCP below.
    [string]$DockerHostShare = "\\dockerhost\saga-backups",

    # Local directory on this NAS / backup server.
    [string]$LocalBackupDir  = "Z:\Backups\Saga",

    # GFS retention settings
    [int]$KeepDaily   = 7,
    [int]$KeepWeekly  = 4,   # Sunday archives
    [int]$KeepMonthly = 12   # 1st-of-month archives
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# ── Logging ───────────────────────────────────────────────────────────────────
function Write-Log {
    param([string]$Message, [string]$Level = "INFO")
    $ts = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
    Write-Host "[$ts] [$Level] $Message"
}

# ── Pull ──────────────────────────────────────────────────────────────────────
Write-Log "Pulling from $DockerHostShare → $LocalBackupDir"

if (-not (Test-Path $LocalBackupDir)) {
    New-Item -ItemType Directory -Path $LocalBackupDir -Force | Out-Null
    Write-Log "Created local backup directory: $LocalBackupDir"
}

# Robocopy: /MIR mirrors (copies new, deletes removed), /Z restartable mode,
# /R:3 = 3 retries, /W:10 = 10s between retries, /NP = no progress percentage
$roboResult = robocopy $DockerHostShare $LocalBackupDir "saga_backup_*.tar.gz" `
    /MIR /Z /R:3 /W:10 /NP /LOG+:"$LocalBackupDir\pull-backup.log"

# Robocopy exit codes: 0–7 are success/info; 8+ indicate errors.
if ($LASTEXITCODE -ge 8) {
    Write-Log "Robocopy reported an error (exit $LASTEXITCODE). Check $LocalBackupDir\pull-backup.log" -Level "ERROR"
    exit $LASTEXITCODE
}
Write-Log "Robocopy finished (exit $LASTEXITCODE)."

# ── GFS Retention ─────────────────────────────────────────────────────────────
Write-Log "Applying GFS retention (daily=$KeepDaily, weekly=$KeepWeekly, monthly=$KeepMonthly)"

# Collect all matching archives sorted oldest → newest
$archives = Get-ChildItem -Path $LocalBackupDir -Filter "saga_backup_*.tar.gz" |
    Sort-Object Name

Write-Log "Found $($archives.Count) archive(s)."

if ($archives.Count -eq 0) {
    Write-Log "Nothing to do."
    exit 0
}

# Extract YYYYMMDD from filename: saga_backup_<store>_YYYYMMDD_HHMMSS.tar.gz
function Get-ArchiveDate {
    param([string]$FileName)
    if ($FileName -match '_(\d{8})_\d{6}\.tar\.gz$') {
        $dateStr = $Matches[1]
        try {
            return [datetime]::ParseExact($dateStr, "yyyyMMdd",
                   [System.Globalization.CultureInfo]::InvariantCulture)
        } catch {
            return $null
        }
    }
    return $null
}

# Build the keep-set
$keepSet  = [System.Collections.Generic.HashSet[string]]::new()
$keepNote = @{}  # for logging

# ── Daily: last $KeepDaily archives ──────────────────────────────────────────
$dailyKept = 0
for ($i = $archives.Count - 1; $i -ge 0; $i--) {
    if ($dailyKept -ge $KeepDaily) { break }
    $keepSet.Add($archives[$i].FullName) | Out-Null
    $keepNote[$archives[$i].FullName] = "daily"
    $dailyKept++
}

# ── Weekly: last $KeepWeekly Sunday archives ──────────────────────────────────
$weeklyKept = 0
for ($i = $archives.Count - 1; $i -ge 0; $i--) {
    if ($weeklyKept -ge $KeepWeekly) { break }
    $f = $archives[$i]
    $d = Get-ArchiveDate -FileName $f.Name
    if ($null -ne $d -and $d.DayOfWeek -eq [System.DayOfWeek]::Sunday) {
        $keepSet.Add($f.FullName) | Out-Null
        if (-not $keepNote.ContainsKey($f.FullName)) {
            $keepNote[$f.FullName] = "weekly"
        }
        $weeklyKept++
    }
}

# ── Monthly: last $KeepMonthly 1st-of-month archives ─────────────────────────
$monthlyKept = 0
for ($i = $archives.Count - 1; $i -ge 0; $i--) {
    if ($monthlyKept -ge $KeepMonthly) { break }
    $f = $archives[$i]
    $d = Get-ArchiveDate -FileName $f.Name
    if ($null -ne $d -and $d.Day -eq 1) {
        $keepSet.Add($f.FullName) | Out-Null
        if (-not $keepNote.ContainsKey($f.FullName)) {
            $keepNote[$f.FullName] = "monthly"
        }
        $monthlyKept++
    }
}

# ── Delete ────────────────────────────────────────────────────────────────────
$deleted = 0
foreach ($f in $archives) {
    if ($keepSet.Contains($f.FullName)) {
        $reason = $keepNote[$f.FullName]
        Write-Log "  Keep  ($reason): $($f.Name)"
    } else {
        Write-Log "  Delete (retention): $($f.Name)"
        Remove-Item -Path $f.FullName -Force
        $deleted++
    }
}

$kept = $archives.Count - $deleted
Write-Log "Retention complete: kept $kept, deleted $deleted."
Write-Log "Done."
