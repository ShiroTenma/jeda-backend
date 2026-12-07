import logging
import math
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api.auth import router as auth_router
from app.api.behavior import router as behavior_router
from app.api.visual import router as visual_router
from app.api.cognitive import router as cognitive_router
from app.api.subscription import router as subscription_router
from app.config import get_settings
from app.db import init_db

logger = logging.getLogger("jeda")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    if not get_settings().backend_token:
        logger.warning(
            "BACKEND_TOKEN is not set; protected scoring endpoints are failing closed (HTTP 401). "
            "Set BACKEND_TOKEN before serving device traffic."
        )
    yield


app = FastAPI(title="JEDA Backend", version="0.3.0", lifespan=lifespan)


def _sanitize_for_json(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {k: _sanitize_for_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize_for_json(item) for item in value]
    if isinstance(value, Exception):
        return str(value)
    return value


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    _request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    sanitized = _sanitize_for_json(exc.errors())
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"detail": jsonable_encoder(sanitized)},
    )


@app.get("/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "jeda-backend",
        "version": "0.3.0",
    }


app.include_router(auth_router)
app.include_router(subscription_router)
app.include_router(behavior_router)
app.include_router(visual_router)
app.include_router(cognitive_router)

