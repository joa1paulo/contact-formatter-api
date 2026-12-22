"""Centralized application settings loaded from environment variables."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Single environment-variable contract shared across local, Docker, and cloud."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    port: int = Field(default=8000, alias="PORT", ge=1, le=65535)
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    admin_username: str = Field(default="admin", alias="ADMIN_USERNAME")
    admin_password: str = Field(default="", alias="ADMIN_PASSWORD")
    session_secret_key: str = Field(default="", alias="SESSION_SECRET_KEY")

    max_upload_mb: int = Field(default=100, alias="MAX_UPLOAD_MB", ge=1)
    max_rows: int = Field(default=1_000_000, alias="MAX_LINHAS", ge=1)
    spool_ram_mb: int = Field(default=4, alias="SPOOL_RAM_MB", ge=1)

    r2_bucket_name: str = Field(default="", alias="R2_BUCKET_NAME")
    r2_access_key_id: str = Field(default="", alias="R2_ACCESS_KEY_ID")
    r2_secret_access_key: str = Field(default="", alias="R2_SECRET_ACCESS_KEY")
    r2_account_id: str = Field(default="", alias="R2_ACCOUNT_ID")
    r2_endpoint_url: str = Field(default="", alias="R2_ENDPOINT_URL")

    duckdb_memory_limit: str = Field(default="160MB", alias="DUCKDB_MEMORY_LIMIT")
    duckdb_extension_dir: str = Field(default="", alias="DUCKDB_EXTENSION_DIR")

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def spool_ram_bytes(self) -> int:
        return self.spool_ram_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance for default runtime usage."""
    return Settings()
