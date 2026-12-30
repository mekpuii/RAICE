"""FastAPI application: REST + WebSocket + static dashboard (local only)."""
from __future__ import annotations

import asyncio
import contextlib
import json
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import Body, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .config import ROOT, Section, load_config, resolve_path
from .advisor import Advisor, WeatherClient
from .chat import ChatService, history_block, parse_window
from .engine import Engine
from .hw import ModbusSource, MqttSource, SerialSource, SimulatorSource, SCENARIOS, SCENARIO_NAMES, list_ports
from .storage import Storage
from .tools.hwcheck import CHECKS

STATIC = ROOT / "static"


class Hub:
    """Fan-out of engine messages to WebSocket clients (thread-safe)."""

    def __init__(self):
        self.loop: asyncio.AbstractEventLoop | None = None
        self.clients: set[asyncio.Queue] = set()

    def push(self, msg: dict[str, Any]) -> None:        # called from any thread
        loop = self.loop
        if not loop or loop.is_closed():
            return
        data = json.dumps(msg, ensure_ascii=False, default=str)
        loop.call_soon_threadsafe(self._fan, data)

    def _fan(self, data: str) -> None:
        for q in list(self.clients):
            try:
                q.put_nowait(data)
            except asyncio.QueueFull:
                self.clients.discard(q)                    # slow client: drop it


def build_sources(cfg: Section, engine: Engine) -> None:
    ids = [m["id"] for m in cfg.machines]
    fm = dict(cfg.field_map)
    engine.register_source(MqttSource("mqtt", dict(cfg.mqtt), engine, bool(cfg.mqtt.enabled), fm, cfg.site.id))
    engine.register_source(SerialSource("serial", dict(cfg.serial), engine, bool(cfg.serial.enabled), fm))
    engine.register_source(ModbusSource("modbus", dict(cfg.modbus), engine, bool(cfg.modbus.enabled)))
    engine.register_source(SimulatorSource("sim", dict(cfg.simulator), engine, ids, bool(cfg.simulator.enabled)))


