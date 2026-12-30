"""Simulator source: generates realistic feature streams so the dashboard can be
developed, demonstrated and tested without any hardware.

It is NOT evidence about the real mill: the numbers are made-up shapes that mimic
the proposal (steady air hiss for normal, sharp bursts for rice, isolated knocks...).
"""
from __future__ import annotations

import random
import threading
import time
from typing import Any

from .base import SourceBase

SCENARIOS = ["normal", "minor", "severe", "knock", "idle", "transition", "fault"]
SCENARIO_NAMES = {
    "normal": "เดินปกติ",
    "minor": "ข้าวหลุดน้อย",
    "severe": "ข้าวหลุดมาก",
    "knock": "เคาะท่อ/เสียงแปลก",
    "idle": "เครื่องหยุด",
    "transition": "เริ่ม/เปลี่ยนอัตราป้อน",
    "fault": "เซนเซอร์เสีย",
}
# (min_s, max_s, weight) used when auto-scheduling the next phase
_AUTO = {
    "normal": (40, 90, 6),
    "minor": (15, 30, 2),
    "severe": (15, 25, 2),
    "knock": (4, 8, 1),
    "idle": (10, 20, 1),
    "transition": (6, 10, 0),   # only inserted automatically after idle
    "fault": (8, 12, 0.3),
}


class _Machine:
    def __init__(self, mid: str, rng: random.Random, start_cal_s: float):
        self.id = mid
        self.rng = rng
        self.scenario = "normal"
        self.until = 0.0
        self.cal_until = time.time() + start_cal_s
        self.ramp = 0.0
        self.manual = False
        self.prev = "normal"


