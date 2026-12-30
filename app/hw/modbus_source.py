"""Modbus/TCP source for Advantech ADAM-6017-D (analog inputs, e.g. motor current via CT).

IMPORTANT: the register map / function code / raw format of the ADAM-6017-D must be
confirmed from its manual. This source is fully config-driven (``[modbus]`` in
config.toml): function (holding|input), start_address, count, raw range and a
per-channel mapping to a machine + field. Nothing here is hard-coded to a guess.
"""
from __future__ import annotations

import time
from typing import Any

from .base import SourceBase


def read_registers(client, function: str, address: int, count: int, unit: int):
    """Version-tolerant register read (pymodbus 3.x renamed ``slave`` -> ``device_id``)."""
    fn = client.read_input_registers if function == "input" else client.read_holding_registers
    for kw in ({"device_id": unit}, {"slave": unit}, {"unit": unit}):
        try:
            return fn(address, count=count, **kw)
        except TypeError:
            continue
    return fn(address, count=count)


def scale(raw: int, raw_min: float, raw_max: float, eng_min: float, eng_max: float) -> float:
    if raw_max == raw_min:
        return eng_min
    frac = (raw - raw_min) / (raw_max - raw_min)
    return eng_min + frac * (eng_max - eng_min)


class ModbusSource(SourceBase):
    kind = "modbus"
    label = "Modbus/TCP (ADAM-6017-D)"

    def __init__(self, name, cfg, engine, enabled=True):
        super().__init__(name, cfg, engine, enabled)
        self.client = None

    def describe(self) -> dict[str, Any]:
        c = self.cfg
        return {"host": f"{c.get('host')}:{c.get('port')}", "unit": c.get("unit_id"),
                "function": c.get("function"), "start": c.get("start_address"),
                "count": c.get("count"), "channels": len(c.get("channels") or [])}

    def run(self) -> None:
        try:
            from pymodbus.client import ModbusTcpClient
        except ImportError:
            self._error("ไม่ได้ติดตั้ง pymodbus (pip install pymodbus)")
            return
        c = self.cfg
        backoff = 1.0
        while not self._stop.is_set():
            try:
                self._set("connecting", f"กำลังต่อ {c.get('host')}:{c.get('port')}…")
                client = ModbusTcpClient(c.get("host"), port=int(c.get("port", 502)),
                                         timeout=float(c.get("timeout_s", 2.0)))
                self.client = client
                if not client.connect():
                    raise ConnectionError("เชื่อมต่อไม่สำเร็จ")
                self._set("connected", f"ต่อ {c.get('host')} แล้ว")
                backoff = 1.0
                poll = max(0.05, float(c.get("poll_ms", 500)) / 1000.0)
                while not self._stop.is_set():
                    rr = read_registers(client, c.get("function", "holding"),
                                        int(c.get("start_address", 0)), int(c.get("count", 8)),
                                        int(c.get("unit_id", 1)))
                    if rr is None or (hasattr(rr, "isError") and rr.isError()):
                        raise IOError(f"อ่าน register ไม่ได้: {rr}")
                    regs = list(rr.registers)
                    self.mark_msg()
                    self.engine.record_raw(self.name, f"hr@{c.get('start_address')}", str(regs))
                    self._emit(regs)
                    self._stop.wait(poll)
            except Exception as e:
                self._error(f"{e}")
                self._close()
                self._stop.wait(backoff)
                backoff = min(backoff * 2, 10.0)
        self._close()

    def _emit(self, regs: list[int]) -> None:
        c = self.cfg
        per_machine: dict[str, dict[str, float]] = {}
        for ch in c.get("channels") or []:
            idx = int(ch.get("channel", 0))
            if idx >= len(regs):
                continue
            val = scale(regs[idx], float(ch.get("raw_min", c.get("raw_min", 0))),
                        float(ch.get("raw_max", c.get("raw_max", 65535))),
                        float(ch.get("eng_min", 0.0)), float(ch.get("eng_max", 1.0)))
            per_machine.setdefault(str(ch.get("machine")), {})[str(ch.get("field", "current_a"))] = round(val, 3)
        for machine, fields in per_machine.items():
            self.engine.ingest(machine, fields, self.name)

    def _close(self) -> None:
        cl, self.client = self.client, None
        if cl is not None:
            try:
                cl.close()
            except Exception:
                pass

    def on_stop(self) -> None:
        self._close()
