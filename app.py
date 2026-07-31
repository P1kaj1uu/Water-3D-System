#!/usr/bin/env python3
"""澜境水利数字孪生大屏 — zero-dependency local web server."""

from __future__ import annotations

import json
import math
import mimetypes
import random
import time
from datetime import datetime
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
STARTED_AT = time.time()


def telemetry() -> dict:
    """Create smooth, realistic demo telemetry around a stable operating point."""
    now = time.time()
    phase = now / 18
    noise = lambda scale: random.uniform(-scale, scale)
    upstream = 172.42 + math.sin(phase) * 0.13 + noise(0.018)
    downstream = 143.18 + math.sin(phase * 1.15) * 0.09 + noise(0.014)
    inflow = 428 + math.sin(phase * 0.72) * 17 + noise(3)
    outflow = 376 + math.sin(phase * 0.81) * 13 + noise(2)
    rain = max(0, 12.6 + math.sin(phase * 0.34) * 4.2 + noise(0.7))
    storage = 8.72 + math.sin(phase * 0.25) * 0.04
    return {
        "timestamp": int(now * 1000),
        "upstream": round(upstream, 2),
        "downstream": round(downstream, 2),
        "inflow": round(inflow, 1),
        "outflow": round(outflow, 1),
        "rain": round(rain, 1),
        "storage": round(storage, 2),
        "capacity": 86.7,
        "power": round(128.4 + math.sin(phase * 0.9) * 5.8 + noise(0.5), 1),
        "quality": round(96.8 + math.sin(phase * 0.6) * 0.7, 1),
        "gate_openings": [
            round(42 + math.sin(phase) * 3, 1),
            round(58 + math.sin(phase * 0.8) * 4, 1),
            round(36 + math.sin(phase * 1.1) * 2, 1),
            0,
            0,
        ],
        "pumps": [True, True, False, True],
        "online_devices": 126,
        "total_devices": 128,
        "weather": {"temperature": 24, "wind": "东南风 2级", "condition": "阵雨转阴"},
    }


ALERTS = [
    {"level": "warning", "site": "青峦支流 S12", "message": "水位上涨速率 0.18m/h", "time": "14:32"},
    {"level": "notice", "site": "溢洪道 G03", "message": "振动传感器数据波动", "time": "14:18"},
    {"level": "handled", "site": "北岸泵站 P02", "message": "通信链路已自动恢复", "time": "13:47"},
]


class Handler(SimpleHTTPRequestHandler):
    server_version = "LanjingTwin/1.0"

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"[{datetime.now():%H:%M:%S}] {fmt % args}")

    def _json(self, payload: dict | list, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        route = urlparse(self.path).path
        if route == "/api/telemetry":
            self._json(telemetry())
            return
        if route == "/api/alerts":
            self._json(ALERTS)
            return
        if route == "/api/health":
            self._json({"status": "ok", "uptime": round(time.time() - STARTED_AT, 1)})
            return
        if route in {"/", "/index.html"}:
            self.path = "/static/index.html"
        elif route.startswith("/static/"):
            self.path = route
        else:
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        return super().do_GET()

    def do_POST(self) -> None:
        route = urlparse(self.path).path
        if route != "/api/command":
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            self._json({"ok": False, "message": "Invalid JSON"}, 400)
            return
        allowed = {"gate", "pump", "dispatch", "patrol"}
        if payload.get("type") not in allowed:
            self._json({"ok": False, "message": "Unknown command"}, 400)
            return
        self._json(
            {
                "ok": True,
                "message": "指令已进入仿真调度队列",
                "command_id": f"CMD-{int(time.time())}",
            }
        )


def main() -> None:
    mimetypes.add_type("text/javascript", ".js")
    host, port = "127.0.0.1", 8000
    print(f"澜境水利数字孪生已启动：http://{host}:{port}")
    ThreadingHTTPServer((host, port), Handler).serve_forever()


if __name__ == "__main__":
    main()
