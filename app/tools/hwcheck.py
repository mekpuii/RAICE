"""Hardware connection self-tests (CLI + used by the dashboard's "ทดสอบการเชื่อมต่อ" buttons).

    python -m app.tools.hwcheck all
    python -m app.tools.hwcheck mqtt | serial | modbus
"""
from __future__ import annotations

import json
import socket
import sys
import threading
import time
from typing import Any

from ..config import load_config
from ..hw.mqtt_source import make_client
from ..hw.modbus_source import read_registers
from ..hw.serial_source import list_ports


def check_tcp(host: str, port: int, timeout: float = 2.0) -> dict[str, Any]:
    t0 = time.time()
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return {"ok": True, "detail": f"เปิดพอร์ต {host}:{port} ได้ ({(time.time() - t0) * 1000:.0f} ms)"}
    except OSError as e:
        return {"ok": False, "detail": f"ต่อ {host}:{port} ไม่ได้: {e}"}


def check_mqtt(cfg, listen_s: float = 3.0) -> dict[str, Any]:
    c = cfg.mqtt
    tcp = check_tcp(c.host, c.port)
    if not tcp["ok"]:
        return {**tcp, "kind": "mqtt", "hint": "ตรวจว่า Mosquitto ทำงานอยู่ (บน Windows: services.msc → Mosquitto Broker)"}
    got: list[str] = []
    state = {"connected": False, "rc": None}
    done = threading.Event()
    cl = make_client((c.client_id or "riceflow") + "-check")
    if c.username:
        cl.username_pw_set(c.username, c.password or None)

    def on_connect(client, userdata, flags, rc=None, props=None):
        state["rc"] = getattr(rc, "value", rc)
        state["connected"] = state["rc"] in (0, None)
        if state["connected"]:
            client.subscribe("#")

    def on_message(client, userdata, msg):
        if len(got) < 5:
            got.append(f"{msg.topic}: {msg.payload[:80]!r}")

    cl.on_connect, cl.on_message = on_connect, on_message
    try:
        cl.connect(c.host, int(c.port), keepalive=10)
        cl.loop_start()
        t0 = time.time()
        while time.time() - t0 < listen_s:
            time.sleep(0.2)
        cl.loop_stop()
        cl.disconnect()
    except Exception as e:
        return {"ok": False, "kind": "mqtt", "detail": f"เชื่อมต่อ MQTT ไม่สำเร็จ: {e}"}
    if not state["connected"]:
        return {"ok": False, "kind": "mqtt", "detail": f"broker ปฏิเสธ (rc={state['rc']}) — ตรวจ username/password"}
    return {"ok": True, "kind": "mqtt", "detail": f"ต่อ broker ได้ · ฟัง {listen_s:.0f} วินาที ได้ {len(got)} ข้อความ",
            "samples": got}


def check_serial(cfg) -> dict[str, Any]:
    ports = list_ports()
    if not ports:
        return {"ok": False, "kind": "serial", "detail": "ไม่พบพอร์ต serial (เสียบสาย USB หรือยัง? ลงไดรเวอร์ CP210x/CH340 หรือยัง?)",
                "ports": []}
    likely = [p for p in ports if p["likely_esp32"]]
    return {"ok": True, "kind": "serial", "ports": ports,
            "detail": f"พบ {len(ports)} พอร์ต" + (f" (น่าจะเป็น ESP32: {likely[0]['device']})" if likely else "")}


def check_modbus(cfg) -> dict[str, Any]:
    c = cfg.modbus
    tcp = check_tcp(c.host, c.port)
    if not tcp["ok"]:
        return {**tcp, "kind": "modbus", "hint": "ตรวจ IP ของ ADAM-6017-D, สายแลน และว่าอยู่วง IP เดียวกับคอมหรือไม่"}
    try:
        from pymodbus.client import ModbusTcpClient
    except ImportError:
        return {"ok": False, "kind": "modbus", "detail": "ไม่ได้ติดตั้ง pymodbus"}
    cl = ModbusTcpClient(c.host, port=int(c.port), timeout=float(c.timeout_s))
    try:
        if not cl.connect():
            return {"ok": False, "kind": "modbus", "detail": "เปิด Modbus/TCP ไม่สำเร็จ"}
        rr = read_registers(cl, c.function, int(c.start_address), int(c.count), int(c.unit_id))
        if rr is None or (hasattr(rr, "isError") and rr.isError()):
            return {"ok": False, "kind": "modbus", "detail": f"อ่าน register ไม่ได้: {rr}",
                    "hint": "ตรวจ function (holding/input), start_address, unit_id กับคู่มือ ADAM-6017-D"}
        return {"ok": True, "kind": "modbus", "detail": f"อ่าน {len(rr.registers)} register ได้", "registers": list(rr.registers)}
    except Exception as e:
        return {"ok": False, "kind": "modbus", "detail": f"ผิดพลาด: {e}"}
    finally:
        try:
            cl.close()
        except Exception:
            pass


CHECKS = {"mqtt": check_mqtt, "serial": check_serial, "modbus": check_modbus}


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    which = argv[0] if argv else "all"
    cfg = load_config()
    kinds = list(CHECKS) if which == "all" else [which]
    rc = 0
    for k in kinds:
        if k not in CHECKS:
            print(f"ไม่รู้จัก '{k}' (ใช้ได้: all, {', '.join(CHECKS)})")
            return 2
        res = CHECKS[k](cfg)
        print(f"[{'OK ' if res['ok'] else 'FAIL'}] {k}: {res['detail']}")
        for extra in ("hint", "samples", "ports", "registers"):
            if res.get(extra):
                print(f"       {extra}: {json.dumps(res[extra], ensure_ascii=False)}")
        rc |= 0 if res["ok"] else 1
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
