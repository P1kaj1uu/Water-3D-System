#!/usr/bin/env python3
"""澜境水利数字孪生综合态势平台入口。"""

from __future__ import annotations

import json
import mimetypes
import os
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from water_twin.repository import ConflictError, NotFoundError
from water_twin.persistence import LedgerStore
from water_twin.service import ValidationError, WaterTwinService

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
SERVICE = WaterTwinService(ledger=LedgerStore(ROOT / "data" / "lanjing.db"))


class Handler(SimpleHTTPRequestHandler):
    server_version = "LanjingTwin/2.3"

    def log_message(self, fmt: str, *args: object) -> None:
        from datetime import datetime
        print(f"[{datetime.now():%H:%M:%S}] {fmt % args}")

    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "same-origin")
        super().end_headers()

    def _json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _file(self, body: bytes, content_type: str, filename: str) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{filename}")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _payload(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValidationError("Content-Length 无效") from exc
        if length > 1_000_000:
            raise ValidationError("请求体不能超过 1MB")
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValidationError("请求体不是有效 JSON") from exc
        if not isinstance(payload, dict):
            raise ValidationError("请求体必须为 JSON 对象")
        return payload

    def _execute(self, callback: Callable[[], Any], success_status: int = 200) -> None:
        try:
            self._json(callback(), success_status)
        except ValidationError as exc:
            self._json({"ok": False, "error": "validation_error", "message": str(exc)}, 400)
        except NotFoundError as exc:
            self._json({"ok": False, "error": "not_found", "message": str(exc)}, 404)
        except ConflictError as exc:
            self._json({"ok": False, "error": "conflict", "message": str(exc)}, 409)
        except (TypeError, ValueError) as exc:
            self._json({"ok": False, "error": "invalid_parameter", "message": str(exc)}, 400)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        route = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query)
        if route == "/api/telemetry":
            self._json(SERVICE.telemetry())
            return
        if route == "/api/health":
            self._json(SERVICE.health())
            return
        if route == "/api/stations":
            self._json(SERVICE.station_overview())
            return
        if route == "/api/data-quality":
            self._json(SERVICE.data_quality())
            return
        if route == "/api/alerts":
            handled_value = query.get("handled", [None])[0]
            handled = None if handled_value is None else handled_value.lower() == "true"
            self._json(SERVICE.list_alerts(handled))
            return
        if route == "/api/forecast":
            scenario = query.get("scenario", ["moderate"])[0]
            hours = query.get("hours", ["24"])[0]
            self._execute(lambda: SERVICE.forecast(scenario, int(hours)))
            return
        if route == "/api/dispatch/schemes":
            scenario = query.get("scenario", ["moderate"])[0]
            hours = query.get("hours", ["24"])[0]
            self._execute(lambda: SERVICE.dispatch_schemes(scenario, int(hours)))
            return
        if route.startswith("/api/dispatch/schemes/"):
            scheme_id = route.rsplit("/", 1)[-1]
            scenario = query.get("scenario", ["moderate"])[0]
            self._execute(lambda: SERVICE.scheme_detail(scheme_id, scenario))
            return
        if route == "/api/risk-assessment":
            scenario = query.get("scenario", ["moderate"])[0]
            self._execute(lambda: SERVICE.risk_assessment(scenario))
            return
        if route == "/api/assets/health":
            self._json(SERVICE.asset_health())
            return
        if route == "/api/work-orders":
            status = query.get("status", [None])[0]
            self._json(SERVICE.list_work_orders(status))
            return
        if route == "/api/inspections":
            self._execute(lambda: SERVICE.list_inspection_tasks(query.get("state", [None])[0]))
            return
        if route.startswith("/api/inspections/"):
            task_id = route.rsplit("/", 1)[-1]
            self._execute(lambda: SERVICE.repository.get_inspection_task(task_id).to_dict())
            return
        if route == "/api/maintenance/plan":
            self._json(SERVICE.maintenance_plan())
            return
        if route == "/api/emergency/readiness":
            self._execute(lambda: SERVICE.emergency_check(query.get("scenario", ["extreme_rain"])[0]))
            return
        if route == "/api/reports/operations":
            self._execute(lambda: SERVICE.operations_report(query.get("scenario", ["moderate"])[0]))
            return
        if route == "/api/operations/overview":
            self._json(SERVICE.operations_overview())
            return
        if route == "/api/operations/shift-handover":
            self._execute(lambda: SERVICE.shift_handover(
                query.get("outgoing", ["运行甲值"])[0], query.get("incoming", ["运行乙值"])[0],
            ))
            return
        if route == "/api/supply/demand-forecast":
            self._execute(lambda: SERVICE.supply_demand_forecast(
                int(query.get("days", ["7"])[0]), float(query.get("temperature", ["26"])[0]),
                float(query.get("rainfall", ["12"])[0]),
            ))
            return
        if route == "/api/supply/plan":
            self._json(SERVICE.supply_plan())
            return
        if route == "/api/supply/scenarios":
            self._execute(lambda: SERVICE.compare_supply_plans(
                float(query.get("available", ["185"])[0]), float(query.get("reserve", ["28"])[0]),
                float(query.get("maximum_release", ["165"])[0]),
            ))
            return
        if route == "/api/supply/dashboard":
            self._execute(lambda: SERVICE.supply_dashboard(int(query.get("days", ["7"])[0])))
            return
        if route == "/api/incidents":
            self._execute(lambda: SERVICE.list_incidents(
                query.get("state", [None])[0], query.get("level", [None])[0],
            ))
            return
        if route == "/api/incidents/dashboard":
            self._json(SERVICE.incident_dashboard())
            return
        if route.startswith("/api/incidents/"):
            incident_id = route.rsplit("/", 1)[-1]
            self._execute(lambda: SERVICE.repository.get_incident(incident_id).to_dict())
            return
        if route == "/api/audit":
            limit = query.get("limit", ["50"])[0]
            self._execute(lambda: SERVICE.audit_log(int(limit)))
            return
        if route == "/api/meetings":
            limit = query.get("limit", ["20"])[0]
            self._execute(lambda: SERVICE.list_meetings(int(limit)))
            return
        if route.startswith("/api/meetings/") and route.endswith("/report"):
            meeting_id = route.split("/")[-2]
            try:
                body = SERVICE.meeting_report(meeting_id)
                self._file(body, "text/plain; charset=utf-8", f"{meeting_id}.txt")
            except NotFoundError as exc:
                self._json({"ok": False, "error": "not_found", "message": str(exc)}, 404)
            return
        if route == "/api/execution-tickets":
            limit = query.get("limit", ["20"])[0]
            self._execute(lambda: SERVICE.list_execution_tickets(int(limit)))
            return
        if route == "/api/export/hydrology.csv":
            self._file(SERVICE.export_hydrology_csv(), "text/csv; charset=utf-8", "hydrology-report.csv")
            return
        if route in {"/", "/index.html"}:
            self.path = "/static/index.html"
        elif route.startswith("/static/"):
            self.path = route
        else:
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        super().do_GET()

    def do_POST(self) -> None:
        route = urlparse(self.path).path.rstrip("/")
        if route == "/api/command":
            self._execute(lambda: SERVICE.submit_command(self._payload()), HTTPStatus.ACCEPTED)
            return
        if route.startswith("/api/commands/") and route.endswith("/transition"):
            command_id = route.split("/")[-2]
            self._execute(lambda: SERVICE.transition_command(command_id, self._payload()))
            return
        if route.startswith("/api/alerts/") and route.endswith("/acknowledge"):
            alert_id = route.split("/")[-2]
            self._execute(lambda: SERVICE.acknowledge_alert(alert_id, str(self._payload().get("operator", "演示管理员"))))
            return
        if route == "/api/work-orders":
            self._execute(lambda: SERVICE.create_work_order(self._payload()), HTTPStatus.CREATED)
            return
        if route == "/api/inspections":
            self._execute(lambda: SERVICE.create_inspection_task(self._payload()), HTTPStatus.CREATED)
            return
        if route == "/api/supply/plan":
            self._execute(lambda: SERVICE.supply_plan(self._payload()), HTTPStatus.CREATED)
            return
        if route == "/api/incidents":
            self._execute(lambda: SERVICE.create_incident(self._payload()), HTTPStatus.CREATED)
            return
        if route.startswith("/api/incidents/") and route.endswith("/transition"):
            incident_id = route.split("/")[-2]
            self._execute(lambda: SERVICE.transition_incident(incident_id, self._payload()))
            return
        if route.startswith("/api/incidents/") and "/actions/" in route:
            parts = route.split("/")
            self._execute(lambda: SERVICE.complete_incident_action(parts[3], parts[5], self._payload()))
            return
        if route.startswith("/api/incidents/") and route.endswith("/resources"):
            incident_id = route.split("/")[-2]
            self._execute(lambda: SERVICE.dispatch_incident_resource(incident_id, self._payload()), HTTPStatus.CREATED)
            return
        if route.startswith("/api/inspections/") and route.endswith("/transition"):
            task_id = route.split("/")[-2]
            self._execute(lambda: SERVICE.transition_inspection_task(task_id, self._payload()))
            return
        if route.startswith("/api/inspections/") and "/points/" in route:
            parts = route.split("/")
            self._execute(lambda: SERVICE.record_inspection_point(parts[3], parts[5], self._payload()))
            return
        if route == "/api/meetings":
            self._execute(lambda: SERVICE.create_meeting(self._payload()), HTTPStatus.CREATED)
            return
        if route.startswith("/api/meetings/") and route.endswith("/sign"):
            meeting_id = route.split("/")[-2]
            self._execute(lambda: SERVICE.sign_meeting(
                meeting_id, str(self._payload().get("operator", "防洪值班长"))
            ))
            return
        if route == "/api/execution-tickets":
            self._execute(lambda: SERVICE.create_execution_ticket(self._payload()), HTTPStatus.CREATED)
            return
        if route.startswith("/api/execution-tickets/") and route.endswith("/transition"):
            ticket_id = route.split("/")[-2]
            self._execute(lambda: SERVICE.transition_execution_ticket(ticket_id, self._payload()))
            return
        self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def do_PATCH(self) -> None:
        route = urlparse(self.path).path.rstrip("/")
        if route.startswith("/api/work-orders/"):
            order_id = route.rsplit("/", 1)[-1]
            self._execute(lambda: SERVICE.update_work_order(order_id, self._payload()))
            return
        self.send_error(HTTPStatus.NOT_FOUND, "Not found")


def main() -> None:
    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("text/css", ".css")
    host = os.environ.get("WATER_TWIN_HOST", "127.0.0.1")
    try:
        port = int(os.environ.get("WATER_TWIN_PORT", "8000"))
    except ValueError as exc:
        raise SystemExit("WATER_TWIN_PORT 必须是有效端口号") from exc
    if not 1 <= port <= 65535:
        raise SystemExit("WATER_TWIN_PORT 必须位于 1—65535")
    print(f"澜境水利数字孪生 2.3 已启动：http://{host}:{port}")
    print("按 Ctrl+C 停止服务")
    try:
        ThreadingHTTPServer((host, port), Handler).serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止")


if __name__ == "__main__":
    main()
