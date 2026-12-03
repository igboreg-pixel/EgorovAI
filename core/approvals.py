from __future__ import annotations

from enum import StrEnum
from typing import Any
from uuid import uuid4

from .audit import AuditLog
from .statuses import TaskStatus
from .storage import SQLiteStorage
from .tasks import TaskManager
from .util import utc_now


class CriticalAction(StrEnum):
    PAID_EXTERNAL_REQUEST = "paid_external_request"
    CHANGE_BUDGET_POLICY = "change_budget_policy"
    PUBLISH_GAME = "publish_game"
    FINANCIAL_OPERATION = "financial_operation"
    INSTALL_SOFTWARE = "install_software"
    MODIFY_GDEVELOP_PROJECT = "modify_gdevelop_project"
    DELETE_DATA = "delete_data"
    CONNECT_MCP = "connect_mcp"
    DESKTOP_CONTROL = "desktop_control"


CRITICAL_ACTIONS = frozenset(action.value for action in CriticalAction)


class ApprovalRequired(PermissionError):
    pass


class ApprovalManager:
    def __init__(self, storage: SQLiteStorage, audit: AuditLog, tasks: TaskManager):
        self.storage = storage
        self.audit = audit
        self.tasks = tasks

    def request(
        self,
        *,
        action: str,
        description: str,
        requested_by: str,
        task_id: str | None = None,
    ) -> str:
        if action not in CRITICAL_ACTIONS:
            raise ValueError(f"Действие не относится к критическим: {action}")
        if task_id:
            task = self.tasks.get(task_id)
            if task.status == TaskStatus.IN_PROGRESS:
                self.tasks.transition(
                    task_id,
                    TaskStatus.WAITING_APPROVAL,
                    actor=requested_by,
                    reason=f"Требуется подтверждение: {action}",
                )
        approval_id = str(uuid4())
        with self.storage.connection() as connection:
            connection.execute(
                """
                INSERT INTO approvals(
                    id, task_id, action, description, status, requested_by, created_at
                ) VALUES (?, ?, ?, ?, 'PENDING', ?, ?)
                """,
                (approval_id, task_id, action, description, requested_by, utc_now()),
            )
        self.audit.record(
            actor=requested_by,
            action="approval.requested",
            object_type="approval",
            object_id=approval_id,
            details={"critical_action": action, "task_id": task_id},
            severity="WARNING",
        )
        return approval_id

    def decide(
        self,
        approval_id: str,
        *,
        approved: bool,
        decided_by: str,
        note: str = "",
    ) -> dict[str, Any]:
        approval = self.get(approval_id)
        if approval["status"] != "PENDING":
            raise ValueError("Решение по подтверждению уже принято")
        status = "APPROVED" if approved else "REJECTED"
        now = utc_now()
        with self.storage.connection() as connection:
            connection.execute(
                """
                UPDATE approvals
                SET status = ?, decided_by = ?, decision_note = ?, decided_at = ?
                WHERE id = ? AND status = 'PENDING'
                """,
                (status, decided_by, note, now, approval_id),
            )
        task_id = approval["task_id"]
        if task_id:
            task = self.tasks.get(task_id)
            if task.status == TaskStatus.WAITING_APPROVAL:
                target = TaskStatus.IN_PROGRESS if approved else TaskStatus.BLOCKED
                self.tasks.transition(
                    task_id,
                    target,
                    actor=decided_by,
                    reason=f"Подтверждение {status}: {approval['action']}",
                )
        self.audit.record(
            actor=decided_by,
            action="approval.decided",
            object_type="approval",
            object_id=approval_id,
            details={"status": status, "note": note},
            severity="WARNING",
        )
        return self.get(approval_id)

    def get(self, approval_id: str) -> dict[str, Any]:
        with self.storage.connection() as connection:
            row = connection.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
        if row is None:
            raise KeyError(f"Подтверждение не найдено: {approval_id}")
        return dict(row)

    def list(self, status: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM approvals"
        parameters: tuple[str, ...] = ()
        if status:
            query += " WHERE status = ?"
            parameters = (status,)
        query += " ORDER BY created_at DESC, rowid DESC"
        with self.storage.connection() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [dict(row) for row in rows]

    def require_approved(
        self,
        action: str,
        approval_id: str | None,
        task_id: str | None = None,
    ) -> None:
        if action not in CRITICAL_ACTIONS:
            return
        if not approval_id:
            raise ApprovalRequired(f"Действие '{action}' требует подтверждения владельца")
        approval = self.get(approval_id)
        if approval["action"] != action or approval["status"] != "APPROVED":
            raise ApprovalRequired(f"Нет действующего подтверждения для '{action}'")
        if approval.get("consumed_at") is not None:
            raise ApprovalRequired(f"Подтверждение для '{action}' уже использовано")
        if task_id is not None and approval["task_id"] != task_id:
            raise ApprovalRequired(f"Подтверждение для '{action}' относится к другой задаче")

