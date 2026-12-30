"""Advisor: turns live machine state + learned history + weather into on/off advice.

Design rules (see README):
* ADVISORY ONLY — it never switches anything; the operator decides.
* Live measurements drive the headline (a machine at L3 is "stop and inspect" regardless of history).
* Learned history (hour of day, weather bucket, machine temperature) only ADDS risk when a bucket has
  enough samples AND its leak rate is clearly above that machine's own average (lift). With little
  data the advisor says so instead of guessing.
* Every recommendation carries its reasons, the basis (live / learned / context) and a confidence.
"""
from __future__ import annotations

import threading
import time
from typing import Any

from .weather import WeatherClient

ACTION_TEXT = {
    "run": "เดินต่อได้", "inspect_soon": "ตรวจตะแกรงเมื่อหยุดได้", "stop_inspect": "หยุดและตรวจตะแกรง",
    "check_sensor": "ตรวจเซนเซอร์/สาย", "idle": "หยุดอยู่", "calibrating": "กำลังเรียนรู้ baseline", "no_data": "ยังไม่มีข้อมูล",
}
BASE_SCORE = {"L0": 5, "L1": 10, "L2": 50, "L3": 90, "LF": 40}


def bucket_weather(w: dict[str, Any]) -> dict[str, str]:
    """Map a weather reading to coarse buckets used for learning (kept coarse on purpose)."""
    out: dict[str, str] = {}
    h = w.get("humidity")
    if isinstance(h, (int, float)):
        out["humidity"] = "ความชื้น <70%" if h < 70 else "ความชื้น 70–85%" if h < 85 else "ความชื้น ≥85%"
    r = w.get("rain_mm")
    if isinstance(r, (int, float)):
        out["rain"] = "ฝนตก" if r >= 0.1 else "ไม่มีฝน"
    t = w.get("temp_c")
    if isinstance(t, (int, float)):
        out["temp"] = "อากาศ <30°C" if t < 30 else "อากาศ 30–34°C" if t < 34 else "อากาศ ≥34°C"
    return out


