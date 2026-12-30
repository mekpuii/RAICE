"""Engine: the heart of the dashboard.

sources (MQTT / serial / Modbus / simulator)  --ingest()-->  per-machine runtime
    -> state machine (S0–S7 + levels) -> health/run-hours -> SQLite -> listeners (WebSocket)
"""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any, Callable

from .analytics import HealthTracker, MachineStateMachine
from .models import (ACK_REASONS, FEATURE_KEYS, LEVELS, STATES, TICK_KEYS, Tick)
from .storage import Storage


class MachineRuntime:
    def __init__(self, mid: str, name: str, history_points: int):
        self.id = mid
        self.name = name
        self.sm: MachineStateMachine | None = None
        self.health = HealthTracker()
        self.latest: dict[str, Any] = {}
        self.latest_ts: dict[str, float] = {}
        self.last_feat_t = 0.0
        self.last_tick_t = 0.0
        self.last_store_t = 0.0
        self.reading: dict[str, Any] | None = None
        self.prev_state = "S0"
        self.prev_level = "L1"
        self.points: deque[dict[str, Any]] = deque(maxlen=history_points)
        self.timeline: deque[list[Any]] = deque(maxlen=600)   # [t_start, t_end|None, state]
        self.sources: set[str] = set()
        self.level_since = 0.0
        self.worst_since_ok = "L0"
        self.stale = False


