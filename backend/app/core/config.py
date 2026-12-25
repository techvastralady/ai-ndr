"""Application settings, loaded from environment variables / .env."""

from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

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

    # Run the scheduler inside the API process (required for live Plivo calls: their webhooks reach this process).
    worker_in_api: bool = False
    # Speech recognition for Hindi turns: a Hugging Face id or a LOCAL folder (e.g. a private fine-tuned model)
    ndr_asr_model: str | None = None
    worker_interval_seconds: int = 30
    # Bearer token for GET /metrics (Prometheus). Unset = the endpoint is disabled.
    metrics_token: SecretStr | None = None

    telephony_provider: str = "mock"  # mock | simulated | plivo
    telephony_live_calls_enabled: bool = False
    # Numbers that may be dialled for real (E.164, comma-separated in .env). Empty = no real number may be called
    # outside the production profile.
    telephony_allowed_numbers: Annotated[list[str], NoDecode] = []
    # Plivo (only used when telephony_provider=plivo). Secrets come from the environment, never from code or git.
    plivo_auth_id: str | None = None
    plivo_auth_token: SecretStr | None = None
    plivo_from_number: str | None = None  # the Plivo-rented Indian number used as caller ID
    # Plivo Koyal text-to-speech (paid per character): OFF until the owner approves it (APPROVAL_REQUIRED.md)
    koyal_enabled: bool = False
    koyal_voice_hi: str | None = None  # voice_id from the Plivo console (e.g. a female Hindi voice)
    koyal_voice_en: str | None = None
    # Public HTTPS address where Plivo reaches this server (webhooks + audio WebSocket), e.g. a tunnel URL.
    public_base_url: str | None = None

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

    @field_validator("telephony_allowed_numbers", mode="before")
    @classmethod
    def _split_numbers(cls, v: object) -> list[str]:
        from app.core.phone import normalize_phone

        items = v.split(",") if isinstance(v, str) else list(v or [])  # type: ignore[call-overload]
        out = []
        for raw in items:
            if str(raw).strip():
                n = normalize_phone(str(raw))
                if not n:
                    raise ValueError(f"TELEPHONY_ALLOWED_NUMBERS: not a phone number: {raw}")
                out.append(n)
        return out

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
        if self.telephony_provider == "plivo" and self.telephony_live_calls_enabled:
            missing = [
                n
                for n, v in (
                    ("PLIVO_AUTH_ID", self.plivo_auth_id),
                    ("PLIVO_AUTH_TOKEN", self.plivo_auth_token),
                    ("PLIVO_FROM_NUMBER", self.plivo_from_number),
                    ("PUBLIC_BASE_URL", self.public_base_url),
                )
                if not v
            ]
            if missing:
                raise ValueError(f"Plivo live calls need: {', '.join(missing)}")
            if not str(self.public_base_url).startswith("https://"):
                raise ValueError("PUBLIC_BASE_URL must be https:// (Plivo needs TLS for webhooks and audio)")
            if self.app_profile != Profile.PRODUCTION and not self.telephony_allowed_numbers:
                raise ValueError("Set TELEPHONY_ALLOWED_NUMBERS: outside production only listed numbers may be called")
        return self

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()
