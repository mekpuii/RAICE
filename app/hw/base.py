"""Base class for hardware / data sources.

A *source* runs in its own thread, talks to one kind of hardware and pushes
canonical samples into the Engine with ``engine.ingest(machine, fields, source)``.
Every source reports a live status that the dashboard shows in the header and
on the workflow diagram.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import TYPE_CHECKING, Any

from ..models import SourceStatus

if TYPE_CHECKING:  # pragma: no cover
    from ..engine import Engine


class SourceBase:
    kind = "base"
    label = "Source"

    def __init__(self, name: str, cfg: dict, engine: "Engine", enabled: bool = True):
        self.name = name
        self.cfg = cfg
        self.engine = engine
        self.enabled = enabled
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._status = SourceStatus(name=name, kind=self.kind, state="idle" if enabled else "disabled")
        self._recent: deque[float] = deque(maxlen=400)   # message timestamps for rate

    # ---- lifecycle -------------------------------------------------
    def start(self) -> None:
        if not self.enabled or (self._thread and self._thread.is_alive()):
            return
        self._stop.clear()
        self._set("connecting", "กำลังเริ่ม…")
        self._thread = threading.Thread(target=self._safe_run, name=f"src-{self.name}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.on_stop()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3)
        self._set("disabled" if not self.enabled else "idle", "หยุดแล้ว")

    def restart(self) -> None:
        self.stop()
        self.enabled = True
        self.start()

    def on_stop(self) -> None:  # hook
        pass

    def _safe_run(self) -> None:
        try:
            self.run()
        except Exception as e:  # pragma: no cover - last-resort guard
            self._error(f"หยุดทำงานผิดพลาด: {e!r}")

    def run(self) -> None:  # pragma: no cover - abstract
        raise NotImplementedError

    # ---- status ----------------------------------------------------
    def _set(self, state: str, detail: str = "") -> None:
        with self._lock:
            self._status.state = state
            self._status.detail = detail

    def _error(self, msg: str) -> None:
        with self._lock:
            self._status.state = "error"
            self._status.detail = msg
            self._status.errors.append(f"{time.strftime('%H:%M:%S')} {msg}")
            del self._status.errors[:-5]

    def mark_msg(self, n: int = 1) -> None:
        now = time.time()
        with self._lock:
            self._status.last_msg_ts = now
            self._status.msg_total += n
            for _ in range(n):
                self._recent.append(now)

    def status(self) -> dict[str, Any]:
        now = time.time()
        with self._lock:
            window = 5.0
            cnt = sum(1 for t in self._recent if now - t <= window)
            self._status.rate = round(cnt / window, 2)
            d = {
                "name": self._status.name,
                "kind": self._status.kind,
                "label": self.label,
                "state": self._status.state,
                "detail": self._status.detail,
                "last_msg_ts": self._status.last_msg_ts,
                "msg_total": self._status.msg_total,
                "rate": self._status.rate,
                "errors": list(self._status.errors),
                "enabled": self.enabled,
            }
        # connected but silent for a while => say so
        if d["state"] == "connected" and d["last_msg_ts"] and now - d["last_msg_ts"] > 10:
            d["detail"] = f"เชื่อมต่อแล้วแต่เงียบมา {int(now - d['last_msg_ts'])} วินาที"
        return d

    def describe(self) -> dict[str, Any]:
        """Non-secret configuration summary for the Hardware tab."""
        return {}

    # ---- commands to hardware ---------------------------------------
    def send_command(self, machine: str, cmd: str, **kw: Any) -> bool:
        """Send a command (e.g. ``ack``) to the hardware. Return True if sent."""
        return False
