"""Unit tests for the Settings class and its derived properties."""

from __future__ import annotations

from saga_backup.settings import Settings


def test_bucket_name_uses_store_name() -> None:
    s = Settings(
        saga_store_name="mystore",
        postgres_dsn="postgresql://u:p@h:5432/db",
        minio_access_key="key",
        minio_secret_key="secret",
    )
    assert s.bucket_name == "mystore-originals"


def test_bucket_name_default() -> None:
    s = Settings(
        postgres_dsn="postgresql://u:p@h:5432/db",
        minio_access_key="key",
        minio_secret_key="secret",
    )
    assert s.bucket_name == "saga-originals"


def test_pg_dsn_strips_asyncpg_prefix() -> None:
    s = Settings(
        postgres_dsn="postgresql+asyncpg://user:pass@host:5432/db",
        minio_access_key="k",
        minio_secret_key="s",
    )
    assert s.pg_dsn == "postgresql://user:pass@host:5432/db"


def test_pg_dsn_strips_postgres_asyncpg_prefix() -> None:
    s = Settings(
        postgres_dsn="postgres+asyncpg://user:pass@host:5432/db",
        minio_access_key="k",
        minio_secret_key="s",
    )
    assert s.pg_dsn == "postgresql://user:pass@host:5432/db"


def test_pg_dsn_plain_passthrough() -> None:
    plain = "postgresql://user:pass@host:5432/db"
    s = Settings(postgres_dsn=plain, minio_access_key="k", minio_secret_key="s")
    assert s.pg_dsn == plain


def test_pg_dsn_redacted_hides_password() -> None:
    s = Settings(
        postgres_dsn="postgresql://admin:supersecret@db:5432/saga",
        minio_access_key="k",
        minio_secret_key="s",
    )
    redacted = s.pg_dsn_redacted
    assert "supersecret" not in redacted
    assert "***" in redacted
    assert "admin" in redacted
    assert "db:5432" in redacted


def test_pg_dsn_redacted_no_crash_on_unusual_dsn() -> None:
    s = Settings(
        postgres_dsn="postgresql://host/db",
        minio_access_key="k",
        minio_secret_key="s",
    )
    # Should not raise
    _ = s.pg_dsn_redacted
