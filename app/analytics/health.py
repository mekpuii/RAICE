"""Run-hours, screen age and a simple, explainable Health Index (proposal section 6.4).

Health Index (0-100):
    100 - min(60, 0.5 * minor_minutes_24h + 2.0 * severe_minutes_24h)
        - min(30, 5 * leak_events_24h)
It is deliberately simple so the mill owner can read it. It is NOT a remaining-useful-
life prediction; that needs several screen replacement cycles of data.
"""
from __future__ import annotations

from collections import deque
from typing import Any

from ..models import RUNNING_STATES

DAY = 24 * 3600


class HealthTracker:
    def __init__(self, run_seconds: float = 0.0, screen_reset_ts: float | None = None,
                 screen_run_base: float | None = None):
        self.run_seconds = float(run_seconds)             # lifetime operating seconds
        self.screen_reset_ts = screen_reset_ts
        self.screen_run_base = float(run_seconds if screen_run_base is None else screen_run_base)
        # per-minute buckets: [minute_start, minor_s, severe_s, run_s]
        self.buckets: deque[list[float]] = deque()
        self.events: deque[float] = deque()               # timestamps of leak events
        self._last_t: float | None = None

    # ------------------------------------------------------------------
    def add(self, t: float, state: str) -> None:
        dt = 0.0
        if self._last_t is not None:
            dt = min(max(t - self._last_t, 0.0), 5.0)     # ignore gaps (offline) > 5 s
        self._last_t = t
        if dt <= 0:
            return
        minute = int(t // 60) * 60
        if not self.buckets or self.buckets[-1][0] != minute:
            self.buckets.append([minute, 0.0, 0.0, 0.0])
        b = self.buckets[-1]
        if state in RUNNING_STATES:
            self.run_seconds += dt
            b[3] += dt
        if state == "S4":
            b[1] += dt
        elif state == "S5":
            b[2] += dt
        self._trim(t)

    def leak_event(self, t: float) -> None:
        self.events.append(t)
        self._trim(t)

    def _trim(self, t: float) -> None:
        while self.buckets and t - self.buckets[0][0] > DAY:
            self.buckets.popleft()
        while self.events and t - self.events[0] > DAY:
            self.events.popleft()

    def reset_screen(self, t: float) -> None:
        self.screen_reset_ts = t
        self.screen_run_base = self.run_seconds

    # ------------------------------------------------------------------
    def snapshot(self, t: float) -> dict[str, Any]:
        self._trim(t)
        minor_m = sum(b[1] for b in self.buckets) / 60.0
        severe_m = sum(b[2] for b in self.buckets) / 60.0
        run_24h_h = sum(b[3] for b in self.buckets) / 3600.0
        ev = len(self.events)
        pen_time = min(60.0, 0.5 * minor_m + 2.0 * severe_m)
        pen_ev = min(30.0, 5.0 * ev)
        hi = max(0.0, 100.0 - pen_time - pen_ev)
        return {
            "health_index": round(hi, 1),
            "run_hours_total": round(self.run_seconds / 3600.0, 2),
            "run_hours_24h": round(run_24h_h, 2),
            "screen_age_h": round((self.run_seconds - self.screen_run_base) / 3600.0, 2),
            "screen_reset_ts": self.screen_reset_ts,
            "minor_min_24h": round(minor_m, 1),
            "severe_min_24h": round(severe_m, 1),
            "leak_events_24h": ev,
            "penalty_time": round(pen_time, 1),
            "penalty_events": round(pen_ev, 1),
        }
