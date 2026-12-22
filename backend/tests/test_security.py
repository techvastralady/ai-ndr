import uuid
from datetime import UTC, datetime, timedelta

import jwt

from app.core.config import Settings
from app.core.rbac import Permission, Role, permissions_for
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    new_api_key,
    parse_api_key,
    sha256_hex,
    verify_password,
)

S = Settings(_env_file=None)


def test_password_hash_is_argon2id_and_verifies() -> None:
    h = hash_password("Some-Long-Password-1")
    assert h.startswith("$argon2id$")
    assert verify_password("Some-Long-Password-1", h)
    assert not verify_password("wrong", h)
    assert not verify_password("anything", None)


def test_access_token_roundtrip_and_tamper_detection() -> None:
    uid = uuid.uuid4()
    token, ttl = create_access_token(S, uid)
    assert ttl == 15 * 60
    assert decode_access_token(S, token) == uid
    assert decode_access_token(S, token[:-3] + "abc") is None
    other = Settings(_env_file=None, app_secret_key="a-completely-different-secret-value-0123")
    assert decode_access_token(other, token) is None


def test_expired_and_wrong_type_tokens_rejected() -> None:
    now = datetime.now(UTC)
    expired = jwt.encode(
        {"sub": str(uuid.uuid4()), "typ": "access", "exp": now - timedelta(seconds=1)},
        S.app_secret_key,
        algorithm="HS256",
    )
    assert decode_access_token(S, expired) is None
    refresh_like = jwt.encode(
        {"sub": str(uuid.uuid4()), "typ": "refresh", "exp": now + timedelta(minutes=5)},
        S.app_secret_key,
        algorithm="HS256",
    )
    assert decode_access_token(S, refresh_like) is None
    none_alg = jwt.encode(
        {"sub": str(uuid.uuid4()), "typ": "access", "exp": now + timedelta(minutes=5)}, None, algorithm="none"
    )
    assert decode_access_token(S, none_alg) is None


def test_api_key_format_and_hash() -> None:
    full, lookup, h = new_api_key()
    assert parse_api_key(full) == lookup
    assert h == sha256_hex(full) and full not in h
    assert parse_api_key("ndr_short_x") is None


def test_permissions() -> None:
    assert permissions_for(None, is_super_admin=True) == frozenset(Permission)
    assert permissions_for(None, is_super_admin=False) == frozenset()
    assert Permission.TEAM_MANAGE not in permissions_for(Role.OPS_MANAGER, is_super_admin=False)
    assert Permission.REPORTS_VIEW in permissions_for(Role.ANALYST, is_super_admin=False)
