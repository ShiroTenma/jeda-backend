"""Prototype request authentication.

Every protected scoring and cognitive route fails closed: if `BACKEND_TOKEN` is
unset or empty, or if the supplied Bearer token does not match in constant time,
the request is rejected with HTTP 401.
"""

from __future__ import annotations

import hmac
import logging

from fastapi import Depends, Header, HTTPException, status

from app.config import Settings, get_settings
from app.db import get_user_by_session

logger = logging.getLogger("jeda.auth")

_UNAUTHORIZED_DETAIL = {
    "error": {
        "code": "UNAUTHORIZED",
        "message": "A valid backend token is required.",
    }
}


def require_token(
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> None:
    if not settings.backend_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_UNAUTHORIZED_DETAIL,
        )

    expected = f"Bearer {settings.backend_token}"
    if not hmac.compare_digest(authorization or "", expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_UNAUTHORIZED_DETAIL,
        )


def require_authenticated_user(
    authorization: str | None = Header(default=None),
) -> dict:
    """Resolve bearer session token to an authenticated user row."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Authorization header.",
        )
    token = authorization.split("Bearer ", 1)[1].strip()
    user_data = get_user_by_session(token)
    if not user_data:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has expired or is invalid.",
        )
    return user_data
