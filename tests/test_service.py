from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from water_twin.models import CommandState, StationReading
from water_twin.persistence import LedgerStore
from water_twin.quality import diagnose, level_from_score
from water_twin.repository import ConflictError, NotFoundError, TwinRepository
from water_twin.service import ValidationError, WaterTwinService


class RepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repository = TwinRepository()

    def test_alert_can_be_acknowledged_once(self) -> None:
        alert = self.repository.acknowledge_alert("ALT-20260729-001", "值班员")
        self.assertTrue(alert.handled)
        self.assertEqual(alert.handler, "值班员")
        with self.assertRaises(ConflictError):
            self.repository.acknowledge_alert("ALT-20260729-001", "复核员")

    def test_unknown_alert_raises_not_found(self) -> None:
        with self.assertRaises(NotFoundError):
            self.repository.acknowledge_alert("ALT-NOT-FOUND", "值班员")

    def test_work_order_lifecycle(self) -> None:
        created = self.repository.create_work_order("检查闸门", "G01", "机械班", "high", 12, "调度员")
        self.assertEqual(created.status, "pending")
        updated = self.repository.update_work_order(created.order_id, "processing", 40, "现场检查中", "检修员")
        self.assertEqual(updated.progress, 40)
        self.assertEqual(len(updated.notes), 1)

    def test_command_transition_state_machine(self) -> None:
        command = self.repository.create_command("gate", "G01", {"opening": 50}, "调度员")
        command_id = str(command["command_id"])
        approved = self.repository.transition_command(command_id, CommandState.APPROVED, "复核员")
        self.assertEqual(approved["state"], "approved")
        executing = self.repository.transition_command(command_id, CommandState.EXECUTING, "调度员")
        self.assertEqual(executing["state"], "executing")
        completed = self.repository.transition_command(command_id, CommandState.COMPLETED, "调度员")
        self.assertEqual(completed["state"], "completed")
        with self.assertRaises(ConflictError):
            self.repository.transition_command(command_id, CommandState.APPROVED, "复核员")

    def test_audit_log_uses_reverse_chronological_order(self) -> None:
        self.repository.append_audit("first", "甲", "A", "第一条")
        self.repository.append_audit("second", "乙", "B", "第二条")
        entries = self.repository.list_audit(2)
        self.assertEqual(entries[0].action, "second")
        self.assertEqual(entries[1].action, "first")


class ServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.service = WaterTwinService()

    def test_telemetry_contract(self) -> None:
        data = self.service.telemetry()
        required = {"timestamp", "upstream", "inflow", "outflow", "storage", "gate_openings", "pumps"}
        self.assertTrue(required.issubset(data))
        self.assertEqual(len(data["gate_openings"]), 5)
        self.assertEqual(len(data["pumps"]), 4)

    def test_forecast_validates_scenario_and_hours(self) -> None:
        with self.assertRaises(ValidationError):
            self.service.forecast("unknown")
        result = self.service.forecast("moderate", 200)
        self.assertEqual(len(result["points"]), 72)

    def test_dispatch_has_recommended_scheme(self) -> None:
        result = self.service.dispatch_schemes("moderate", 12)
        identifiers = [item["scheme_id"] for item in result["schemes"]]
        self.assertIn(result["recommended_scheme_id"], identifiers)
        self.assertTrue(all(len(item["steps"]) == 12 for item in result["schemes"]))

    def test_risk_assessment_contract(self) -> None:
        result = self.service.risk_assessment("heavy")
        self.assertIn(result["level"], {"低风险", "一般风险", "较高风险", "高风险"})
        self.assertEqual(len(result["factors"]), 6)

    def test_command_validation(self) -> None:
        with self.assertRaises(ValidationError):
            self.service.submit_command({"type": "unknown"})
        with self.assertRaises(ValidationError):
            self.service.submit_command({"type": "gate", "gate": 0, "opening": 120})

    def test_gate_command_full_lifecycle_updates_device(self) -> None:
        submitted = self.service.submit_command({"type": "gate", "gate": 0, "opening": 51})
        command_id = submitted["command_id"]
        self.service.transition_command(command_id, {"state": "approved", "operator": "复核员"})
        self.service.transition_command(command_id, {"state": "executing", "operator": "调度员"})
        completed = self.service.transition_command(command_id, {"state": "completed", "operator": "调度员"})
        self.assertEqual(completed["device"]["gate_id"], "G01")
        self.assertEqual(completed["device"]["opening"], 51)

    def test_create_and_update_work_order(self) -> None:
        order = self.service.create_work_order({
            "title": "复核坝肩位移点",
            "asset_id": "D08",
            "team": "监测班组",
            "due_hours": 8,
        })
        updated = self.service.update_work_order(order["order_id"], {
            "status": "processing",
            "progress": 30,
            "note": "开始人工比测",
        })
        self.assertEqual(updated["progress"], 30)

    def test_csv_export_has_bom_and_station_name(self) -> None:
        report = self.service.export_hydrology_csv()
        self.assertTrue(report.startswith(b"\xef\xbb\xbf"))
        self.assertIn("青峦水库", report.decode("utf-8-sig"))

    def test_health_lists_all_components(self) -> None:
        result = self.service.health()
        self.assertEqual(result["status"], "ok")
        self.assertEqual(set(result["components"].values()), {"healthy"})

    def test_inspection_lifecycle_and_defect_work_order(self) -> None:
        task = self.service.create_inspection_task({
            "title": "闸门专项巡检", "route_code": "RT-GATE-01", "assignee": "巡检甲班",
            "points": [
                {"point_id": "P1", "name": "一号闸门", "asset_id": "G01"},
                {"point_id": "P2", "name": "二号闸门", "asset_id": "G02"},
            ],
        })
        task_id = task["task_id"]
        self.service.transition_inspection_task(task_id, {"state": "assigned"})
        self.service.transition_inspection_task(task_id, {"state": "running"})
        first = self.service.record_inspection_point(task_id, "P1", {
            "finding": "制动器温度偏高", "severity": "major", "measured_value": 71.2,
            "measured_unit": "℃",
        })
        self.assertIsNotNone(first["generated_work_order"])
        self.service.record_inspection_point(task_id, "P2", {
            "finding": "运行正常", "severity": "normal",
        })
        reviewing = self.service.transition_inspection_task(task_id, {"state": "reviewing"})
        self.assertEqual(reviewing["progress"], 100)
        completed = self.service.transition_inspection_task(task_id, {"state": "completed"})
        self.assertEqual(completed["state"], "completed")

    def test_incomplete_inspection_cannot_be_reviewed(self) -> None:
        task = self.service.create_inspection_task({
            "title": "短任务", "route_code": "RT-02", "assignee": "乙班",
            "points": [{"name": "点一", "asset_id": "A1"}, {"name": "点二", "asset_id": "A2"}],
        })
        self.service.transition_inspection_task(task["task_id"], {"state": "assigned"})
        self.service.transition_inspection_task(task["task_id"], {"state": "running"})
        with self.assertRaises(ConflictError):
            self.service.transition_inspection_task(task["task_id"], {"state": "reviewing"})

    def test_maintenance_emergency_and_operations_reports(self) -> None:
        plan = self.service.maintenance_plan()
        self.assertEqual(plan["summary"]["candidate_count"], 9)
        self.assertGreater(plan["items"][0]["priority_score"], 0)
        readiness = self.service.emergency_check("extreme_rain")
        self.assertIn(readiness["level"], {"完备", "基本完备", "存在缺口"})
        report = self.service.operations_report()
        self.assertIn("indicators", report)
        self.assertIn("next_shift", report)

    def test_supply_forecast_plan_and_validation(self) -> None:
        forecast = self.service.supply_demand_forecast(5, 31, 4)
        self.assertEqual(len(forecast["points"]), 5)
        plan = self.service.supply_plan({"available_water": 125, "reserve_water": 20})
        self.assertEqual(len(plan["allocations"]), 6)
        self.assertLessEqual(plan["summary"]["allocated"], 105)
        with self.assertRaises(ValidationError):
            self.service.supply_plan({"demands": {"UNKNOWN": 10}})

    def test_incident_full_lifecycle_and_resources(self) -> None:
        incident = self.service.create_incident({
            "title": "主通信链路中断", "incident_type": "communication", "level": "III",
            "location": "中心机房", "description": "主链路连续中断超过一分钟", "reporter": "值班员",
        })
        incident_id = incident["incident_id"]
        self.service.transition_incident(incident_id, {"state": "verified", "note": "确认主链路故障"})
        responding = self.service.transition_incident(incident_id, {"state": "responding", "note": "启动通信保障预案"})
        for action in responding["actions"]:
            self.service.complete_incident_action(incident_id, action["action_id"], {
                "result": "已按预案完成", "operator": action["owner"],
            })
        resource = self.service.dispatch_incident_resource(incident_id, {
            "resource_id": "SAT-01", "name": "卫星电话", "quantity": 2,
        })
        self.assertEqual(resource["resources"][0]["quantity"], 2)
        controlled = self.service.transition_incident(incident_id, {"state": "controlled", "note": "备用链路运行稳定"})
        self.assertEqual(controlled["progress"], 100)
        self.service.transition_incident(incident_id, {"state": "recovering", "note": "主链路修复观察"})
        closed = self.service.transition_incident(incident_id, {"state": "closed", "note": "更换光模块并完善月度切换测试"})
        self.assertEqual(closed["state"], "closed")

    def test_incident_cannot_be_controlled_before_actions_complete(self) -> None:
        incident = self.service.create_incident({
            "title": "取水口水质异常", "incident_type": "water_pollution", "level": "II",
            "location": "北岸取水口", "description": "浊度快速上升", "reporter": "水质员",
        })
        self.service.transition_incident(incident["incident_id"], {"state": "verified"})
        self.service.transition_incident(incident["incident_id"], {"state": "responding"})
        with self.assertRaises(ConflictError):
            self.service.transition_incident(incident["incident_id"], {"state": "controlled"})

    def test_operations_overview_aggregates_business_domains(self) -> None:
        overview = self.service.operations_overview()
        self.assertIn("asset_summary", overview)
        self.assertIn("maintenance_top", overview)
        self.assertEqual(len(overview["maintenance_top"]), 5)
        self.assertIn("status_counts", overview["work_orders"])
        self.assertIn("active", overview["incidents"])

    def test_supply_dashboard_combines_forecast_and_plan(self) -> None:
        dashboard = self.service.supply_dashboard(5)
        self.assertEqual(len(dashboard["forecast"]["points"]), 5)
        self.assertEqual(len(dashboard["today_plan"]["allocations"]), 6)
        self.assertEqual(len(dashboard["scenario_comparison"]["scenarios"]), 3)
        self.assertIn("domestic", dashboard["category_totals"])

    def test_incident_dashboard_exposes_command_information(self) -> None:
        dashboard = self.service.incident_dashboard()
        self.assertGreaterEqual(dashboard["summary"]["active"], 1)
        self.assertIn("III", dashboard["level_counts"])
        self.assertGreaterEqual(len(dashboard["recent_timeline"]), 1)

    def test_shift_handover_collects_pending_business(self) -> None:
        handover = self.service.shift_handover("甲值", "乙值")
        self.assertEqual(handover["outgoing"], "甲值")
        self.assertEqual(handover["incoming"], "乙值")
        self.assertEqual(handover["pending_count"], len(handover["pending_items"]))
        self.assertTrue(any(item["required"] for item in handover["confirmations"]))
        with self.assertRaises(ValidationError):
            self.service.shift_handover("", "乙值")

    def test_data_quality_report(self) -> None:
        result = self.service.data_quality()
        self.assertEqual(result["station_count"], 6)
        self.assertGreaterEqual(result["score"], 0)
        self.assertLessEqual(result["score"], 100)

    def test_meeting_sign_and_report_lifecycle(self) -> None:
        meeting = self.service.create_meeting({
            "title": "第六次防洪滚动会商",
            "attendees": ["值班长", "水文预报员", "工程负责人"],
            "scenario": "heavy",
            "operator": "值班长",
        })
        self.assertEqual(meeting["status"], "draft")
        signed = self.service.sign_meeting(meeting["meeting_id"], "防洪办主任")
        self.assertEqual(signed["status"], "signed")
        report = self.service.meeting_report(meeting["meeting_id"]).decode("utf-8-sig")
        self.assertIn("第六次防洪滚动会商", report)
        self.assertIn("防洪办主任", report)

    def test_meeting_requires_multiple_attendees(self) -> None:
        with self.assertRaises(ValidationError):
            self.service.create_meeting({"title": "会商", "attendees": ["一人"]})

    def test_execution_ticket_state_machine(self) -> None:
        ticket = self.service.create_execution_ticket({
            "scheme_id": "SCH-BALANCED",
            "scenario": "moderate",
            "operator": "运行甲值",
        })
        self.assertEqual(ticket["state"], "prepared")
        reviewed = self.service.transition_execution_ticket(ticket["ticket_id"], {
            "state": "reviewed", "operator": "复核员",
        })
        self.assertEqual(reviewed["reviewer"], "复核员")
        issued = self.service.transition_execution_ticket(ticket["ticket_id"], {
            "state": "issued", "operator": "值班长",
        })
        self.assertEqual(issued["state"], "issued")
        with self.assertRaises(ConflictError):
            self.service.transition_execution_ticket(ticket["ticket_id"], {
                "state": "completed", "operator": "值班长",
            })


