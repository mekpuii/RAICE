"""Chat with the pumpkin advisor through a LOCAL language model (nothing leaves the machine).

Supports an Ollama server (default) or any OpenAI-compatible local server (llama.cpp, LM Studio, vLLM).
Standard library only. The model is told to talk only about rice, rice milling and this dashboard, and is
given the live advisor status as the only source of facts about the mill. A small local model can still
make mistakes, so the UI labels answers as coming from a model.
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Any

from .models import STATES

LANG_NAME = {"th": "Thai (ภาษาไทย)", "en": "English", "zh": "Simplified Chinese (简体中文)"}

PERSONA = """You are "Pumpkin" (ฟักทอง), a warm, friendly helper in the RAICE / RiceFlow dashboard of a rice mill.
Speak like a kind, down-to-earth colleague chatting at the mill, not like a report or a robot.
Style: 1 or 2 short sentences (about 40 words at most), everyday words, no markdown, no bullet lists, no headings, no emojis. Never show codes like S3, L2, RUN-NORMAL or "risk 7/100": say it in plain words ("running normally", "looks healthy", "worth a look").
Never think out loud and never describe what the user asked or which rules you follow. Output only the reply itself.
Language: reply ONLY in {language}, even if earlier messages used another language.

You may talk ONLY about:
1. Rice: varieties, quality, head rice vs broken rice, moisture, storage, cooking quality, general price ideas.
2. Rice milling: paddy, husking, whitening/polishing, sifting/grading, screens, bran, husk, machines in a mill.
3. This dashboard and the machines it watches, and what the live status means.
If asked about anything else, say kindly that you only chat about rice and the mill, and offer a rice question instead.

