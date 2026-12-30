"""Pure parsing helpers: turn raw MQTT / serial payloads into canonical fields.

Kept free of I/O so they are easy to unit-test and easy to adapt when the real
firmware payload differs from the proposed one (edit ``[field_map]`` in
config.toml instead of the code).
"""
from __future__ import annotations

import json
import re
from typing import Any, Iterable

from ..models import FEATURE_KEYS


def _to_float(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f or f in (float("inf"), float("-inf")):
        return None
    return f


def _to_bool(v: Any) -> bool | None:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ("1", "true", "yes", "on"):
            return True
        if s in ("0", "false", "no", "off"):
            return False
    return None


def normalize_fields(obj: dict[str, Any], field_map: dict[str, Iterable[str]]) -> dict[str, Any]:
    """Map arbitrary payload keys to canonical field names using ``field_map``."""
    out: dict[str, Any] = {}
    lower = {str(k).lower(): v for k, v in obj.items()}
    for canon, aliases in field_map.items():
        for a in aliases:
            if a.lower() in lower:
                raw = lower[a.lower()]
                if canon in FEATURE_KEYS:
                    f = _to_float(raw)
                    if f is not None:
                        out[canon] = f
                elif canon == "band":
                    if isinstance(raw, (list, tuple)):
                        vals = [_to_float(x) for x in raw]
                        if vals and all(x is not None for x in vals):
                            out["band"] = vals
                elif canon in ("active", "fault"):
                    b = _to_bool(raw)
                    if b is not None:
                        out[canon] = b
                elif canon == "fw_state":
                    if isinstance(raw, str):
                        out["fw_state"] = raw.strip().upper()
                break
    return out


def parse_json_payload(payload: bytes | str) -> dict[str, Any] | None:
    if isinstance(payload, bytes):
        try:
            payload = payload.decode("utf-8", errors="replace")
        except Exception:  # pragma: no cover
            return None
    payload = payload.strip()
    if not payload.startswith("{"):
        return None
    try:
        obj = json.loads(payload)
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


def parse_mqtt(topic: str, payload: bytes | str, mqtt_cfg: dict, field_map: dict) -> dict[str, Any] | None:
    """Return ``{"machine", "site", "kind", "fields", "event"}`` or ``None``.

    * ``feat``  -> fields (numeric features) for the state machine
    * ``event`` -> firmware event such as ALARM_ON / ALARM_OFF
    * other kinds are recorded in the sniffer only.
    """
    rx = re.compile(mqtt_cfg.get("topic_regex") or r"^$")
    m = rx.match(topic)
    gd = m.groupdict() if m else {}
    machine = gd.get("machine") or mqtt_cfg.get("default_machine") or ""
    kind = gd.get("kind") or "feat"
    obj = parse_json_payload(payload)
    if obj is None:
        return None
    if not machine:
        machine = str(obj.get("machine") or obj.get("id") or "")
    if not machine:
        return None
    res: dict[str, Any] = {"machine": machine, "site": gd.get("site", ""), "kind": kind, "fields": {}, "event": None}
    if kind == "event":
        res["event"] = {
            "type": str(obj.get("type") or obj.get("event") or obj.get("name") or "EVENT"),
            "detail": obj,
        }
    elif kind == "feat":
        res["fields"] = normalize_fields(obj, field_map)
        if not res["fields"]:
            return None
    else:
        return res
    return res


def parse_serial_line(line: str, default_machine: str, field_map: dict) -> dict[str, Any] | None:
    """Accept either a JSON object per line or ``machine,rms_ratio,impact_rate,...`` CSV.

    CSV column order (after the optional machine id) follows
    rms_ratio, impact_rate, persist, crest, kurt, current_a, temp_c.
    """
    line = line.strip()
    if not line:
        return None
    obj = parse_json_payload(line)
    if obj is not None:
        machine = str(obj.get("machine") or obj.get("id") or default_machine)
        fields = normalize_fields(obj, field_map)
        return {"machine": machine, "fields": fields} if fields else None
    parts = [p.strip() for p in line.split(",")]
    if len(parts) < 2:
        return None
    order = ["rms_ratio", "impact_rate", "persist", "crest", "kurt", "current_a", "temp_c"]
    machine = default_machine
    nums = parts
    if _to_float(parts[0]) is None:
        machine, nums = parts[0], parts[1:]
    fields: dict[str, Any] = {}
    for key, raw in zip(order, nums):
        f = _to_float(raw)
        if f is not None:
            fields[key] = f
    return {"machine": machine, "fields": fields} if fields else None
