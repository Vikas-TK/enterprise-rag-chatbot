import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import create_access_token, hash_password, verify_password
from app.models.schemas import (
    LoginRequest,
    LoginResponse,
    RegisterRequest,
    RegisterResponse,
)
from app.models.user import User


def register_user(db: Session, payload: RegisterRequest) -> RegisterResponse:
    """Register a new user with an Argon2-hashed password."""
    existing = db.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User with this email already exists",
        )

    user = User(
        id=uuid.uuid4(),
        email=payload.email,
        password_hash=hash_password(payload.password),
        role=payload.role,
        department=payload.department,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User with this email already exists",
        ) from exc

    db.refresh(user)
    return RegisterResponse(
        user_id=user.id,
        email=user.email,
        role=user.role,  # type: ignore[arg-type]
        department=user.department,
        created_at=user.created_at,
    )


def authenticate_user(
    db: Session,
    payload: LoginRequest,
    settings: Settings | None = None,
) -> LoginResponse:
    """Verify credentials and issue a signed JWT access token."""
    user = db.scalar(select(User).where(User.email == payload.email))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = create_access_token(
        user_id=str(user.id),
        email=user.email,
        role=user.role,
        department=user.department,
        settings=settings,
    )
    return LoginResponse(
        access_token=token,
        token_type="bearer",
        role=user.role,  # type: ignore[arg-type]
        department=user.department,
    )
