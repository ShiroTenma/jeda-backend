from __future__ import annotations

import re

from pydantic import BaseModel, Field, field_validator

_EMAIL_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
)


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    name: str = Field(default="Mindful Explorer", min_length=1, max_length=100)
    password: str = Field(..., min_length=6, max_length=128)

    @field_validator("email")
    @classmethod
    def validate_email_format(cls, value: str) -> str:
        cleaned = value.strip()
        if not (3 <= len(cleaned) <= 255) or ".." in cleaned or not _EMAIL_RE.match(cleaned):
            raise ValueError("Invalid email address format.")
        return cleaned

    @field_validator("password")
    @classmethod
    def validate_password_chars(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Password contains invalid characters.")
        return value


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def validate_login_email(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("Email must not be blank.")
        return cleaned


class UserResponse(BaseModel):
    id: str
    email: str
    name: str
    tier: str
    billing_cycle: str = "none"
    subscription_status: str = "none"
    created_at: float


class AuthResponse(BaseModel):
    token: str
    user: UserResponse
    message: str = "Success"
