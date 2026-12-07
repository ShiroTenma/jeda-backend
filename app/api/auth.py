from __future__ import annotations

import sqlite3
from fastapi import APIRouter, Depends, Header, HTTPException, status

from app.api.deps import require_authenticated_user
from app.db import (
    authenticate_user,
    create_session,
    create_user,
    delete_session,
)
from app.schemas.auth import AuthResponse, LoginRequest, RegisterRequest, UserResponse

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest) -> AuthResponse:
    try:
        user_data = create_user(
            email=payload.email,
            name=payload.name,
            password=payload.password,
            tier="FREE",
        )
    except sqlite3.IntegrityError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this email already exists.",
        )

    token = create_session(user_data["id"])
    return AuthResponse(
        token=token,
        user=UserResponse(**user_data),
        message="Account created successfully",
    )


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest) -> AuthResponse:
    user_data = authenticate_user(email=payload.email, password=payload.password)
    if not user_data:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    token = create_session(user_data["id"])
    return AuthResponse(
        token=token,
        user=UserResponse(**user_data),
        message="Welcome back",
    )


@router.get("/me", response_model=UserResponse)
def get_me(user_data: dict = Depends(require_authenticated_user)) -> UserResponse:
    return UserResponse(**user_data)


@router.post("/logout")
def logout(authorization: str | None = Header(default=None)) -> dict[str, str]:
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split("Bearer ", 1)[1].strip()
        delete_session(token)
    return {"message": "Logged out successfully"}
