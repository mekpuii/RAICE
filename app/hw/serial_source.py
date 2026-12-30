"""USB-serial source: read lines from an ESP32 / USB-UART bridge (bench testing).

Each line is a JSON object (preferred) or CSV. See ``parsing.parse_serial_line``.
"""
from __future__ import annotations

import time
from typing import Any

from .base import SourceBase
from .parsing import parse_serial_line

# USB vendor ids commonly used by ESP32 dev boards / USB-UART bridges
_KNOWN_VIDS = {
    0x10C4: "Silicon Labs CP210x",
    0x1A86: "WCH CH340/CH9102",
    0x0403: "FTDI",
    0x303A: "Espressif USB",
    0x067B: "Prolific",
}


def list_ports() -> list[dict[str, Any]]:
    """Return available serial ports with hints about which look like an ESP32."""
    try:
        from serial.tools import list_ports as lp
    except ImportError:
        return []
    out = []
    for p in lp.comports():
        out.append({
            "device": p.device,
            "description": p.description,
            "vid": p.vid,
            "pid": p.pid,
            "hint": _KNOWN_VIDS.get(p.vid or -1, ""),
            "likely_esp32": (p.vid in _KNOWN_VIDS) if p.vid else False,
        })
    return sorted(out, key=lambda d: (not d["likely_esp32"], d["device"]))


def pick_port(configured: str) -> str | None:
    if configured and configured.lower() != "auto":
        return configured
    ports = list_ports()
    likely = [p for p in ports if p["likely_esp32"]]
    chosen = likely or ports
    return chosen[0]["device"] if chosen else None


class SerialSource(SourceBase):
    kind = "serial"
    label = "USB Serial (ESP32)"

    def __init__(self, name, cfg, engine, enabled=True, field_map=None):
        super().__init__(name, cfg, engine, enabled)
        self.field_map = field_map or {}
        self.ser = None

    def describe(self) -> dict[str, Any]:
        return {"port": self.cfg.get("port"), "baud": self.cfg.get("baud"),
                "default_machine": self.cfg.get("machine")}

    def run(self) -> None:
        try:
            import serial  # pyserial
        except ImportError:
            self._error("ไม่ได้ติดตั้ง pyserial (pip install pyserial)")
            return
        backoff = 1.0
        while not self._stop.is_set():
            port = pick_port(self.cfg.get("port", "auto"))
            if not port:
                self._error("ไม่พบพอร์ต serial (เสียบสาย USB หรือยัง?)")
                self._stop.wait(3.0)
                continue
            try:
                self._set("connecting", f"กำลังเปิด {port} @ {self.cfg.get('baud')}…")
                self.ser = serial.Serial(port, int(self.cfg.get("baud", 115200)), timeout=1.0)
                self._set("connected", f"เปิด {port} แล้ว")
                backoff = 1.0
                buf = b""
                while not self._stop.is_set():
                    chunk = self.ser.read(256)
                    if not chunk:
                        continue
                    buf += chunk
                    while b"\n" in buf:
                        raw, buf = buf.split(b"\n", 1)
                        line = raw.decode("utf-8", errors="replace")
                        self.engine.record_raw(self.name, port, line)
                        self.mark_msg()
                        res = parse_serial_line(line, self.cfg.get("machine", ""), self.field_map)
                        if res:
                            self.engine.ingest(res["machine"], res["fields"], self.name)
                    if len(buf) > 8192:      # runaway line without newline
                        buf = b""
            except Exception as e:
                self._error(f"{port}: {e}")
                self._close()
                self._stop.wait(backoff)
                backoff = min(backoff * 2, 10.0)
        self._close()

    def _close(self) -> None:
        s, self.ser = self.ser, None
        if s is not None:
            try:
                s.close()
            except Exception:
                pass

    def on_stop(self) -> None:
        self._close()

    def send_command(self, machine: str, cmd: str, **kw: Any) -> bool:
        s = self.ser
        if s is None or not getattr(s, "is_open", False):
            return False
        try:
            s.write((cmd.upper() + "\n").encode())
            return True
        except Exception:
            return False
