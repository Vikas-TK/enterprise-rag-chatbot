import uuid
from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError

from app.core.config import Settings, get_settings

_bearer_scheme = HTTPBearer(auto_error=False)
_REQUIRED_CLAIMS = ("sub", "role", "iat", "exp")


@dataclass(frozen=True)
class AuthenticatedUser:
    """Verified identity extracted from a Bearer JWT."""

    user_id: uuid.UUID
    role: str
    department: str | None = None
    email: str | None = None


def decode_bearer_token(
    token: str,
    settings: Settings,
) -> AuthenticatedUser:
    """Decode and validate a JWT, raising HTTP 401 on invalid or expired tokens."""
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": list(_REQUIRED_CLAIMS)},
        )
        user_id = uuid.UUID(str(payload["sub"]))
    except (InvalidTokenError, ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    return AuthenticatedUser(
        user_id=user_id,
        role=str(payload["role"]),
        department=payload.get("department"),
        email=payload.get("email"),
    )


def require_admin_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedUser:
    """Validate Bearer JWT and enforce admin role for ingestion endpoints."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = decode_bearer_token(credentials.credentials, settings=settings)
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin role required",
        )
    return user
