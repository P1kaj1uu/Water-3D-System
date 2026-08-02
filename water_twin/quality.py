"""遥测数据质量诊断。

诊断过程遵循水文自动测报常见检查顺序：完整性、时效性、物理范围、
变化速率和空间一致性。模块不修改原始数据，只输出问题清单和可追溯评分。
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable

from .models import StationReading


@dataclass(slots=True)
class QualityIssue:
    code: str
    station_id: str
    station_name: str
    field: str
    severity: str
    value: float | str | None
    message: str
    suggestion: str

    def to_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "station_id": self.station_id,
            "station_name": self.station_name,
            "field": self.field,
            "severity": self.severity,
            "value": self.value,
            "message": self.message,
            "suggestion": self.suggestion,
        }


@dataclass(slots=True)
class QualityReport:
    score: float
    level: str
    completeness: float
    timeliness: float
    validity: float
    consistency: float
    station_count: int
    issue_count: int
    issues: list[QualityIssue] = field(default_factory=list)
    generated_at: datetime = field(default_factory=datetime.now)

    def to_dict(self) -> dict[str, object]:
        return {
            "score": self.score,
            "level": self.level,
            "completeness": self.completeness,
            "timeliness": self.timeliness,
            "validity": self.validity,
            "consistency": self.consistency,
            "station_count": self.station_count,
            "issue_count": self.issue_count,
            "issues": [issue.to_dict() for issue in self.issues],
            "generated_at": self.generated_at.isoformat(timespec="seconds"),
        }


RANGES = {
    "water_level": (100.0, 220.0),
    "flow": (0.0, 5000.0),
    "rainfall": (0.0, 250.0),
    "temperature": (-35.0, 60.0),
}


EXPECTED_FIELDS = {
    "reservoir": ("water_level", "flow", "rainfall", "temperature"),
    "hydrology": ("water_level", "flow", "rainfall"),
    "rainfall": ("rainfall", "temperature"),
}


def level_from_score(score: float) -> str:
    if score >= 95:
        return "优秀"
    if score >= 85:
        return "良好"
    if score >= 70:
        return "一般"
    return "待整改"


def completeness_check(stations: list[StationReading]) -> tuple[float, list[QualityIssue]]:
    expected_count = 0
    present_count = 0
    issues: list[QualityIssue] = []
    for station in stations:
        fields = EXPECTED_FIELDS.get(station.station_type, ("water_level", "flow", "rainfall"))
        for field_name in fields:
            expected_count += 1
            value = getattr(station, field_name)
            if value is not None:
                present_count += 1
            else:
                issues.append(QualityIssue(
                    code="MISSING_VALUE",
                    station_id=station.station_id,
                    station_name=station.station_name,
                    field=field_name,
                    severity="warning",
                    value=None,
                    message=f"{field_name} 当前时次缺测",
                    suggestion="检查采集器通道和传感器供电，必要时进行人工补测",
                ))
    score = present_count / expected_count * 100 if expected_count else 100.0
    return round(score, 1), issues


def timeliness_check(
    stations: list[StationReading],
    now: datetime,
    warning_minutes: int = 10,
) -> tuple[float, list[QualityIssue]]:
    issues: list[QualityIssue] = []
    timely = 0
    for station in stations:
        delay = max(0.0, (now - station.updated_at).total_seconds() / 60)
        if delay <= warning_minutes:
            timely += 1
            continue
        severity = "critical" if delay > warning_minutes * 3 else "warning"
        issues.append(QualityIssue(
            code="STALE_READING",
            station_id=station.station_id,
            station_name=station.station_name,
            field="updated_at",
            severity=severity,
            value=round(delay, 1),
            message=f"数据已延迟 {delay:.1f} 分钟",
            suggestion="核查遥测链路、边缘网关缓存和中心站时钟同步",
        ))
    score = timely / len(stations) * 100 if stations else 100.0
    return round(score, 1), issues


def range_check(stations: list[StationReading]) -> tuple[float, list[QualityIssue]]:
    checked = 0
    valid = 0
    issues: list[QualityIssue] = []
    for station in stations:
        for field_name, (lower, upper) in RANGES.items():
            value = getattr(station, field_name)
            if value is None:
                continue
            checked += 1
            if lower <= value <= upper:
                valid += 1
                continue
            issues.append(QualityIssue(
                code="OUT_OF_RANGE",
                station_id=station.station_id,
                station_name=station.station_name,
                field=field_name,
                severity="critical",
                value=value,
                message=f"数值超出允许范围 [{lower}, {upper}]",
                suggestion="隔离异常值并与现场仪表或相邻测站进行比对",
            ))
    score = valid / checked * 100 if checked else 100.0
    return round(score, 1), issues


def quality_flag_check(stations: list[StationReading]) -> tuple[float, list[QualityIssue]]:
    issues: list[QualityIssue] = []
    for station in stations:
        if station.quality >= 90:
            continue
        issues.append(QualityIssue(
            code="LOW_QUALITY_FLAG",
            station_id=station.station_id,
            station_name=station.station_name,
            field="quality",
            severity="warning" if station.quality >= 70 else "critical",
            value=station.quality,
            message=f"采集质量标识为 {station.quality}",
            suggestion="复核传感器自诊断码并安排校准",
        ))
    score = statistics.fmean(station.quality for station in stations) if stations else 100.0
    return round(score, 1), issues


def spatial_consistency_check(stations: list[StationReading]) -> tuple[float, list[QualityIssue]]:
    hydro = [station for station in stations if station.flow is not None]
    if len(hydro) < 3:
        return 100.0, []
    flows = [float(station.flow) for station in hydro]
    median = statistics.median(flows)
    deviations = [abs(value - median) for value in flows]
    median_deviation = statistics.median(deviations) or 1.0
    issues: list[QualityIssue] = []
    consistent = 0
    for station, value in zip(hydro, flows):
        robust_z = abs(value - median) / (1.4826 * median_deviation)
        if robust_z <= 3.5:
            consistent += 1
            continue
        issues.append(QualityIssue(
            code="SPATIAL_OUTLIER",
            station_id=station.station_id,
            station_name=station.station_name,
            field="flow",
            severity="notice",
            value=round(value, 2),
            message=f"与相邻站流量中位数偏差较大，稳健 Z 值 {robust_z:.2f}",
            suggestion="结合区间产流和闸坝调度记录判断是否为真实突变",
        ))
    score = consistent / len(hydro) * 100
    return round(score, 1), issues


def diagnose(stations: Iterable[StationReading], now: datetime | None = None) -> QualityReport:
    readings = list(stations)
    reference_time = now or datetime.now()
    completeness, missing = completeness_check(readings)
    timeliness, stale = timeliness_check(readings, reference_time)
    physical_validity, invalid = range_check(readings)
    flag_score, flags = quality_flag_check(readings)
    spatial_score, outliers = spatial_consistency_check(readings)
    validity = physical_validity * 0.7 + flag_score * 0.3
    consistency = spatial_score
    total = completeness * 0.28 + timeliness * 0.24 + validity * 0.28 + consistency * 0.20
    issues = missing + stale + invalid + flags + outliers
    severity_order = {"critical": 0, "warning": 1, "notice": 2}
    issues.sort(key=lambda item: (severity_order.get(item.severity, 9), item.station_id, item.field))
    return QualityReport(
        score=round(total, 1),
        level=level_from_score(total),
        completeness=round(completeness, 1),
        timeliness=round(timeliness, 1),
        validity=round(validity, 1),
        consistency=round(consistency, 1),
        station_count=len(readings),
        issue_count=len(issues),
        issues=issues,
        generated_at=reference_time,
    )
