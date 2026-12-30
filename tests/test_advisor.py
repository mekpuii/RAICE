import json
import time

from app.advisor import Advisor, WeatherClient, describe_code
from app.advisor.advisor import bucket_weather
from app.advisor.weather import parse_response
from app.engine import Engine
from app.storage import Storage
from tests.conftest import make_cfg


def mk(**over):
    cfg = make_cfg(**over)
    st = Storage(":memory:")
    eng = Engine(cfg, st)
    return cfg, st, eng, Advisor(cfg, st, eng, WeatherClient(cfg.weather))


def machine(mid, name, state, level, health=100.0, temp=None, reason=""):
    return {"id": mid, "name": name, "state": {"state": state, "level": level, "state_name": state, "reason": reason, "dwell_s": 5},
            "health": {"health_index": health}, "feat": {"temp_c": temp}}


def snap(*ms):
    return {"machines": list(ms)}


def test_parse_open_meteo_unixtime():
    body = {"current": {"time": 1700000000, "temperature_2m": 31.2, "relative_humidity_2m": 72, "precipitation": 0.0,
                        "weather_code": 3, "wind_speed_10m": 8.5, "apparent_temperature": 36.0},
            "hourly": {"time": [1700000000, 1700003600], "temperature_2m": [31, 30], "relative_humidity_2m": [72, 75],
                       "precipitation_probability": [10, 70], "precipitation": [0, 0.4]}}
    d = parse_response(body, now=1.0)
    assert d["ok"] and d["temp_c"] == 31.2 and d["text"] == describe_code(3)
    assert len(d["hourly"]) == 2 and d["hourly"][1]["rain_prob"] == 70


def test_weather_failure_keeps_last_good(monkeypatch):
    cfg, *_ = mk()
    w = WeatherClient(cfg.weather)
    assert w.get()["ok"] is False
    w.set_data({"ok": True, "fetched": time.time(), "temp_c": 30})
    monkeypatch.setattr(w, "fetch", lambda: (_ for _ in ()).throw(OSError("offline")))
    d = w.refresh()
    assert d["ok"] and d["temp_c"] == 30 and "offline" in d["error"] and d["stale"] is True


def test_buckets():
    b = bucket_weather({"humidity": 90, "rain_mm": 0.5, "temp_c": 35})
    assert b == {"humidity": "ความชื้น ≥85%", "rain": "ฝนตก", "temp": "อากาศ ≥34°C"}


def test_critical_machine_recommends_stop_and_backup():
    _, _, _, adv = mk()
    out = adv.advise(snap(machine("a", "A", "S5", "L3", 70, reason="ratio ≥ 4"), machine("b", "B", "S3", "L0", 95)))
    assert out["level"] == "critical"
    texts = [s["text"] for s in out["steps"]]
    assert "หยุด A" in texts[0] and any("B" in t and "เดินรับงาน" in t for t in texts)
    assert out["steps"][0]["basis"] == ["live"] and out["learned_ready"] is False


def test_idle_backup_is_suggested_to_start():
    _, _, _, adv = mk()
    out = adv.advise(snap(machine("a", "A", "S5", "L3", 70), machine("b", "B", "S1", "L1", 95)))
    assert any(s["action"] == "start" and s["machine"] == "b" for s in out["steps"])


def test_no_backup_when_other_is_risky():
    _, _, _, adv = mk()
    out = adv.advise(snap(machine("a", "A", "S5", "L3", 70), machine("b", "B", "S4", "L2", 60)))
    assert any(s["action"] == "none" for s in out["steps"])


def test_all_ok():
    _, _, _, adv = mk()
    out = adv.advise(snap(machine("a", "A", "S3", "L0"), machine("b", "B", "S3", "L0")))
    assert out["level"] == "ok" and "เดินต่อได้ทุกเครื่อง" in out["steps"][0]["text"]


def test_learned_only_counts_when_significant():
    cfg, st, eng, adv = mk()
    hour = time.localtime(1_700_000_000).tm_hour
    def L(sig):
        hrs = [{"h": h, "leak": 0, "n": 0, "rate": None, "lift": None, "significant": False, "enough": False} for h in range(24)]
        hrs[hour] = {"h": hour, "leak": 50, "n": 500, "rate": .1, "lift": 3.0, "significant": sig, "enough": True}
        return {"machines": {"a": {"hours": hrs, "weather": {}, "temp_median": None}}}
    base = adv.advise(snap(machine("a", "A", "S3", "L0")), now=1_700_000_000)["machines"][0]["score"]
    adv.set_learned(L(False))
    assert adv.advise(snap(machine("a", "A", "S3", "L0")), now=1_700_000_000)["machines"][0]["score"] == base
    adv.set_learned(L(True))
    out = adv.advise(snap(machine("a", "A", "S3", "L0")), now=1_700_000_000)
    assert out["machines"][0]["score"] == base + 12
    assert any(r["kind"] == "learned" and "3.0 เท่า" in r["text"] for r in out["machines"][0]["reasons"])


def test_temperature_flag_uses_machines_own_median():
    _, _, _, adv = mk()
    adv.set_learned({"machines": {"a": {"hours": [], "weather": {}, "temp_median": 40.0}}})
    hot = adv.advise(snap(machine("a", "A", "S3", "L0", temp=49.5)))["machines"][0]
    cool = adv.advise(snap(machine("a", "A", "S3", "L0", temp=44.0)))["machines"][0]
    assert any("อุณหภูมิ" in r["text"] for r in hot["reasons"]) and not any("อุณหภูมิ" in r["text"] for r in cool["reasons"])


def test_learn_from_database_end_to_end():
    cfg, st, eng, adv = mk(advisor={"min_samples": 50, "min_leak_samples": 5}, weather={"enabled": True})
    now = time.time()
    # machine vta12-1a: 200 normal samples in the "dry" interval, 200 samples with 50% leak in the "rain" interval
    st.add_weather(now - 4000, {"humidity": 60, "rain_mm": 0.0, "temp_c": 30})
    st.add_weather(now - 2000, {"humidity": 95, "rain_mm": 1.0, "temp_c": 27})
    for i in range(200):
        st.add_sample(now - 3900 + i, "vta12-1a", {"rms_ratio": 1.0, "temp_c": 40.0}, "S3")
    for i in range(200):
        st.add_sample(now - 1900 + i, "vta12-1a", {"rms_ratio": 3.0}, "S4" if i % 2 == 0 else "S3")
    out = adv.learn(now)
    m = out["machines"]["vta12-1a"]
    assert m["running_samples"] == 400 and m["leak_samples"] == 100
    rain = {r["bucket"]: r for r in m["weather"]["rain"]}
    assert rain["ฝนตก"]["leak"] == 100 and rain["ฝนตก"]["significant"] is True
    assert rain["ไม่มีฝน"]["leak"] == 0 and rain["ไม่มีฝน"]["significant"] is False
    assert m["temp_median"] == 40.0
    # and the advisor now explains rain as a learned factor when it is raining
    adv.weather.set_data({"ok": True, "fetched": time.time(), "temp_c": 27, "humidity": 95, "rain_mm": 1.0, "hourly": []})
    res = adv.advise(snap(machine("vta12-1a", "A", "S3", "L0")))
    assert any(r["kind"] == "learned" and "ฝนตก" in r["text"] for r in res["machines"][0]["reasons"])
