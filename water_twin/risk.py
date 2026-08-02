"""工程安全、洪水与设备风险评估规则。"""

from __future__ import annotations

from datetime import datetime
from typing import Sequence

from .hydrology import clamp, linear_trend
from .models import PumpState, ReservoirState, RiskAssessment, RiskFactor


def status_from_score(score: float) -> str:
    if score >= 85:
        return "严重"
    if score >= 65:
        return "较高"
    if score >= 40:
        return "关注"
    return "正常"


def flood_level_factor(state: ReservoirState, forecast_levels: Sequence[float]) -> RiskFactor:
    peak = max(forecast_levels, default=state.level)
    span = max(0.1, state.design_flood_level - state.flood_limit_level)
    exceedance = peak - state.flood_limit_level
    score = clamp(28 + exceedance / span * 76, 5, 100)
    return RiskFactor(
        code="FLOOD_LEVEL",
        name="库水位风险",
        score=round(score, 1),
        weight=0.24,
        status=status_from_score(score),
        evidence=f"预报最高水位 {peak:.2f}m，汛限水位 {state.flood_limit_level:.2f}m",
        recommendation="动态复核入库预报，必要时提前预泄腾库",
    )


def inflow_growth_factor(inflows: Sequence[float]) -> RiskFactor:
    trend = linear_trend(inflows[-8:]) if inflows else 0.0
    peak = max(inflows, default=0.0)
    baseline = max(1.0, inflows[0] if inflows else 1.0)
    growth = (peak - baseline) / baseline
    score = clamp(18 + growth * 58 + max(0, trend) * 0.12, 4, 100)
    return RiskFactor(
        code="INFLOW_GROWTH",
        name="洪水涨势风险",
        score=round(score, 1),
        weight=0.18,
        status=status_from_score(score),
        evidence=f"预报洪峰 {peak:.1f}m³/s，近期逐时变化率 {trend:+.1f}m³/s",
        recommendation="加密水文会商频次，关注上游强降雨移动方向",
    )


def downstream_factor(outflows: Sequence[float], safe_flow: float = 520.0) -> RiskFactor:
    peak = max(outflows, default=0.0)
    ratio = peak / max(1.0, safe_flow)
    score = clamp(10 + ratio ** 2 * 48, 5, 100)
    return RiskFactor(
        code="DOWNSTREAM",
        name="下游河道风险",
        score=round(score, 1),
        weight=0.18,
        status=status_from_score(score),
        evidence=f"最大演算流量 {peak:.1f}m³/s，安全泄量 {safe_flow:.1f}m³/s",
        recommendation="超过 80% 安全泄量时提前通知沿线乡镇和涉水作业点",
    )


def seepage_factor(level: float, seepage_pressure: float, drainage_flow: float) -> RiskFactor:
    expected_pressure = max(55.0, (level - 138.0) * 2.35)
    pressure_ratio = seepage_pressure / expected_pressure
    drainage_penalty = max(0.0, drainage_flow - 8.0) * 3.4
    score = clamp(18 + max(0.0, pressure_ratio - 0.85) * 85 + drainage_penalty, 5, 100)
    return RiskFactor(
        code="SEEPAGE",
        name="坝体渗流风险",
        score=round(score, 1),
        weight=0.16,
        status=status_from_score(score),
        evidence=f"代表测点渗压 {seepage_pressure:.1f}kPa，排水量 {drainage_flow:.2f}L/s",
        recommendation="对照同期库水位复核扬压力，检查排水孔通畅情况",
    )


def deformation_factor(displacements: Sequence[float]) -> RiskFactor:
    maximum = max((abs(value) for value in displacements), default=0.0)
    trend = abs(linear_trend(displacements[-10:])) if displacements else 0.0
    score = clamp(12 + maximum * 8.5 + trend * 42, 4, 100)
    return RiskFactor(
        code="DEFORMATION",
        name="坝体变形风险",
        score=round(score, 1),
        weight=0.12,
        status=status_from_score(score),
        evidence=f"最大位移 {maximum:.2f}mm，近期变化率 {trend:.3f}mm/时段",
        recommendation="结合温度效应分离水压分量，持续跟踪异常测点",
    )


def equipment_factor(pumps: Sequence[PumpState]) -> RiskFactor:
    if not pumps:
        score = 50.0
        detail = "暂无机组状态数据"
    else:
        low_health = min(pump.health_score for pump in pumps)
        hot = max(pump.bearing_temperature for pump in pumps)
        vibration = max(pump.vibration for pump in pumps)
        score = clamp((100 - low_health) * 1.4 + max(0, hot - 55) * 2.2 + max(0, vibration - 2.8) * 8, 5, 100)
        detail = f"最低健康度 {low_health:.1f}，最高温度 {hot:.1f}℃，最大振动 {vibration:.2f}mm/s"
    return RiskFactor(
        code="EQUIPMENT",
        name="机电设备风险",
        score=round(score, 1),
        weight=0.12,
        status=status_from_score(score),
        evidence=detail,
        recommendation="对温升和振动同步增长的机组安排停机复核",
    )


def assess_risk(
    state: ReservoirState,
    forecast_levels: Sequence[float],
    forecast_inflows: Sequence[float],
    planned_outflows: Sequence[float],
    pumps: Sequence[PumpState],
    seepage_pressure: float = 82.4,
    drainage_flow: float = 5.7,
    displacements: Sequence[float] = (1.10, 1.14, 1.16, 1.21, 1.26),
) -> RiskAssessment:
    factors = [
        flood_level_factor(state, forecast_levels),
        inflow_growth_factor(forecast_inflows),
        downstream_factor(planned_outflows),
        seepage_factor(state.level, seepage_pressure, drainage_flow),
        deformation_factor(displacements),
        equipment_factor(pumps),
    ]
    raw_risk = sum(factor.weighted_score for factor in factors)
    overall_score = round(clamp(100 - raw_risk, 0, 100), 1)
    if overall_score >= 85:
        level, conclusion = "低风险", "工程整体运行平稳，按常规频次监测。"
    elif overall_score >= 70:
        level, conclusion = "一般风险", "局部指标需要关注，建议加密监测并滚动会商。"
    elif overall_score >= 55:
        level, conclusion = "较高风险", "多项风险出现耦合，应准备执行预泄和现场复核。"
    else:
        level, conclusion = "高风险", "安全裕度不足，建议立即启动防洪调度响应。"
    return RiskAssessment(
        overall_score=overall_score,
        level=level,
        factors=factors,
        assessed_at=datetime.now(),
        conclusion=conclusion,
    )
