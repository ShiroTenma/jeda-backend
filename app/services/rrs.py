import math
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Dict, List, Tuple
from app.schemas.rrs import RrsAnalysisResponse

@dataclass
class Observation:
    timestamp: float
    confidence: float

class RrsEngine:
    """Maintains rolling observation windows and calculates Relapse Risk Score (RRS)."""

    def __init__(
        self,
        window_seconds: float = 15.0,
        t_ref: float = 10.0,
        context_enabled: bool = True,
        night_multiplier: float = 1.5,
        elevated_threshold: float = 0.30,
        high_threshold: float = 0.50,
        # Obsolete legacy parameter retained only for constructor signature compatibility;
        # Extended Pause (HARD_INTERVENTION) does not require prior Mindful Pauses.
        required_soft_interventions: int = 3
    ):
        self.window_seconds = window_seconds
        self.t_ref = t_ref
        self.context_enabled = context_enabled
        self.night_multiplier = night_multiplier
        self.elevated_threshold = elevated_threshold
        self.high_threshold = high_threshold
        self.required_soft_interventions = required_soft_interventions
        
        # session_id -> deque of Observation
        self._history: Dict[str, deque[Observation]] = {}

    def add_observation(self, session_id: str, confidence: float, now: float | None = None) -> List[float]:
        now = time.time() if now is None else now
        if not math.isfinite(now):
            raise ValueError("now timestamp must be finite.")
        if session_id not in self._history:
            self._history[session_id] = deque()

        q = self._history[session_id]
        q.append(Observation(timestamp=now, confidence=confidence))

        # Evict older than window_seconds
        while q and (now - q[0].timestamp > self.window_seconds):
            q.popleft()

        return [obs.confidence for obs in q]

    def evaluate(
        self,
        session_id: str,
        current_confidence: float,
        exposure_seconds: float,
        soft_intervention_count: int,
        hour_of_day: int = 12,
        now: float | None = None
    ) -> RrsAnalysisResponse:
        if not session_id or not session_id.strip():
            raise ValueError("session_id must not be blank.")
        if not math.isfinite(current_confidence) or not (0.0 <= current_confidence <= 1.0):
            raise ValueError("current_confidence must be finite and between 0.0 and 1.0.")
        if not math.isfinite(exposure_seconds) or exposure_seconds < 0.0:
            raise ValueError("exposure_seconds must be a finite non-negative number.")
        if soft_intervention_count < 0:
            raise ValueError("soft_intervention_count must be non-negative.")
        if not (0 <= hour_of_day <= 23):
            raise ValueError("hour_of_day must be within 0..23.")

        observations = self.add_observation(session_id, current_confidence, now)

        # 1. Calculate Pavg from up to latest 3 observations
        recent = observations[-3:]
        p_avg = sum(recent) / len(recent) if recent else current_confidence

        # 2. Calculate Dn = min(Texposure / Tref, 1.0)
        dn = min(max(exposure_seconds / self.t_ref, 0.0), 1.0)

        # 3. Context Multiplier Ct (23:00 - 04:00 -> 1.5 if enabled)
        is_night = (hour_of_day >= 23 or hour_of_day < 4)
        ct = self.night_multiplier if (self.context_enabled and is_night) else 1.0

        # 4. RRS = clip(Pavg * Dn * Ct, 0, 1)
        raw_rrs = p_avg * dn * ct
        rrs = min(max(raw_rrs, 0.0), 1.0)

        level, action, duration, sampling_interval = self.decide(rrs, len(recent), soft_intervention_count)
        return RrsAnalysisResponse(
            visual_confidence=round(current_confidence, 4),
            p_avg=round(p_avg, 4),
            dn=round(dn, 4),
            ct=round(ct, 2),
            rrs=round(rrs, 4),
            level=level,
            action=action,
            duration_seconds=duration,
            sampling_interval_seconds=sampling_interval
        )

    def decide(self, rrs: float, observation_count: int, soft_intervention_count: int) -> tuple[str, str, int, int]:
        """Map the unrounded aggregate and observation count to the existing policy."""
        # 5. Multi-gate decision policy
        level = "NORMAL"
        action = "NONE"
        sampling_interval = 3
        duration = 0

        if rrs < self.elevated_threshold:
            level = "NORMAL"
            action = "NONE"
            sampling_interval = 3
        elif rrs < self.high_threshold:
            level = "ELEVATED"
            action = "ELEVATED_MONITORING"
            sampling_interval = 2
        else:
            # Candidate for hard intervention
            level = "HIGH"
            sampling_interval = 2
            
            # Gating rules:
            # - Must have at least 3 valid observations
            # - For visual path (especially browsers), sustained high visual risk triggers HARD_INTERVENTION directly
            has_3_obs = observation_count >= 3

            if has_3_obs:
                action = "HARD_INTERVENTION"
                # Duration formula: 60s base + 30s per soft intervention beyond 3, capped at 180s
                extra = max(0, soft_intervention_count - 3)
                duration = min(60 + extra * 30, 180)
            else:
                action = "ELEVATED_MONITORING"
        return level, action, duration, sampling_interval
