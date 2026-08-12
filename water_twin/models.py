"""领域对象与序列化约定。

这些对象刻意保持为纯 Python 数据类，便于软著演示环境在不安装数据库、
数值计算库的情况下独立运行，同时也为后续接入真实测站和数据库保留边界。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class AlertLevel(str, Enum):
    INFO = "info"
    NOTICE = "notice"
    WARNING = "warning"
    CRITICAL = "critical"


class DeviceState(str, Enum):
    ONLINE = "online"
    DEGRADED = "degraded"
    OFFLINE = "offline"
    MAINTENANCE = "maintenance"


class CommandState(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    EXECUTING = "executing"
    COMPLETED = "completed"
    REJECTED = "rejected"


class InspectionState(str, Enum):
    PLANNED = "planned"
    ASSIGNED = "assigned"
    RUNNING = "running"
    PAUSED = "paused"
    REVIEWING = "reviewing"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class IncidentState(str, Enum):
    REPORTED = "reported"
    VERIFIED = "verified"
    RESPONDING = "responding"
    CONTROLLED = "controlled"
    RECOVERING = "recovering"
    CLOSED = "closed"
    FALSE_ALARM = "false_alarm"


@dataclass(slots=True)
class TimePoint:
    timestamp: datetime
    value: float
    quality: int = 100

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp.isoformat(timespec="seconds"),
            "value": round(self.value, 4),
            "quality": self.quality,
        }


@dataclass(slots=True)
class StationReading:
    station_id: str
    station_name: str
    station_type: str
    water_level: float | None = None
    flow: float | None = None
    rainfall: float | None = None
    temperature: float | None = None
    trend: float = 0.0
    quality: int = 100
    updated_at: datetime = field(default_factory=datetime.now)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["updated_at"] = self.updated_at.isoformat(timespec="seconds")
        return payload


@dataclass(slots=True)
class ReservoirState:
    level: float
    storage: float
    inflow: float
    outflow: float
    flood_limit_level: float
    normal_level: float
    dead_level: float
    design_flood_level: float
    timestamp: datetime = field(default_factory=datetime.now)

    @property
    def flood_headroom(self) -> float:
        return max(0.0, self.design_flood_level - self.level)

    @property
    def balance_flow(self) -> float:
        return self.inflow - self.outflow

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["timestamp"] = self.timestamp.isoformat(timespec="seconds")
        payload["flood_headroom"] = round(self.flood_headroom, 3)
        payload["balance_flow"] = round(self.balance_flow, 2)
        return payload


@dataclass(slots=True)
class GateState:
    gate_id: str
    opening: float
    target_opening: float
    local_level: float
    discharge: float
    state: DeviceState = DeviceState.ONLINE
    last_action_at: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["state"] = self.state.value
        payload["last_action_at"] = (
            self.last_action_at.isoformat(timespec="seconds")
            if self.last_action_at else None
        )
        return payload


@dataclass(slots=True)
class PumpState:
    pump_id: str
    running: bool
    power_kw: float
    vibration: float
    bearing_temperature: float
    runtime_hours: float
    health_score: float
    state: DeviceState = DeviceState.ONLINE

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["state"] = self.state.value
        return payload


@dataclass(slots=True)
class ForecastPoint:
    timestamp: datetime
    inflow: float
    level: float
    rainfall: float
    lower_bound: float
    upper_bound: float

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["timestamp"] = self.timestamp.isoformat(timespec="seconds")
        return payload


@dataclass(slots=True)
class DispatchStep:
    hour: int
    inflow: float
    outflow: float
    level: float
    storage: float
    gate_openings: list[float]
    downstream_flow: float
    safety_margin: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class DispatchScheme:
    scheme_id: str
    name: str
    strategy: str
    score: float
    peak_level: float
    peak_outflow: float
    reduced_peak: float
    minimum_margin: float
    steps: list[DispatchStep]
    warnings: list[str] = field(default_factory=list)

    def to_dict(self, include_steps: bool = True) -> dict[str, Any]:
        payload = {
            "scheme_id": self.scheme_id,
            "name": self.name,
            "strategy": self.strategy,
            "score": self.score,
            "peak_level": self.peak_level,
            "peak_outflow": self.peak_outflow,
            "reduced_peak": self.reduced_peak,
            "minimum_margin": self.minimum_margin,
            "warnings": self.warnings,
        }
        if include_steps:
            payload["steps"] = [step.to_dict() for step in self.steps]
        return payload


@dataclass(slots=True)
class RiskFactor:
    code: str
    name: str
    score: float
    weight: float
    status: str
    evidence: str
    recommendation: str

    @property
    def weighted_score(self) -> float:
        return self.score * self.weight

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["weighted_score"] = round(self.weighted_score, 2)
        return payload


@dataclass(slots=True)
class RiskAssessment:
    overall_score: float
    level: str
    factors: list[RiskFactor]
    assessed_at: datetime
    conclusion: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "overall_score": self.overall_score,
            "level": self.level,
            "factors": [factor.to_dict() for factor in self.factors],
            "assessed_at": self.assessed_at.isoformat(timespec="seconds"),
            "conclusion": self.conclusion,
        }


@dataclass(slots=True)
class Alert:
    alert_id: str
    level: AlertLevel
    source: str
    title: str
    detail: str
    occurred_at: datetime
    handled: bool = False
    handler: str | None = None
    handled_at: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["level"] = self.level.value
        payload["occurred_at"] = self.occurred_at.isoformat(timespec="seconds")
        payload["handled_at"] = (
            self.handled_at.isoformat(timespec="seconds")
            if self.handled_at else None
        )
        return payload


@dataclass(slots=True)
class WorkOrder:
    order_id: str
    title: str
    asset_id: str
    team: str
    priority: str
    status: str
    created_at: datetime
    due_at: datetime
    progress: int = 0
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["created_at"] = self.created_at.isoformat(timespec="seconds")
        payload["due_at"] = self.due_at.isoformat(timespec="seconds")
        return payload


@dataclass(slots=True)
class InspectionPoint:
    point_id: str
    name: str
    asset_id: str
    method: str
    required: bool = True
    status: str = "pending"
    finding: str = ""
    severity: str = "normal"
    measured_value: float | None = None
    measured_unit: str = ""
    checked_at: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["checked_at"] = (
            self.checked_at.isoformat(timespec="seconds") if self.checked_at else None
        )
        return payload


@dataclass(slots=True)
class InspectionTask:
    task_id: str
    title: str
    route_code: str
    assignee: str
    vehicle: str
    state: InspectionState
    priority: str
    planned_start: datetime
    deadline: datetime
    points: list[InspectionPoint]
    created_by: str
    created_at: datetime = field(default_factory=datetime.now)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    weather_limit: str = "风力不高于 5 级，能见度不低于 1km"
    notes: list[str] = field(default_factory=list)

    @property
    def progress(self) -> int:
        if not self.points:
            return 0
        checked = sum(point.status == "checked" for point in self.points)
        return round(checked / len(self.points) * 100)

    @property
    def defect_count(self) -> int:
        return sum(point.severity != "normal" for point in self.points)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "title": self.title,
            "route_code": self.route_code,
            "assignee": self.assignee,
            "vehicle": self.vehicle,
            "state": self.state.value,
            "priority": self.priority,
            "planned_start": self.planned_start.isoformat(timespec="seconds"),
            "deadline": self.deadline.isoformat(timespec="seconds"),
            "points": [point.to_dict() for point in self.points],
            "created_by": self.created_by,
            "created_at": self.created_at.isoformat(timespec="seconds"),
            "started_at": self.started_at.isoformat(timespec="seconds") if self.started_at else None,
            "finished_at": self.finished_at.isoformat(timespec="seconds") if self.finished_at else None,
            "weather_limit": self.weather_limit,
            "notes": list(self.notes),
            "progress": self.progress,
            "defect_count": self.defect_count,
        }


@dataclass(slots=True)
class IncidentAction:
    action_id: str
    title: str
    owner: str
    deadline_minutes: int
    mandatory: bool = True
    status: str = "pending"
    result: str = ""
    completed_by: str | None = None
    completed_at: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["completed_at"] = (
            self.completed_at.isoformat(timespec="seconds") if self.completed_at else None
        )
        return payload


@dataclass(slots=True)
class Incident:
    incident_id: str
    title: str
    incident_type: str
    level: str
    source: str
    location: str
    description: str
    reporter: str
    commander: str
    state: IncidentState
    occurred_at: datetime
    reported_at: datetime
    actions: list[IncidentAction]
    resources: list[dict[str, Any]] = field(default_factory=list)
    timeline: list[dict[str, str]] = field(default_factory=list)
    controlled_at: datetime | None = None
    closed_at: datetime | None = None
    review_conclusion: str = ""

    @property
    def progress(self) -> int:
        if not self.actions:
            return 0
        completed = sum(action.status in {"completed", "skipped"} for action in self.actions)
        return round(completed / len(self.actions) * 100)

    @property
    def overdue_actions(self) -> int:
        elapsed = (datetime.now() - self.reported_at).total_seconds() / 60
        return sum(
            action.status == "pending" and elapsed > action.deadline_minutes
            for action in self.actions
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "incident_id": self.incident_id, "title": self.title,
            "incident_type": self.incident_type, "level": self.level,
            "source": self.source, "location": self.location,
            "description": self.description, "reporter": self.reporter,
            "commander": self.commander, "state": self.state.value,
            "occurred_at": self.occurred_at.isoformat(timespec="seconds"),
            "reported_at": self.reported_at.isoformat(timespec="seconds"),
            "actions": [action.to_dict() for action in self.actions],
            "resources": [dict(item) for item in self.resources],
            "timeline": [dict(item) for item in self.timeline],
            "controlled_at": self.controlled_at.isoformat(timespec="seconds") if self.controlled_at else None,
            "closed_at": self.closed_at.isoformat(timespec="seconds") if self.closed_at else None,
            "review_conclusion": self.review_conclusion,
            "progress": self.progress, "overdue_actions": self.overdue_actions,
        }


@dataclass(slots=True)
class AuditEntry:
    sequence: int
    action: str
    operator: str
    target: str
    detail: str
    timestamp: datetime
    result: str = "success"

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["timestamp"] = self.timestamp.isoformat(timespec="seconds")
        return payload
