import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

AllowedRole = Literal["admin", "employee", "hr", "finance"]

_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _normalize_email(value: str) -> str:
    cleaned = value.strip().lower()
    if not _EMAIL_PATTERN.match(cleaned):
        raise ValueError("Invalid email address format")
    return cleaned


def _strip_non_empty(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty")
    return cleaned


class RegisterRequest(BaseModel):
    """Request payload for user registration."""

    email: str = Field(max_length=255)
    password: str = Field(min_length=1)
    role: AllowedRole
    department: str = Field(min_length=1, max_length=100)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _normalize_email(value)

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("password must not be empty")
        return value

    @field_validator("department")
    @classmethod
    def validate_department(cls, value: str) -> str:
        return _strip_non_empty(value, "department")


class RegisterResponse(BaseModel):
    """Public user metadata returned after registration (excludes password_hash)."""

    model_config = ConfigDict(from_attributes=True)

    user_id: uuid.UUID
    email: str
    role: AllowedRole
    department: str
    created_at: datetime | None = None


class LoginRequest(BaseModel):
    """Request payload for user authentication."""

    email: str = Field(max_length=255)
    password: str = Field(min_length=1)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _normalize_email(value)


class LoginResponse(BaseModel):
    """JWT access token and RBAC claims returned upon login."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    role: AllowedRole
    department: str


class MeResponse(BaseModel):
    """Authenticated user claims returned by GET /api/auth/me."""

    user_id: str
    email: str
    role: AllowedRole
    department: str
