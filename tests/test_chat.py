"""Chat service: prompt building and API behaviour with a fake local model (no real LLM needed)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from app.chat import ChatService, live_block
from app.config import Section, load_config
from app.server import create_app


class FakeOllama(BaseHTTPRequestHandler):
    seen: list = []

    def log_message(self, *a):  # silence
        pass

    def do_GET(self):
        body = json.dumps({"models": [{"name": "qwen2.5:3b"}]}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        FakeOllama.seen.append(json.loads(self.rfile.read(n)))
        body = json.dumps({"message": {"content": "<think>x</think>ข้าวเต็มเมล็ดคือข้าวที่ยาวอย่างน้อยสามในสี่ส่วน"}}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)


@pytest.fixture()
def fake_server():
    srv = HTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def _cfg(url):
    return Section({"enabled": True, "api": "ollama", "base_url": url, "model": "qwen2.5:3b",
                    "temperature": 0.3, "max_tokens": 100, "timeout_s": 5, "history": 4})


def test_reply_strips_think_and_sends_grounded_prompt(fake_server):
    FakeOllama.seen.clear()
    svc = ChatService(_cfg(fake_server))
    adv = {"level": "warn", "headline": "x", "machines": [{"name": "เครื่อง A", "state": "S4", "action": "inspect_soon", "score": 40, "health": None}], "steps": []}
    out = svc.reply([{"role": "user", "content": "ข้าวหักคืออะไร"}], "th", adv)
    assert out["reply"].startswith("ข้าวเต็มเมล็ด") and "<think>" not in out["reply"]
    sent = FakeOllama.seen[-1]
    assert sent["messages"][0]["role"] == "system" and "เครื่อง A" in sent["messages"][0]["content"]
    assert "Thai" in sent["messages"][0]["content"] and sent["stream"] is False


def test_history_is_trimmed(fake_server):
    FakeOllama.seen.clear()
    svc = ChatService(_cfg(fake_server))
    msgs = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}"} for i in range(9)]
    svc.reply(msgs, "en", None)
    assert len(FakeOllama.seen[-1]["messages"]) == 1 + 4


def test_status_reports_reachable_and_model(fake_server):
    st = ChatService(_cfg(fake_server)).status()
    assert st["reachable"] and st["model_present"]


def test_status_unreachable():
    st = ChatService(_cfg("http://127.0.0.1:9")).status()
    assert st["reachable"] is False


def test_live_block_handles_missing():
    assert "not available" in live_block(None)


def test_api_validation_and_fallback_signal():
    cfg = load_config(); cfg.chat["base_url"] = "http://127.0.0.1:9"
    with TestClient(create_app(cfg, start_background=False)) as c:
        assert c.post("/api/chat", json={"messages": []}).status_code == 400
        assert c.post("/api/chat", json={"messages": [{"role": "system", "content": "x"}]}).status_code == 400
        assert c.post("/api/chat", json={"messages": [{"role": "assistant", "content": "hi"}]}).status_code == 400
        r = c.post("/api/chat", json={"messages": [{"role": "user", "content": "hi"}]})
        assert r.status_code == 503 and "model_unavailable" in r.json()["detail"]
        assert c.get("/api/chat/status").json()["reachable"] is False


def test_strip_markdown_and_answer_tag():
    from app.chat import _strip
    assert _strip("<think>x</think><answer>**ทุกอย่างปกติ**\n- ไม่ต้องทำอะไร</answer>") == "ทุกอย่างปกติ\nไม่ต้องทำอะไร"


def test_live_block_has_no_codes():
    from app.chat import live_block
    t = live_block({"level": "L0", "machines": [{"name": "เครื่อง A", "state": "S3", "health": 95, "action": "run"}], "steps": []})
    assert "running normally" in t and "S3" not in t and "RUN-NORMAL" not in t


def test_reasoning_leak_is_rejected():
    import pytest
    from app.chat import ChatService
    svc = ChatService(_cfg_for_leak())
    with pytest.raises(RuntimeError):
        svc.reply([{"role": "user", "content": "hi"}], "th", None)


def _cfg_for_leak():
    import json, threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            b = json.dumps({"message": {"content": "Okay, the user is asking about the machine status. Let me check the LIVE STATUS block."}}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b)
    srv = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    from app.config import Section
    return Section({"enabled": True, "api": "ollama", "base_url": f"http://127.0.0.1:{srv.server_address[1]}", "model": "qwen3:4b",
                    "temperature": 0.3, "max_tokens": 100, "timeout_s": 5, "history": 8})


def test_history_block_summarises_last_hour(tmp_path):
    import time
    from app.storage import Storage
    from app.chat import history_block
    st = Storage(tmp_path / "t.db")
    now = time.time()
    st.add_state(now - 1800, "A", "S3", "L0", "")
    st.add_state(now - 1200, "A", "S4", "L2", "")
    st.add_state(now - 900, "A", "S3", "L0", "")
    st.add_event(now - 1200, "A", "level", "L2", "S4", "x")
    txt = history_block(st, [("A", "Machine A")], now)
    assert "Machine A, in this window" in txt and "running normally" in txt and "episodes: 1" in txt
    assert "events in this window" in txt and "S4" not in txt


def test_parse_window_min_30_min_and_ranges():
    import time
    from app.chat import parse_window
    now = time.mktime((2026, 12, 1, 20, 40, 0, 0, 0, -1))
    s, e, _ = parse_window("ข้อมูล 20:20 - 20:30", now)
    assert e - s == 1800 and s <= time.mktime((2026, 12, 1, 20, 20, 0, 0, 0, -1)) and e >= time.mktime((2026, 12, 1, 20, 30, 0, 0, 0, -1))
    s, e, _ = parse_window("5 นาทีที่แล้ว", now)
    assert (s, e) == (now - 1800, now)
    s, e, _ = parse_window("last 2 hours", now)
    assert e - s == 7200
    s, e, _ = parse_window("how are you", now)
    assert e - s == 3600
