from app.core.config import Settings
from app.core.errors import AppError


class WeakPassword(AppError):
    status_code = 422
    code = "weak_password"


def check_password_policy(settings: Settings, password: str, email: str = "") -> None:
    if len(password) < settings.min_password_length:
        raise WeakPassword(f"Password must be at least {settings.min_password_length} characters")
    if email and email.split("@")[0].lower() in password.lower():
        raise WeakPassword("Password must not contain your email name")
    if len(set(password)) < 5:
        raise WeakPassword("Password is too repetitive")
