"""水文序列处理、洪水预报和库容换算。"""

from __future__ import annotations

import math
import statistics
from datetime import datetime, timedelta
from typing import Iterable, Sequence

from .models import ForecastPoint, ReservoirState, StationReading


# 青峦水库演示用水位—库容曲线，单位分别为 m、亿 m³。
LEVEL_STORAGE_CURVE = (
    (138.0, 1.05),
    (145.0, 2.18),
    (150.0, 3.12),
    (155.0, 4.28),
    (160.0, 5.51),
    (165.0, 6.76),
    (170.0, 8.03),
    (171.5, 8.40),
    (173.0, 8.78),
    (175.0, 9.31),
    (177.0, 9.87),
    (179.8, 10.71),
)


def clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def interpolate(x: float, points: Sequence[tuple[float, float]]) -> float:
    """在单调折线中线性插值，超出范围时使用端点斜率外推。"""
    if len(points) < 2:
        raise ValueError("插值曲线至少需要两个控制点")
    ordered = sorted(points)
    if x <= ordered[0][0]:
        left, right = ordered[0], ordered[1]
    elif x >= ordered[-1][0]:
        left, right = ordered[-2], ordered[-1]
    else:
        left, right = ordered[0], ordered[1]
        for index in range(1, len(ordered)):
            if x <= ordered[index][0]:
                left, right = ordered[index - 1], ordered[index]
                break
    ratio = (x - left[0]) / (right[0] - left[0])
    return left[1] + ratio * (right[1] - left[1])


def storage_from_level(level: float) -> float:
    return interpolate(level, LEVEL_STORAGE_CURVE)


def level_from_storage(storage: float) -> float:
    inverse = tuple((volume, level) for level, volume in LEVEL_STORAGE_CURVE)
    return interpolate(storage, inverse)


def moving_average(values: Sequence[float], window: int = 3) -> list[float]:
    if window < 1:
        raise ValueError("滑动窗口必须大于零")
    result: list[float] = []
    for index in range(len(values)):
        start = max(0, index - window + 1)
        result.append(sum(values[start:index + 1]) / (index - start + 1))
    return result


def exponential_smooth(values: Sequence[float], alpha: float = 0.35) -> list[float]:
    if not 0 < alpha <= 1:
        raise ValueError("平滑系数必须位于 (0, 1]")
    if not values:
        return []
    smoothed = [float(values[0])]
    for value in values[1:]:
        smoothed.append(alpha * value + (1 - alpha) * smoothed[-1])
    return smoothed


def linear_trend(values: Sequence[float]) -> float:
    """返回序列每个采样步的最小二乘变化率。"""
    count = len(values)
    if count < 2:
        return 0.0
    mean_x = (count - 1) / 2
    mean_y = statistics.fmean(values)
    numerator = sum((i - mean_x) * (value - mean_y) for i, value in enumerate(values))
    denominator = sum((i - mean_x) ** 2 for i in range(count))
    return numerator / denominator if denominator else 0.0


def rainfall_runoff(
    rainfall: Sequence[float],
    area_km2: float = 824.0,
    runoff_coefficient: float = 0.58,
    baseflow: float = 176.0,
) -> list[float]:
    """使用分层产流与三角单位线估算逐时入库流量。"""
    if area_km2 <= 0:
        raise ValueError("流域面积必须大于零")
    coefficient = clamp(runoff_coefficient, 0.05, 0.95)
    antecedent = 0.0
    effective: list[float] = []
    for depth in rainfall:
        depth = max(0.0, depth)
        antecedent = antecedent * 0.82 + depth
        saturation = clamp(0.36 + antecedent / 160, 0.36, 0.88)
        initial_loss = 0.8 if antecedent < 18 else 0.25
        effective.append(max(0.0, depth - initial_loss) * coefficient * saturation)

    # 1 mm/h over 1 km² is 0.27778 m³/s; unit hydrograph sums to one.
    unit_hydrograph = (0.08, 0.19, 0.29, 0.23, 0.13, 0.06, 0.02)
    runoff: list[float] = []
    for hour in range(len(effective)):
        response = 0.0
        for lag, weight in enumerate(unit_hydrograph):
            source = hour - lag
            if source >= 0:
                response += effective[source] * weight
        runoff.append(baseflow + response * area_km2 * 0.27778)
    return runoff


