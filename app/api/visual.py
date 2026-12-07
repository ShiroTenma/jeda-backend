import logging
import math

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from PIL import UnidentifiedImageError

from app.api.deps import require_token
from app.schemas.rrs import RrsAnalysisResponse
from app.services.rrs import RrsEngine
from app.services.visual import VisualClassifier

logger = logging.getLogger("jeda.visual")

router = APIRouter(prefix="/api", tags=["visual"])

_rrs_engine = RrsEngine()
MAX_FRAME_BYTES = 10 * 1024 * 1024  # 10 MiB


@router.post("/analyze-frame", response_model=RrsAnalysisResponse)
async def analyze_frame(
    file: UploadFile = File(...),
    session_id: str = Form(default="default_session", min_length=1, max_length=128),
    exposure_seconds: float = Form(default=10.0, ge=0.0),
    soft_intervention_count: int = Form(default=0, ge=0),
    hour_of_day: int = Form(default=12, ge=0, le=23),
    _: None = Depends(require_token),
) -> RrsAnalysisResponse:
    if not session_id.strip():
        raise HTTPException(status_code=422, detail="session_id must not be blank.")
    if not math.isfinite(exposure_seconds):
        raise HTTPException(status_code=422, detail="exposure_seconds must be a finite number.")

    if file.content_type not in ("image/jpeg", "image/png", "application/octet-stream"):
        raise HTTPException(status_code=400, detail="Invalid image content type")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Empty frame content")
    if len(content) > MAX_FRAME_BYTES:
        raise HTTPException(status_code=413, detail="Frame payload exceeds maximum allowed size")

    try:
        classifier = VisualClassifier.get_instance()
        res = classifier.infer(content)
        confidence = res[0]

        evaluation = _rrs_engine.evaluate(
            session_id=session_id,
            current_confidence=confidence,
            exposure_seconds=exposure_seconds,
            soft_intervention_count=soft_intervention_count,
            hour_of_day=hour_of_day,
        )
        return evaluation
    except (UnidentifiedImageError, ValueError, OSError):
        raise HTTPException(
            status_code=422,
            detail="Frame processing failed. Upload a valid JPEG or PNG image.",
        )
    except Exception:
        logger.exception("Unexpected error during visual frame analysis")
        raise HTTPException(status_code=500, detail="Internal frame processing error.")
