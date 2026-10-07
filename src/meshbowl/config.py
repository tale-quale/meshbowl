"""Runtime settings, loaded from environment / .env."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

EMBEDDING_DIM = 1024
"""Qwen3-Embedding-0.6B output dimension. Changing the embedder means re-indexing
every news row; see ADR-016."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: str = "dev"
    log_level: str = "INFO"

    #: The field's own name is the variable's name: ``MESHBOWL_OPENROUTER_API_KEY`` and no
    #: other (ADR-149). ``OPENROUTER_API_KEY`` is a name the code does not know, so the
    #: key of another project in the shell cannot pay for a call here. Renamed, not given
    #: an alias: an alias with ``populate_by_name`` still reads the shell variable.
    meshbowl_openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_app_name: str = "meshbowl"
    openrouter_app_url: str = ""

    bot_token: str = ""
    admin_tg_ids: str = ""

    postgres_user: str = "meshbowl"
    postgres_password: str = "meshbowl"
    postgres_db: str = "meshbowl"
    postgres_host: str = "localhost"
    postgres_port: int = 5432

    redis_url: str = "redis://localhost:6379/0"

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def sync_database_url(self) -> str:
        """Alembic runs synchronously."""
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def admin_ids(self) -> list[int]:
        return [int(x) for x in self.admin_tg_ids.split(",") if x.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
