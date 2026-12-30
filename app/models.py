"""Shared constants and small data classes."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any

# State model S0–S7 (see proposal section 4)
STATES: dict[str, dict[str, str]] = {
    "S0": {"code": "CAL", "name": "เรียนรู้ baseline", "color": "#4A78B5"},
    "S1": {"code": "IDLE", "name": "เครื่องหยุด", "color": "#7a746e"},
    "S2": {"code": "TRANSITION", "name": "เริ่ม/หยุด/เปลี่ยนอัตราป้อน", "color": "#9b948d"},
    "S3": {"code": "RUN-NORMAL", "name": "เดินปกติ", "color": "#2E8B57"},
    "S4": {"code": "LEAK-MINOR", "name": "ข้าวหลุดน้อย", "color": "#F5B400"},
    "S5": {"code": "LEAK-SEVERE", "name": "ข้าวหลุดมาก", "color": "#C0392B"},
    "S6": {"code": "OTHER-ANOMALY", "name": "เสียงผิดปกติอื่น", "color": "#7B4FA3"},
    "S7": {"code": "SENSOR-FAULT", "name": "เซนเซอร์/ข้อมูลผิดปกติ", "color": "#444444"},
}

# Decision levels (proposal section 7)
LEVELS: dict[str, dict[str, str]] = {
    "L0": {"name": "ปกติ", "advice": "ไม่ต้องทำอะไร"},
    "L1": {"name": "ข้อมูล", "advice": "ไม่ต้องทำอะไร"},
    "L2": {"name": "เตือน", "advice": "ตรวจตะแกรงในโอกาสแรกที่หยุดเครื่องได้"},
    "L3": {"name": "วิกฤต", "advice": "แนะนำหยุดเครื่องและตรวจตะแกรง (ผู้ปฏิบัติงานตัดสินใจ)"},
    "LF": {"name": "เซนเซอร์", "advice": "ตรวจสายและการยึดเซนเซอร์ ระบบงดประเมินการรั่ว"},
}

RUNNING_STATES = {"S2", "S3", "S4", "S5", "S6"}   # counted as operating hours
LEAK_STATES = {"S4", "S5", "S6"}

# canonical numeric feature keys the state machine / charts understand
FEATURE_KEYS = (
    "rms_ratio", "impact_rate", "persist", "crest", "kurt",
    "centroid", "ch_ratio", "current_a", "rms", "temp_c",
)
OTHER_KEYS = ("band", "active", "fault", "fw_state")
TICK_KEYS = {"rms_ratio", "impact_rate", "persist", "crest", "rms", "fault", "fw_state", "active"}

ACK_REASONS = [
    {"id": "screen_torn", "label": "ตรวจแล้วพบตะแกรงฉีก"},
    {"id": "nothing_found", "label": "ตรวจแล้วไม่พบอะไร (เตือนผิด)"},
    {"id": "other_machine", "label": "เสียงจากเครื่องอื่น"},
    {"id": "knock_or_foreign", "label": "เคาะท่อ / วัตถุแปลกปลอม"},
    {"id": "sensor_issue", "label": "ปัญหาเซนเซอร์ / สาย"},
    {"id": "other", "label": "อื่น ๆ"},
]


@dataclass
class StateReading:
    state: str
    level: str
    since: float
    reason: str = ""
    confidence: float = 1.0
    dwell_s: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["code"] = STATES[self.state]["code"]
        d["state_name"] = STATES[self.state]["name"]
        d["level_name"] = LEVELS[self.level]["name"]
        d["advice"] = LEVELS[self.level]["advice"]
        return d


@dataclass
class Tick:
    t: float
    rms_ratio: float | None = None
    impact_rate: float | None = None
    persist: float | None = None
    crest: float | None = None
    current_a: float | None = None
    rms: float | None = None
    active: bool | None = None
    fault: bool = False
    fw_state: str | None = None
    no_data: bool = False


@dataclass
class SourceStatus:
    name: str
    kind: str
    state: str = "disabled"       # disabled | connecting | connected | error | idle
    detail: str = ""
    last_msg_ts: float = 0.0
    msg_total: int = 0
    rate: float = 0.0
    errors: list[str] = field(default_factory=list)
