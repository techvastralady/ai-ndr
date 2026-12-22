"""Application settings, loaded from environment variables / .env."""

from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Profile(StrEnum):
    FREE_DEV = "free_dev"
    PILOT = "pilot"
    PRODUCTION = "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "NDR Voice AI"
    app_profile: Profile = Profile.FREE_DEV
    app_env: str = "development"
    app_secret_key: str = Field(default="dev-insecure-key-change-me-not-for-production", min_length=32)

    database_url: str = f"sqlite+aiosqlite:///{(BACKEND_DIR / 'storage' / 'dev.db').as_posix()}"
    redis_url: str | None = None

    # Fernet key for brand integration credentials. Derived from APP_SECRET_KEY in free_dev if unset.
    credentials_encryption_key: str | None = None

    # Integrations: "mock" forces every adapter into mock mode (no outbound calls to real systems).
    integrations_mode: str = "mock"

    # AI Training Lab
    storage_dir: Path = BACKEND_DIR / "storage" / "blobs"
    max_upload_mb: int = 25
    brand_storage_quota_mb: int = 2048
    lab_min_seconds: float = 0.3
    lab_max_seconds: float = 60.0
    # Training on real customer call audio needs explicit owner approval (APPROVAL_REQUIRED.md). Default off.
    allow_customer_audio_training: bool = False

    telephony_provider: str = "mock"
    telephony_live_calls_enabled: bool = False

    cors_origins: list[str] = ["http://localhost:3000"]

    # Auth
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 15
    refresh_token_ttl_days: int = 14
    refresh_cookie_name: str = "ndr_refresh"
    cookie_secure: bool = False  # must be True behind HTTPS (pilot/production)
    min_password_length: int = 12

    # Rate limits (attempts per window)
    login_rate_limit: int = 5
    login_rate_window_seconds: int = 60

    log_level: str = "INFO"
    log_json: bool = False

    @model_validator(mode="after")
    def _guard_unsafe_combinations(self) -> "Settings":
        # Safety rail: live calls are impossible in the free development profile.
        if self.app_profile == Profile.FREE_DEV and self.telephony_live_calls_enabled:
            raise ValueError("Live calls cannot be enabled in the free_dev profile (owner approval required).")
        if self.app_profile != Profile.FREE_DEV and self.app_secret_key.startswith("dev-insecure"):
            raise ValueError("A real APP_SECRET_KEY is required outside free_dev.")
        if self.app_profile != Profile.FREE_DEV and not self.credentials_encryption_key:
            raise ValueError("CREDENTIALS_ENCRYPTION_KEY is required outside free_dev.")
        if self.app_profile != Profile.FREE_DEV and not self.cookie_secure:
            raise ValueError("COOKIE_SECURE must be true outside free_dev.")
        return self

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()