class QualityTests(unittest.TestCase):
    def test_quality_score_levels(self) -> None:
        self.assertEqual(level_from_score(98), "优秀")
        self.assertEqual(level_from_score(90), "良好")
        self.assertEqual(level_from_score(75), "一般")
        self.assertEqual(level_from_score(50), "待整改")

    def test_diagnose_detects_stale_and_invalid_values(self) -> None:
        now = datetime.now()
        readings = [
            StationReading(
                "X01", "异常水文站", "hydrology", water_level=350, flow=-4,
                rainfall=None, quality=60, updated_at=now - timedelta(minutes=45),
            ),
            StationReading(
                "X02", "正常水文站", "hydrology", water_level=151, flow=320,
                rainfall=8, quality=100, updated_at=now,
            ),
            StationReading(
                "X03", "下游水文站", "hydrology", water_level=143, flow=300,
                rainfall=7, quality=100, updated_at=now,
            ),
        ]
        report = diagnose(readings, now)
        codes = {issue.code for issue in report.issues}
        self.assertIn("MISSING_VALUE", codes)
        self.assertIn("STALE_READING", codes)
        self.assertIn("OUT_OF_RANGE", codes)
        self.assertIn("LOW_QUALITY_FLAG", codes)
        self.assertLess(report.score, 90)


class LedgerStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = LedgerStore()

    def tearDown(self) -> None:
        self.store.close()

    def test_meeting_round_trip(self) -> None:
        payload = {
            "meeting_id": "MTG-001", "title": "防洪会商", "scenario": "moderate",
            "attendees": ["甲", "乙"], "conclusion": "执行均衡泄洪方案",
            "scheme_id": "SCH-BALANCED", "scheme_name": "均衡泄洪方案",
            "risk_score": 82.5, "forecast_peak": 685.4, "status": "draft",
            "created_by": "甲", "created_at": "2026-08-01T12:00:00",
        }
        created = self.store.create_meeting(payload)
        self.assertEqual(created["attendees"], ["甲", "乙"])
        signed = self.store.sign_meeting("MTG-001", "主任")
        self.assertEqual(signed["signed_by"], "主任")
        with self.assertRaises(RuntimeError):
            self.store.sign_meeting("MTG-001", "主任")

    def test_ticket_round_trip(self) -> None:
        payload = {
            "ticket_id": "OPT-001", "meeting_id": None,
            "scheme_id": "SCH-BALANCED", "scheme_name": "均衡泄洪方案",
            "state": "prepared", "steps": [{"sequence": 1, "gate_openings": [40, 50, 60, 0, 0]}],
            "current_step": 0, "operator": "甲",
            "created_at": "2026-08-01T12:00:00", "updated_at": "2026-08-01T12:00:00",
        }
        created = self.store.create_ticket(payload)
        self.assertEqual(len(created["steps"]), 1)
        updated = self.store.transition_ticket("OPT-001", "reviewed", "乙")
        self.assertEqual(updated["reviewer"], "乙")


if __name__ == "__main__":
    unittest.main()
