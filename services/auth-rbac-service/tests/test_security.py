from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi import HTTPException

from app.core.config import Settings
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def _test_settings(expire_minutes: int = 60) -> Settings:
    return Settings(
        POSTGRES_PASSWORD="test-only-password",
        JWT_SECRET_KEY="test-only-jwt-secret-key-min-32-bytes",
        JWT_ALGORITHM="HS256",
        JWT_EXPIRE_MINUTES=expire_minutes,
    )


def test_argon2_hash_and_verify_round_trip() -> None:
    plaintext = "S3cur3!Ent3rpris3Pass"
    hashed = hash_password(plaintext)

    assert hashed != plaintext
    assert hashed.startswith("$argon2")
    assert verify_password(plaintext, hashed) is True
    assert verify_password("wrong-password", hashed) is False


def test_jwt_create_and_decode_claims() -> None:
    settings = _test_settings()
    token = create_access_token(
        user_id="11111111-1111-1111-1111-111111111111",
        email="alice@company.com",
        role="hr",
        department="human_resources",
        settings=settings,
    )

    claims = decode_access_token(token, settings=settings)

    assert claims["sub"] == "11111111-1111-1111-1111-111111111111"
    assert claims["email"] == "alice@company.com"
    assert claims["role"] == "hr"
    assert claims["department"] == "human_resources"
    assert "iat" in claims
    assert "exp" in claims


def test_jwt_rejects_expired_token() -> None:
    settings = _test_settings()
    past = datetime.now(timezone.utc) - timedelta(minutes=5)
    expired_token = jwt.encode(
        {
            "sub": "11111111-1111-1111-1111-111111111111",
            "email": "alice@company.com",
            "role": "employee",
            "department": "engineering",
            "iat": int((past - timedelta(minutes=10)).timestamp()),
            "exp": int(past.timestamp()),
        },
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )

    with pytest.raises(HTTPException) as exc_info:
        decode_access_token(expired_token, settings=settings)

    assert exc_info.value.status_code == 401


def test_jwt_rejects_malformed_or_tampered_token() -> None:
    settings = _test_settings()

    with pytest.raises(HTTPException) as malformed_exc:
        decode_access_token("not.a.valid.jwt", settings=settings)
    assert malformed_exc.value.status_code == 401

    wrong_secret_token = jwt.encode(
        {
            "sub": "11111111-1111-1111-1111-111111111111",
            "email": "alice@company.com",
            "role": "admin",
            "department": "it",
            "iat": int(datetime.now(timezone.utc).timestamp()),
            "exp": int((datetime.now(timezone.utc) + timedelta(minutes=30)).timestamp()),
        },
        "completely-different-secret-key-min-32-bytes",
        algorithm="HS256",
    )

    with pytest.raises(HTTPException) as tampered_exc:
        decode_access_token(wrong_secret_token, settings=settings)
    assert tampered_exc.value.status_code == 401
