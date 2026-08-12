"""线程安全的演示数据仓库。

仓库维持设备、工单、告警、命令和审计状态。所有写操作通过同一把可重入锁，
以适配 ThreadingHTTPServer 的并发请求；重启后恢复为内置演示基线。
"""

from __future__ import annotations

import copy
import itertools
import threading
from datetime import datetime, timedelta
from typing import Callable, TypeVar

from .models import (
    Alert,
    AlertLevel,
    AuditEntry,
    CommandState,
    DeviceState,
    GateState,
    InspectionPoint,
    InspectionState,
    InspectionTask,
    Incident,
    IncidentAction,
    IncidentState,
    PumpState,
    StationReading,
    WorkOrder,
)

T = TypeVar("T")


class NotFoundError(LookupError):
    pass


class ConflictError(RuntimeError):
    pass


class TwinRepository:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._audit_sequence = itertools.count(1)
        self._command_sequence = itertools.count(1001)
        now = datetime.now()
        self.gates = {
            f"G0{index + 1}": GateState(
                gate_id=f"G0{index + 1}",
                opening=opening,
                target_opening=opening,
                local_level=143.18,
                discharge=flow,
            )
            for index, (opening, flow) in enumerate(
                zip((42.0, 58.0, 36.0, 0.0, 0.0), (87.4, 119.8, 74.7, 0.0, 0.0))
            )
        }
        self.pumps = {
            "P01": PumpState("P01", True, 860, 2.14, 47.8, 8924, 97.2),
            "P02": PumpState("P02", True, 875, 2.36, 49.2, 8417, 94.8),
            "P03": PumpState("P03", False, 0, 1.12, 32.4, 7651, 91.6, DeviceState.MAINTENANCE),
            "P04": PumpState("P04", True, 842, 2.08, 46.9, 8012, 96.1),
        }
        self.stations = {
            "H01": StationReading("H01", "青峦水库", "reservoir", 172.42, 428.0, 12.6, 24.0, 0.08),
            "H02": StationReading("H02", "峡口水文站", "hydrology", 151.62, 391.2, 17.2, 23.4, 0.04),
            "R03": StationReading("R03", "青峦北麓", "rainfall", rainfall=28.4, temperature=21.8),
            "R04": StationReading("R04", "南谷雨量站", "rainfall", rainfall=15.3, temperature=24.5),
            "H05": StationReading("H05", "青峦镇断面", "hydrology", 143.18, 368.5, 9.8, 25.1, 0.02),
            "H06": StationReading("H06", "汇河口水文站", "hydrology", 138.74, 352.1, 5.2, 25.4),
        }
        self.alerts = {
            "ALT-20260729-001": Alert(
                "ALT-20260729-001", AlertLevel.WARNING, "青峦支流 S12",
                "水位涨速偏快", "连续 30 分钟上涨速率达到 0.18m/h。", now - timedelta(minutes=15),
            ),
            "ALT-20260729-002": Alert(
                "ALT-20260729-002", AlertLevel.NOTICE, "溢洪道 G03",
                "振动监测波动", "启闭机振动有效值短时达到 3.42mm/s。", now - timedelta(minutes=29),
            ),
            "ALT-20260729-003": Alert(
                "ALT-20260729-003", AlertLevel.INFO, "北岸泵站 P02",
                "通信链路恢复", "边缘网关已自动切换备用链路。", now - timedelta(minutes=60),
                handled=True, handler="系统自动处置", handled_at=now - timedelta(minutes=57),
            ),
        }
        self.work_orders = {
            "WO-260729-01": WorkOrder(
                "WO-260729-01", "G03 启闭机减速箱异响复核", "G03", "机械班组",
                "high", "processing", now - timedelta(hours=2), now + timedelta(hours=2), 55,
                ["已完成外观检查", "正在采集空载振动频谱"],
            ),
            "WO-260729-02": WorkOrder(
                "WO-260729-02", "坝顶廊道照明回路检修", "DAM-LIGHT-02", "电气班组",
                "normal", "pending", now - timedelta(minutes=40), now + timedelta(hours=18), 0,
            ),
            "WO-260729-03": WorkOrder(
                "WO-260729-03", "P12 渗压计数据校核", "SENSOR-P12", "监测班组",
                "normal", "reviewing", now - timedelta(hours=1), now + timedelta(hours=3), 80,
                ["人工比测完成", "等待监测负责人复核"],
            ),
        }
        self.commands: dict[str, dict[str, object]] = {}
        self.inspection_tasks: dict[str, InspectionTask] = {
            "PAT-260729-04": InspectionTask(
                task_id="PAT-260729-04", title="坝区重点部位飞巡", route_code="LJ-XJ-0729-04",
                assignee="巡检一班", vehicle="UAV-03", state=InspectionState.RUNNING,
                priority="high", planned_start=now - timedelta(minutes=35),
                deadline=now + timedelta(minutes=25), created_by="运行值班长",
                started_at=now - timedelta(minutes=32),
                points=[
                    InspectionPoint("PT-01", "左坝肩", "DAM-LA", "可见光+红外", status="checked", finding="未见异常", checked_at=now - timedelta(minutes=25)),
                    InspectionPoint("PT-02", "坝顶启闭机房", "G03", "可见光+声纹", status="checked", finding="减速箱附近存在间歇异响", severity="minor", measured_value=3.42, measured_unit="mm/s", checked_at=now - timedelta(minutes=12)),
                    InspectionPoint("PT-03", "下游坝面", "DAM-DS", "裂缝识别"),
                    InspectionPoint("PT-04", "右岸边坡", "SLOPE-R", "倾斜摄影"),
                ],
            )
        }
        self._inspection_sequence = itertools.count(5)
        self._incident_sequence = itertools.count(2)
        self.incidents: dict[str, Incident] = {
            "INC-260729-001": Incident(
                incident_id="INC-260729-001", title="G03 启闭机振动异常",
                incident_type="equipment_failure", level="III", source="边缘诊断网关",
                location="东岸溢洪道 G03", description="振动有效值连续三次超过关注阈值。",
                reporter="自动监测系统", commander="运行值班长", state=IncidentState.RESPONDING,
                occurred_at=now - timedelta(minutes=34), reported_at=now - timedelta(minutes=31),
                actions=[
                    IncidentAction("A01", "限制 G03 开度变化幅度", "调度值班员", 5, status="completed", result="限制为每步 8%", completed_by="调度甲", completed_at=now - timedelta(minutes=27)),
                    IncidentAction("A02", "现场复核减速箱和制动器", "机械班组", 20, status="in_progress"),
                    IncidentAction("A03", "准备相邻闸门替代泄量方案", "水库调度组", 30),
                    IncidentAction("A04", "形成异常设备隔离建议", "机电负责人", 45),
                ],
                resources=[{"resource_id": "TEAM-M01", "name": "机械抢修一组", "quantity": 1, "status": "dispatched"}],
                timeline=[{"time": (now - timedelta(minutes=31)).isoformat(timespec="seconds"), "operator": "系统", "event": "事件自动建档"}],
            )
        }
        self.audit_entries: list[AuditEntry] = []

    def _copy(self, value: T) -> T:
        return copy.deepcopy(value)

    def snapshot_gates(self) -> list[GateState]:
        with self._lock:
            return self._copy(list(self.gates.values()))

    def snapshot_pumps(self) -> list[PumpState]:
        with self._lock:
            return self._copy(list(self.pumps.values()))

    def snapshot_stations(self) -> list[StationReading]:
        with self._lock:
            return self._copy(list(self.stations.values()))

    def list_alerts(self, handled: bool | None = None) -> list[Alert]:
        with self._lock:
            values = list(self.alerts.values())
            if handled is not None:
                values = [item for item in values if item.handled is handled]
            values.sort(key=lambda item: item.occurred_at, reverse=True)
            return self._copy(values)

    def acknowledge_alert(self, alert_id: str, operator: str) -> Alert:
        with self._lock:
            alert = self.alerts.get(alert_id)
            if not alert:
                raise NotFoundError(f"告警 {alert_id} 不存在")
            if alert.handled:
                raise ConflictError(f"告警 {alert_id} 已处置")
            alert.handled = True
            alert.handler = operator
            alert.handled_at = datetime.now()
            self.append_audit("acknowledge_alert", operator, alert_id, alert.title)
            return self._copy(alert)

    def list_work_orders(self, status: str | None = None) -> list[WorkOrder]:
        with self._lock:
            values = list(self.work_orders.values())
            if status:
                values = [item for item in values if item.status == status]
            values.sort(key=lambda item: (item.due_at, item.order_id))
            return self._copy(values)

    def create_work_order(
        self,
        title: str,
        asset_id: str,
        team: str,
        priority: str,
        due_hours: int,
        operator: str,
    ) -> WorkOrder:
        with self._lock:
            now = datetime.now()
            sequence = len(self.work_orders) + 1
            order_id = f"WO-{now:%y%m%d}-{sequence:02d}"
            while order_id in self.work_orders:
                sequence += 1
                order_id = f"WO-{now:%y%m%d}-{sequence:02d}"
            order = WorkOrder(
                order_id=order_id,
                title=title,
                asset_id=asset_id,
                team=team,
                priority=priority,
                status="pending",
                created_at=now,
                due_at=now + timedelta(hours=max(1, min(due_hours, 720))),
            )
            self.work_orders[order_id] = order
            self.append_audit("create_work_order", operator, order_id, title)
            return self._copy(order)

    def update_work_order(
        self,
        order_id: str,
        status: str,
        progress: int,
        note: str,
        operator: str,
    ) -> WorkOrder:
        allowed = {"pending", "accepted", "processing", "reviewing", "completed", "closed"}
        if status not in allowed:
            raise ValueError("无效的工单状态")
        with self._lock:
            order = self.work_orders.get(order_id)
            if not order:
                raise NotFoundError(f"工单 {order_id} 不存在")
            order.status = status
            order.progress = max(0, min(100, int(progress)))
            if note:
                order.notes.append(f"{datetime.now():%m-%d %H:%M} {operator}：{note}")
            self.append_audit("update_work_order", operator, order_id, f"{status}/{order.progress}%")
            return self._copy(order)

    def create_command(
        self,
        command_type: str,
        target: str,
        parameters: dict[str, object],
        operator: str,
    ) -> dict[str, object]:
        with self._lock:
            now = datetime.now()
            command_id = f"CMD-{now:%Y%m%d}-{next(self._command_sequence)}"
            command = {
                "command_id": command_id,
                "type": command_type,
                "target": target,
                "parameters": self._copy(parameters),
                "operator": operator,
                "state": CommandState.PENDING.value,
                "created_at": now.isoformat(timespec="seconds"),
                "updated_at": now.isoformat(timespec="seconds"),
                "message": "指令已进入复核队列",
            }
            self.commands[command_id] = command
            self.append_audit("create_command", operator, target, f"{command_type}: {parameters}")
            return self._copy(command)

    def transition_command(
        self,
        command_id: str,
        new_state: CommandState,
        operator: str,
    ) -> dict[str, object]:
        transitions = {
            CommandState.PENDING: {CommandState.APPROVED, CommandState.REJECTED},
            CommandState.APPROVED: {CommandState.EXECUTING, CommandState.REJECTED},
            CommandState.EXECUTING: {CommandState.COMPLETED},
            CommandState.COMPLETED: set(),
            CommandState.REJECTED: set(),
        }
        with self._lock:
            command = self.commands.get(command_id)
            if not command:
                raise NotFoundError(f"指令 {command_id} 不存在")
            current = CommandState(str(command["state"]))
            if new_state not in transitions[current]:
                raise ConflictError(f"指令不能从 {current.value} 变更为 {new_state.value}")
            command["state"] = new_state.value
            command["updated_at"] = datetime.now().isoformat(timespec="seconds")
            command["message"] = {
                CommandState.APPROVED: "指令复核通过",
                CommandState.EXECUTING: "边缘控制器正在执行",
                CommandState.COMPLETED: "执行完成且状态回传一致",
                CommandState.REJECTED: "指令已驳回",
            }[new_state]
            self.append_audit("transition_command", operator, command_id, new_state.value)
            return self._copy(command)

    def apply_gate_target(self, gate_id: str, opening: float, operator: str) -> GateState:
        with self._lock:
            gate = self.gates.get(gate_id)
            if not gate:
                raise NotFoundError(f"闸门 {gate_id} 不存在")
            if gate.state not in {DeviceState.ONLINE, DeviceState.DEGRADED}:
                raise ConflictError(f"闸门 {gate_id} 当前不可控")
            gate.target_opening = max(0.0, min(100.0, opening))
            gate.opening = gate.target_opening
            gate.last_action_at = datetime.now()
            self.append_audit("set_gate_opening", operator, gate_id, f"目标开度 {opening:.1f}%")
            return self._copy(gate)

    def append_audit(
        self,
        action: str,
        operator: str,
        target: str,
        detail: str,
        result: str = "success",
    ) -> AuditEntry:
        with self._lock:
            entry = AuditEntry(
                sequence=next(self._audit_sequence),
                action=action,
                operator=operator,
                target=target,
                detail=detail,
                timestamp=datetime.now(),
                result=result,
            )
            self.audit_entries.append(entry)
            self.audit_entries = self.audit_entries[-500:]
            return self._copy(entry)

    def list_audit(self, limit: int = 50) -> list[AuditEntry]:
        with self._lock:
            limit = max(1, min(limit, 200))
            return self._copy(list(reversed(self.audit_entries[-limit:])))

    def list_inspection_tasks(self, state: str | None = None) -> list[InspectionTask]:
        with self._lock:
            values = list(self.inspection_tasks.values())
            if state:
                values = [task for task in values if task.state.value == state]
            values.sort(key=lambda task: (task.deadline, task.task_id))
            return self._copy(values)

    def get_inspection_task(self, task_id: str) -> InspectionTask:
        with self._lock:
            task = self.inspection_tasks.get(task_id)
            if not task:
                raise NotFoundError(f"巡检任务 {task_id} 不存在")
            return self._copy(task)

    def create_inspection_task(
        self, title: str, route_code: str, assignee: str, vehicle: str,
        priority: str, duration_minutes: int, points: list[InspectionPoint], operator: str,
    ) -> InspectionTask:
        with self._lock:
            now = datetime.now()
            task_id = f"PAT-{now:%y%m%d}-{next(self._inspection_sequence):02d}"
            task = InspectionTask(
                task_id, title, route_code, assignee, vehicle, InspectionState.PLANNED,
                priority, now, now + timedelta(minutes=duration_minutes), points, operator,
            )
            self.inspection_tasks[task_id] = task
            self.append_audit("create_inspection_task", operator, task_id, f"{route_code}/{len(points)}个检查点")
            return self._copy(task)

    def transition_inspection_task(
        self, task_id: str, new_state: InspectionState, operator: str, note: str = "",
    ) -> InspectionTask:
        transitions = {
            InspectionState.PLANNED: {InspectionState.ASSIGNED, InspectionState.CANCELLED},
            InspectionState.ASSIGNED: {InspectionState.RUNNING, InspectionState.CANCELLED},
            InspectionState.RUNNING: {InspectionState.PAUSED, InspectionState.REVIEWING, InspectionState.CANCELLED},
            InspectionState.PAUSED: {InspectionState.RUNNING, InspectionState.CANCELLED},
            InspectionState.REVIEWING: {InspectionState.COMPLETED, InspectionState.RUNNING},
            InspectionState.COMPLETED: set(), InspectionState.CANCELLED: set(),
        }
        with self._lock:
            task = self.inspection_tasks.get(task_id)
            if not task:
                raise NotFoundError(f"巡检任务 {task_id} 不存在")
            if new_state not in transitions[task.state]:
                raise ConflictError(f"巡检任务不能从 {task.state.value} 变更为 {new_state.value}")
            if new_state is InspectionState.REVIEWING and any(
                point.required and point.status != "checked" for point in task.points
            ):
                raise ConflictError("必检点尚未全部完成，不能提交复核")
            previous = task.state
            task.state = new_state
            now = datetime.now()
            if new_state is InspectionState.RUNNING and task.started_at is None:
                task.started_at = now
            if new_state is InspectionState.COMPLETED:
                task.finished_at = now
            if note:
                task.notes.append(f"{now:%m-%d %H:%M} {operator}：{note}")
            self.append_audit("transition_inspection", operator, task_id, f"{previous.value} -> {new_state.value}")
            return self._copy(task)

    def record_inspection_point(
        self, task_id: str, point_id: str, finding: str, severity: str,
        measured_value: float | None, measured_unit: str, operator: str,
    ) -> InspectionTask:
        with self._lock:
            task = self.inspection_tasks.get(task_id)
            if not task:
                raise NotFoundError(f"巡检任务 {task_id} 不存在")
            if task.state not in {InspectionState.RUNNING, InspectionState.PAUSED}:
                raise ConflictError("只有执行中或暂停的任务可以上报检查结果")
            point = next((item for item in task.points if item.point_id == point_id), None)
            if not point:
                raise NotFoundError(f"检查点 {point_id} 不存在")
            point.status, point.finding, point.severity = "checked", finding, severity
            point.measured_value, point.measured_unit, point.checked_at = measured_value, measured_unit, datetime.now()
            self.append_audit("record_inspection_point", operator, f"{task_id}/{point_id}", f"{severity}: {finding}")
            return self._copy(task)

    def list_incidents(self, state: str | None = None, level: str | None = None) -> list[Incident]:
        with self._lock:
            values = list(self.incidents.values())
            if state:
                values = [item for item in values if item.state.value == state]
            if level:
                values = [item for item in values if item.level == level]
            values.sort(key=lambda item: item.reported_at, reverse=True)
            return self._copy(values)

    def get_incident(self, incident_id: str) -> Incident:
        with self._lock:
            incident = self.incidents.get(incident_id)
            if not incident:
                raise NotFoundError(f"事件 {incident_id} 不存在")
            return self._copy(incident)

    def create_incident(
        self, title: str, incident_type: str, level: str, source: str,
        location: str, description: str, reporter: str, commander: str,
        actions: list[IncidentAction],
    ) -> Incident:
        with self._lock:
            now = datetime.now()
            incident_id = f"INC-{now:%y%m%d}-{next(self._incident_sequence):03d}"
            incident = Incident(
                incident_id, title, incident_type, level, source, location, description,
                reporter, commander, IncidentState.REPORTED, now, now, actions,
                timeline=[{"time": now.isoformat(timespec="seconds"), "operator": reporter, "event": "事件上报并建档"}],
            )
            self.incidents[incident_id] = incident
            self.append_audit("create_incident", reporter, incident_id, f"{level}级/{title}")
            return self._copy(incident)

    def transition_incident(
        self, incident_id: str, state: IncidentState, operator: str, note: str,
    ) -> Incident:
        transitions = {
            IncidentState.REPORTED: {IncidentState.VERIFIED, IncidentState.FALSE_ALARM},
            IncidentState.VERIFIED: {IncidentState.RESPONDING, IncidentState.FALSE_ALARM},
            IncidentState.RESPONDING: {IncidentState.CONTROLLED},
            IncidentState.CONTROLLED: {IncidentState.RECOVERING},
            IncidentState.RECOVERING: {IncidentState.CLOSED},
            IncidentState.CLOSED: set(), IncidentState.FALSE_ALARM: set(),
        }
        with self._lock:
            incident = self.incidents.get(incident_id)
            if not incident:
                raise NotFoundError(f"事件 {incident_id} 不存在")
            if state not in transitions[incident.state]:
                raise ConflictError(f"事件不能从 {incident.state.value} 变更为 {state.value}")
            if state is IncidentState.CONTROLLED and any(
                action.mandatory and action.status != "completed" for action in incident.actions
            ):
                raise ConflictError("强制处置步骤未全部完成，事件不能转为已控制")
            if state is IncidentState.CLOSED and not note.strip():
                raise ConflictError("关闭事件必须填写复盘结论")
            previous = incident.state
            incident.state = state
            now = datetime.now()
            if state is IncidentState.CONTROLLED:
                incident.controlled_at = now
            if state in {IncidentState.CLOSED, IncidentState.FALSE_ALARM}:
                incident.closed_at = now
                incident.review_conclusion = note.strip()
            incident.timeline.append({"time": now.isoformat(timespec="seconds"), "operator": operator, "event": note or f"状态变更为 {state.value}"})
            self.append_audit("transition_incident", operator, incident_id, f"{previous.value} -> {state.value}")
            return self._copy(incident)

    def complete_incident_action(
        self, incident_id: str, action_id: str, operator: str, result: str,
    ) -> Incident:
        with self._lock:
            incident = self.incidents.get(incident_id)
            if not incident:
                raise NotFoundError(f"事件 {incident_id} 不存在")
            if incident.state not in {IncidentState.VERIFIED, IncidentState.RESPONDING}:
                raise ConflictError("当前事件状态不能执行处置步骤")
            action = next((item for item in incident.actions if item.action_id == action_id), None)
            if not action:
                raise NotFoundError(f"处置步骤 {action_id} 不存在")
            if action.status == "completed":
                raise ConflictError(f"处置步骤 {action_id} 已完成")
            action.status, action.result = "completed", result
            action.completed_by, action.completed_at = operator, datetime.now()
            incident.timeline.append({"time": action.completed_at.isoformat(timespec="seconds"), "operator": operator, "event": f"完成 {action.title}：{result}"})
            self.append_audit("complete_incident_action", operator, f"{incident_id}/{action_id}", result)
            return self._copy(incident)

    def dispatch_incident_resource(
        self, incident_id: str, resource_id: str, name: str, quantity: int, operator: str,
    ) -> Incident:
        with self._lock:
            incident = self.incidents.get(incident_id)
            if not incident:
                raise NotFoundError(f"事件 {incident_id} 不存在")
            if incident.state in {IncidentState.CLOSED, IncidentState.FALSE_ALARM}:
                raise ConflictError("已关闭事件不能继续调派资源")
            existing = next((item for item in incident.resources if item["resource_id"] == resource_id), None)
            if existing:
                existing["quantity"] = int(existing["quantity"]) + quantity
                existing["status"] = "dispatched"
            else:
                incident.resources.append({"resource_id": resource_id, "name": name, "quantity": quantity, "status": "dispatched"})
            now = datetime.now().isoformat(timespec="seconds")
            incident.timeline.append({"time": now, "operator": operator, "event": f"调派{name} × {quantity}"})
            self.append_audit("dispatch_incident_resource", operator, incident_id, f"{name} × {quantity}")
            return self._copy(incident)

    def transaction(self, callback: Callable[["TwinRepository"], T]) -> T:
        """为需要同时修改多个聚合的操作提供显式事务边界。"""
        with self._lock:
            return callback(self)
