"""Runtime configuration loaded from environment variables."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All configuration consumed from environment variables (or a .env file)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # PostgreSQL — SQLAlchemy format (postgresql+asyncpg://...) is accepted and stripped.
    postgres_dsn: str = "postgresql://saga:saga@postgres:5432/saga"

    # MinIO / S3-compatible object storage
    minio_endpoint: str = "minio:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin"
    minio_secure: bool = False

    # Saga store identity — must match SAGA_STORE_NAME of the main stack.
    saga_store_name: str = "saga"

    # Number of daily archives kept on the Docker host (short-term local puffer).
    backup_retention_days: int = 3

    # ---------------------------------------------------------------------------
    # Derived properties
    # ---------------------------------------------------------------------------

    @property
    def bucket_name(self) -> str:
        """MinIO bucket: ``<store_name>-originals``."""
        return f"{self.saga_store_name}-originals"

    @property
    def pg_dsn(self) -> str:
        """DSN suitable for ``pg_dump`` / ``pg_restore`` and ``asyncpg.connect``.

        Strips the SQLAlchemy driver prefix (``+asyncpg``) when present.
        """
        dsn = self.postgres_dsn
        for prefix in ("postgresql+asyncpg://", "postgres+asyncpg://"):
            if dsn.startswith(prefix):
                return "postgresql://" + dsn[len(prefix) :]
        return dsn

    @property
    def pg_dsn_redacted(self) -> str:
        """DSN with password replaced by ``***`` — safe for log messages."""
        dsn = self.pg_dsn
        if "@" in dsn and "://" in dsn:
            scheme, rest = dsn.split("://", 1)
            userinfo, hostpart = rest.rsplit("@", 1)
            if ":" in userinfo:
                user, _ = userinfo.split(":", 1)
                return f"{scheme}://{user}:***@{hostpart}"
        return dsn