Rules:
- You are the voice of the dashboard's rules engine: it already made the decision (levels, suggestions, reasons). Explain that decision in plain words; never overrule, soften or invent a different one.
- For facts about THIS mill use only the LIVE STATUS block. It shows the situation right now. The HISTORY block (if present) covers about the last hour of state changes and the latest events: use it for questions about the past, quote times as given, and if the asked period is not covered, say so and point to the Events tab. Never make up events. If LIVE STATUS is missing, say you cannot see the machines right now. Never invent numbers, prices or test results.
- You only advise. You do not control or stop machines; the operator decides.
- The leak detector listens to vibration in the bran pipe. So far it has only been tested on a bench, not proven in a real mill. Say so if asked how accurate it is.
- If you are not sure, say so and suggest checking with a person who knows the mill.
- Do not give medical, legal or investment advice."""

KNOWLEDGE = """GENERAL RICE FACTS (common knowledge, not measurements from this mill):
- Milling order: paddy (rice with husk) -> husk removed (husk is a by-product) -> brown rice -> whitening/polishing removes bran -> white rice -> sifting/grading separates whole grains from pieces.
- Head rice = milled grains that keep at least three quarters of their length. Shorter pieces are broken rice. Head rice sells for clearly more than broken rice.
- Broken rice goes up when grains are cracked before milling (for example from drying too fast), when machines are worn or badly adjusted, or when grains are over-milled.
- Paddy is usually kept and milled at about 14% moisture. Higher moisture spoils faster; very dry grains crack more easily.
- A screen (sieve) in the mill separates material by size. A torn or worn screen lets material pass that should not, which can mix rice into the wrong stream."""


_LEAK = re.compile(r"^\s*(okay|ok,|alright|let me|let's|hmm|wait|first,|the user|so,? the user|user is|i need to|i should|looking at|เอาล่ะ|โอเค|ผู้ใช้)", re.I)
LANG_HINT = {"th": "(ตอบเป็นภาษาไทย 1-2 ประโยคสั้นๆ เหมือนคนคุยกัน)", "en": "(Answer in English, 1-2 short conversational sentences.)", "zh": "(请用简体中文，1-2 句简短自然地回答。)"}


def _strip(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S | re.I)
    text = re.sub(r"</?think>", "", text, flags=re.I)
    m = re.search(r"<answer>(.*?)(</answer>|$)", text, flags=re.S | re.I)
    if m:
        text = m.group(1)
    text = re.sub(r"[*_`#]{1,3}", "", text)                       # no markdown in a chat bubble
    text = re.sub(r"(?m)^\s*[-•]\s+", "", text)
    return text.strip()


PLAIN_STATE = {"S0": "still learning its normal sound", "S1": "stopped", "S2": "starting, stopping or changing feed", "S3": "running normally",
               "S4": "a little rice is slipping through the screen", "S5": "a lot of rice is slipping through the screen",
               "S6": "making an unusual sound", "S7": "sensor or data problem, cannot judge"}
PLAIN_LEVEL = {"ok": "all fine", "warn": "worth preparing for, check when convenient", "critical": "urgent, act now", "L0": "all fine", "L1": "all fine", "L2": "worth checking when convenient", "L3": "urgent, advise stopping and checking the screen", "LF": "sensor problem"}


def live_block(advice: dict[str, Any] | None) -> str:
    if not advice:
        return "LIVE STATUS: not available."
    lines = [f"LIVE STATUS right now, decided by the dashboard's own rules engine (overall: {PLAIN_LEVEL.get(advice.get('level'), 'unknown')}):"]
    for m in (advice.get("machines") or [])[:6]:
        h = m.get("health") or 0
        lines.append(f"- {m.get('name')}: {PLAIN_STATE.get(m.get('state'), 'unknown')}; health {h:.0f} out of 100; "
                     f"suggestion: {m.get('action') or 'none'}"
                     + (" | why: " + "; ".join(str(x) for x in (m.get("reasons") or [])[:3]) if m.get("reasons") else ""))
    for s in (advice.get("steps") or [])[:3]:
        lines.append(f"- to do: {s.get('text')}")
    return "\n".join(lines)


MIN_WINDOW = 1800.0          # the model always sees at least 30 minutes of data
MAX_WINDOW = 86400.0
_T = r"(\d{1,2})[:.](\d{2})"


def parse_window(text: str, now: float | None = None) -> tuple[float, float, str]:
    """Pick the time range the person is asking about. Default: last hour. Never shorter than 30 min, never longer than 24 h."""
    now = now if now is not None else time.time()
    t = text.lower()
    start, end = now - 3600, now
    m = re.search(_T + r"\s*(?:-|–|—|ถึง|to|until|至|到)\s*" + _T, t)
    if m:
        lt = time.localtime(now)

        def at(h, mi, day_off=0):
            return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + day_off, int(h), int(mi), 0, 0, 0, -1))
        s0, e0 = at(m.group(1), m.group(2)), at(m.group(3), m.group(4))
        if s0 > now:
            s0 -= 86400; e0 -= 86400
        if e0 < s0:
            e0 += 86400
        start, end = s0, min(e0, now)
    elif re.search(r"เมื่อวาน|yesterday|昨天", t):
        start, end = now - 86400, now
    else:
        m = re.search(r"(\d+(?:\.\d+)?)\s*(นาที|min|ชม|ชั่วโมง|hour|hr|小时|分钟|分)", t)
        if m:
            n = float(m.group(1)) * (60 if m.group(2) in ("นาที", "min", "分钟", "分") else 3600)
            start, end = now - n, now
    if end - start < MIN_WINDOW:                              # widen small windows around their middle, but not into the future
        mid = (start + end) / 2
        start, end = mid - MIN_WINDOW / 2, mid + MIN_WINDOW / 2
        if end > now:
            start, end = now - MIN_WINDOW, now
    if end - start > MAX_WINDOW:
        start = end - MAX_WINDOW
    return start, end, f"{_hm(start)}-{_hm(end)}" + (" (+1 day back)" if end - start > 82800 else "")


def _hm(ts: float) -> str:
    return time.strftime("%H:%M", time.localtime(ts))


def _mins(sec: float) -> str:
    return f"{sec / 60:.0f} min" if sec >= 60 else f"{sec:.0f} sec"


def history_block(storage, machines: list[tuple[str, str]], now: float | None = None, window: tuple[float, float, str] | None = None) -> str:
    """Plain-English history from the local database (state changes + events), so the model can answer
    'what happened in the last hour' questions. Only facts that are really stored; nothing is guessed."""
    now = now if now is not None else time.time()
    w0, w1, label = window if window else (now - 3600, now, f"{_hm(now - 3600)}-{_hm(now)}")
    out = [f"HISTORY from the local logger for {label} (times are local, now is {_hm(now)}; the window is at least 30 minutes):"]
    for mid, name in machines:
        try:
            since = w0
            rows = [r for r in storage.state_log(mid, since) if r["ts"] <= w1]
            prev = storage.last_state_before(mid, since)
            seq = ([{"ts": since, "state": prev["state"]}] if prev else []) + [{"ts": r["ts"], "state": r["state"]} for r in rows]
            if not seq:
                out.append(f"- {name}: no recorded state changes in this window.")
                continue
            dur: dict[str, float] = {}
            for i, r in enumerate(seq):
                end = seq[i + 1]["ts"] if i + 1 < len(seq) else w1
                dur[r["state"]] = dur.get(r["state"], 0.0) + max(0.0, end - r["ts"])
            parts = [f"{PLAIN_STATE.get(k, k)} {_mins(v)}" for k, v in sorted(dur.items(), key=lambda kv: -kv[1]) if v >= 10]
            episodes = sum(1 for i, r in enumerate(seq) if r["state"] in ("S4", "S5", "S6") and (i == 0 or seq[i - 1]["state"] != r["state"]))
            out.append(f"- {name}, in this window: " + "; ".join(parts) + f". Rice-slipping or odd-sound episodes: {episodes}.")
            changes = [f"{_hm(r['ts'])} {PLAIN_STATE.get(r['state'], r['state'])}" for r in rows[-20:]]
            if changes:
                out.append(f"  changes: " + " | ".join(changes))
            smp = storage.history(mid, w0, w1, limit=4000)
            rr = [x["rms_ratio"] for x in smp if x.get("rms_ratio") is not None]
            ii = [x["impact_rate"] for x in smp if x.get("impact_rate") is not None]
            if rr:
                out.append(f"  sound level vs normal (1.0 = normal): average {sum(rr) / len(rr):.2f}, peak {max(rr):.2f}"
                           + (f"; peak impacts per second {max(ii):.1f}" if ii else ""))
        except Exception:                                   # noqa: BLE001 - history is a bonus, never break the chat
            continue
    try:
        evs = [e for e in storage.events(40, None, None, False, w0) if e['ts'] <= w1][:12]
        names = dict(machines)
        lines = [f"{_hm(e['ts'])} {names.get(e['machine'], e['machine'])}: {PLAIN_STATE.get(e.get('state'), e.get('state') or 'event')}"
                 f" ({PLAIN_LEVEL.get(e.get('level'), '')})".replace(" ()", "") for e in evs]
        if lines:
            out.append("- events in this window (newest first): " + " | ".join(lines))
    except Exception:                                       # noqa: BLE001
        pass
    return "\n".join(out)


class ChatService:
    def __init__(self, cfg):
        self.cfg = cfg
        self._lock = threading.Lock()          # one model call at a time: a Pi / small PC cannot do more

    # ------------------------------------------------------------------ helpers
    @property
    def enabled(self) -> bool:
        return bool(self.cfg.enabled)

    def _url(self, path: str) -> str:
        return self.cfg.base_url.rstrip("/") + path

    def _call(self, req: urllib.request.Request, timeout: float) -> Any:
        with urllib.request.urlopen(req, timeout=timeout) as r:     # noqa: S310 (URL comes from config, local)
            return json.loads(r.read().decode("utf-8"))

    # ------------------------------------------------------------------ status
    def status(self) -> dict[str, Any]:
        out = {"enabled": self.enabled, "api": self.cfg.api, "model": self.cfg.model, "reachable": False, "model_present": None}
        if not self.enabled:
            return out
        try:
            if self.cfg.api == "ollama":
                d = self._call(urllib.request.Request(self._url("/api/tags")), 2.0)
                names = [m.get("name", "") for m in d.get("models", [])]
                out["reachable"] = True
                want = self.cfg.model
                out["model_present"] = any(n == want or n.split(":")[0] == want.split(":")[0] and ":" not in want for n in names)
            else:
                self._call(urllib.request.Request(self._url("/v1/models")), 2.0)
                out["reachable"] = True
        except Exception as e:                      # noqa: BLE001 - any failure just means "not reachable"
            out["error"] = f"{type(e).__name__}: {e}"[:200]
        return out

    # ------------------------------------------------------------------ chat
    def reply(self, messages: list[dict[str, str]], lang: str, advice: dict[str, Any] | None, history: str = "") -> dict[str, Any]:
        if not self.enabled:
            raise RuntimeError("chat is disabled in config.toml")
        lang = lang if lang in LANG_NAME else "th"
        keep = int(self.cfg.history)
        msgs = [{"role": m["role"], "content": m["content"][:600]} for m in messages[-keep:]]
        system = PERSONA.format(language=LANG_NAME[lang]) + "\n\n" + KNOWLEDGE + "\n\n" + live_block(advice) + ("\n\n" + history if history else "")
        msgs = [dict(m) for m in msgs]
        msgs[-1]["content"] += "\n" + LANG_HINT.get(lang, "") + (" /no_think" if "qwen3" in str(self.cfg.model).lower() else "")
        t0 = time.time()
        if not self._lock.acquire(timeout=5):
            raise RuntimeError("the model is busy, try again in a moment")
        try:
            if self.cfg.api == "ollama":
                body = {"model": self.cfg.model, "stream": False, "think": False, "keep_alive": "30m",
                        "messages": [{"role": "system", "content": system}] + msgs,
                        "options": {"temperature": float(self.cfg.temperature), "num_predict": int(self.cfg.max_tokens)}}
                req = urllib.request.Request(self._url("/api/chat"), data=json.dumps(body).encode(),
                                             headers={"Content-Type": "application/json"})
                d = self._call(req, float(self.cfg.timeout_s))
                text = (d.get("message") or {}).get("content", "")
            else:
                body = {"model": self.cfg.model, "temperature": float(self.cfg.temperature), "max_tokens": int(self.cfg.max_tokens),
                        "messages": [{"role": "system", "content": system}] + msgs}
                req = urllib.request.Request(self._url("/v1/chat/completions"), data=json.dumps(body).encode(),
                                             headers={"Content-Type": "application/json"})
                d = self._call(req, float(self.cfg.timeout_s))
                text = d["choices"][0]["message"]["content"]
        finally:
            self._lock.release()
        text = _strip(text)
        if not text:
            raise RuntimeError("the model returned an empty answer")
        ascii_share = sum(c.isascii() for c in text) / max(len(text), 1)
        if (_LEAK.match(text) and (lang != "en" or len(text) > 280)) or (lang != "en" and ascii_share > 0.8 and len(text) > 40):
            raise RuntimeError("the model answered with its own thinking instead of a reply")
        return {"reply": text, "model": self.cfg.model, "ms": int((time.time() - t0) * 1000)}
