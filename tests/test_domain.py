from __future__ import annotations

import unittest

from water_twin.dispatch import (
    DispatchConstraints,
    STRATEGIES,
    compare_schemes,
    distribute_openings,
    gate_capacity,
    openings_flow,
    simulate_scheme,
)
from water_twin.hydrology import (
    aggregate_stations,
    exponential_smooth,
    forecast_reservoir,
    interpolate,
    level_from_storage,
    linear_trend,
    moving_average,
    muskingum_route,
    rainfall_runoff,
    storage_from_level,
    synthesize_rainfall,
)
from water_twin.models import DeviceState, PumpState, ReservoirState, StationReading
from water_twin.risk import assess_risk, status_from_score
from water_twin.supply import (
    DEFAULT_USERS, SupplyConstraint, allocate_water,
    compare_supply_scenarios, forecast_demands,
)


class HydrologyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state = ReservoirState(
            level=172.42,
            storage=8.72,
            inflow=428.0,
            outflow=376.0,
            flood_limit_level=171.5,
            normal_level=175.0,
            dead_level=138.0,
            design_flood_level=179.8,
        )

    def test_interpolate_inside_and_outside_curve(self) -> None:
        points = ((0.0, 0.0), (10.0, 20.0), (20.0, 30.0))
        self.assertAlmostEqual(interpolate(5.0, points), 10.0)
        self.assertAlmostEqual(interpolate(-5.0, points), -10.0)
        self.assertAlmostEqual(interpolate(30.0, points), 40.0)

    def test_level_storage_round_trip(self) -> None:
        for level in (138.0, 151.3, 165.8, 172.42, 179.8):
            storage = storage_from_level(level)
            restored = level_from_storage(storage)
            self.assertAlmostEqual(restored, level, places=6)

    def test_moving_average_keeps_sequence_length(self) -> None:
        result = moving_average([3, 6, 9, 12], window=3)
        self.assertEqual(result, [3.0, 4.5, 6.0, 9.0])

    def test_moving_average_rejects_invalid_window(self) -> None:
        with self.assertRaises(ValueError):
            moving_average([1, 2], window=0)

    def test_exponential_smoothing(self) -> None:
        self.assertEqual(exponential_smooth([], 0.4), [])
        self.assertEqual(exponential_smooth([10, 20], 0.5), [10.0, 15.0])
        with self.assertRaises(ValueError):
            exponential_smooth([1], 1.2)

    def test_linear_trend(self) -> None:
        self.assertAlmostEqual(linear_trend([2, 4, 6, 8]), 2.0)
        self.assertEqual(linear_trend([5]), 0.0)

    def test_rainfall_profile_preserves_total(self) -> None:
        expected = {"light": 18, "moderate": 46, "heavy": 92, "extreme": 168}
        for scenario, total in expected.items():
            rainfall = synthesize_rainfall(24, scenario)
            self.assertEqual(len(rainfall), 24)
            self.assertAlmostEqual(sum(rainfall), total, delta=0.08)

    def test_rainfall_runoff_reacts_to_storm(self) -> None:
        dry = rainfall_runoff([0] * 24)
        storm = rainfall_runoff(synthesize_rainfall(24, "heavy"))
        self.assertGreater(max(storm), max(dry))
        self.assertTrue(all(value >= 0 for value in storm))

    def test_muskingum_route_attenuates_peak(self) -> None:
        inflow = [100, 150, 400, 800, 500, 250, 120]
        routed = muskingum_route(inflow)
        self.assertEqual(len(routed), len(inflow))
        self.assertLess(max(routed), max(inflow))
        self.assertGreater(routed.index(max(routed)), inflow.index(max(inflow)))

    def test_forecast_reservoir_returns_bounds(self) -> None:
        points = forecast_reservoir(self.state, synthesize_rainfall(12, "moderate"))
        self.assertEqual(len(points), 12)
        for point in points:
            self.assertLess(point.lower_bound, point.level)
            self.assertGreater(point.upper_bound, point.level)

    def test_station_aggregation(self) -> None:
        stations = [
            StationReading("A", "甲站", "rain", rainfall=10, quality=100),
            StationReading("B", "乙站", "rain", rainfall=20, quality=90),
        ]
        result = aggregate_stations(stations)
        self.assertEqual(result["station_count"], 2)
        self.assertEqual(result["average_rainfall"], 15)
        self.assertEqual(result["data_completeness"], 95)


class DispatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state = ReservoirState(172.42, 8.72, 428, 376, 171.5, 175, 138, 179.8)
        self.inflow = rainfall_runoff(synthesize_rainfall(24, "heavy"), baseflow=180)

    def test_gate_capacity_monotonic(self) -> None:
        capacities = [gate_capacity(172.4, value) for value in (0, 20, 50, 100)]
        self.assertEqual(capacities[0], 0)
        self.assertEqual(capacities, sorted(capacities))

    def test_opening_change_is_limited(self) -> None:
        old = [42, 58, 36, 0, 0]
        new = distribute_openings(800, 172.4, old, maximum_change=12)
        self.assertTrue(all(abs(a - b) <= 12 for a, b in zip(new, old)))
        self.assertTrue(all(0 <= value <= 100 for value in new))

    def test_openings_flow_sums_all_gates(self) -> None:
        flow = openings_flow([50, 50, 0, 0, 0], 172.4)
        self.assertAlmostEqual(flow, gate_capacity(172.4, 100), places=6)

    def test_scheme_contains_hourly_trace(self) -> None:
        scheme = simulate_scheme(self.state, self.inflow, STRATEGIES[0])
        self.assertEqual(len(scheme.steps), 24)
        self.assertGreaterEqual(scheme.score, 0)
        self.assertLessEqual(scheme.score, 100)
        self.assertTrue(all(len(step.gate_openings) == 5 for step in scheme.steps))

    def test_compare_schemes_sorted_by_score(self) -> None:
        schemes = compare_schemes(self.state, self.inflow, DispatchConstraints())
        self.assertEqual(len(schemes), len(STRATEGIES))
        self.assertEqual([item.score for item in schemes], sorted([item.score for item in schemes], reverse=True))


class RiskTests(unittest.TestCase):
    def test_status_thresholds(self) -> None:
        self.assertEqual(status_from_score(20), "正常")
        self.assertEqual(status_from_score(50), "关注")
        self.assertEqual(status_from_score(70), "较高")
        self.assertEqual(status_from_score(90), "严重")

    def test_assessment_weights_and_score(self) -> None:
        state = ReservoirState(172.4, 8.72, 428, 376, 171.5, 175, 138, 179.8)
        pumps = [PumpState("P01", True, 800, 2.1, 48, 8000, 96, DeviceState.ONLINE)]
        result = assess_risk(
            state,
            [172.4, 172.8, 173.0],
            [428, 510, 620],
            [376, 420, 470],
            pumps,
        )
        self.assertEqual(len(result.factors), 6)
        self.assertAlmostEqual(sum(item.weight for item in result.factors), 1.0)
        self.assertGreaterEqual(result.overall_score, 0)
        self.assertLessEqual(result.overall_score, 100)


class WaterSupplyTests(unittest.TestCase):
    def test_forecast_adjusts_agricultural_demand_for_rainfall(self) -> None:
        dry = forecast_demands(DEFAULT_USERS, 3, rainfall_forecast=0)
        wet = forecast_demands(DEFAULT_USERS, 3, rainfall_forecast=60)
        dry_agriculture = sum(row["demand"] for row in dry[0]["users"] if row["user_code"].startswith("AGR"))
        wet_agriculture = sum(row["demand"] for row in wet[0]["users"] if row["user_code"].startswith("AGR"))
        self.assertGreater(dry_agriculture, wet_agriculture)

    def test_allocation_protects_domestic_and_ecological_minimum(self) -> None:
        plan = allocate_water(DEFAULT_USERS, SupplyConstraint(100, 10, 90, 15))
        by_code = {row["user_code"]: row for row in plan["allocations"]}
        self.assertGreaterEqual(by_code["DOM-CITY"]["allocated"], 29)
        self.assertGreaterEqual(by_code["ECO-RIVER"]["allocated"], 15)
        self.assertGreater(plan["summary"]["shortage"], 0)
        self.assertLessEqual(plan["summary"]["gross_release"], 90.01)

    def test_supply_scenario_comparison(self) -> None:
        result = compare_supply_scenarios(185, 28, 165)
        self.assertEqual(len(result["scenarios"]), 3)
        self.assertIn(result["recommended"], {"normal", "dry", "emergency"})


if __name__ == "__main__":
    unittest.main()
