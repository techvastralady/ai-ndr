"""Encryption at rest for brand integration credentials and webhook secrets (Fernet = AES-128-CBC + HMAC)."""

import base64
import hashlib
import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import Settings


def _fernet(settings: Settings) -> Fernet:
    if settings.credentials_encryption_key:
        return Fernet(settings.credentials_encryption_key.encode())
    # free_dev only (settings validation enforces an explicit key elsewhere).
    derived = hashlib.sha256(f"credentials:{settings.app_secret_key}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(derived))


def encrypt_json(settings: Settings, data: dict[str, Any]) -> str:
    return _fernet(settings).encrypt(json.dumps(data, separators=(",", ":")).encode()).decode()


def decrypt_json(settings: Settings, token: str | None) -> dict[str, Any]:
    if not token:
        return {}
    try:
        value: dict[str, Any] = json.loads(_fernet(settings).decrypt(token.encode()))
        return value
    except (InvalidToken, ValueError) as exc:
        raise ValueError("Stored credentials could not be decrypted (wrong key?)") from exc


def encrypt_str(settings: Settings, value: str) -> str:
    return _fernet(settings).encrypt(value.encode()).decode()


def decrypt_str(settings: Settings, token: str) -> str:
    return _fernet(settings).decrypt(token.encode()).decode()
