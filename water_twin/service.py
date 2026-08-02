"""面向接口层的水利数字孪生应用服务。"""

from __future__ import annotations

import csv
import io
import math
import random
import time
from datetime import datetime
from typing import Any

from .dispatch import compare_schemes
from .hydrology import (
    aggregate_stations,
    forecast_reservoir,
    rainfall_runoff,
    storage_from_level,
    synthesize_rainfall,
)
from .models import CommandState, ReservoirState
from .persistence import LedgerStore
from .quality import diagnose
from .repository import ConflictError, NotFoundError, TwinRepository
from .risk import assess_risk


class ValidationError(ValueError):
    pass


class WaterTwinService:
    def __init__(
        self,
        repository: TwinRepository | None = None,
        ledger: LedgerStore | None = None,
    ) -> None:
        self.repository = repository or TwinRepository()
        self.ledger = ledger or LedgerStore()
        self.started_at = time.time()
        self._forecast_cache: dict[str, tuple[float, dict[str, Any]]] = {}

    def current_state(self) -> ReservoirState:
        now = time.time()
        phase = now / 18
        noise = lambda scale: random.uniform(-scale, scale)
        upstream = 172.42 + math.sin(phase) * 0.13 + noise(0.018)
        inflow = 428 + math.sin(phase * 0.72) * 17 + noise(3)
        outflow = sum(gate.discharge for gate in self.repository.snapshot_gates())
        if outflow < 10:
            outflow = 376 + math.sin(phase * 0.81) * 13 + noise(2)
        return ReservoirState(
            level=round(upstream, 2),
            storage=round(storage_from_level(upstream), 3),
            inflow=round(inflow, 1),
            outflow=round(outflow, 1),
            flood_limit_level=171.50,
            normal_level=175.00,
            dead_level=138.00,
            design_flood_level=179.80,
        )

    def telemetry(self) -> dict[str, Any]:
        state = self.current_state()
        now = time.time()
        phase = now / 18
        gates = self.repository.snapshot_gates()
        pumps = self.repository.snapshot_pumps()
        return {
            "timestamp": int(now * 1000),
            "upstream": state.level,
            "downstream": round(143.18 + math.sin(phase * 1.15) * 0.09, 2),
            "inflow": state.inflow,
            "outflow": state.outflow,
            "rain": round(max(0, 12.6 + math.sin(phase * 0.34) * 4.2), 1),
            "storage": state.storage,
            "capacity": round(state.storage / 10.71 * 100, 1),
            "power": round(128.4 + math.sin(phase * 0.9) * 5.8, 1),
            "quality": round(96.8 + math.sin(phase * 0.6) * 0.7, 1),
            "gate_openings": [gate.opening for gate in gates],
            "gate_targets": [gate.target_opening for gate in gates],
            "pumps": [pump.running for pump in pumps],
            "online_devices": 126,
            "total_devices": 128,
            "weather": {"temperature": 24, "wind": "东南风 2级", "condition": "阵雨转阴"},
            "balance_flow": state.balance_flow,
            "flood_headroom": state.flood_headroom,
        }

    def station_overview(self) -> dict[str, Any]:
        stations = self.repository.snapshot_stations()
        return {
            "summary": aggregate_stations(stations),
            "stations": [station.to_dict() for station in stations],
        }

    def data_quality(self) -> dict[str, Any]:
        return diagnose(self.repository.snapshot_stations()).to_dict()

    def forecast(self, scenario: str = "moderate", hours: int = 24) -> dict[str, Any]:
        if scenario not in {"light", "moderate", "heavy", "extreme"}:
            raise ValidationError("场景必须为 light、moderate、heavy 或 extreme")
        hours = max(6, min(int(hours), 72))
        cache_key = f"{scenario}:{hours}"
        cached = self._forecast_cache.get(cache_key)
        if cached and time.time() - cached[0] < 30:
            return cached[1]
        state = self.current_state()
        rainfall = synthesize_rainfall(hours, scenario)
        points = forecast_reservoir(state, rainfall)
        inflows = [point.inflow for point in points]
        peak_index = inflows.index(max(inflows)) if inflows else 0
        result = {
            "scenario": scenario,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "current": state.to_dict(),
            "summary": {
                "total_rainfall": round(sum(rainfall), 1),
                "peak_inflow": round(max(inflows, default=state.inflow), 1),
                "peak_hour": peak_index + 1,
                "peak_level": round(max((point.level for point in points), default=state.level), 3),
                "confidence": round(max(72.0, 94.0 - hours * 0.18), 1),
            },
            "points": [point.to_dict() for point in points],
        }
        self._forecast_cache[cache_key] = (time.time(), result)
        return result

    def dispatch_schemes(self, scenario: str = "moderate", hours: int = 24) -> dict[str, Any]:
        state = self.current_state()
        rainfall = synthesize_rainfall(hours, scenario)
        inflows = rainfall_runoff(rainfall, baseflow=max(80.0, state.inflow * 0.42))
        schemes = compare_schemes(state, inflows)
        return {
            "scenario": scenario,
            "boundary": {
                "initial_level": state.level,
                "initial_inflow": state.inflow,
                "forecast_rainfall": round(sum(rainfall), 1),
                "downstream_safe_flow": 520.0,
            },
            "recommended_scheme_id": schemes[0].scheme_id if schemes else None,
            "schemes": [scheme.to_dict() for scheme in schemes],
        }

    def scheme_detail(self, scheme_id: str, scenario: str = "moderate") -> dict[str, Any]:
        payload = self.dispatch_schemes(scenario)
        for scheme in payload["schemes"]:
            if scheme["scheme_id"] == scheme_id:
                # Reconstruct a compact command chain from serialized steps.
                steps = scheme["steps"]
                actions = []
                previous = None
                for step in steps:
                    openings = step["gate_openings"]
                    if previous is None or max(abs(a - b) for a, b in zip(openings, previous)) >= 5:
                        actions.append({
                            "sequence": len(actions) + 1,
                            "execute_at_hour": step["hour"],
                            "gate_openings": openings,
                            "expected_outflow": step["outflow"],
                            "verification": "回传偏差 ≤ 1.5%，稳定观察 10 分钟",
                        })
                    previous = openings
                scheme["command_sequence"] = actions
                return scheme
        raise ValidationError(f"调度方案 {scheme_id} 不存在")

    def risk_assessment(self, scenario: str = "moderate") -> dict[str, Any]:
        forecast = self.forecast(scenario)
        schemes = self.dispatch_schemes(scenario)
        recommended = schemes["schemes"][0]
        points = forecast["points"]
        assessment = assess_risk(
            state=self.current_state(),
            forecast_levels=[item["level"] for item in points],
            forecast_inflows=[item["inflow"] for item in points],
            planned_outflows=[item["downstream_flow"] for item in recommended["steps"]],
            pumps=self.repository.snapshot_pumps(),
        )
        return assessment.to_dict()

    def asset_health(self) -> dict[str, Any]:
        pumps = self.repository.snapshot_pumps()
        gates = self.repository.snapshot_gates()
        assets = [
            {"asset_id": "DAM-01", "name": "青峦水库主坝", "category": "挡水建筑物", "health": 98.6, "status": "normal", "inspection_cycle": "每日"},
            {"asset_id": "SPILL-01", "name": "东岸溢洪道", "category": "泄洪建筑物", "health": 95.2, "status": "attention", "inspection_cycle": "每日"},
            {"asset_id": "POWER-01", "name": "坝后电站", "category": "发电建筑物", "health": 96.8, "status": "normal", "inspection_cycle": "每班"},
        ]
        assets.extend({
            "asset_id": gate.gate_id,
            "name": f"{gate.gate_id} 工作闸门",
            "category": "金属结构",
            "health": round(94.8 - int(gate.gate_id[-1]) * 0.35, 1),
            "status": gate.state.value,
            "opening": gate.opening,
        } for gate in gates)
        assets.extend({
            "asset_id": pump.pump_id,
            "name": f"{pump.pump_id} 提水泵组",
            "category": "机电设备",
            "health": pump.health_score,
            "status": pump.state.value,
            "runtime_hours": pump.runtime_hours,
        } for pump in pumps)
        average = sum(item["health"] for item in assets) / len(assets)
        return {
            "summary": {
                "asset_count": 1284,
                "listed_key_assets": len(assets),
                "average_health": round(average, 1),
                "online_rate": 98.4,
                "maintenance_due": 7,
            },
            "assets": assets,
        }

    def list_alerts(self, handled: bool | None = None) -> list[dict[str, Any]]:
        return [item.to_dict() for item in self.repository.list_alerts(handled)]

    def acknowledge_alert(self, alert_id: str, operator: str) -> dict[str, Any]:
        if not operator.strip():
            raise ValidationError("处置人不能为空")
        return self.repository.acknowledge_alert(alert_id, operator.strip()).to_dict()

    def list_work_orders(self, status: str | None = None) -> list[dict[str, Any]]:
        return [item.to_dict() for item in self.repository.list_work_orders(status)]

    def create_work_order(self, payload: dict[str, Any]) -> dict[str, Any]:
        required = ("title", "asset_id", "team")
        missing = [name for name in required if not str(payload.get(name, "")).strip()]
        if missing:
            raise ValidationError(f"缺少字段：{', '.join(missing)}")
        order = self.repository.create_work_order(
            title=str(payload["title"]).strip(),
            asset_id=str(payload["asset_id"]).strip(),
            team=str(payload["team"]).strip(),
            priority=str(payload.get("priority", "normal")),
            due_hours=int(payload.get("due_hours", 24)),
            operator=str(payload.get("operator", "演示管理员")),
        )
        return order.to_dict()

    def update_work_order(self, order_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        order = self.repository.update_work_order(
            order_id=order_id,
            status=str(payload.get("status", "processing")),
            progress=int(payload.get("progress", 0)),
            note=str(payload.get("note", "")),
            operator=str(payload.get("operator", "演示管理员")),
        )
        return order.to_dict()

    def submit_command(self, payload: dict[str, Any]) -> dict[str, Any]:
        command_type = str(payload.get("type", ""))
        if command_type not in {"gate", "pump", "dispatch", "patrol"}:
            raise ValidationError("未知的控制指令类型")
        target = str(payload.get("target") or payload.get("gate") or "SYSTEM")
        operator = str(payload.get("operator", "演示管理员"))
        parameters = dict(payload.get("parameters") or {})
        if command_type == "gate":
            index = payload.get("gate")
            if isinstance(index, int) or (isinstance(index, str) and index.isdigit()):
                target = f"G0{int(index) + 1}"
            opening = float(payload.get("opening", parameters.get("opening", 0)))
            if not 0 <= opening <= 100:
                raise ValidationError("闸门开度必须位于 0—100%")
            parameters["opening"] = opening
        command = self.repository.create_command(command_type, target, parameters, operator)
        return {"ok": True, **command}

    def transition_command(self, command_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            state = CommandState(str(payload.get("state", "")))
        except ValueError as exc:
            raise ValidationError("无效的指令状态") from exc
        operator = str(payload.get("operator", "演示管理员"))
        command = self.repository.transition_command(command_id, state, operator)
        if state is CommandState.COMPLETED and command["type"] == "gate":
            opening = float(dict(command["parameters"]).get("opening", 0))
            gate = self.repository.apply_gate_target(str(command["target"]), opening, operator)
            command["device"] = gate.to_dict()
        return command

    def audit_log(self, limit: int = 50) -> list[dict[str, Any]]:
        return [item.to_dict() for item in self.repository.list_audit(limit)]

    def list_meetings(self, limit: int = 20) -> list[dict[str, Any]]:
        return self.ledger.list_meetings(limit)

    def create_meeting(self, payload: dict[str, Any]) -> dict[str, Any]:
        title = str(payload.get("title", "")).strip()
        attendees_value = payload.get("attendees", [])
        if isinstance(attendees_value, str):
            attendees = [item.strip() for item in attendees_value.replace("，", ",").split(",") if item.strip()]
        elif isinstance(attendees_value, list):
            attendees = [str(item).strip() for item in attendees_value if str(item).strip()]
        else:
            attendees = []
        scenario = str(payload.get("scenario", "moderate"))
        if not title:
            raise ValidationError("会商主题不能为空")
        if len(attendees) < 2:
            raise ValidationError("会商记录至少需要两名参会人员")
        forecast = self.forecast(scenario)
        dispatch = self.dispatch_schemes(scenario)
        risk = self.risk_assessment(scenario)
        recommended = next(
            item for item in dispatch["schemes"]
            if item["scheme_id"] == dispatch["recommended_scheme_id"]
        )
        conclusion = str(payload.get("conclusion", "")).strip()
        if not conclusion:
            conclusion = f"{risk['conclusion']} 推荐采用{recommended['name']}。"
        now = datetime.now()
        meeting = self.ledger.create_meeting({
            "meeting_id": f"MTG-{now:%Y%m%d-%H%M%S-%f}",
            "title": title,
            "scenario": scenario,
            "attendees": attendees,
            "conclusion": conclusion,
            "scheme_id": recommended["scheme_id"],
            "scheme_name": recommended["name"],
            "risk_score": risk["overall_score"],
            "forecast_peak": forecast["summary"]["peak_inflow"],
            "status": "draft",
            "created_by": str(payload.get("operator", attendees[0])),
            "created_at": now.isoformat(timespec="seconds"),
        })
        self.repository.append_audit(
            "create_meeting", meeting["created_by"], meeting["meeting_id"], title
        )
        return meeting

    def sign_meeting(self, meeting_id: str, operator: str) -> dict[str, Any]:
        if not operator.strip():
            raise ValidationError("签发人不能为空")
        try:
            meeting = self.ledger.sign_meeting(meeting_id, operator.strip())
        except KeyError as exc:
            raise NotFoundError(f"会商记录 {meeting_id} 不存在") from exc
        except RuntimeError as exc:
            raise ConflictError(str(exc)) from exc
        self.repository.append_audit("sign_meeting", operator, meeting_id, meeting["title"])
        return meeting

    def meeting_report(self, meeting_id: str) -> bytes:
        try:
            meeting = self.ledger.get_meeting(meeting_id)
        except KeyError as exc:
            raise NotFoundError(f"会商记录 {meeting_id} 不存在") from exc
        status = "已签发" if meeting["status"] == "signed" else "草稿"
        lines = [
            "澜境水库防洪调度会商纪要",
            "=" * 32,
            f"记录编号：{meeting['meeting_id']}",
            f"会商主题：{meeting['title']}",
            f"会商时间：{meeting['created_at']}",
            f"参会人员：{'、'.join(meeting['attendees'])}",
            f"预报场景：{meeting['scenario']}",
            f"预报洪峰：{meeting['forecast_peak']} m³/s",
            f"安全指数：{meeting['risk_score']} 分",
            f"推荐方案：{meeting['scheme_name']}（{meeting['scheme_id']}）",
            "",
            "会商结论：",
            meeting["conclusion"],
            "",
            f"文件状态：{status}",
            f"记录人：{meeting['created_by']}",
            f"签发人：{meeting.get('signed_by') or '未签发'}",
            f"签发时间：{meeting.get('signed_at') or '--'}",
        ]
        return ("\ufeff" + "\r\n".join(lines)).encode("utf-8")

    def list_execution_tickets(self, limit: int = 20) -> list[dict[str, Any]]:
        return self.ledger.list_tickets(limit)

    def create_execution_ticket(self, payload: dict[str, Any]) -> dict[str, Any]:
        scheme_id = str(payload.get("scheme_id", ""))
        scenario = str(payload.get("scenario", "moderate"))
        if not scheme_id:
            raise ValidationError("必须选择调度方案")
        scheme = self.scheme_detail(scheme_id, scenario)
        meeting_id = str(payload.get("meeting_id", "")).strip() or None
        if meeting_id:
            try:
                meeting = self.ledger.get_meeting(meeting_id)
            except KeyError as exc:
                raise NotFoundError(f"会商记录 {meeting_id} 不存在") from exc
            if meeting["status"] != "signed":
                raise ConflictError("会商记录签发后才能生成执行票")
        now = datetime.now()
        ticket = self.ledger.create_ticket({
            "ticket_id": f"OPT-{now:%Y%m%d-%H%M%S-%f}",
            "meeting_id": meeting_id,
            "scheme_id": scheme_id,
            "scheme_name": scheme["name"],
            "state": "prepared",
            "steps": scheme["command_sequence"],
            "current_step": 0,
            "operator": str(payload.get("operator", "运行值班员")),
            "created_at": now.isoformat(timespec="seconds"),
            "updated_at": now.isoformat(timespec="seconds"),
        })
        self.repository.append_audit(
            "create_execution_ticket", ticket["operator"], ticket["ticket_id"], scheme["name"]
        )
        return ticket

    def transition_execution_ticket(self, ticket_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        transitions = {
            "prepared": {"reviewed", "cancelled"},
            "reviewed": {"issued", "cancelled"},
            "issued": {"executing", "cancelled"},
            "executing": {"executing", "completed", "cancelled"},
            "completed": set(),
            "cancelled": set(),
        }
        target = str(payload.get("state", ""))
        operator = str(payload.get("operator", "运行值班员")).strip()
        try:
            current = self.ledger.get_ticket(ticket_id)
        except KeyError as exc:
            raise NotFoundError(f"执行票 {ticket_id} 不存在") from exc
        if target not in transitions.get(current["state"], set()):
            raise ConflictError(f"执行票不能从 {current['state']} 变更为 {target}")
        step = payload.get("current_step")
        if step is not None:
            step = max(0, min(int(step), len(current["steps"])))
        ticket = self.ledger.transition_ticket(ticket_id, target, operator, step)
        self.repository.append_audit(
            "transition_execution_ticket", operator, ticket_id,
            f"{current['state']} -> {target}, step={ticket['current_step']}",
        )
        return ticket

    def export_hydrology_csv(self) -> bytes:
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["测站编码", "测站名称", "类型", "水位(m)", "流量(m³/s)", "雨量(mm)", "数据质量", "更新时间"])
        for station in self.repository.snapshot_stations():
            writer.writerow([
                station.station_id,
                station.station_name,
                station.station_type,
                station.water_level if station.water_level is not None else "",
                station.flow if station.flow is not None else "",
                station.rainfall if station.rainfall is not None else "",
                station.quality,
                station.updated_at.isoformat(timespec="seconds"),
            ])
        return ("\ufeff" + output.getvalue()).encode("utf-8")

    def health(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "version": "2.1.0",
            "uptime": round(time.time() - self.started_at, 1),
            "time": datetime.now().isoformat(timespec="seconds"),
            "components": {
                "telemetry": "healthy",
                "forecast_engine": "healthy",
                "dispatch_engine": "healthy",
                "repository": "healthy",
            },
        }
