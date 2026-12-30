import time

from app.engine import Engine
from app.storage import Storage
from conftest import make_cfg


def new_engine():
    cfg = make_cfg()
    eng = Engine(cfg, Storage(":memory:"))
    seen = []
    eng.add_listener(seen.append)
    return eng, seen


def feed(eng, mid, n, t0, **f):
    for i in range(n):
        eng.ingest(mid, dict(f), "test", ts=t0 + i)


NORMAL = dict(rms_ratio=1.0, impact_rate=2.0, persist=0.0, crest=3.0, current_a=7.0)
SEVERE = dict(rms_ratio=6.0, impact_rate=40.0, persist=0.95, crest=7.0, current_a=7.0)


def test_end_to_end_leak_creates_event_then_ack_and_recover():
    eng, seen = new_engine()
    t = time.time() - 60
    feed(eng, "vta12-1a", 10, t, **NORMAL)
    feed(eng, "vta12-1a", 10, t + 10, **SEVERE)
    evs = eng.storage.events(unacked_only=True)
    assert any(e["level"] == "L3" for e in evs), evs
    assert any(m["type"] == "event" for m in seen)
    # health: severe minutes counted, leak event counted
    snap = eng.snapshot()
    m = next(x for x in snap["machines"] if x["id"] == "vta12-1a")
    assert m["state"]["state"] == "S5" and m["health"]["leak_events_24h"] == 1
    assert m["health"]["health_index"] < 100
    res = eng.ack("screen_torn", "tester", "", machine="vta12-1a")
    assert res["acked"]
    assert not eng.storage.events(unacked_only=True)
    labels = eng.storage.export_labels()
    assert "screen_torn" in labels


def test_unknown_machine_autoregisters():
    eng, _ = new_engine()
    eng.ingest("new-node", dict(NORMAL), "test", ts=1.0)
    assert "new-node" in eng.machines


def test_stale_detection_goes_to_fault():
    eng, _ = new_engine()
    t = 2000.0
    feed(eng, "vta12-1b", 10, t, **NORMAL)
    eng.housekeeping_once(now=t + 9 + 10)            # 10 s after last sample, stale_s = 3
    m = eng.machines["vta12-1b"]
    assert m.reading["state"] == "S7" and m.stale


def test_partial_modbus_update_does_not_tick_or_break():
    eng, _ = new_engine()
    eng.ingest("vta12-1a", {"current_a": 7.2}, "modbus", ts=1.0)
    m = eng.machines["vta12-1a"]
    assert m.reading is None and m.latest["current_a"] == 7.2
    eng.ingest("vta12-1a", {"rms_ratio": 1.0}, "mqtt", ts=2.0)
    assert m.reading is not None


def test_runtime_hours_accumulate_and_screen_reset():
    eng, _ = new_engine()
    feed(eng, "vta12-1a", 30, 5000.0, **NORMAL)
    h = eng.machines["vta12-1a"].health
    assert h.run_seconds > 15
    before = h.snapshot(5030.0)["screen_age_h"]
    assert eng.reset_screen("vta12-1a")
    assert h.snapshot(5030.0)["screen_age_h"] <= before


def test_throttle_ticks_to_about_one_per_second():
    eng, seen = new_engine()
    for i in range(20):                                # 20 msgs within 2 s (10 Hz)
        eng.ingest("vta12-1a", dict(NORMAL), "test", ts=100.0 + i * 0.1)
    ticks = [m for m in seen if m["type"] == "tick"]
    assert 2 <= len(ticks) <= 3


def test_runtime_persistence_roundtrip(tmp_path):
    cfg = make_cfg()
    st = Storage(tmp_path / "t.db")
    eng = Engine(cfg, st)
    feed(eng, "vta12-1a", 20, 9000.0, **NORMAL)
    eng.housekeeping_once(now=9020.0 + 40)             # triggers runtime save (>30 s)
    eng2 = Engine(cfg, st)
    assert eng2.machines["vta12-1a"].health.run_seconds > 5