class SimulatorSource(SourceBase):
    kind = "sim"
    label = "Simulator"

    def __init__(self, name, cfg, engine, machine_ids, enabled=True):
        super().__init__(name, cfg, engine, enabled)
        seed = int(cfg.get("seed", 0)) or None
        self.rng = random.Random(seed)
        self.machine_ids = list(machine_ids)
        self.machines: dict[str, _Machine] = {}
        self._lock2 = threading.Lock()
        self.auto_events = bool(cfg.get("auto_events", True))

    def describe(self) -> dict[str, Any]:
        return {"machines": len(self.machine_ids), "auto_events": self.auto_events,
                "scenarios": SCENARIOS}

    # ---- control ---------------------------------------------------
    def inject(self, machine: str, scenario: str, seconds: float = 20.0) -> bool:
        if scenario not in SCENARIOS:
            return False
        with self._lock2:
            m = self.machines.get(machine)
            if not m:
                return False
            m.scenario = scenario
            m.until = time.time() + max(2.0, float(seconds))
            m.manual = True
            m.ramp = 0.0
        return True

    def _next_phase(self, m: _Machine) -> None:
        if m.prev == "idle" and m.scenario == "idle":
            m.scenario, dur = "transition", self.rng.uniform(*_AUTO["transition"][:2])
        else:
            if not self.auto_events:
                m.scenario = "normal"
            else:
                names = [k for k, v in _AUTO.items() if v[2] > 0]
                weights = [_AUTO[k][2] for k in names]
                if m.scenario != "normal":      # always return to normal between events
                    m.scenario = "normal"
                else:
                    m.scenario = self.rng.choices(names, weights=weights)[0]
            lo, hi, _ = _AUTO[m.scenario]
            dur = self.rng.uniform(lo, hi)
        m.prev = m.scenario
        m.until = time.time() + dur
        m.ramp = 0.0
        m.manual = False

    # ---- signal generation ------------------------------------------
    def _sample(self, m: _Machine) -> dict[str, Any]:
        r = m.rng
        sc = m.scenario
        m.ramp += 1.0
        base_band = [0.50, 0.30, 0.15, 0.05]
        f: dict[str, Any] = {"active": True, "fault": False}

        def band(shift: float) -> list[float]:
            b = [max(0.01, x + r.gauss(0, 0.015)) for x in base_band]
            b[0] -= shift
            b[2] += shift * 0.5
            b[3] += shift * 0.5
            s = sum(b)
            return [round(x / s, 3) for x in b]

        if sc == "normal":
            f.update(rms_ratio=r.gauss(1.0, 0.08), impact_rate=max(0.0, r.gauss(2.0, 0.8)),
                     persist=max(0.0, r.gauss(0.02, 0.02)), crest=r.gauss(3.2, 0.3), kurt=r.gauss(3.0, 0.4),
                     current_a=r.gauss(7.0, 0.2), centroid=r.gauss(900, 40), ch_ratio=r.gauss(1.0, 0.05),
                     band=band(0.0))
        elif sc == "minor":
            hit = r.random() < 0.45
            f.update(rms_ratio=r.uniform(2.6, 3.6) if hit else r.gauss(1.3, 0.1),
                     impact_rate=r.uniform(8, 15) if hit else r.uniform(3, 6),
                     persist=r.uniform(0.2, 0.5), crest=r.gauss(5.5, 0.6), kurt=r.gauss(6.0, 0.8),
                     current_a=r.gauss(7.0, 0.25), centroid=r.gauss(1300, 80), ch_ratio=r.gauss(1.2, 0.07),
                     band=band(0.08))
        elif sc == "severe":
            f.update(rms_ratio=r.uniform(4.5, 8.0), impact_rate=r.uniform(35, 60),
                     persist=r.uniform(0.85, 1.0), crest=r.gauss(7.0, 0.7), kurt=r.gauss(10.0, 1.2),
                     current_a=r.gauss(7.1, 0.25), centroid=r.gauss(1900, 100), ch_ratio=r.gauss(1.5, 0.08),
                     band=band(0.2))
        elif sc == "knock":
            hit = r.random() < 0.35
            f.update(rms_ratio=r.uniform(5.0, 9.0) if hit else r.gauss(1.05, 0.08),
                     impact_rate=r.uniform(1, 4), persist=r.uniform(0.02, 0.12) if hit else 0.02,
                     crest=r.uniform(9.0, 12.0) if hit else r.gauss(3.3, 0.3), kurt=r.gauss(18.0, 3.0) if hit else 3.0,
                     current_a=r.gauss(7.0, 0.2), centroid=r.gauss(600, 60), ch_ratio=r.gauss(2.1, 0.2),
                     band=band(-0.1))
        elif sc == "idle":
            f.update(rms_ratio=abs(r.gauss(0.08, 0.02)), impact_rate=0.0, persist=0.0, crest=r.gauss(2.8, 0.2),
                     kurt=3.0, current_a=abs(r.gauss(0.2, 0.05)), centroid=r.gauss(300, 30), ch_ratio=1.0,
                     band=[0.7, 0.2, 0.07, 0.03], active=False)
        elif sc == "transition":
            k = min(1.0, m.ramp / 8.0)
            f.update(rms_ratio=0.2 + k * 0.8 + r.gauss(0, 0.2), impact_rate=max(0.0, r.gauss(3, 1.5)),
                     persist=0.0, crest=r.gauss(4.0, 0.5), kurt=r.gauss(4.0, 0.6),
                     current_a=0.5 + k * 6.5 + r.gauss(0, 0.3), centroid=r.gauss(800, 100),
                     ch_ratio=r.gauss(1.0, 0.1), band=band(0.0))
        elif sc == "fault":
            if r.random() < 0.5:
                f.update(rms_ratio=0.0, rms=0.0, impact_rate=0.0, persist=0.0, fault=True, current_a=r.gauss(7.0, 0.2))
            else:
                return {}                     # node goes silent -> stale detection
        f["rms"] = round(float(f.get("rms_ratio", 0)) * 120.0, 2) if "rms" not in f else f["rms"]
        for k, v in list(f.items()):
            if isinstance(v, float):
                f[k] = round(v, 3)
        f["rms_ratio"] = max(0.0, f.get("rms_ratio", 0.0))
        # simulated bearing/pipe temperature: slow drift, a little warmer while leaking
        base = 38.0 + (hash(m.id) % 7) + (3.0 if sc in ("minor", "severe") else 0.0)
        m.temp = getattr(m, "temp", base) + (base - getattr(m, "temp", base)) * 0.03 + r.gauss(0, 0.15)
        f["temp_c"] = round(m.temp, 1)
        return f

    # ---- thread ----------------------------------------------------
    def run(self) -> None:
        cal = float(self.cfg.get("cal_seconds", 8))
        with self._lock2:
            self.machines = {
                mid: _Machine(mid, random.Random(self.rng.random()), cal + 2.0 * i)
                for i, mid in enumerate(self.machine_ids)
            }
            now = time.time()
            for i, m in enumerate(self.machines.values()):
                m.until = now + self.rng.uniform(20, 70) + 6 * i
        self._set("connected", f"จำลอง {len(self.machines)} เครื่อง")
        while not self._stop.wait(1.0):
            now = time.time()
            with self._lock2:
                items = list(self.machines.values())
            for m in items:
                if now >= m.until:
                    with self._lock2:
                        self._next_phase(m)
                if now < m.cal_until:      # initial baseline learning: steady, nothing to flag
                    sample = {"rms_ratio": 1.0 + m.rng.gauss(0, 0.03), "fw_state": "CAL",
                              "current_a": m.rng.gauss(7.0, 0.1), "active": True, "temp_c": round(38.0 + m.rng.gauss(0, 0.2), 1)}
                else:
                    sample = self._sample(m)
                if not sample:
                    continue
                self.mark_msg()
                self.engine.record_raw(self.name, f"sim/{m.id}/feat", str(sample))
                self.engine.ingest(m.id, sample, self.name)
        self._set("idle", "หยุดแล้ว")

    def send_command(self, machine: str, cmd: str, **kw: Any) -> bool:
        return cmd == "ack"       # accepted; nothing to do for the simulator
