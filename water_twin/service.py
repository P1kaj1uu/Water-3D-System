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
from .models import (
    CommandState, IncidentAction, IncidentState, InspectionPoint,
    InspectionState, ReservoirState,
)
from .operations import build_maintenance_plan, emergency_readiness, summarize_operations
from .supply import (
    DEFAULT_USERS, SupplyConstraint, allocate_water,
    compare_supply_scenarios, forecast_demands,
)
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

    def list_inspection_tasks(self, state: str | None = None) -> dict[str, Any]:
        if state:
            try:
                InspectionState(state)
            except ValueError as exc:
                raise ValidationError("无效的巡检任务状态") from exc
        tasks = self.repository.list_inspection_tasks(state)
        return {
            "summary": {
                "total": len(tasks),
                "running": sum(task.state is InspectionState.RUNNING for task in tasks),
                "overdue": sum(
                    task.deadline < datetime.now()
                    and task.state not in {InspectionState.COMPLETED, InspectionState.CANCELLED}
                    for task in tasks
                ),
                "defects": sum(task.defect_count for task in tasks),
                "average_progress": round(sum(task.progress for task in tasks) / max(1, len(tasks)), 1),
            },
            "tasks": [task.to_dict() for task in tasks],
        }

    def create_inspection_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        required = ("title", "route_code", "assignee")
        missing = [key for key in required if not str(payload.get(key, "")).strip()]
        if missing:
            raise ValidationError(f"缺少字段：{', '.join(missing)}")
        raw_points = payload.get("points")
        if not isinstance(raw_points, list) or len(raw_points) < 2:
            raise ValidationError("巡检任务至少需要两个检查点")
        if len(raw_points) > 50:
            raise ValidationError("单个任务不能超过 50 个检查点")
        points: list[InspectionPoint] = []
        identifiers: set[str] = set()
        for index, raw in enumerate(raw_points, 1):
            if not isinstance(raw, dict):
                raise ValidationError(f"第 {index} 个检查点格式无效")
            point_id = str(raw.get("point_id") or f"PT-{index:02d}").strip()
            name = str(raw.get("name", "")).strip()
            asset_id = str(raw.get("asset_id", "")).strip()
            if not name or not asset_id:
                raise ValidationError(f"第 {index} 个检查点缺少名称或资产编码")
            if point_id in identifiers:
                raise ValidationError(f"检查点编码 {point_id} 重复")
            identifiers.add(point_id)
            points.append(InspectionPoint(
                point_id=point_id, name=name, asset_id=asset_id,
                method=str(raw.get("method", "人工目视")), required=bool(raw.get("required", True)),
            ))
        duration = int(payload.get("duration_minutes", 60))
        if not 15 <= duration <= 1440:
            raise ValidationError("计划时长必须位于 15—1440 分钟")
        task = self.repository.create_inspection_task(
            str(payload["title"]).strip(), str(payload["route_code"]).strip(),
            str(payload["assignee"]).strip(), str(payload.get("vehicle", "人工巡检")),
            str(payload.get("priority", "normal")), duration, points,
            str(payload.get("operator", "巡检管理员")),
        )
        return task.to_dict()

    def transition_inspection_task(self, task_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            state = InspectionState(str(payload.get("state", "")))
        except ValueError as exc:
            raise ValidationError("无效的巡检任务状态") from exc
        task = self.repository.transition_inspection_task(
            task_id, state, str(payload.get("operator", "巡检负责人")), str(payload.get("note", "")),
        )
        return task.to_dict()

    def record_inspection_point(self, task_id: str, point_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        severity = str(payload.get("severity", "normal"))
        if severity not in {"normal", "minor", "major", "critical"}:
            raise ValidationError("缺陷等级必须为 normal、minor、major 或 critical")
        finding = str(payload.get("finding", "")).strip()
        if not finding:
            raise ValidationError("检查结论不能为空")
        value = payload.get("measured_value")
        measured_value = None if value in (None, "") else float(value)
        operator = str(payload.get("operator", "巡检员"))
        task = self.repository.record_inspection_point(
            task_id, point_id, finding, severity, measured_value,
            str(payload.get("measured_unit", "")), operator,
        )
        generated_order = None
        if severity in {"major", "critical"} and bool(payload.get("create_work_order", True)):
            point = next(item for item in task.points if item.point_id == point_id)
            generated_order = self.repository.create_work_order(
                f"巡检缺陷处置：{point.name}", point.asset_id,
                str(payload.get("team", "工程抢修班")),
                "urgent" if severity == "critical" else "high",
                2 if severity == "critical" else 8, operator,
            ).to_dict()
        result = task.to_dict()
        result["generated_work_order"] = generated_order
        return result

    def maintenance_plan(self) -> dict[str, Any]:
        return build_maintenance_plan(
            self.repository.snapshot_gates(), self.repository.snapshot_pumps(),
            self.repository.list_work_orders(), self.repository.list_inspection_tasks(),
        )

    def emergency_check(self, scenario: str = "extreme_rain") -> dict[str, Any]:
        try:
            return emergency_readiness(
                scenario, 126, 128,
                sum(not item.handled for item in self.repository.list_alerts()),
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

    def supply_demand_forecast(self, days: int = 7, temperature: float = 26.0, rainfall: float = 12.0) -> dict[str, Any]:
        days = max(1, min(int(days), 31))
        if not -20 <= temperature <= 55:
            raise ValidationError("气温超出合理范围")
        if rainfall < 0:
            raise ValidationError("预报降雨量不能为负数")
        points = forecast_demands(DEFAULT_USERS, days, temperature, rainfall)
        return {
            "parameters": {"days": days, "temperature": temperature, "rainfall": rainfall},
            "peak_daily_demand": max((item["total_demand"] for item in points), default=0),
            "average_daily_demand": round(sum(item["total_demand"] for item in points) / days, 2),
            "users": [
                {"code": user.code, "name": user.name, "category": user.category,
                 "baseline_demand": user.demand, "priority": user.priority}
                for user in DEFAULT_USERS
            ],
            "points": points,
        }

    def supply_plan(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        state = self.current_state()
        # 库容单位为亿 m³，此处换算出可纳入短期计划的万 m³ 水量。
        storage_above_dead = max(0, state.storage - storage_from_level(state.dead_level)) * 10_000
        available = float(payload.get("available_water", min(185.0, storage_above_dead * .012)))
        reserve = float(payload.get("reserve_water", 28.0))
        maximum_release = float(payload.get("maximum_daily_release", 165.0))
        ecological_minimum = float(payload.get("ecological_minimum", 15.0))
        if min(available, reserve, maximum_release, ecological_minimum) < 0:
            raise ValidationError("配水约束参数不能为负数")
        raw_demands = payload.get("demands") or {}
        if not isinstance(raw_demands, dict):
            raise ValidationError("demands 必须是按用水户编码组织的对象")
        known = {user.code for user in DEFAULT_USERS}
        unknown = set(raw_demands) - known
        if unknown:
            raise ValidationError(f"未知用水户：{', '.join(sorted(unknown))}")
        demands = {key: float(value) for key, value in raw_demands.items()}
        plan = allocate_water(DEFAULT_USERS, SupplyConstraint(
            available, reserve, maximum_release, ecological_minimum,
            str(payload.get("source_quality", "II类")),
        ), demands)
        plan["generated_at"] = datetime.now().isoformat(timespec="seconds")
        plan["reservoir_level"] = state.level
        return plan

    def compare_supply_plans(self, available: float = 185.0, reserve: float = 28.0, maximum_release: float = 165.0) -> dict[str, Any]:
        if min(available, reserve, maximum_release) < 0:
            raise ValidationError("供水方案边界不能为负数")
        return compare_supply_scenarios(available, reserve, maximum_release)

    def list_incidents(self, state: str | None = None, level: str | None = None) -> dict[str, Any]:
        if state:
            try:
                IncidentState(state)
            except ValueError as exc:
                raise ValidationError("无效的事件状态") from exc
        if level and level not in {"I", "II", "III", "IV"}:
            raise ValidationError("事件等级必须为 I、II、III 或 IV")
        incidents = self.repository.list_incidents(state, level)
        return {
            "summary": {
                "total": len(incidents),
                "active": sum(item.state not in {IncidentState.CLOSED, IncidentState.FALSE_ALARM} for item in incidents),
                "overdue_actions": sum(item.overdue_actions for item in incidents),
                "level_counts": {code: sum(item.level == code for item in incidents) for code in ("I", "II", "III", "IV")},
            },
            "incidents": [item.to_dict() for item in incidents],
        }

    def create_incident(self, payload: dict[str, Any]) -> dict[str, Any]:
        required = ("title", "incident_type", "location", "description", "reporter")
        missing = [key for key in required if not str(payload.get(key, "")).strip()]
        if missing:
            raise ValidationError(f"缺少字段：{', '.join(missing)}")
        level = str(payload.get("level", "IV")).upper()
        if level not in {"I", "II", "III", "IV"}:
            raise ValidationError("事件等级必须为 I、II、III 或 IV")
        templates = {
            "equipment_failure": [("现场安全隔离", "运行班组", 10), ("故障诊断和影响评估", "机电班组", 30), ("制定替代运行方式", "调度值班员", 45)],
            "water_pollution": [("关闭相关取水口", "供水调度组", 5), ("上下游同步采样", "水质监测组", 20), ("通知供水单位切换水源", "应急指挥组", 15)],
            "dam_safety": [("加密工程监测频次", "监测班组", 5), ("现场核查异常部位", "工程管理组", 15), ("评估降低库水位措施", "调度专家组", 30)],
            "communication": [("启用备用通信链路", "通信保障组", 5), ("人工核验关键测站", "水文班组", 20), ("建立定时报汛制度", "运行值班长", 10)],
        }
        incident_type = str(payload["incident_type"])
        if incident_type not in templates:
            raise ValidationError("未知的事件类型")
        actions = [
            IncidentAction(f"A{index:02d}", title, owner, deadline)
            for index, (title, owner, deadline) in enumerate(templates[incident_type], 1)
        ]
        incident = self.repository.create_incident(
            str(payload["title"]).strip(), incident_type, level,
            str(payload.get("source", "人工上报")), str(payload["location"]).strip(),
            str(payload["description"]).strip(), str(payload["reporter"]).strip(),
            str(payload.get("commander", "运行值班长")), actions,
        )
        if bool(payload.get("create_work_order", incident_type == "equipment_failure")):
            self.repository.create_work_order(
                f"事件联动处置：{incident.title}", str(payload.get("asset_id", incident.location)),
                "应急抢修班", "urgent" if level in {"I", "II"} else "high",
                2 if level in {"I", "II"} else 8, incident.reporter,
            )
        return incident.to_dict()

    def transition_incident(self, incident_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            state = IncidentState(str(payload.get("state", "")))
        except ValueError as exc:
            raise ValidationError("无效的事件状态") from exc
        return self.repository.transition_incident(
            incident_id, state, str(payload.get("operator", "应急值班员")),
            str(payload.get("note", "")),
        ).to_dict()

    def complete_incident_action(self, incident_id: str, action_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        result = str(payload.get("result", "")).strip()
        if not result:
            raise ValidationError("必须填写处置结果")
        return self.repository.complete_incident_action(
            incident_id, action_id, str(payload.get("operator", "处置人员")), result,
        ).to_dict()

    def dispatch_incident_resource(self, incident_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        resource_id = str(payload.get("resource_id", "")).strip()
        name = str(payload.get("name", "")).strip()
        quantity = int(payload.get("quantity", 1))
        if not resource_id or not name or not 1 <= quantity <= 999:
            raise ValidationError("资源编码、名称或数量无效")
        return self.repository.dispatch_incident_resource(
            incident_id, resource_id, name, quantity,
            str(payload.get("operator", "应急调度员")),
        ).to_dict()

    def operations_report(self, scenario: str = "moderate") -> dict[str, Any]:
        return summarize_operations(
            self.telemetry(), self.repository.list_alerts(), self.repository.list_work_orders(),
            self.repository.list_inspection_tasks(), self.risk_assessment(scenario), self.data_quality(),
        )

    def operations_overview(self) -> dict[str, Any]:
        """为工程运行专题提供一次请求即可完成首屏渲染的聚合视图。"""
        assets = self.asset_health()
        maintenance = self.maintenance_plan()
        orders = self.repository.list_work_orders()
        inspections = self.repository.list_inspection_tasks()
        incidents = self.repository.list_incidents()
        active_incidents = [
            item for item in incidents
            if item.state not in {IncidentState.CLOSED, IncidentState.FALSE_ALARM}
        ]
        order_statuses = {
            status: sum(order.status == status for order in orders)
            for status in ("pending", "accepted", "processing", "reviewing", "completed", "closed")
        }
        return {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "asset_summary": assets["summary"],
            "maintenance_summary": maintenance["summary"],
            "maintenance_top": maintenance["items"][:5],
            "work_orders": {
                "total": len(orders), "status_counts": order_statuses,
                "overdue": sum(
                    order.due_at < datetime.now() and order.status not in {"completed", "closed"}
                    for order in orders
                ),
                "items": [order.to_dict() for order in orders[:6]],
            },
            "inspections": {
                "active": sum(
                    item.state not in {InspectionState.COMPLETED, InspectionState.CANCELLED}
                    for item in inspections
                ),
                "defects": sum(item.defect_count for item in inspections),
            },
            "incidents": {
                "active": len(active_incidents),
                "overdue_actions": sum(item.overdue_actions for item in active_incidents),
                "items": [item.to_dict() for item in active_incidents[:5]],
            },
        }

    def supply_dashboard(self, days: int = 7) -> dict[str, Any]:
        """组合需水预测、当日配水和三情景比选，供水专题统一使用。"""
        forecast = self.supply_demand_forecast(days)
        plan = self.supply_plan()
        constraint = plan["constraint"]
        scenarios = self.compare_supply_plans(
            float(constraint["available_water"]), float(constraint["reserve_water"]),
            float(constraint["maximum_daily_release"]),
        )
        category_totals: dict[str, dict[str, float]] = {}
        for row in plan["allocations"]:
            category = str(row["category"])
            bucket = category_totals.setdefault(category, {"demand": 0.0, "allocated": 0.0, "shortage": 0.0})
            for field in ("demand", "allocated", "shortage"):
                bucket[field] = round(bucket[field] + float(row[field]), 2)
        return {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "forecast": forecast,
            "today_plan": plan,
            "scenario_comparison": scenarios,
            "category_totals": category_totals,
            "recommendation": (
                "优先保障城乡生活及生态基流，农业用水执行分时轮灌。"
                if plan["summary"]["shortage"] > 0
                else "当前水源能力可满足全部申报需求，维持常规供水计划。"
            ),
        }

    def incident_dashboard(self) -> dict[str, Any]:
        """返回事件指挥台所需的分级统计、超时步骤与最近时间线。"""
        incidents = self.repository.list_incidents()
        active = [item for item in incidents if item.state not in {IncidentState.CLOSED, IncidentState.FALSE_ALARM}]
        overdue = []
        timeline = []
        for incident in active:
            elapsed = (datetime.now() - incident.reported_at).total_seconds() / 60
            for action in incident.actions:
                if action.status == "pending" and elapsed > action.deadline_minutes:
                    overdue.append({
                        "incident_id": incident.incident_id, "incident_title": incident.title,
                        "action_id": action.action_id, "action_title": action.title,
                        "owner": action.owner, "overdue_minutes": round(elapsed - action.deadline_minutes),
                    })
            for event in incident.timeline[-5:]:
                timeline.append({"incident_id": incident.incident_id, **event})
        timeline.sort(key=lambda item: item["time"], reverse=True)
        return {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "summary": {
                "active": len(active), "overdue_actions": len(overdue),
                "resource_count": sum(len(item.resources) for item in active),
                "average_progress": round(sum(item.progress for item in active) / max(1, len(active)), 1),
            },
            "level_counts": {level: sum(item.level == level for item in active) for level in ("I", "II", "III", "IV")},
            "state_counts": {
                state.value: sum(item.state is state for item in active)
                for state in IncidentState
                if state not in {IncidentState.CLOSED, IncidentState.FALSE_ALARM}
            },
            "active_incidents": [item.to_dict() for item in active],
            "overdue_actions": overdue,
            "recent_timeline": timeline[:20],
        }

    def shift_handover(self, outgoing: str = "运行甲值", incoming: str = "运行乙值") -> dict[str, Any]:
        """生成交接班摘要，明确未闭环事项和接班确认清单。"""
        if not outgoing.strip() or not incoming.strip():
            raise ValidationError("交班和接班班组不能为空")
        report = self.operations_report()
        orders = self.repository.list_work_orders()
        incidents = self.repository.list_incidents()
        inspections = self.repository.list_inspection_tasks()
        pending_items = []
        for incident in incidents:
            if incident.state not in {IncidentState.CLOSED, IncidentState.FALSE_ALARM}:
                pending_items.append({
                    "type": "incident", "id": incident.incident_id, "title": incident.title,
                    "owner": incident.commander, "status": incident.state.value,
                    "deadline": "立即跟踪" if incident.overdue_actions else "本班持续跟踪",
                })
        for order in orders:
            if order.status not in {"completed", "closed"}:
                pending_items.append({
                    "type": "work_order", "id": order.order_id, "title": order.title,
                    "owner": order.team, "status": order.status,
                    "deadline": order.due_at.isoformat(timespec="minutes"),
                })
        for task in inspections:
            if task.state not in {InspectionState.COMPLETED, InspectionState.CANCELLED}:
                pending_items.append({
                    "type": "inspection", "id": task.task_id, "title": task.title,
                    "owner": task.assignee, "status": task.state.value,
                    "deadline": task.deadline.isoformat(timespec="minutes"),
                })
        return {
            "handover_id": f"SHIFT-{datetime.now():%Y%m%d-%H%M%S}",
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "outgoing": outgoing.strip(), "incoming": incoming.strip(),
            "operating_summary": report["headline"],
            "key_indicators": report["indicators"],
            "pending_count": len(pending_items), "pending_items": pending_items,
            "confirmations": [
                {"code": "WATER", "label": "核对水位、入出库流量及闸门开度", "required": True},
                {"code": "ALARM", "label": "逐项说明未闭环告警和突发事件", "required": True},
                {"code": "ORDER", "label": "移交在途工单、钥匙及操作票", "required": True},
                {"code": "COMMS", "label": "测试调度电话和备用通信链路", "required": True},
                {"code": "PATROL", "label": "确认巡检终端位置及剩余电量", "required": False},
            ],
            "next_shift": report["next_shift"],
        }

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
            "version": "2.3.0",
            "uptime": round(time.time() - self.started_at, 1),
            "time": datetime.now().isoformat(timespec="seconds"),
            "components": {
                "telemetry": "healthy",
                "forecast_engine": "healthy",
                "dispatch_engine": "healthy",
                "repository": "healthy",
                "inspection_engine": "healthy",
                "operations_engine": "healthy",
                "supply_engine": "healthy",
                "incident_center": "healthy",
            },
        }
