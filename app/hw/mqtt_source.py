"""MQTT source (the main path: ESP32 C1 -> Ethernet -> Mosquitto -> this dashboard)."""
from __future__ import annotations

import json
import time
from typing import Any

from .base import SourceBase
from .parsing import parse_mqtt


def make_client(client_id: str):
    """Create a paho client that works with both paho-mqtt 2.x and 1.x."""
    import paho.mqtt.client as mqtt

    try:
        return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    except AttributeError:  # paho 1.x
        return mqtt.Client(client_id=client_id)


class MqttSource(SourceBase):
    kind = "mqtt"
    label = "MQTT broker"

    def __init__(self, name, cfg, engine, enabled=True, field_map=None, site_id=""):
        super().__init__(name, cfg, engine, enabled)
        self.field_map = field_map or {}
        self.site_id = site_id
        self.client = None
        self._subscribed: list[str] = []

    def describe(self) -> dict[str, Any]:
        c = self.cfg
        return {
            "broker": f"{c.get('host')}:{c.get('port')}",
            "subscribe": c.get("subscribe"),
            "tls": bool(c.get("tls")),
            "auth": bool(c.get("username")),
            "command_topic": c.get("command_topic"),
        }

    # ---- paho callbacks (accept both v1 / v2 signatures) -------------
    def _on_connect(self, client, userdata, flags, reason_code=None, properties=None):
        rc = getattr(reason_code, "value", reason_code)
        if rc in (0, None) or str(reason_code) == "Success":
            self._set("connected", f"เชื่อมต่อ {self.cfg.get('host')}:{self.cfg.get('port')} แล้ว")
            for t in self.cfg.get("subscribe") or ["#"]:
                client.subscribe(t, qos=0)
                self._subscribed.append(t)
        else:
            self._error(f"broker ปฏิเสธการเชื่อมต่อ (รหัส {reason_code})")

    def _on_disconnect(self, client, userdata, *args):
        if not self._stop.is_set():
            self._set("connecting", "หลุดการเชื่อมต่อ กำลังต่อใหม่…")

    def _on_message(self, client, userdata, msg):
        try:
            payload = msg.payload
            text = payload.decode("utf-8", errors="replace")
            self.engine.record_raw(self.name, msg.topic, text)
            self.mark_msg()
            res = parse_mqtt(msg.topic, payload, self.cfg, self.field_map)
            if not res:
                return
            if res["kind"] == "feat":
                self.engine.ingest(res["machine"], res["fields"], self.name)
            elif res["kind"] == "event" and res["event"]:
                self.engine.node_event(res["machine"], res["event"]["type"], res["event"]["detail"], self.name)
        except Exception as e:  # never let a bad packet kill the loop
            self._error(f"อ่านข้อความไม่ได้: {e!r}")

    # ---- thread ----------------------------------------------------
    def run(self) -> None:
        c = self.cfg
        client = make_client(c.get("client_id") or "riceflow-dash")
        self.client = client
        if c.get("username"):
            client.username_pw_set(c.get("username"), c.get("password") or None)
        if c.get("tls"):
            client.tls_set()
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        client.reconnect_delay_set(min_delay=1, max_delay=15)
        self._set("connecting", f"กำลังต่อ {c.get('host')}:{c.get('port')}…")
        try:
            client.connect_async(c.get("host"), int(c.get("port")), keepalive=30)
            client.loop_start()
        except Exception as e:
            self._error(f"เริ่ม MQTT ไม่ได้: {e!r}")
            return
        # paho runs its own network thread; we just watch for connect timeouts
        t0 = time.time()
        while not self._stop.wait(1.0):
            if client.is_connected():
                continue
            if self.status()["state"] == "connected":
                self._set("connecting", "หลุดการเชื่อมต่อ กำลังต่อใหม่…")
            elif time.time() - t0 > 6 and self.status()["state"] == "connecting":
                self._error(f"ต่อ broker {c.get('host')}:{c.get('port')} ไม่ได้ (เปิด Mosquitto หรือยัง?)")
        client.loop_stop()

    def on_stop(self) -> None:
        c = self.client
        if c is not None:
            try:
                c.disconnect()
                c.loop_stop()
            except Exception:
                pass

    # ---- commands --------------------------------------------------
    def send_command(self, machine: str, cmd: str, **kw: Any) -> bool:
        c = self.client
        if c is None or not c.is_connected():
            return False
        topic = (self.cfg.get("command_topic") or "raice/{site}/{machine}/cmd").format(
            site=self.site_id, machine=machine)
        payload = json.dumps({"cmd": cmd, **kw, "ts": time.time()})
        info = c.publish(topic, payload, qos=1)
        return getattr(info, "rc", 0) == 0
