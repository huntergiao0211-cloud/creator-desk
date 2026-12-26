"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Required runtime configuration for the TikTok integration.

    The three TikTok credentials and the sandbox flag deliberately have no
    defaults.  This makes a missing setting a startup error instead of silently
    running with an unusable configuration.
    """

    tiktok_client_key: str = Field(..., alias="TIKTOK_CLIENT_KEY")
    tiktok_client_secret: str = Field(..., alias="TIKTOK_CLIENT_SECRET")
    tiktok_redirect_uri: str = Field(..., alias="TIKTOK_REDIRECT_URI")
    tiktok_sandbox: bool = Field(..., alias="TIKTOK_SANDBOX")
    token_encryption_key: str = Field(..., alias="TIKTOK_TOKEN_ENCRYPTION_KEY")
    token_encryption_next_key: str | None = Field(default=None, alias="TIKTOK_TOKEN_ENCRYPTION_NEXT_KEY")
    database_path: str = Field(default="tiktok_tokens.db", alias="DATABASE_PATH")
    auth_state_ttl_seconds: int = Field(default=600, alias="AUTH_STATE_TTL_SECONDS")

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
    )

    @property
    def database_file(self) -> Path:
        """Return the SQLite path as a ``Path`` for callers that need it."""

        return Path(self.database_path)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load and cache settings.

    ``pydantic-settings`` raises ``ValidationError`` when any required
    environment variable is missing.  The FastAPI startup hook lets that
    exception terminate the process with a clear configuration error while
    keeping module imports test-friendly.
    """

    return Settings()


__all__ = ["Settings", "get_settings"]
