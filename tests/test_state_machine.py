from app.analytics.state_machine import MachineStateMachine
from app.models import Tick
from conftest import make_cfg


def run(sm, seq, t0=0.0, **kw):
    """seq: list of dicts of Tick fields, one per second. Returns list of readings."""
    out = []
    for i, f in enumerate(seq):
        out.append(sm.update(Tick(t=t0 + i, **{**kw, **f})))
    return out


def new_sm(**over):
    cfg = make_cfg(analytics=over) if over else make_cfg()
    return MachineStateMachine(dict(cfg.analytics), 0.0)


def normal(n, r=1.0):
    return [dict(rms_ratio=r, impact_rate=2.0, persist=0.0, crest=3.0, current_a=7.0) for _ in range(n)]


def test_starts_in_cal_then_normal():
    sm = new_sm()
    rd = run(sm, normal(12))
    assert rd[0].state == "S0" and rd[3].state == "S0"
    assert rd[-1].state == "S3" and rd[-1].level == "L0"


def test_severe_needs_three_ticks_like_firmware_rule():
    sm = new_sm()
    run(sm, normal(10))
    seq = [dict(rms_ratio=6.0, impact_rate=40, persist=0.95, crest=7.0, current_a=7.0)] * 8
    rd = run(sm, seq, t0=10)
    states = [r.state for r in rd]
    assert "S5" in states
    first = states.index("S5")
    assert first <= 5                       # escalates within ~5 s (target <= 5 s)
    assert rd[-1].level == "L3"             # persisted >= l3_after_s


def test_single_spike_is_other_anomaly_not_severe():
    sm = new_sm()
    run(sm, normal(10))
    seq = normal(2) + [dict(rms_ratio=7.0, impact_rate=2, persist=0.05, crest=10.0, current_a=7.0)] + normal(2)
    seq = seq * 3                           # repeated knocks
    rd = run(sm, seq, t0=10)
    states = {r.state for r in rd}
    assert "S5" not in states               # never counted as severe leak
    assert "S6" in states or "S3" in states


def test_minor_leak_is_s4_and_level_l2_after_dwell():
    sm = new_sm()
    run(sm, normal(10))
    seq = [dict(rms_ratio=3.0, impact_rate=10, persist=0.3, crest=5.0, current_a=7.0)] * 8
    rd = run(sm, seq, t0=10)
    assert rd[-1].state == "S4" and rd[-1].level == "L2"


def test_idle_detection_by_current_and_ratio():
    sm = new_sm()
    run(sm, normal(10))
    rd = run(sm, [dict(rms_ratio=0.05, current_a=0.2, active=False)] * 6, t0=10)
    assert rd[-1].state == "S1"


def test_deescalation_is_slow_and_transition_after_restart():
    sm = new_sm()
    run(sm, normal(10))
    run(sm, [dict(rms_ratio=6.0, impact_rate=40, persist=0.9, crest=7.0, current_a=7.0)] * 8, t0=10)
    assert sm.state == "S5"
    rd = run(sm, normal(4), t0=18)          # short clear period: still S5 (hysteresis)
    assert rd[-1].state == "S5"
    rd = run(sm, normal(12), t0=22)
    assert rd[-1].state in ("S3", "S4", "S2")
    assert rd[-1].state != "S5"


def test_fault_is_immediate_and_overrides():
    sm = new_sm()
    run(sm, normal(10))
    rd = sm.update(Tick(t=10, fault=True))
    assert rd.state == "S7" and rd.level == "LF"
    rd = sm.update(Tick(t=11, no_data=True))
    assert rd.state == "S7"


def test_fw_state_cal_forces_s0():
    sm = new_sm()
    rd = run(sm, [dict(rms_ratio=1.0, fw_state="CAL")] * 3)
    assert all(r.state == "S0" for r in rd)
