"""Real-time weather from Open-Meteo (https://open-meteo.com — free, no API key, non-commercial terms).

Only the standard library is used. A failed request never raises into the dashboard: the last good
reading is kept and the error is reported so the UI can say "weather unavailable".
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

URL = "https://api.open-meteo.com/v1/forecast"
CURRENT = "temperature_2m,relative_humidity_2m,precipitation,weather_code,wind_speed_10m,apparent_temperature"
HOURLY = "temperature_2m,relative_humidity_2m,precipitation_probability,precipitation"

_CODES = {
    0: "ท้องฟ้าแจ่มใส", 1: "ท้องฟ้าโปร่ง", 2: "มีเมฆบางส่วน", 3: "เมฆมาก", 45: "หมอก", 48: "หมอกน้ำค้างแข็ง",
    51: "ฝนปรอยเล็กน้อย", 53: "ฝนปรอย", 55: "ฝนปรอยหนา", 56: "ฝนปรอยเยือกแข็ง", 57: "ฝนปรอยเยือกแข็งหนา",
    61: "ฝนเล็กน้อย", 63: "ฝนปานกลาง", 65: "ฝนหนัก", 66: "ฝนเยือกแข็ง", 67: "ฝนเยือกแข็งหนัก",
    80: "ฝนซู่เล็กน้อย", 81: "ฝนซู่", 82: "ฝนซู่หนักมาก", 95: "พายุฝนฟ้าคะนอง", 96: "พายุฝนฟ้าคะนองมีลูกเห็บ",
    99: "พายุฝนฟ้าคะนองลูกเห็บหนัก",
}


def describe_code(code: int | None) -> str:
    if code is None:
        return "—"
    return _CODES.get(int(code), f"รหัสสภาพอากาศ {code}")


def parse_response(d: dict[str, Any], now: float | None = None) -> dict[str, Any]:
    """Turn an Open-Meteo JSON body (requested with timeformat=unixtime) into our flat structure."""
    cur = d.get("current") or {}
    hr = d.get("hourly") or {}
    times = hr.get("time") or []
    hours = []
    for i, t in enumerate(times):
        def g(k):
            arr = hr.get(k) or []
            return arr[i] if i < len(arr) else None
        hours.append({"t": t, "temp_c": g("temperature_2m"), "humidity": g("relative_humidity_2m"),
                      "rain_prob": g("precipitation_probability"), "rain_mm": g("precipitation")})
    return {
        "ok": True, "error": None, "fetched": now if now is not None else time.time(),
        "t": cur.get("time"), "temp_c": cur.get("temperature_2m"), "feels_c": cur.get("apparent_temperature"),
        "humidity": cur.get("relative_humidity_2m"), "rain_mm": cur.get("precipitation"),
        "wind_kmh": cur.get("wind_speed_10m"), "code": cur.get("weather_code"),
        "text": describe_code(cur.get("weather_code")), "hourly": hours,
    }


class WeatherClient:
    def __init__(self, cfg):
        self.cfg = cfg
        self._lock = threading.Lock()
        self._data: dict[str, Any] | None = None
        self._err: str | None = None
        self._last_try = 0.0

    def url(self) -> str:
        c = self.cfg
        q = {"latitude": c.latitude, "longitude": c.longitude, "current": CURRENT, "hourly": HOURLY,
             "forecast_hours": 6, "timezone": c.get("timezone", "auto"), "timeformat": "unixtime"}
        return URL + "?" + urllib.parse.urlencode(q)

    def fetch(self) -> dict[str, Any]:
        """Blocking network call. Returns the parsed reading or raises."""
        req = urllib.request.Request(self.url(), headers={"User-Agent": "RAICE-dashboard/0.1"})
        with urllib.request.urlopen(req, timeout=float(self.cfg.get("timeout_s", 8))) as r:
            body = json.loads(r.read().decode("utf-8"))
        if "current" not in body:
            raise ValueError(body.get("reason") or "คำตอบจาก Open-Meteo ไม่มีข้อมูลปัจจุบัน")
        return parse_response(body)

    def refresh(self) -> dict[str, Any]:
        """Fetch and cache; on failure keep the previous reading and record the error."""
        self._last_try = time.time()
        try:
            data = self.fetch()
            with self._lock:
                self._data, self._err = data, None
        except Exception as e:  # network down, DNS, timeout, bad JSON ...
            with self._lock:
                self._err = f"{type(e).__name__}: {e}"
        return self.get()

    def get(self) -> dict[str, Any]:
        with self._lock:
            if self._data is None:
                return {"ok": False, "error": self._err or "ยังไม่ได้ดึงข้อมูลสภาพอากาศ", "stale": True}
            d = dict(self._data)
            d["error"] = self._err
            d["stale"] = self._err is not None or time.time() - d["fetched"] > 3 * 60 * float(self.cfg.get("interval_min", 10))
            return d

    def set_data(self, data: dict[str, Any]) -> None:   # used by tests / the simulator fallback
        with self._lock:
            self._data, self._err = data, None