def muskingum_route(
    inflow: Sequence[float],
    initial_outflow: float | None = None,
    k_hours: float = 2.2,
    weight: float = 0.18,
    step_hours: float = 1.0,
) -> list[float]:
    """Muskingum 河道演算，用于下游控制断面洪水传播。"""
    if not inflow:
        return []
    denominator = 2 * k_hours * (1 - weight) + step_hours
    c0 = (step_hours - 2 * k_hours * weight) / denominator
    c1 = (step_hours + 2 * k_hours * weight) / denominator
    c2 = (2 * k_hours * (1 - weight) - step_hours) / denominator
    outflow = [initial_outflow if initial_outflow is not None else inflow[0]]
    for index in range(1, len(inflow)):
        routed = c0 * inflow[index] + c1 * inflow[index - 1] + c2 * outflow[-1]
        outflow.append(max(0.0, routed))
    return outflow


def synthesize_rainfall(hours: int, scenario: str = "moderate") -> list[float]:
    profiles = {
        "light": (18.0, 0.38, 7.0),
        "moderate": (46.0, 0.44, 5.5),
        "heavy": (92.0, 0.48, 4.6),
        "extreme": (168.0, 0.52, 3.8),
    }
    total, peak_position, spread = profiles.get(scenario, profiles["moderate"])
    raw = []
    for hour in range(hours):
        distance = hour - max(1, hours * peak_position)
        main = math.exp(-(distance ** 2) / (2 * spread ** 2))
        secondary = 0.28 * math.exp(-((distance + 6) ** 2) / 10)
        raw.append(main + secondary + 0.03)
    factor = total / sum(raw)
    return [round(value * factor, 2) for value in raw]


def forecast_reservoir(
    current: ReservoirState,
    rainfall: Sequence[float],
    planned_outflow: Sequence[float] | None = None,
) -> list[ForecastPoint]:
    inflows = rainfall_runoff(rainfall, baseflow=max(80.0, current.inflow * 0.42))
    outflows = list(planned_outflow or [current.outflow] * len(inflows))
    if len(outflows) < len(inflows):
        outflows.extend([outflows[-1]] * (len(inflows) - len(outflows)))
    storage = current.storage
    now = current.timestamp.replace(minute=0, second=0, microsecond=0)
    result: list[ForecastPoint] = []
    for index, (rain, inflow) in enumerate(zip(rainfall, inflows)):
        outflow = max(0.0, outflows[index])
        # m³/s × 3600s / 1e8 => 亿 m³
        storage += (inflow - outflow) * 3600 / 100_000_000
        level = level_from_storage(storage)
        uncertainty = 0.035 + index * 0.006 + rain * 0.0012
        result.append(ForecastPoint(
            timestamp=now + timedelta(hours=index + 1),
            inflow=round(inflow, 2),
            level=round(level, 3),
            rainfall=round(rain, 2),
            lower_bound=round(level - uncertainty, 3),
            upper_bound=round(level + uncertainty, 3),
        ))
    return result


def aggregate_stations(stations: Iterable[StationReading]) -> dict[str, float | int]:
    readings = list(stations)
    rain = [item.rainfall for item in readings if item.rainfall is not None]
    levels = [item.water_level for item in readings if item.water_level is not None]
    flows = [item.flow for item in readings if item.flow is not None]
    quality = [item.quality for item in readings]
    return {
        "station_count": len(readings),
        "average_rainfall": round(statistics.fmean(rain), 2) if rain else 0.0,
        "maximum_rainfall": round(max(rain), 2) if rain else 0.0,
        "average_level": round(statistics.fmean(levels), 3) if levels else 0.0,
        "total_observed_flow": round(sum(flows), 2),
        "data_completeness": round(statistics.fmean(quality), 2) if quality else 0.0,
    }