class Advisor:
    def __init__(self, cfg, storage, engine, weather: WeatherClient | None = None):
        self.cfg = cfg
        self.ac = dict(cfg.advisor)
        self.storage = storage
        self.engine = engine
        self.weather = weather
        self._learned: dict[str, Any] = {"generated_at": None, "machines": {}}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_weather = 0.0
        self._last_learn = 0.0

    # ------------------------------------------------------------ background
    def start(self) -> None:
        def loop():
            while not self._stop.wait(2.0):
                now = time.time()
                try:
                    if self.weather and self.cfg.weather.enabled and now - self._last_weather >= 60 * float(self.cfg.weather.interval_min):
                        self._last_weather = now
                        d = self.weather.refresh()
                        if d.get("ok") and not d.get("error"):
                            self.storage.add_weather(now, d)
                    if now - self._last_learn >= 60 * float(self.ac["learn_every_min"]):
                        self._last_learn = now
                        self.learn(now)
                except Exception:
                    pass
        self._thread = threading.Thread(target=loop, name="advisor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    # ------------------------------------------------------------ learning
    @staticmethod
    def _stat(leak: int, n: int, baseline: float | None, ac: dict) -> dict[str, Any]:
        rate = leak / n if n else None
        lift = (rate / baseline) if (rate is not None and baseline and baseline > 0) else None
        sig = bool(n >= ac["min_samples"] and leak >= ac["min_leak_samples"] and lift is not None and lift >= ac["lift_min"])
        return {"leak": int(leak), "n": int(n), "rate": rate, "lift": lift, "significant": sig,
                "enough": n >= ac["min_samples"]}

    def learn(self, now: float | None = None) -> dict[str, Any]:
        now = now if now is not None else time.time()
        since = now - float(self.ac["history_days"]) * 86400
        res: dict[str, Any] = {}
        for mid in list(self.engine.machines.keys()):
            hours = self.storage.leak_by_hour(mid, since)
            tot_leak = sum(h["leak"] for h in hours)
            tot_n = sum(h["n"] for h in hours)
            base = (tot_leak / tot_n) if tot_n else None
            hrs = [{"h": h["h"], **self._stat(h["leak"], h["n"], base, self.ac)} for h in hours]
            wb = self.storage.leak_by_weather(mid, since, bucket_weather)
            wx = {dim: [{"bucket": b, **self._stat(v["leak"], v["n"], base, self.ac)} for b, v in sorted(bk.items())]
                  for dim, bk in wb.items()}
            res[mid] = {"baseline_rate": base, "running_samples": tot_n, "leak_samples": tot_leak, "hours": hrs,
                        "weather": wx, "temp_median": self.storage.temp_median(mid, now - 86400)}
        with self._lock:
            self._learned = {"generated_at": now, "history_days": self.ac["history_days"], "min_samples": self.ac["min_samples"],
                             "lift_min": self.ac["lift_min"], "machines": res}
        return self._learned

    def learned(self) -> dict[str, Any]:
        with self._lock:
            return self._learned

    def set_learned(self, learned: dict[str, Any]) -> None:   # tests / demos
        with self._lock:
            self._learned = learned

    # ------------------------------------------------------------ advice
    def assess(self, m: dict[str, Any], now: float, wx: dict[str, Any], learned_m: dict[str, Any] | None) -> dict[str, Any]:
        ac = self.ac
        st = m.get("state") or None
        level = st["level"] if st else None
        state = st["state"] if st else None
        reasons: list[dict[str, Any]] = []
        if st is None:
            action = "no_data"
        elif state == "S7" or level == "LF":
            action = "check_sensor"
        elif state == "S0":
            action = "calibrating"
        elif state == "S1":
            action = "idle"
        elif level == "L3":
            action = "stop_inspect"
        elif level == "L2":
            action = "inspect_soon"
        else:
            action = "run"
        score = float(BASE_SCORE.get(level, 0)) if st else 0.0
        if st:
            reasons.append({"kind": "live", "points": BASE_SCORE.get(level, 0),
                            "text": f"สถานะตอนนี้ {state} ({st.get('state_name', '')}) ระดับ {level}"
                                    + (f" — {st['reason']}" if st.get("reason") else "")})
        hi = (m.get("health") or {}).get("health_index")
        if st and hi is not None and hi < 100:
            pts = round((100 - hi) * 0.3, 1)
            score += pts
            reasons.append({"kind": "live", "points": pts, "text": f"ดัชนีสุขภาพ {hi:.0f}/100 (รั่วใน 24 ชม. ที่ผ่านมา)"})
            if hi < ac["low_health"] and action == "run":
                action = "inspect_soon"
                reasons.append({"kind": "live", "points": 0, "text": f"ดัชนีสุขภาพต่ำกว่า {ac['low_health']} → ตรวจตะแกรงเมื่อหยุดได้"})
        lm = learned_m or {}
        hour = time.localtime(now).tm_hour
        if st and action not in ("check_sensor", "calibrating", "no_data"):
            hrow = next((x for x in lm.get("hours", []) if x["h"] == hour), None)
            if hrow and hrow["significant"]:
                score += 12
                reasons.append({"kind": "learned", "points": 12, "n": hrow["n"],
                                "text": f"ช่วง {hour:02d}:00 ในอดีตรั่วบ่อยกว่าค่าเฉลี่ยของเครื่องนี้ {hrow['lift']:.1f} เท่า (จาก {hrow['n']} ตัวอย่าง)"})
            cur_b = bucket_weather(wx) if wx.get("ok") else {}
            used = 0
            for dim, b in cur_b.items():
                row = next((x for x in lm.get("weather", {}).get(dim, []) if x["bucket"] == b), None)
                if row and row["significant"] and used < 2:
                    used += 1
                    score += 10
                    reasons.append({"kind": "learned", "points": 10, "n": row["n"],
                                    "text": f"สภาพอากาศตอนนี้ ({b}) ในอดีตรั่วบ่อยกว่าเฉลี่ย {row['lift']:.1f} เท่า (จาก {row['n']} ตัวอย่าง)"})
            tmed = lm.get("temp_median")
            tnow = (m.get("feat") or {}).get("temp_c")
            if tmed is not None and tnow is not None and tnow - tmed >= ac["temp_delta_c"]:
                score += 10
                reasons.append({"kind": "learned", "points": 10,
                                "text": f"อุณหภูมิเครื่อง {tnow:.1f}°C สูงกว่าค่ากลาง 24 ชม. ของเครื่องนี้ ({tmed:.1f}°C) อยู่ {tnow - tmed:.1f}°C"})
        return {"id": m["id"], "name": m["name"], "action": action, "action_text": ACTION_TEXT[action],
                "score": round(min(100.0, score), 1), "level": level, "state": state, "health": hi, "reasons": reasons}

    def advise(self, snap: dict[str, Any], now: float | None = None) -> dict[str, Any]:
        now = now if now is not None else time.time()
        ac = self.ac
        wx = self.weather.get() if (self.weather and self.cfg.weather.enabled) else {"ok": False, "error": "ปิดการดึงสภาพอากาศ"}
        learned = self.learned().get("machines", {})
        ms = [self.assess(m, now, wx, learned.get(m["id"])) for m in snap["machines"]]
        by = {a["id"]: a for a in ms}
        steps: list[dict[str, Any]] = []
        add = lambda pr, mid, action, text, basis, conf: steps.append(
            {"priority": pr, "machine": mid, "action": action, "text": text, "basis": basis, "confidence": conf})

        crit = [a for a in ms if a["action"] == "stop_inspect"]
        sensor = [a for a in ms if a["action"] == "check_sensor"]
        soon = [a for a in ms if a["action"] == "inspect_soon"]
        idle = [a for a in ms if a["action"] == "idle"]
        running = [a for a in ms if a["action"] in ("run", "inspect_soon")]
        others = lambda a: [x for x in ms if x["id"] != a["id"]]
        level = "ok"

        for a in sorted(crit, key=lambda x: -x["score"]):
            level = "critical"
            add(1, a["id"], "stop_inspect", f"หยุด {a['name']} และตรวจตะแกรง (ผู้ปฏิบัติงานเป็นผู้ตัดสินใจ)", ["live"], "สูง")
            cands = sorted([x for x in others(a) if x["action"] in ("run", "idle") and x["score"] < ac["backup_max_risk"]], key=lambda x: x["score"])
            if cands:
                c = cands[0]
                if c["action"] == "run":
                    add(2, c["id"], "run", f"ให้ {c['name']} เดินรับงานต่อ (ความเสี่ยง {c['score']:.0f}/100 สุขภาพ {c['health']:.0f})", ["live"], "สูง")
                else:
                    add(2, c["id"], "start", f"เปิด {c['name']} เป็นเครื่องสำรอง (ความเสี่ยง {c['score']:.0f}/100 สุขภาพ {c['health']:.0f})", ["live"], "สูง")
            else:
                add(2, None, "none", "ยังไม่มีเครื่องสำรองที่เสี่ยงต่ำพอ — ตัดสินใจตามความเร่งด่วนของงาน", ["live"], "สูง")
        for a in sensor:
            level = "critical" if level != "critical" else level
            add(2, a["id"], "check_sensor", f"ตรวจสายและการยึดเซนเซอร์ของ {a['name']} — ระบบงดประเมินการรั่วระหว่างนี้", ["live"], "สูง")
        if not crit:
            for a in soon:
                level = "warn" if level == "ok" else level
                add(3, a["id"], "inspect_soon", f"ตรวจตะแกรง {a['name']} ในโอกาสแรกที่หยุดเครื่องได้", ["live"] + (["learned"] if any(r["kind"] == "learned" for r in a["reasons"]) else []), "กลาง")
            run_sorted = sorted([a for a in ms if a["action"] in ("run", "inspect_soon")], key=lambda x: x["score"])
            if len(run_sorted) >= 2 and run_sorted[-1]["score"] - run_sorted[0]["score"] >= ac["switch_margin"]:
                lo, hi = run_sorted[0], run_sorted[-1]
                level = "warn" if level == "ok" else level
                add(3, lo["id"], "prefer", f"พิจารณาให้ {lo['name']} เดินเป็นหลัก และลดภาระ {hi['name']} (ความเสี่ยง {lo['score']:.0f} เทียบ {hi['score']:.0f})",
                    ["live", "learned"] if any(r["kind"] == "learned" for r in hi["reasons"]) else ["live"], "กลาง")
            for a in idle:
                if any(r["score"] >= 50 for r in others(a) if r["action"] in ("run", "inspect_soon")) and a["score"] < ac["backup_max_risk"]:
                    level = "warn" if level == "ok" else level
                    add(3, a["id"], "start", f"เตรียมเปิด {a['name']} เป็นเครื่องสำรอง เพราะอีกเครื่องเริ่มเสี่ยงสูง", ["live"], "กลาง")
        # weather / time context (never changes the headline on its own)
        ctx: list[str] = []
        if wx.get("ok"):
            if (wx.get("rain_mm") or 0) >= 0.1:
                ctx.append("ตอนนี้ฝนตก")
            if (wx.get("humidity") or 0) >= ac["humidity_high"]:
                ctx.append(f"ความชื้นสูง {wx['humidity']:.0f}%")
        learned_ready = any(any(h["enough"] for h in v.get("hours", [])) for v in learned.values())
        if not steps:
            steps.append({"priority": 9, "machine": None, "action": "none", "text": "เดินต่อได้ทุกเครื่อง — ไม่มีสิ่งที่ต้องทำตอนนี้" if running else
                          "ยังไม่มีเครื่องที่กำลังเดิน", "basis": ["live"], "confidence": "สูง" if running else "—"})
        steps.sort(key=lambda s: s["priority"])
        headline = {"critical": "ต้องดำเนินการทันที", "warn": "ควรเตรียมการ", "ok": "ปกติ"}[level]
        lt = time.localtime(now)
        return {
            "ts": now, "level": level, "headline": headline, "steps": steps, "machines": ms, "context": ctx,
            "time": {"text": time.strftime("%H:%M", lt), "hour": lt.tm_hour, "shift": "กะกลางวัน" if 6 <= lt.tm_hour < 18 else "กะกลางคืน"},
            "weather": wx, "learned_ready": learned_ready,
            "learned_note": None if learned_ready else "ข้อมูลประวัติยังไม่พอ — คำแนะนำตอนนี้อิงการวัดสดและกฎ ไม่ได้ใช้รูปแบบจากอดีต",
            "disclaimer": "คำแนะนำเท่านั้น ระบบไม่ได้สั่งเปิด/ปิดเครื่อง ผู้ปฏิบัติงานเป็นผู้ตัดสินใจ",
        }
