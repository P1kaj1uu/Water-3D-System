"""供水需求预测、多水源约束配水和计划评价。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Sequence


@dataclass(frozen=True, slots=True)
class SupplyUser:
    code: str
    name: str
    category: str
    demand: float
    minimum: float
    priority: int
    loss_rate: float
    unit_benefit: float
    quality_requirement: str = "III类"


@dataclass(frozen=True, slots=True)
class SupplyConstraint:
    available_water: float
    reserve_water: float
    maximum_daily_release: float
    ecological_minimum: float
    source_quality: str = "II类"


DEFAULT_USERS = (
    SupplyUser("DOM-CITY", "青峦城区生活供水", "domestic", 31.5, 29.0, 1, .045, 10.0, "II类"),
    SupplyUser("DOM-RURAL", "沿河乡镇生活供水", "domestic", 12.8, 11.5, 1, .068, 9.6, "II类"),
    SupplyUser("ECO-RIVER", "下游河道生态补水", "ecological", 18.2, 15.0, 1, .015, 8.8, "III类"),
    SupplyUser("IND-PARK", "东岸产业园工业供水", "industrial", 24.6, 17.0, 2, .052, 7.4, "III类"),
    SupplyUser("AGR-NORTH", "北灌区农业供水", "agricultural", 38.0, 18.0, 3, .125, 5.2, "IV类"),
    SupplyUser("AGR-SOUTH", "南谷灌区农业供水", "agricultural", 29.0, 13.0, 3, .142, 4.8, "IV类"),
)


def forecast_demands(
    users: Sequence[SupplyUser], days: int, temperature: float = 26.0,
    rainfall_forecast: float = 12.0, holiday: bool = False,
) -> list[dict[str, Any]]:
    """用可解释的业务系数生成逐日需水预测，单位为万 m³。"""
    result = []
    heat_factor = 1 + max(0.0, temperature - 25) * .012
    rain_relief = min(.38, rainfall_forecast / max(1, days) * .018)
    for day_index in range(days):
        weekday = (date.today() + timedelta(days=day_index)).weekday()
        rows = []
        for user in users:
            factor = heat_factor
            if user.category == "agricultural":
                factor *= 1 - rain_relief
                factor *= 1.08 if day_index < 3 else .96
            elif user.category == "industrial":
                factor *= .88 if weekday >= 5 else 1.03
            elif user.category == "domestic":
                factor *= 1.07 if holiday or weekday >= 5 else 1.0
            else:
                factor = 1.0
            predicted = round(max(user.minimum, user.demand * factor), 2)
            rows.append({"user_code": user.code, "demand": predicted})
        result.append({
            "date": (date.today() + timedelta(days=day_index)).isoformat(),
            "total_demand": round(sum(row["demand"] for row in rows), 2), "users": rows,
        })
    return result


def allocate_water(
    users: Sequence[SupplyUser], constraint: SupplyConstraint,
    demand_overrides: dict[str, float] | None = None,
) -> dict[str, Any]:
    """先保障刚性最低量，再按优先级和边际效益分配剩余水量。"""
    overrides = demand_overrides or {}
    usable = max(0.0, min(
        constraint.maximum_daily_release,
        constraint.available_water - constraint.reserve_water,
    ))
    demands = {user.code: max(0.0, float(overrides.get(user.code, user.demand))) for user in users}
    allocations = {user.code: 0.0 for user in users}
    shortage_reasons: dict[str, str] = {}

    # 生态和生活用水的刚性保障量不能参与经济效益竞争。
    minimums = {
        user.code: min(demands[user.code], max(
            user.minimum,
            constraint.ecological_minimum if user.category == "ecological" else 0.0,
        )) for user in users
    }
    minimum_release = sum(
        minimums[user.code] / max(.01, 1 - user.loss_rate) for user in users
    )
    if minimum_release > usable and minimum_release:
        # 极端缺水时仍按类别优先级顺序分配，不使用简单等比例削减生活用水。
        remaining_release = usable
        for user in sorted(users, key=lambda item: (item.priority, -item.unit_benefit)):
            supplied = min(minimums[user.code], remaining_release * (1 - user.loss_rate))
            allocations[user.code] = supplied
            remaining_release -= supplied / max(.01, 1 - user.loss_rate)
            if supplied < minimums[user.code]:
                shortage_reasons[user.code] = "可供水量不足，刚性需求未完全保障"
    else:
        allocations.update(minimums)
        remaining_release = usable - minimum_release
        candidates = sorted(users, key=lambda item: (item.priority, -item.unit_benefit, item.loss_rate))
        for user in candidates:
            additional = max(0.0, demands[user.code] - allocations[user.code])
            supplied = min(additional, remaining_release * (1 - user.loss_rate))
            allocations[user.code] += supplied
            remaining_release -= supplied / max(.01, 1 - user.loss_rate)
            if supplied < additional:
                shortage_reasons[user.code] = "达到当日可供水上限，执行压减计划"

    rows = []
    gross_release = 0.0
    weighted_benefit = 0.0
    for user in users:
        delivered = allocations[user.code]
        release = delivered / max(.01, 1 - user.loss_rate)
        gross_release += release
        weighted_benefit += delivered * user.unit_benefit
        demand = demands[user.code]
        rows.append({
            "user_code": user.code, "user_name": user.name, "category": user.category,
            "demand": round(demand, 2), "allocated": round(delivered, 2),
            "source_release": round(release, 2), "shortage": round(max(0, demand - delivered), 2),
            "guarantee_rate": round(delivered / max(.01, demand) * 100, 1),
            "conveyance_loss": round(release - delivered, 2),
            "quality_requirement": user.quality_requirement,
            "reason": shortage_reasons.get(user.code, "按计划足额保障"),
        })
    total_demand = sum(demands.values())
    delivered_total = sum(allocations.values())
    return {
        "constraint": {
            "available_water": constraint.available_water, "reserve_water": constraint.reserve_water,
            "maximum_daily_release": constraint.maximum_daily_release,
            "ecological_minimum": constraint.ecological_minimum, "usable_water": round(usable, 2),
            "source_quality": constraint.source_quality,
        },
        "summary": {
            "total_demand": round(total_demand, 2), "allocated": round(delivered_total, 2),
            "gross_release": round(gross_release, 2),
            "shortage": round(max(0, total_demand - delivered_total), 2),
            "guarantee_rate": round(delivered_total / max(.01, total_demand) * 100, 1),
            "conveyance_efficiency": round(delivered_total / max(.01, gross_release) * 100, 1),
            "benefit_score": round(weighted_benefit, 1),
        },
        "allocations": rows,
        "warnings": _allocation_warnings(rows, constraint),
    }


def _allocation_warnings(rows: list[dict[str, Any]], constraint: SupplyConstraint) -> list[str]:
    warnings = []
    for row in rows:
        if row["guarantee_rate"] < 100:
            warnings.append(f"{row['user_name']}缺水 {row['shortage']:.2f} 万m³")
        if row["conveyance_loss"] > 4:
            warnings.append(f"{row['user_name']}输水损失偏高，建议安排渠道巡查")
        if constraint.source_quality == "III类" and row["quality_requirement"] == "II类":
            warnings.append(f"{row['user_name']}需启用深度处理工艺")
    return warnings or ["各用水户保障率及输水损失均处于计划范围"]


def compare_supply_scenarios(
    available_water: float, reserve_water: float, maximum_release: float,
) -> dict[str, Any]:
    scenarios = {
        "normal": {},
        "dry": {"AGR-NORTH": 44.0, "AGR-SOUTH": 35.0},
        "emergency": {"DOM-CITY": 34.0, "DOM-RURAL": 14.0, "IND-PARK": 28.0},
    }
    results = []
    for code, demands in scenarios.items():
        plan = allocate_water(DEFAULT_USERS, SupplyConstraint(
            available_water, reserve_water, maximum_release, 15.0,
        ), demands)
        results.append({"scenario": code, **plan["summary"], "warnings": plan["warnings"]})
    return {"recommended": max(results, key=lambda row: (row["guarantee_rate"], row["benefit_score"]))["scenario"], "scenarios": results}
