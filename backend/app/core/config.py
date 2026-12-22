"""Application settings, loaded from environment variables / .env."""

from enum import StrEnum
from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Profile(StrEnum):
    FREE_DEV = "free_dev"
    PILOT = "pilot"
    PRODUCTION = "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "NDR Voice AI"
    app_profile: Profile = Profile.FREE_DEV
    app_env: str = "development"
    app_secret_key: str = Field(default="dev-insecure-key-change-me", min_length=16)

    database_url: str = "sqlite+aiosqlite:///./storage/dev.db"
    redis_url: str | None = None

    telephony_provider: str = "mock"
    telephony_live_calls_enabled: bool = False

    cors_origins: list[str] = ["http://localhost:3000"]

    log_level: str = "INFO"
    log_json: bool = False

    @model_validator(mode="after")
    def _guard_unsafe_combinations(self) -> "Settings":
        # Safety rail: live calls are impossible in the free development profile.
        if self.app_profile == Profile.FREE_DEV and self.telephony_live_calls_enabled:
            raise ValueError(
                "Live calls cannot be enabled in the free_dev profile (owner approval required)."
            )
        if self.app_profile != Profile.FREE_DEV and self.app_secret_key.startswith("dev-insecure"):
            raise ValueError("A real APP_SECRET_KEY is required outside free_dev.")
        return self

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()
