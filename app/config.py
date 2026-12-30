"""Configuration loader.

Reads ``config.toml`` (if present) and deep-merges it over DEFAULTS, so a missing
key never crashes the dashboard. Values are exposed with attribute access:

    cfg.mqtt.host, cfg.analytics.severe_ratio, ...
"""
from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

try:  # Python 3.11+
    import tomllib  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    import tomli as tomllib  # type: ignore

ROOT = Path(__file__).resolve().parent.parent

DEFAULTS: dict[str, Any] = {
    "site": {"id": "demo-mill", "name": "Demo Rice Mill"},
    "server": {"host": "127.0.0.1", "port": 8765, "open_browser": True},
    "storage": {"path": "data/riceflow.db", "sample_every_s": 2, "retention_days": 30},
    "machines": [
        {"id": "vta12-1a", "name": "เครื่อง A"},
        {"id": "vta12-1b", "name": "เครื่อง B"},
    ],
    # NOTE: every threshold below is a STARTING VALUE. Tune them with real data
    # and lock them before any evaluation run (see proposal section 4.1 / 9.3).
    "analytics": {
        "auto_register": True,        # create a machine when an unknown id shows up
        "cal_seconds": 120,           # S0 baseline learning (fw 0.2.0 uses 120 s)
        "idle_ratio": 0.35,           # rms_ratio below this => IDLE (if no 'active' flag)
        "idle_current_a": 0.8,        # motor current below this => IDLE (if CT present)
        "transition_hold_s": 10,      # S2 hold after leaving IDLE
        "transition_delta": 0.8,      # |ratio - mean(prev 3)| above this => S2
        "minor_ratio": 2.5,           # ratio >= this => LEAK-MINOR candidate
        "severe_ratio": 4.0,          # ratio >= this for severe_ticks => LEAK-SEVERE (fw rule)
        "severe_ticks": 3,
        "minor_impact_rate": 0.0,     # 0 = unused. impacts/s needed for minor (when provided)
        "severe_impact_rate": 0.0,    # 0 = unused
        "knock_persist": 0.3,         # spike with persist below this => OTHER-ANOMALY
        "knock_crest": 8.0,
        "vote_n": 3,                  # accept a new state when N of last M ticks agree
        "vote_m": 5,
        "deescalate_s": 30,           # leak states need this long of 'clear' to drop
        "l2_after_s": 10,             # S4 (or S6) for this long => level L2
        "l3_after_s": 5,              # S5 for this long => level L3
        "stale_s": 5,                 # no data for this long => SENSOR-FAULT(no data)
        "history_points": 900,        # in-memory chart points per machine
    },
    "mqtt": {
        "enabled": True,
        "host": "127.0.0.1",
        "port": 1883,
        "username": "",
        "password": "",
        "client_id": "riceflow-dash",
        "tls": False,
        "subscribe": ["raice/#"],
        # topic layout; named groups: site, machine, kind
        "topic_regex": r"^raice/(?P<site>[^/]+)/(?P<machine>[^/]+)/(?P<kind>feat|event|state|health|ack)$",
        "command_topic": "raice/{site}/{machine}/cmd",
        "default_machine": "",        # machine to use when the topic has no machine part
        "sniffer_buffer": 300,
    },
    "serial": {
        "enabled": False,
        "port": "auto",               # "auto" | "COM3" | "/dev/ttyUSB0"
        "baud": 115200,
        "machine": "vta12-1a",        # used when a line carries no machine id
    },
    "modbus": {
        "enabled": False,
        "host": "192.168.1.10",
        "port": 502,
        "unit_id": 1,
        "poll_ms": 500,
        "function": "holding",        # "holding" | "input"  (CHECK the ADAM-6017-D manual)
        "start_address": 0,
        "count": 8,
        "timeout_s": 2.0,
        # raw register -> engineering units. Defaults assume a 16-bit raw value
        # spanning 0..65535 => 0..eng_max. CHECK range/format in the manual.
        "raw_min": 0,
        "raw_max": 65535,
        "channels": [
            # {"channel": 0, "machine": "vta12-1a", "field": "current_a", "eng_min": 0.0, "eng_max": 20.0},
        ],
    },
    # Real-time weather (Open-Meteo, no API key). SET latitude/longitude to the mill's real location.
    "weather": {"enabled": True, "latitude": 13.7563, "longitude": 100.5018, "timezone": "Asia/Bangkok",
                "interval_min": 10, "timeout_s": 8},
    # Advisor: every number is a STARTING VALUE to tune with real data.
    "advisor": {
        "enabled": True,
        "refresh_s": 5,
        "learn_every_min": 10,        # how often history statistics are recomputed
        "history_days": 30,
        "min_samples": 300,           # running samples needed in a bucket before it may influence advice (~10 min at 2 s)
        "min_leak_samples": 10,
        "lift_min": 1.5,              # bucket leak rate must be this many times the machine's own average
        "switch_margin": 20,          # risk-score gap that justifies preferring one machine over the other
        "backup_max_risk": 30,        # an idle machine is only suggested as backup if its risk is below this
        "low_health": 55,             # health index below this => inspect screen at next stop
        "temp_delta_c": 8.0,          # machine temp above its own 24 h median by this => flag
        "rain_prob_warn": 60,
        "humidity_high": 85,
    },
    # Pumpkin chat through a LOCAL model (Ollama by default). Nothing is sent outside this computer.
    # Small models: qwen2.5:1.5b (Raspberry Pi 4), qwen2.5:3b / gemma2:2b (PC). Pull one first: `ollama pull qwen2.5:3b`
    "chat": {"enabled": True, "api": "ollama", "base_url": "http://127.0.0.1:11434", "model": "qwen2.5:3b",
             "temperature": 0.3, "max_tokens": 150, "timeout_s": 180, "history": 8},
    "simulator": {"enabled": True, "cal_seconds": 8, "seed": 0, "auto_events": True},
    "field_map": {
        "rms_ratio": ["rms_ratio", "ratio", "r"],
        "impact_rate": ["impact_rate", "impacts", "ir"],
        "persist": ["persist", "persistence"],
        "crest": ["crest", "crest_factor"],
        "kurt": ["kurt", "kurtosis"],
        "band": ["band", "bands"],
        "centroid": ["centroid", "spectral_centroid"],
        "ch_ratio": ["ch_ratio", "channel_ratio"],
        "current_a": ["current_a", "current", "i"],
        "rms": ["rms", "level"],
        "temp_c": ["temp_c", "temperature", "temp", "t_c"],
        "active": ["active"],
        "fault": ["fault", "sensor_fault"],
        "fw_state": ["fw_state", "mode"],
    },
}


class Section(dict):
    """dict with attribute access (read-only convenience)."""

    def __getattr__(self, item: str) -> Any:
        try:
            v = self[item]
        except KeyError as e:  # pragma: no cover
            raise AttributeError(item) from e
        return Section(v) if isinstance(v, dict) else v


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path: str | os.PathLike | None = None) -> Section:
    cfg_path = Path(path) if path else Path(os.environ.get("RICEFLOW_CONFIG", ROOT / "config.toml"))
    data = copy.deepcopy(DEFAULTS)
    if cfg_path.exists():
        with open(cfg_path, "rb") as f:
            data = _merge(data, tomllib.load(f))
    return Section(data)


def resolve_path(p: str) -> Path:
    """Resolve a config path relative to the project root."""
    pp = Path(p)
    return pp if pp.is_absolute() else ROOT / pp
