from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All configuration comes from environment variables or backend/.env."""

    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[1] / ".env", extra="ignore"
    )

    database_url: str = (
        "postgresql+psycopg://intelliquery_reader:reader_local_only@127.0.0.1:5433/intelliquery"
    )
    # Uploaded tables are written by a role that can only reach its own schema.
    loader_password: str = "loader_local_only"
    uploads_schema: str = "mydata"
    max_upload_bytes: int = 5_000_000
    # Optional: a PostgreSQL database of your own to practise on. It is only ever read.
    my_database_url: str = Field("", repr=False)
    my_database_schema: str = "public"
    cors_origins: str = "http://localhost:4200,http://127.0.0.1:4200"
    statement_timeout_ms: int = 3000
    row_limit: int = 200
    max_body_bytes: int = 32_000

    # Optional AI. Everything works with this left off.
    ai_enabled: bool = False
    ai_model: str = "claude-opus-5-6"
    ai_timeout_seconds: float = 60


@lru_cache
def get_settings() -> Settings:
    return Settings()
