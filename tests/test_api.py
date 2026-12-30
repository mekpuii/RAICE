import time

import pytest
from fastapi.testclient import TestClient

from app.server import create_app
from conftest import make_cfg

NORMAL = dict(rms_ratio=1.0, impact_rate=2.0, persist=0.0, crest=3.0, current_a=7.0)
SEVERE = dict(rms_ratio=6.0, impact_rate=40.0, persist=0.95, crest=7.0, current_a=7.0)


@pytest.fixture
def client():
    app = create_app(make_cfg(), start_background=False)
    with TestClient(app) as c:
        yield c


def test_index_and_health(client):
    assert client.get("/api/health").json()["ok"] is True
    r = client.get("/")
    assert r.status_code == 200 and "RAICE" in r.text


def test_snapshot_shape(client):
    s = client.get("/api/snapshot").json()
    assert len(s["machines"]) == 2 and "S5" in s["states"] and s["summary"]["unacked"] == 0
    assert any(x["name"] == "mqtt" for x in s["sources"])


def test_ingest_then_events_ack_export(client):
    eng = client.app.state.engine
    t = time.time() - 40
    for i in range(10):
        eng.ingest("vta12-1b", dict(NORMAL), "test", ts=t + i)
    for i in range(10):
        eng.ingest("vta12-1b", dict(SEVERE), "test", ts=t + 10 + i)
    ev = client.get("/api/events?unacked=true").json()["events"]
    assert ev and ev[0]["level"] == "L3"
    r = client.post("/api/ack", json={"event_id": ev[0]["id"], "reason": "screen_torn"})
    assert r.status_code == 200 and r.json()["acked"]
    assert client.post("/api/ack", json={"event_id": 99999, "reason": "x"}).status_code == 404
    assert "screen_torn" in client.get("/api/export/labels.csv").text
    csv = client.get("/api/export/samples.csv?hours=1").text
    assert csv.startswith("ts,machine,rms_ratio")
    h = client.get("/api/history?machine=vta12-1b&seconds=600").json()
    assert len(h["points"]) > 5


def test_cross_origin_post_blocked(client):
    r = client.post("/api/screen_reset", json={"machine": "vta12-1a"}, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    r = client.post("/api/screen_reset", json={"machine": "vta12-1a"}, headers={"Origin": "http://localhost:8765"})
    assert r.status_code == 200


def test_ws_init_and_tick(client):
    with client.websocket_connect("/ws") as ws:
        init = ws.receive_json()
        assert init["type"] == "init" and len(init["snapshot"]["machines"]) == 2
        client.app.state.engine.ingest("vta12-1a", dict(NORMAL), "test")
        msg = ws.receive_json()
        assert msg["type"] == "tick" and msg["machine"] == "vta12-1a"


def test_ws_rejects_foreign_origin(client):
    with pytest.raises(Exception):
        with client.websocket_connect("/ws", headers={"origin": "http://evil.example"}) as ws:
            ws.receive_json()


def test_hwcheck_and_ports_endpoints(client):
    assert "ports" in client.get("/api/ports").json()
    r = client.post("/api/hwcheck/serial").json()
    assert r["kind"] == "serial"
    assert client.post("/api/hwcheck/nope").status_code == 404
    r = client.post("/api/hwcheck/mqtt").json()         # no broker in sandbox -> clean failure, no crash
    assert r["kind"] == "mqtt" or r["ok"] is False


def test_sim_inject_requires_simulator(client):
    r = client.post("/api/sim/inject", json={"machine": "vta12-1a", "scenario": "severe"})
    assert r.status_code == 409


def test_advisor_endpoints(client):
    a = client.get("/api/advice").json()
    assert a["level"] in ("ok", "warn", "critical") and "disclaimer" in a and len(a["machines"]) == 2
    assert client.get("/api/weather").json()["ok"] is False          # weather disabled in tests
    l = client.get("/api/learned").json()
    assert "machines" in l and set(l["machines"]) == {"vta12-1a", "vta12-1b"}
    assert client.post("/api/learned/recompute").status_code == 200
    with client.websocket_connect("/ws") as ws:
        assert "advice" in ws.receive_json()
