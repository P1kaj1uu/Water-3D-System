"""巡检、检修决策和应急保障等运行管理算法。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Iterable, Sequence

from .models import GateState, InspectionTask, PumpState, WorkOrder


@dataclass(frozen=True, slots=True)
class MaintenanceRule:
    category: str
    cycle_hours: int
    warning_health: float
    critical_health: float
    base_duration_hours: float
    required_team: str
    spare_parts: tuple[str, ...]


MAINTENANCE_RULES = {
    "gate": MaintenanceRule("闸门及启闭机", 720, 94.0, 87.0, 4.0, "机械班组", ("润滑脂", "制动器摩擦片")),
    "pump": MaintenanceRule("水泵机组", 500, 93.0, 85.0, 6.0, "机电班组", ("轴承", "机械密封")),
    "dam": MaintenanceRule("挡水建筑物", 168, 96.0, 90.0, 3.0, "监测班组", ("测缝计附件",)),
}


def priority_score(
    health: float, runtime_ratio: float, open_order_count: int,
    defect_severity: str = "normal", criticality: int = 3,
) -> float:
    """计算 0—100 的检修优先指数，分数越高越应先处理。"""
    defect = {"normal": 0, "minor": 12, "major": 28, "critical": 45}.get(defect_severity, 18)
    health_loss = max(0.0, 100.0 - health) * 1.75
    overdue = max(0.0, runtime_ratio - 0.75) * 24
    workload = min(16, open_order_count * 5)
    importance = max(1, min(5, criticality)) * 3.2
    return round(min(100.0, health_loss + overdue + workload + defect + importance), 1)


def build_maintenance_plan(
    gates: Sequence[GateState], pumps: Sequence[PumpState], orders: Sequence[WorkOrder],
    inspections: Sequence[InspectionTask], now: datetime | None = None,
) -> dict[str, Any]:
    now = now or datetime.now()
    open_orders = [order for order in orders if order.status not in {"completed", "closed"}]
    defect_by_asset: dict[str, str] = {}
    severity_rank = {"normal": 0, "minor": 1, "major": 2, "critical": 3}
    for task in inspections:
        for point in task.points:
            old = defect_by_asset.get(point.asset_id, "normal")
            if severity_rank.get(point.severity, 0) > severity_rank.get(old, 0):
                defect_by_asset[point.asset_id] = point.severity

    candidates: list[dict[str, Any]] = []
    for gate in gates:
        health = round(95.2 - int(gate.gate_id[-1]) * .42 - abs(gate.opening - gate.target_opening) * .08, 1)
        related = sum(order.asset_id == gate.gate_id for order in open_orders)
        score = priority_score(health, .82, related, defect_by_asset.get(gate.gate_id, "normal"), 5)
        candidates.append(_plan_item(gate.gate_id, f"{gate.gate_id} 工作闸门", health, score, "gate", now, related))
    for pump in pumps:
        related = sum(order.asset_id == pump.pump_id for order in open_orders)
        runtime_ratio = (pump.runtime_hours % 500) / 500
        score = priority_score(pump.health_score, runtime_ratio, related, defect_by_asset.get(pump.pump_id, "normal"), 4)
        candidates.append(_plan_item(pump.pump_id, f"{pump.pump_id} 提水泵组", pump.health_score, score, "pump", now, related))
    candidates.sort(key=lambda item: (-item["priority_score"], item["asset_id"]))
    for sequence, item in enumerate(candidates, 1):
        item["sequence"] = sequence
    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "summary": {
            "candidate_count": len(candidates),
            "urgent_count": sum(item["priority"] == "urgent" for item in candidates),
            "planned_labor_hours": round(sum(item["estimated_hours"] for item in candidates[:5]), 1),
            "open_order_count": len(open_orders),
        },
        "items": candidates,
    }


def _plan_item(asset_id: str, name: str, health: float, score: float, kind: str, now: datetime, orders: int) -> dict[str, Any]:
    rule = MAINTENANCE_RULES[kind]
    priority = "urgent" if score >= 65 else "high" if score >= 45 else "normal"
    offset = 1 if priority == "urgent" else 3 if priority == "high" else 7
    reasons = []
    if health < rule.warning_health:
        reasons.append(f"健康度 {health} 低于关注阈值 {rule.warning_health}")
    if orders:
        reasons.append(f"关联 {orders} 张未闭环工单")
    if not reasons:
        reasons.append("按运行周期开展预防性维护")
    return {
        "asset_id": asset_id, "asset_name": name, "health": health,
        "priority_score": score, "priority": priority,
        "suggested_date": (now + timedelta(days=offset)).date().isoformat(),
        "estimated_hours": rule.base_duration_hours + orders * 1.5,
        "team": rule.required_team, "spare_parts": list(rule.spare_parts), "reasons": reasons,
    }


def emergency_readiness(
    scenario: str, online_devices: int, total_devices: int,
    open_alerts: int, available_teams: int = 4,
) -> dict[str, Any]:
    requirements = {
        "gate_jam": (3, 2, ("移动液压泵站", "手动启闭工具", "应急发电车")),
        "power_loss": (2, 2, ("柴油发电机", "UPS 电源", "卫星电话")),
        "extreme_rain": (4, 3, ("冲锋舟", "排水泵", "照明车", "防汛砂石料")),
        "communication_loss": (2, 1, ("卫星电话", "短波电台", "便携中继站")),
    }
    if scenario not in requirements:
        raise ValueError("未知的应急场景")
    team_need, command_posts, materials = requirements[scenario]
    online_rate = online_devices / max(1, total_devices) * 100
    team_rate = min(100.0, available_teams / team_need * 100)
    communication = max(40.0, online_rate - open_alerts * 2.5)
    material_rate = 96.0 if scenario != "extreme_rain" else 88.0
    score = round(team_rate * .30 + communication * .30 + material_rate * .25 + 92 * .15, 1)
    gaps = []
    if available_teams < team_need:
        gaps.append(f"尚缺 {team_need - available_teams} 支应急队伍")
    if online_rate < 99:
        gaps.append("存在离线遥测终端，需启用人工报汛")
    if scenario == "extreme_rain":
        gaps.append("南仓防汛砂石料低于三日连续抢险储备线")
    return {
        "scenario": scenario, "score": score,
        "level": "完备" if score >= 90 else "基本完备" if score >= 75 else "存在缺口",
        "command_posts": command_posts,
        "checks": [
            {"name": "抢险队伍", "value": round(team_rate, 1), "status": "pass" if team_rate >= 100 else "warning"},
            {"name": "通信保障", "value": round(communication, 1), "status": "pass" if communication >= 95 else "warning"},
            {"name": "物资储备", "value": material_rate, "status": "pass" if material_rate >= 90 else "warning"},
            {"name": "预案熟悉度", "value": 92.0, "status": "pass"},
        ],
        "required_materials": list(materials), "gaps": gaps,
        "actions": ["通知当班负责人完成 10 分钟响应确认", "检查备用通信链路", "核对物资领用和回补责任人"],
    }


def summarize_operations(
    telemetry: dict[str, Any], alerts: Iterable[Any], orders: Sequence[WorkOrder],
    inspections: Sequence[InspectionTask], risk: dict[str, Any], quality: dict[str, Any],
) -> dict[str, Any]:
    alerts = list(alerts)
    overdue = [order for order in orders if order.status not in {"completed", "closed"} and order.due_at < datetime.now()]
    active_tasks = [task for task in inspections if task.state.value not in {"completed", "cancelled"}]
    concerns = []
    if telemetry["upstream"] > 171.5:
        concerns.append(f"当前水位超过汛限 {telemetry['upstream'] - 171.5:.2f}m")
    if overdue:
        concerns.append(f"{len(overdue)} 张运维工单已经超期")
    if quality["score"] < 95:
        concerns.append("遥测资料质量未达到优秀标准")
    return {
        "report_date": datetime.now().date().isoformat(),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "headline": f"库水位 {telemetry['upstream']:.2f}m，入库流量 {telemetry['inflow']:.1f}m³/s，总体{risk['level']}",
        "indicators": {
            "water_level": telemetry["upstream"], "inflow": telemetry["inflow"],
            "outflow": telemetry["outflow"], "storage": telemetry["storage"],
            "online_rate": round(telemetry["online_devices"] / telemetry["total_devices"] * 100, 1),
            "data_quality": quality["score"], "risk_score": risk["overall_score"],
        },
        "operations": {
            "open_alerts": sum(not alert.handled for alert in alerts),
            "open_orders": sum(order.status not in {"completed", "closed"} for order in orders),
            "overdue_orders": len(overdue), "active_inspections": len(active_tasks),
            "inspection_defects": sum(task.defect_count for task in inspections),
        },
        "concerns": concerns or ["本日运行指标均处于控制范围"],
        "next_shift": ["持续跟踪上游来水涨势", "复核 G03 启闭机振动频谱", "完成 P03 检修后的空载试运行"],
    }