class Engine:
    def __init__(self, cfg, storage: Storage):
        self.cfg = cfg
        self.ac = dict(cfg.analytics)
        self.storage = storage
        self.lock = threading.RLock()
        self.machines: dict[str, MachineRuntime] = {}
        self.sources: dict[str, Any] = {}
        self.listeners: list[Callable[[dict], None]] = []
        self.raw: deque[dict[str, Any]] = deque(maxlen=int(cfg.mqtt.get("sniffer_buffer", 300)))
        self._raw_lock = threading.Lock()
        self._bg: threading.Thread | None = None
        self._stop = threading.Event()
        self._last_save = 0.0
        self._last_purge = 0.0
        self.started_at = time.time()
        saved = storage.load_runtime()
        for m in cfg.machines:
            rt = self._create(m["id"], m.get("name") or m["id"])
            if m["id"] in saved:
                s = saved[m["id"]]
                rt.health = HealthTracker(s["run_seconds"] or 0.0, s["screen_reset_ts"], s["screen_run_base"])

    # ---- machines --------------------------------------------------
    def _create(self, mid: str, name: str) -> MachineRuntime:
        rt = MachineRuntime(mid, name, int(self.ac.get("history_points", 900)))
        self.machines[mid] = rt
        return rt

    def ensure_machine(self, mid: str) -> MachineRuntime | None:
        rt = self.machines.get(mid)
        if rt:
            return rt
        if not self.ac.get("auto_register", True):
            return None
        return self._create(mid, mid)

    # ---- wiring ----------------------------------------------------
    def register_source(self, src) -> None:
        self.sources[src.name] = src

    def add_listener(self, fn: Callable[[dict], None]) -> None:
        self.listeners.append(fn)

    def _emit(self, msg: dict[str, Any]) -> None:
        for fn in list(self.listeners):
            try:
                fn(msg)
            except Exception:
                pass

    def record_raw(self, source: str, topic: str, payload: str) -> None:
        with self._raw_lock:
            self.raw.append({"t": time.time(), "src": source, "topic": topic, "payload": payload[:600]})

    def raw_messages(self, limit: int = 100, contains: str = "") -> list[dict[str, Any]]:
        with self._raw_lock:
            items = list(self.raw)
        if contains:
            items = [x for x in items if contains.lower() in (x["topic"] + x["payload"]).lower()]
        return items[-limit:][::-1]

    # ---- ingest ----------------------------------------------------
    def ingest(self, machine: str, fields: dict[str, Any], source: str, ts: float | None = None) -> None:
        now = ts if ts is not None else time.time()
        with self.lock:
            rt = self.ensure_machine(machine)
            if rt is None:
                return
            rt.sources.add(source)
            for k, v in fields.items():
                rt.latest[k] = v
                rt.latest_ts[k] = now
            if TICK_KEYS & set(fields):
                rt.latest["fault"] = bool(fields.get("fault", False))
                rt.latest["fw_state"] = fields.get("fw_state")
                rt.last_feat_t = now
                if rt.stale:
                    rt.stale = False
                if now - rt.last_tick_t >= 0.9 or rt.last_tick_t == 0.0:
                    self._tick(rt, now, no_data=False)

    def _make_tick(self, rt: MachineRuntime, now: float, no_data: bool) -> Tick:
        L = rt.latest

        def g(k):
            v = L.get(k)
            return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None

        return Tick(t=now, rms_ratio=g("rms_ratio"), impact_rate=g("impact_rate"), persist=g("persist"),
                    crest=g("crest"), current_a=g("current_a"), rms=g("rms"),
                    active=L.get("active") if isinstance(L.get("active"), bool) else None,
                    fault=bool(L.get("fault")), fw_state=L.get("fw_state"), no_data=no_data)

    def _tick(self, rt: MachineRuntime, now: float, no_data: bool) -> None:
        if rt.sm is None:
            rt.sm = MachineStateMachine(self.ac, now)
            rt.level_since = now
        tk = self._make_tick(rt, now, no_data)
        reading = rt.sm.update(tk)
        rt.last_tick_t = now
        rt.stale = no_data
        rd = reading.to_dict()
        rt.reading = rd
        rt.health.add(now, reading.state)

        # state change bookkeeping
        if reading.state != rt.prev_state or not rt.timeline:
            if rt.timeline:
                rt.timeline[-1][1] = now
            rt.timeline.append([now, None, reading.state])
            self.storage.add_state(now, rt.id, reading.state, reading.level, reading.reason)
            if reading.state in ("S4", "S5") and rt.prev_state not in ("S4", "S5"):
                rt.health.leak_event(now)
            rt.prev_state = reading.state

        # level change => events
        if reading.level != rt.prev_level:
            self._on_level_change(rt, now, rt.prev_level, reading)
            rt.prev_level = reading.level

        if not no_data:
            if now - rt.last_store_t >= float(self.cfg.storage.sample_every_s):
                self.storage.add_sample(now, rt.id, rt.latest, reading.state)
                rt.last_store_t = now
            rt.points.append({
                "t": round(now, 2), "r": rt.latest.get("rms_ratio"), "i": rt.latest.get("impact_rate"),
                "c": rt.latest.get("current_a"), "tp": rt.latest.get("temp_c"), "s": reading.state,
            })
        self._emit({"type": "tick", "machine": rt.id, "t": now, "stale": no_data,
                    "feat": self._feat_view(rt), "state": rd, "health": rt.health.snapshot(now)})

    def _on_level_change(self, rt: MachineRuntime, now: float, old: str, rd) -> None:
        new = rd.level
        order = {"L0": 0, "L1": 1, "L2": 2, "L3": 3, "LF": 3}
        if new in ("L2", "L3", "LF") and (order[new] > order.get(old, 0) or old in ("L0", "L1")):
            sc = STATES[rd.state]
            kind = "fault" if new == "LF" else "level"
            msg = f"{rt.name}: {sc['name']} ({sc['code']}) — {LEVELS[new]['advice']}"
            if rd.reason:
                msg += f" · เหตุผล: {rd.reason}"
            eid = self.storage.add_event(now, rt.id, kind, new, rd.state, msg)
            self._emit({"type": "event", "event": self.storage.get_event(eid)})
            rt.worst_since_ok = new
        elif new in ("L0", "L1") and old in ("L2", "L3", "LF"):
            dur = now - rt.level_since
            eid = self.storage.add_event(now, rt.id, "info", new, rd.state,
                                         f"{rt.name}: กลับสู่ปกติ (ผิดปกติรวม {int(dur)} วินาที)")
            self._emit({"type": "event", "event": self.storage.get_event(eid)})
        rt.level_since = now

    def node_event(self, machine: str, etype: str, detail: dict[str, Any], source: str) -> None:
        with self.lock:
            rt = self.ensure_machine(machine)
            if rt is None:
                return
            eid = self.storage.add_event(time.time(), machine, "node", None, None,
                                         f"{rt.name}: firmware ส่งเหตุการณ์ {etype}", source)
        self._emit({"type": "event", "event": self.storage.get_event(eid)})

    # ---- views ------------------------------------------------------
    def _feat_view(self, rt: MachineRuntime) -> dict[str, Any]:
        v = {k: rt.latest.get(k) for k in FEATURE_KEYS}
        v["band"] = rt.latest.get("band")
        v["active"] = rt.latest.get("active")
        return v

    def machine_view(self, rt: MachineRuntime, now: float) -> dict[str, Any]:
        age = (now - rt.last_feat_t) if rt.last_feat_t else None
        return {
            "id": rt.id, "name": rt.name,
            "state": rt.reading, "feat": self._feat_view(rt),
            "health": rt.health.snapshot(now),
            "last_seen_age": age, "stale": rt.stale, "sources": sorted(rt.sources),
            "timeline": [list(x) for x in rt.timeline][-120:],
        }

    def snapshot(self) -> dict[str, Any]:
        now = time.time()
        with self.lock:
            machines = [self.machine_view(rt, now) for rt in self.machines.values()]
        counts = {"L0": 0, "L1": 0, "L2": 0, "L3": 0, "LF": 0, "none": 0}
        for m in machines:
            lv = (m["state"] or {}).get("level")
            counts[lv if lv in counts else "none"] += 1
        unacked = len(self.storage.events(limit=500, unacked_only=True))
        return {
            "now": now,
            "site": {"id": self.cfg.site.id, "name": self.cfg.site.name},
            "machines": machines,
            "sources": [s.status() for s in self.sources.values()],
            "summary": {**counts, "unacked": unacked,
                        "run_hours_24h": round(sum(m["health"]["run_hours_24h"] for m in machines), 2)},
            "sim": any(s.kind == "sim" and s.enabled and s.status()["state"] == "connected"
                       for s in self.sources.values()),
            "states": STATES, "levels": LEVELS, "ack_reasons": ACK_REASONS,
            "thresholds": {k: self.ac[k] for k in ("minor_ratio", "severe_ratio", "severe_ticks",
                                                     "cal_seconds", "deescalate_s", "l2_after_s", "l3_after_s")},
        }

    def history(self, machine: str, seconds: float = 300.0) -> list[dict[str, Any]]:
        cutoff = time.time() - seconds
        with self.lock:
            rt = self.machines.get(machine)
            return [p for p in (rt.points if rt else []) if p["t"] >= cutoff]

    # ---- operator actions ---------------------------------------------
    def ack(self, reason: str, by: str = "operator", note: str = "",
            event_id: int | None = None, machine: str | None = None) -> dict[str, Any]:
        now = time.time()
        ids: list[int] = []
        if event_id is not None:
            ev = self.storage.get_event(event_id)
            if ev and self.storage.ack_event(event_id, reason, by, note, now):
                ids = [event_id]
                machine = ev["machine"]
        elif machine:
            ids = self.storage.ack_open_for_machine(machine, reason, by, note, now)
        sent: list[str] = []
        if machine:
            for s in self.sources.values():
                try:
                    if s.status()["state"] == "connected" and s.send_command(machine, "ack"):
                        sent.append(s.name)
                except Exception:
                    pass
        for i in ids:
            self._emit({"type": "ack", "event": self.storage.get_event(i)})
        return {"acked": ids, "hw_sent": sent}

    def reset_screen(self, machine: str) -> bool:
        with self.lock:
            rt = self.machines.get(machine)
            if not rt:
                return False
            rt.health.reset_screen(time.time())
            self._save_runtime(rt)
        self.storage.add_event(time.time(), machine, "info", None, None, f"{rt.name}: รีเซ็ตอายุตะแกรง (เปลี่ยนตะแกรงใหม่)")
        return True

    # ---- background ------------------------------------------------
    def _save_runtime(self, rt: MachineRuntime) -> None:
        h = rt.health
        self.storage.save_runtime(rt.id, h.run_seconds, h.screen_reset_ts, h.screen_run_base)

    def housekeeping_once(self, now: float | None = None) -> None:
        now = now if now is not None else time.time()
        stale_s = float(self.ac["stale_s"])
        with self.lock:
            for rt in self.machines.values():
                if rt.last_feat_t and now - rt.last_feat_t > stale_s and rt.sm is not None:
                    self._tick(rt, now, no_data=True)
            if now - self._last_save > 30:
                for rt in self.machines.values():
                    self._save_runtime(rt)
                self._last_save = now
        self.storage.flush()
        if now - self._last_purge > 3600:
            self.storage.purge(float(self.cfg.storage.retention_days))
            self._last_purge = now

    def start_background(self) -> None:
        def loop():
            while not self._stop.wait(1.0):
                try:
                    self.housekeeping_once()
                except Exception:
                    pass
        self._bg = threading.Thread(target=loop, name="engine-housekeeping", daemon=True)
        self._bg.start()

    def shutdown(self) -> None:
        self._stop.set()
        for s in self.sources.values():
            try:
                s.stop()
            except Exception:
                pass
        with self.lock:
            for rt in self.machines.values():
                self._save_runtime(rt)
        self.storage.close()
