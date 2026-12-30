from typing import Any

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import get_current_user_claims
from app.models.database import get_db
from app.models.schemas import (
    LoginRequest,
    LoginResponse,
    MeResponse,
    RegisterRequest,
    RegisterResponse,
)
from app.services.auth_service import authenticate_user, register_user

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=RegisterResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(
    payload: RegisterRequest,
    db: Session = Depends(get_db),
) -> RegisterResponse:
    """Register a new user with role and department claims."""
    return register_user(db, payload)


@router.post("/login", response_model=LoginResponse)
def login(
    payload: LoginRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> LoginResponse:
    """Authenticate user credentials and return a Bearer JWT."""
    return authenticate_user(db, payload, settings=settings)


@router.get("/me", response_model=MeResponse)
def read_current_user(
    claims: dict[str, Any] = Depends(get_current_user_claims),
) -> MeResponse:
    """Return identity and RBAC metadata decoded from the Bearer JWT."""
    return MeResponse(
        user_id=str(claims["sub"]),
        email=str(claims["email"]),
        role=claims["role"],
        department=str(claims["department"]),
    )
