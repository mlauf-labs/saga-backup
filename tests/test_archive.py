"""Tests for the archive command's pg_dump invariants."""

from __future__ import annotations

from pathlib import Path

from saga_backup.archive import _pg_dump_command

# pg_dump flags that would restrict the dump to a subset of tables/schemas. Adding any of
# these would silently drop the timeline ``events`` table (saga-core migration 0004) from
# backups — so the dump must contain none of them.
_TABLE_OR_SCHEMA_FILTERS = {
    "-t",
    "--table",
    "-T",
    "--exclude-table",
    "-n",
    "--schema",
    "-N",
    "--exclude-schema",
}


def test_pg_dump_is_a_whole_database_dump() -> None:
    cmd = _pg_dump_command("postgresql://user@host:5432/saga", Path("/tmp/postgres.dump"))

    assert cmd[0] == "pg_dump"
    assert "--format=custom" in cmd
    assert "postgresql://user@host:5432/saga" in cmd
    # No table/schema restriction -> every table (incl. ``events``) is captured.
    flags = {arg.split("=", 1)[0] for arg in cmd}
    assert flags.isdisjoint(_TABLE_OR_SCHEMA_FILTERS)


def test_pg_dump_writes_to_the_requested_file() -> None:
    cmd = _pg_dump_command("postgresql://u@h/db", Path("/backups/out.dump"))
    file_args = [arg for arg in cmd if arg.startswith("--file=")]
    assert len(file_args) == 1
    assert file_args[0].endswith("out.dump")