def create_app(cfg: Section | None = None, start_background: bool = True) -> FastAPI:
    cfg = cfg or load_config()
    hub = Hub()
    storage = Storage(resolve_path(cfg.storage.path) if cfg.storage.path != ":memory:" else ":memory:")
    engine = Engine(cfg, storage)
    engine.add_listener(hub.push)
    weather = WeatherClient(cfg.weather)
    advisor = Advisor(cfg, storage, engine, weather)
    chat = ChatService(cfg.chat)
    build_sources(cfg, engine)
    allowed_hosts = {f"127.0.0.1:{cfg.server.port}", f"localhost:{cfg.server.port}", f"[::1]:{cfg.server.port}",
                     "127.0.0.1", "localhost", "testserver"}

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        hub.loop = asyncio.get_running_loop()
        if start_background:
            engine.start_background()
            if cfg.advisor.enabled:
                advisor.start()
            for s in engine.sources.values():
                if s.enabled:
                    s.start()

        async def periodic():
            while True:
                await asyncio.sleep(2.0)
                snap = engine.snapshot()
                hub.push({"type": "status", "sources": snap["sources"], "summary": snap["summary"],
                          "sim": snap["sim"], "now": snap["now"]})
                if cfg.advisor.enabled:
                    hub.push({"type": "advice", "advice": advisor.advise(snap)})

        task = asyncio.create_task(periodic())
        try:
            yield
        finally:
            task.cancel()
            advisor.stop()
            engine.shutdown()

    app = FastAPI(title="RAICE Dashboard", version=__version__, lifespan=lifespan)
    app.state.engine = engine
    app.state.advisor = advisor
    app.state.weather = weather
    app.state.hub = hub
    app.state.cfg = cfg

    # ---- local-only protection against drive-by POSTs from other web pages ----
    @app.middleware("http")
    async def same_origin_guard(request: Request, call_next):
        if request.method in ("POST", "PUT", "DELETE", "PATCH"):
            origin = request.headers.get("origin")
            if origin and urlparse(origin).netloc not in allowed_hosts:
                return JSONResponse({"detail": "cross-origin request blocked"}, status_code=403)
        return await call_next(request)

    # ---------------- pages ----------------
    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    # ---------------- read APIs ----------------
    @app.get("/api/health")
    async def health():
        return {"ok": True, "version": __version__, "time": time.time()}

    @app.get("/api/snapshot")
    async def snapshot():
        return engine.snapshot()

    @app.get("/api/advice")
    async def advice():
        return advisor.advise(engine.snapshot())

    @app.get("/api/weather")
    async def weather_now():
        return weather.get()

    @app.post("/api/weather/refresh")
    async def weather_refresh():
        return await asyncio.to_thread(weather.refresh)

    @app.get("/api/learned")
    async def learned():
        l = advisor.learned()
        if not l.get("generated_at"):
            await asyncio.to_thread(advisor.learn)
            l = advisor.learned()
        return l

    @app.post("/api/learned/recompute")
    async def learned_recompute():
        return await asyncio.to_thread(advisor.learn)

    @app.get("/api/history")
    async def history(machine: str, seconds: float = Query(300, ge=5, le=86400)):
        if seconds <= 900:
            return {"machine": machine, "points": engine.history(machine, seconds)}
        rows = storage.history(machine, time.time() - seconds, limit=4000)
        return {"machine": machine, "points": [
            {"t": r["ts"], "r": r["rms_ratio"], "i": r["impact_rate"], "c": r["current_a"], "tp": r["temp_c"], "s": r["state"]}
            for r in rows]}

    @app.get("/api/events")
    async def events(limit: int = Query(200, le=2000), machine: str | None = None, level: str | None = None,
                     unacked: bool = False, hours: float | None = None):
        since = time.time() - hours * 3600 if hours else None
        return {"events": storage.events(limit, machine, level, unacked, since)}

    @app.get("/api/sources")
    async def sources():
        out = []
        for s in engine.sources.values():
            d = s.status()
            d["config"] = s.describe()
            out.append(d)
        return {"sources": out}

    @app.get("/api/ports")
    async def ports():
        return {"ports": await asyncio.to_thread(list_ports)}

    @app.get("/api/raw")
    async def raw(limit: int = Query(100, le=500), q: str = ""):
        return {"messages": engine.raw_messages(limit, q)}

    @app.get("/api/config")
    async def config_view():
        c = cfg
        return {
            "site": c.site, "machines": c.machines, "analytics": c.analytics,
            "mqtt": {k: v for k, v in c.mqtt.items() if k != "password"},
            "serial": c.serial, "modbus": c.modbus, "simulator": c.simulator,
            "scenarios": [{"id": s, "name": SCENARIO_NAMES[s]} for s in SCENARIOS],
            "version": __version__,
        }

    # ---------------- write APIs ----------------
    @app.post("/api/ack")
    async def ack(body: dict = Body(...)):
        reason = str(body.get("reason") or "other")
        res = engine.ack(reason, str(body.get("by") or "operator"), str(body.get("note") or ""),
                         event_id=body.get("event_id"), machine=body.get("machine"))
        if not res["acked"]:
            raise HTTPException(404, "ไม่พบเหตุการณ์ที่ต้องรับทราบ")
        return res

    @app.post("/api/screen_reset")
    async def screen_reset(body: dict = Body(...)):
        if not engine.reset_screen(str(body.get("machine"))):
            raise HTTPException(404, "ไม่พบเครื่อง")
        return {"ok": True}

    @app.post("/api/sources/{name}/{action}")
    async def source_action(name: str, action: str):
        s = engine.sources.get(name)
        if not s:
            raise HTTPException(404, "ไม่พบ source")
        if action == "start":
            s.enabled = True
            await asyncio.to_thread(s.start)
        elif action == "stop":
            await asyncio.to_thread(s.stop)
            s.enabled = False
            s._set("disabled", "ปิดโดยผู้ใช้")
        elif action == "restart":
            await asyncio.to_thread(s.restart)
        else:
            raise HTTPException(400, "action ต้องเป็น start|stop|restart")
        return s.status()

    @app.post("/api/hwcheck/{kind}")
    async def hwcheck(kind: str):
        fn = CHECKS.get(kind)
        if not fn:
            raise HTTPException(404, "ไม่รู้จักชนิด")
        return await asyncio.to_thread(fn, cfg)

    @app.post("/api/sim/inject")
    async def sim_inject(body: dict = Body(...)):
        sim = engine.sources.get("sim")
        if not sim or sim.status()["state"] != "connected":
            raise HTTPException(409, "ตัวจำลองไม่ได้เปิดอยู่")
        ok = sim.inject(str(body.get("machine")), str(body.get("scenario")), float(body.get("seconds") or 20))
        if not ok:
            raise HTTPException(400, "เครื่องหรือ scenario ไม่ถูกต้อง")
        return {"ok": True}

    # ---------------- pumpkin chat (local model) ----------------
    @app.get("/api/chat/status")
    async def chat_status():
        return await asyncio.to_thread(chat.status)

    @app.post("/api/chat")
    async def chat_post(body: dict = Body(...)):
        raw = body.get("messages")
        if not isinstance(raw, list) or not raw or len(raw) > 40:
            raise HTTPException(400, "messages must be a non-empty list")
        msgs = []
        for m in raw:
            if not isinstance(m, dict) or m.get("role") not in ("user", "assistant") or not isinstance(m.get("content"), str):
                raise HTTPException(400, "bad message")
            if m["content"].strip():
                msgs.append({"role": m["role"], "content": m["content"].strip()})
        if not msgs or msgs[-1]["role"] != "user":
            raise HTTPException(400, "last message must be from the user")
        try:
            adv = advisor.advise(engine.snapshot()) if cfg.advisor.enabled else None
        except Exception:                                   # noqa: BLE001 - chat still works without live status
            adv = None
        try:
            hist = history_block(storage, [(m.id, m.name) for m in engine.machines.values()], window=parse_window(msgs[-1]["content"]))
        except Exception:                                   # noqa: BLE001
            hist = ""
        try:
            return await asyncio.to_thread(chat.reply, msgs, str(body.get("lang") or "th"), adv, hist)
        except Exception as e:                              # noqa: BLE001 - the UI falls back to ready-made answers
            raise HTTPException(503, f"model_unavailable: {type(e).__name__}: {e}"[:300])

    # ---------------- exports ----------------
    @app.get("/api/export/samples.csv")
    async def export_samples(machine: str | None = None, hours: float = Query(24, gt=0, le=24 * 30)):
        now = time.time()
        gen = storage.export_samples(machine, now - hours * 3600, now)
        return StreamingResponse(gen, media_type="text/csv; charset=utf-8",
                                 headers={"Content-Disposition": 'attachment; filename="riceflow_samples.csv"'})

    @app.get("/api/export/labels.csv")
    async def export_labels():
        return PlainTextResponse(storage.export_labels(), media_type="text/csv; charset=utf-8",
                                 headers={"Content-Disposition": 'attachment; filename="riceflow_labels.csv"'})

    # ---------------- websocket ----------------
    @app.websocket("/ws")
    async def ws(websocket: WebSocket):
        origin = websocket.headers.get("origin")
        if origin and urlparse(origin).netloc not in allowed_hosts:
            await websocket.close(code=1008)
            return
        await websocket.accept()
        q: asyncio.Queue = asyncio.Queue(maxsize=2000)
        hub.clients.add(q)
        try:
            snap = engine.snapshot()
            hist = {m["id"]: engine.history(m["id"], 600) for m in snap["machines"]}
            await websocket.send_text(json.dumps({"type": "init", "snapshot": snap, "history": hist,
                                                  "advice": advisor.advise(snap) if cfg.advisor.enabled else None},
                                                 ensure_ascii=False, default=str))

            async def reader():
                while True:
                    await websocket.receive_text()          # ignore client messages; detect disconnect

            rtask = asyncio.create_task(reader())
            try:
                while True:
                    get = asyncio.create_task(q.get())
                    done, _ = await asyncio.wait({get, rtask}, return_when=asyncio.FIRST_COMPLETED)
                    if rtask in done:
                        get.cancel()
                        break
                    await websocket.send_text(get.result())
            finally:
                rtask.cancel()
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            hub.clients.discard(q)

    return app
