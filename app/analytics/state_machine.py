"""Rule-based S0–S7 state machine (proposal sections 4 and 7).

This is the *baseline* classifier: it reproduces the fw 0.2.0 rule
(ratio >= 4 for 3 consecutive 1 s ticks => severe) and adds the other states with
simple, explainable rules + N-of-M voting + hysteresis. Replace ``raw_state`` with a
trained model (see ``app/analytics/ml.py``) once labelled data exists; everything
around it (voting, hysteresis, levels) stays the same.
"""
from __future__ import annotations

from collections import Counter, deque
from typing import Any

from ..models import StateReading, Tick

# severity ordering used for escalate / de-escalate decisions
_RANK = {"S7": 9, "S5": 5, "S6": 4, "S4": 3, "S3": 2, "S2": 1, "S1": 0, "S0": 0}


class MachineStateMachine:
    def __init__(self, cfg: dict[str, Any], now: float):
        self.c = cfg
        self.state = "S0"
        self.since = now
        self.first_seen = now
        self.idle_exit_t: float | None = None
        self.hist: deque[str] = deque(maxlen=int(cfg["vote_m"]))
        self.ratios: deque[float] = deque(maxlen=4)
        self.sev_ticks = 0
        self.lower_since: float | None = None
        self.last_conf = 1.0
        self.last_reason = "start"
        self.cal_done = False

    # ------------------------------------------------------------------
    def raw_state(self, tk: Tick) -> tuple[str, str]:
        c = self.c
        if tk.no_data:
            return "S7", "ไม่มีข้อมูลจากโหนด"
        if tk.fault:
            return "S7", "โหนดรายงานเซนเซอร์ผิดปกติ"
        ratio = tk.rms_ratio
        fw = (tk.fw_state or "").upper()

        # S0: baseline learning (firmware says CAL, or still inside the learning window)
        if not self.cal_done:
            in_window = (tk.t - self.first_seen) < float(c["cal_seconds"])
            if fw == "CAL" or (in_window and fw in ("", "RUN", "REST")):
                return "S0", "กำลังเรียนรู้ baseline"
            self.cal_done = True
        if ratio is None:
            return self.state if self.state != "S0" else "S1", "ยังไม่มีค่า rms_ratio"

        # S1: idle
        idle = False
        why = ""
        if tk.active is False or fw == "REST":
            idle, why = True, "โหนดรายงานว่าเครื่องหยุด"
        elif tk.current_a is not None and tk.current_a < float(c["idle_current_a"]):
            idle, why = True, f"กระแสมอเตอร์ต่ำ ({tk.current_a:.1f} A)"
        elif ratio < float(c["idle_ratio"]):
            idle, why = True, f"ระดับสัญญาณต่ำ (ratio {ratio:.2f})"
        if idle:
            self.sev_ticks = 0
            return "S1", why

        # S2: just left idle, or the level is changing quickly
        if self.idle_exit_t is not None and (tk.t - self.idle_exit_t) < float(c["transition_hold_s"]):
            return "S2", "เพิ่งเริ่มเดินเครื่อง"
        if len(self.ratios) >= 3 and ratio < float(c["minor_ratio"]):
            mean = sum(list(self.ratios)[-3:]) / 3.0
            if abs(ratio - mean) > float(c["transition_delta"]):
                return "S2", "ระดับสัญญาณเปลี่ยนเร็ว"

        # leak / anomaly logic
        sev_ratio = float(c["severe_ratio"])
        prev_leaking = self.state in ("S4", "S5")
        if ratio >= sev_ratio:
            self.sev_ticks += 1
        else:
            self.sev_ticks = 0
        sev_rate = float(c["severe_impact_rate"])
        if self.sev_ticks >= int(c["severe_ticks"]):
            return "S5", f"ratio ≥ {sev_ratio:g} ต่อเนื่อง {self.sev_ticks} วินาที"
        if sev_rate > 0 and tk.impact_rate is not None and tk.impact_rate >= sev_rate and ratio >= float(c["minor_ratio"]):
            return "S5", f"impact rate {tk.impact_rate:.0f}/s สูง"
        if ratio >= sev_ratio and not prev_leaking:
            persist = tk.persist if tk.persist is not None else 0.0
            crest = tk.crest if tk.crest is not None else 0.0
            if persist < float(c["knock_persist"]) or crest >= float(c["knock_crest"]):
                return "S6", "กระแทกสั้น ๆ ไม่ต่อเนื่อง (ไม่เหมือนข้าวไหล)"
        if ratio >= sev_ratio and prev_leaking:
            return "S5", "ยังรั่วต่อเนื่อง"
        min_rate = float(c["minor_impact_rate"])
        if ratio >= float(c["minor_ratio"]) or (
                min_rate > 0 and tk.impact_rate is not None and tk.impact_rate >= min_rate):
            return "S4", f"ratio {ratio:.1f} สูงกว่า baseline"
        return "S3", "สัญญาณปกติ"

    # ------------------------------------------------------------------
    def update(self, tk: Tick) -> StateReading:
        c = self.c
        prev_state = self.state
        cand, reason = self.raw_state(tk)
        if tk.rms_ratio is not None:
            self.ratios.append(tk.rms_ratio)
        self.hist.append(cand)

        n = int(c["vote_n"])
        counts = Counter(self.hist)
        top, top_n = counts.most_common(1)[0]
        voted = top if top_n >= n else self.state
        if cand == "S7":                      # faults are immediate
            voted = "S7"
        # S0 -> something else only when the cal window is over (no flapping back)
        if self.state != "S0" and voted == "S0":
            voted = self.state

        new_state = self.state
        if voted != self.state:
            leaking_now = self.state in ("S4", "S5", "S6")
            if leaking_now and _RANK[voted] < _RANK[self.state]:
                # de-escalate slowly: need a continuous 'clear' period
                if self.lower_since is None:
                    self.lower_since = tk.t
                if tk.t - self.lower_since >= float(c["deescalate_s"]):
                    new_state = voted
                    self.lower_since = None
            else:
                new_state = voted
                self.lower_since = None
        else:
            self.lower_since = None

        if new_state != self.state:
            if self.state == "S1" and new_state != "S1":
                self.idle_exit_t = tk.t
            self.state = new_state
            self.since = tk.t
            self.last_reason = reason
        elif cand == self.state:
            self.last_reason = reason
        if prev_state == "S1" and self.state != "S1" and self.idle_exit_t is None:
            self.idle_exit_t = tk.t

        self.last_conf = counts.get(self.state, 0) / max(1, len(self.hist))
        return StateReading(
            state=self.state,
            level=self.level(tk.t),
            since=self.since,
            reason=self.last_reason,
            confidence=round(self.last_conf, 2),
            dwell_s=round(tk.t - self.since, 1),
        )

    def level(self, now: float) -> str:
        c = self.c
        dwell = now - self.since
        s = self.state
        if s == "S7":
            return "LF"
        if s == "S5":
            return "L3" if dwell >= float(c["l3_after_s"]) else "L2"
        if s in ("S4", "S6"):
            return "L2" if dwell >= float(c["l2_after_s"]) else "L1"
        if s == "S3":
            return "L0"
        return "L1"
