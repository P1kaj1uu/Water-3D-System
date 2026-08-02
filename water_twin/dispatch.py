"""防洪调度方案生成、演算与多目标评分。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from .hydrology import clamp, level_from_storage, muskingum_route
from .models import DispatchScheme, DispatchStep, ReservoirState


@dataclass(frozen=True, slots=True)
class DispatchConstraints:
    flood_limit_level: float = 171.50
    design_flood_level: float = 179.80
    minimum_operating_level: float = 145.00
    downstream_safe_flow: float = 520.0
    maximum_gate_flow: float = 880.0
    maximum_opening_change: float = 18.0
    ecological_flow: float = 42.0
    preferred_level: float = 171.30


@dataclass(frozen=True, slots=True)
class Strategy:
    code: str
    name: str
    target_level: float
    pre_release_ratio: float
    peak_release_ratio: float
    downstream_weight: float
    level_weight: float


STRATEGIES = (
    Strategy("balanced", "均衡泄洪方案", 171.35, 0.42, 0.72, 0.50, 0.50),
    Strategy("pre_release", "预泄腾库方案", 170.95, 0.63, 0.78, 0.38, 0.62),
    Strategy("downstream", "下游安全优先方案", 171.75, 0.32, 0.58, 0.72, 0.28),
    Strategy("power", "发电协同方案", 171.45, 0.48, 0.68, 0.48, 0.52),
)


def gate_capacity(level: float, opening: float, coefficient: float = 0.82) -> float:
    """单孔平板闸门自由出流近似，返回 m³/s。"""
    width = 4.2
    effective_height = 5.4 * clamp(opening, 0.0, 100.0) / 100
    head = max(0.25, level - 143.18)
    flow = coefficient * width * effective_height * math.sqrt(2 * 9.81 * head)
    return max(0.0, flow)


def distribute_openings(
    target_flow: float,
    level: float,
    previous: Sequence[float],
    maximum_change: float = 18.0,
) -> list[float]:
    """将目标泄量分配到五孔闸门，兼顾对称运行和单步变化限制。"""
    previous = list(previous[:5]) + [0.0] * max(0, 5 - len(previous))
    unit_full_flow = max(1.0, gate_capacity(level, 100.0))
    required_total_opening = clamp(target_flow / unit_full_flow * 100, 0, 500)
    # 中孔优先，左右对称，减少坝体不均匀受力。
    priority = (2, 1, 3, 0, 4)
    desired = [0.0] * 5
    remaining = required_total_opening
    for gate_index in priority:
        value = min(100.0, remaining)
        desired[gate_index] = value
        remaining -= value
    openings = []
    for index, old in enumerate(previous):
        lower = max(0.0, old - maximum_change)
        upper = min(100.0, old + maximum_change)
        openings.append(round(clamp(desired[index], lower, upper), 1))
    return openings


def openings_flow(openings: Sequence[float], level: float) -> float:
    return sum(gate_capacity(level, opening) for opening in openings)


def select_target_outflow(
    hour: int,
    inflow: float,
    level: float,
    strategy: Strategy,
    constraints: DispatchConstraints,
) -> float:
    level_error = level - strategy.target_level
    anticipation = 1.0 if hour < 6 else 0.0
    base = constraints.ecological_flow + inflow * strategy.peak_release_ratio
    pre_release = anticipation * inflow * strategy.pre_release_ratio
    correction = max(-80.0, min(260.0, level_error * 210.0))
    target = max(base, pre_release + constraints.ecological_flow) + correction
    if level > constraints.flood_limit_level:
        target += (level - constraints.flood_limit_level) * 95
    return clamp(target, constraints.ecological_flow, constraints.maximum_gate_flow)


def simulate_scheme(
    current: ReservoirState,
    forecast_inflow: Sequence[float],
    strategy: Strategy,
    constraints: DispatchConstraints | None = None,
    initial_openings: Sequence[float] = (42, 58, 36, 0, 0),
) -> DispatchScheme:
    constraints = constraints or DispatchConstraints()
    storage = current.storage
    level = current.level
    openings = list(initial_openings)
    outflows: list[float] = []
    provisional: list[tuple[float, float, float, list[float], float]] = []

    for hour, inflow in enumerate(forecast_inflow):
        target = select_target_outflow(hour, inflow, level, strategy, constraints)
        openings = distribute_openings(
            target,
            level,
            openings,
            constraints.maximum_opening_change,
        )
        hydraulic_flow = openings_flow(openings, level)
        outflow = clamp(
            hydraulic_flow,
            constraints.ecological_flow,
            constraints.maximum_gate_flow,
        )
        storage += (inflow - outflow) * 3600 / 100_000_000
        level = level_from_storage(storage)
        outflows.append(outflow)
        provisional.append((inflow, outflow, storage, openings[:], level))

    downstream = muskingum_route(outflows, initial_outflow=current.outflow * 0.91)
    steps: list[DispatchStep] = []
    for hour, (source, routed) in enumerate(zip(provisional, downstream), start=1):
        inflow, outflow, storage, gate_openings, level = source
        steps.append(DispatchStep(
            hour=hour,
            inflow=round(inflow, 2),
            outflow=round(outflow, 2),
            level=round(level, 3),
            storage=round(storage, 4),
            gate_openings=gate_openings,
            downstream_flow=round(routed, 2),
            safety_margin=round(constraints.downstream_safe_flow - routed, 2),
        ))

    peak_inflow = max(forecast_inflow, default=current.inflow)
    peak_level = max((step.level for step in steps), default=current.level)
    peak_outflow = max((step.outflow for step in steps), default=current.outflow)
    peak_downstream = max((step.downstream_flow for step in steps), default=current.outflow)
    minimum_margin = min((step.safety_margin for step in steps), default=0.0)
    warnings: list[str] = []
    if peak_level > constraints.design_flood_level:
        warnings.append("演算最高水位超过校核洪水位")
    elif peak_level > constraints.flood_limit_level:
        warnings.append("演算时段内水位高于汛限水位")
    if peak_downstream > constraints.downstream_safe_flow:
        warnings.append("下游控制断面流量超过安全泄量")
    if min((step.level for step in steps), default=current.level) < constraints.minimum_operating_level:
        warnings.append("最低运行水位低于机组允许水位")

    level_penalty = max(0.0, peak_level - constraints.preferred_level) * 18
    downstream_penalty = max(0.0, peak_downstream - constraints.downstream_safe_flow) * 0.07
    movement_penalty = sum(
        sum(abs(step.gate_openings[i] - steps[index - 1].gate_openings[i]) for i in range(5))
        for index, step in enumerate(steps[1:], start=1)
    ) / max(1, len(steps)) * 0.025
    flood_reduction = max(0.0, peak_inflow - peak_outflow)
    benefit = min(20.0, flood_reduction / max(1.0, peak_inflow) * 25)
    score = clamp(100 - level_penalty - downstream_penalty - movement_penalty + benefit, 0, 100)
    return DispatchScheme(
        scheme_id=f"SCH-{strategy.code.upper()}",
        name=strategy.name,
        strategy=strategy.code,
        score=round(score, 1),
        peak_level=round(peak_level, 3),
        peak_outflow=round(peak_outflow, 2),
        reduced_peak=round(peak_inflow - peak_outflow, 2),
        minimum_margin=round(minimum_margin, 2),
        steps=steps,
        warnings=warnings,
    )


def compare_schemes(
    current: ReservoirState,
    forecast_inflow: Sequence[float],
    constraints: DispatchConstraints | None = None,
) -> list[DispatchScheme]:
    schemes = [
        simulate_scheme(current, forecast_inflow, strategy, constraints)
        for strategy in STRATEGIES
    ]
    return sorted(schemes, key=lambda item: item.score, reverse=True)


def command_sequence(scheme: DispatchScheme) -> list[dict[str, object]]:
    """从连续演算结果提取可执行的闸门动作节点。"""
    actions: list[dict[str, object]] = []
    previous: list[float] | None = None
    for step in scheme.steps:
        if previous is None:
            changed = True
        else:
            changed = max(abs(a - b) for a, b in zip(step.gate_openings, previous)) >= 5
        if changed:
            actions.append({
                "sequence": len(actions) + 1,
                "execute_at_hour": step.hour,
                "gate_openings": step.gate_openings,
                "expected_outflow": step.outflow,
                "expected_level": step.level,
                "verification": "闸位回传偏差不大于 1.5%，持续观察 10 分钟",
            })
        previous = step.gate_openings
    return actions
