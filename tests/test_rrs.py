import pytest
from app.services.rrs import RrsEngine

def test_single_high_frame_cannot_trigger_hard_intervention():
    engine = RrsEngine()
    resp = engine.evaluate(
        session_id="s1",
        current_confidence=0.95,
        exposure_seconds=10.0,
        soft_intervention_count=5, # enough soft interventions, but only 1 observation
        hour_of_day=14
    )
    assert resp.level == "HIGH"
    # Action must be gated to ELEVATED_MONITORING because < 3 observations in window
    assert resp.action == "ELEVATED_MONITORING"
    assert resp.duration_seconds == 0

def test_low_confidence_results_in_normal_monitoring():
    engine = RrsEngine()
    resp = engine.evaluate(
        session_id="s2",
        current_confidence=0.20,
        exposure_seconds=10.0,
        soft_intervention_count=0,
        hour_of_day=14
    )
    assert resp.rrs < 0.40
    assert resp.level == "NORMAL"
    assert resp.action == "NONE"
    assert resp.sampling_interval_seconds == 3

def test_sustained_high_frames_with_soft_interventions_triggers_hard_intervention():
    engine = RrsEngine()
    sid = "s3"
    
    # 3 consecutive high observations
    engine.evaluate(sid, 0.85, 10.0, 3, 14)
    engine.evaluate(sid, 0.90, 10.0, 3, 14)
    resp = engine.evaluate(sid, 0.95, 10.0, 3, 14)

    assert resp.level == "HIGH"
    assert resp.action == "HARD_INTERVENTION"
    assert resp.duration_seconds == 60 # base 60s for 3 soft interventions

def test_hard_intervention_escalates_duration_capped_at_180s():
    engine = RrsEngine()
    sid = "s4"
    
    engine.evaluate(sid, 0.90, 10.0, 7, 14)
    engine.evaluate(sid, 0.90, 10.0, 7, 14)
    resp = engine.evaluate(sid, 0.90, 10.0, 7, 14)

    assert resp.action == "HARD_INTERVENTION"
    # 60 + (7-3)*30 = 60 + 120 = 180s
    assert resp.duration_seconds == 180

def test_nighttime_context_multiplier():
    engine = RrsEngine(context_enabled=True)
    # 23:00 local time
    resp = engine.evaluate("s5", 0.50, 10.0, 0, hour_of_day=23)
    assert resp.ct == 1.5
    # 0.5 * 1.0 * 1.5 = 0.75
    assert resp.rrs == 0.75


def test_rrs_elevated_band_and_two_observation_gate():
    engine = RrsEngine()
    # Elevated band: 0.40 <= rrs < 0.70 -> ELEVATED_MONITORING, 2s sampling
    r_elevated = engine.evaluate("s_elev", 0.55, 10.0, 3, hour_of_day=12, now=100.0)
    assert r_elevated.level == "ELEVATED"
    assert r_elevated.action == "ELEVATED_MONITORING"
    assert r_elevated.sampling_interval_seconds == 2
    assert r_elevated.duration_seconds == 0

    # Two high observations (still < 3 required) remain gated to ELEVATED_MONITORING
    r1 = engine.evaluate("s_two", 0.90, 10.0, 3, hour_of_day=12, now=100.0)
    r2 = engine.evaluate("s_two", 0.90, 10.0, 3, hour_of_day=12, now=103.0)
    assert r1.action == "ELEVATED_MONITORING"
    assert r2.level == "HIGH"
    assert r2.action == "ELEVATED_MONITORING"


def test_rolling_window_eviction_drops_stale_observations():
    engine = RrsEngine(window_seconds=15.0)
    engine.evaluate("s_evict", 0.90, 10.0, 3, hour_of_day=12, now=100.0)
    engine.evaluate("s_evict", 0.90, 10.0, 3, hour_of_day=12, now=103.0)

    # Advance past 15s window from both previous observations -> previous two evicted
    r_fresh = engine.evaluate("s_evict", 0.90, 10.0, 3, hour_of_day=12, now=120.0)
    assert r_fresh.action == "ELEVATED_MONITORING"
    assert len(engine._history["s_evict"]) == 1


def test_night_owl_hour_boundaries_and_context_disabled():
    engine = RrsEngine(context_enabled=True)
    assert engine.evaluate("h22", 0.50, 10.0, 0, hour_of_day=22).ct == 1.0
    assert engine.evaluate("h23", 0.50, 10.0, 0, hour_of_day=23).ct == 1.5
    assert engine.evaluate("h00", 0.50, 10.0, 0, hour_of_day=0).ct == 1.5
    assert engine.evaluate("h03", 0.50, 10.0, 0, hour_of_day=3).ct == 1.5
    assert engine.evaluate("h04", 0.50, 10.0, 0, hour_of_day=4).ct == 1.0

    disabled = RrsEngine(context_enabled=False)
    assert disabled.evaluate("h23_off", 0.50, 10.0, 0, hour_of_day=23).ct == 1.0


def test_duration_escalation_step_exposure_bounds_and_session_isolation():
    engine = RrsEngine()
    # Exposure bounds: 0s -> dn=0.0, 15s -> clamped dn=1.0
    assert engine.evaluate("exp0", 0.90, 0.0, 0, hour_of_day=12).dn == 0.0
    assert engine.evaluate("exp15", 0.90, 15.0, 0, hour_of_day=12).dn == 1.0

    # Session isolation + 4 soft interventions -> 60 + (4 - 3) * 30 = 90s
    engine.evaluate("iso_a", 0.90, 10.0, 4, hour_of_day=12, now=10.0)
    engine.evaluate("iso_a", 0.90, 10.0, 4, hour_of_day=12, now=12.0)
    r_iso_b = engine.evaluate("iso_b", 0.90, 10.0, 4, hour_of_day=12, now=13.0)
    assert r_iso_b.action == "ELEVATED_MONITORING"

    r_iso_a = engine.evaluate("iso_a", 0.90, 10.0, 4, hour_of_day=12, now=14.0)
    assert r_iso_a.action == "HARD_INTERVENTION"
    assert r_iso_a.duration_seconds == 90


def test_rrs_rejects_invalid_inputs_and_handles_zero_timestamp():
    import math
    engine = RrsEngine()
    with pytest.raises(ValueError, match="hour_of_day"):
        engine.evaluate("s", 0.5, 10.0, 0, hour_of_day=24, now=10.0)
    with pytest.raises(ValueError, match="hour_of_day"):
        engine.evaluate("s", 0.5, 10.0, 0, hour_of_day=-1, now=10.0)
    with pytest.raises(ValueError, match="exposure_seconds"):
        engine.evaluate("s", 0.5, -1.0, 0, hour_of_day=12, now=10.0)
    with pytest.raises(ValueError, match="exposure_seconds"):
        engine.evaluate("s", 0.5, math.nan, 0, hour_of_day=12, now=10.0)
    with pytest.raises(ValueError, match="current_confidence"):
        engine.evaluate("s", math.inf, 10.0, 0, hour_of_day=12, now=10.0)
    with pytest.raises(ValueError, match="soft_intervention_count"):
        engine.evaluate("s", 0.5, 10.0, -1, hour_of_day=12, now=10.0)
    with pytest.raises(ValueError, match="session_id"):
        engine.evaluate("   ", 0.5, 10.0, 0, hour_of_day=12, now=10.0)

    # Timestamp now=0.0 is preserved rather than falling back to time.time()
    engine.evaluate("zero_ts", 0.90, 10.0, 0, hour_of_day=12, now=0.0)
    assert engine._history["zero_ts"][0].timestamp == 0.0
