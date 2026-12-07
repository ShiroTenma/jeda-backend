import math

from app.config import FdsConfig
from app.services import fds
from app.services.rrs import RrsEngine


def test_fds_unrounded_cutoff_and_real_duration_ladder():
    cfg = FdsConfig.from_env()
    assert fds.decide(math.nextafter(cfg.normal_threshold, -math.inf), 0, cfg).action == "NONE"
    assert fds.decide(cfg.normal_threshold, 0, cfg).cooldown_seconds == cfg.soft_1_seconds
    assert fds.decide(cfg.high_threshold, 2, cfg).level == "HIGH"
    assert fds.decide(cfg.high_threshold, 2, cfg).cooldown_seconds == cfg.soft_3_seconds


def test_rrs_unrounded_cutoff_count_and_cap():
    engine = RrsEngine()
    assert engine.decide(math.nextafter(engine.high_threshold, -math.inf), 3, 0)[1] == "ELEVATED_MONITORING"
    assert engine.decide(engine.high_threshold, 2, 0)[1] == "ELEVATED_MONITORING"
    assert engine.decide(engine.high_threshold, 3, 0)[1:3] == ("HARD_INTERVENTION", 60)
    assert engine.decide(math.nextafter(engine.high_threshold, math.inf), 3, 30)[2] == 180


def test_real_rrs_sequence_uses_isolated_rolling_window():
    engine = RrsEngine()
    assert [engine.evaluate("a", .9, 10, 0, now=100+i*2).action for i in range(3)] == [
        "ELEVATED_MONITORING", "ELEVATED_MONITORING", "HARD_INTERVENTION"]
    assert engine.evaluate("b", .9, 10, 0, now=105).action == "ELEVATED_MONITORING"
    assert engine.evaluate("a", .9, 10, 0, now=120).action == "ELEVATED_MONITORING"
