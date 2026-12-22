import pytest
from pydantic import ValidationError

from app.core.config import Profile, Settings


def test_defaults_are_safe() -> None:
    s = Settings(_env_file=None)
    assert s.app_profile == Profile.FREE_DEV
    assert s.telephony_provider == "mock"
    assert s.telephony_live_calls_enabled is False


def test_live_calls_blocked_in_free_dev() -> None:
    with pytest.raises(ValidationError, match="Live calls cannot be enabled"):
        Settings(_env_file=None, telephony_live_calls_enabled=True)


def test_real_secret_required_outside_free_dev() -> None:
    with pytest.raises(ValidationError, match="APP_SECRET_KEY"):
        Settings(_env_file=None, app_profile=Profile.PILOT)
    with pytest.raises(ValidationError, match="COOKIE_SECURE"):
        Settings(_env_file=None, app_profile=Profile.PILOT, app_secret_key="x" * 40)
    s = Settings(_env_file=None, app_profile=Profile.PILOT, app_secret_key="x" * 40, cookie_secure=True)
    assert s.app_profile == Profile.PILOT


def test_short_secret_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_secret_key="too-short")
