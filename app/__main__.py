"""Run the dashboard:  python -m app   (or double-click run.bat on Windows)."""
from __future__ import annotations

import sys
import threading
import webbrowser

import uvicorn

from .config import load_config
from .server import create_app


def main() -> int:
    cfg = load_config()
    host, port = cfg.server.host, int(cfg.server.port)
    if host not in ("127.0.0.1", "localhost", "::1"):
        print(f"[คำเตือน] server.host = {host} จะเปิดแดชบอร์ดให้เครื่องอื่นในเครือข่ายเข้าถึงได้ "
              "และไม่มีระบบล็อกอิน — แนะนำให้ใช้ 127.0.0.1")
    app = create_app(cfg)
    url = f"http://{'127.0.0.1' if host in ('0.0.0.0', '::') else host}:{port}/"
    print(f"RAICE Dashboard → {url}  (กด Ctrl+C เพื่อหยุด)")
    if cfg.server.open_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
