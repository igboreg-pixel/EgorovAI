from __future__ import annotations

from typing import Any
from uuid import uuid4

from .audit import AuditLog
from .models import Task
from .registry import AgentRegistry
from .security import sanitize
from .statuses import TaskStatus, validate_transition
from .storage import SQLiteStorage
from .util import json_dumps, json_loads, utc_now


class TaskManager:
    def __init__(self, storage: SQLiteStorage, registry: AgentRegistry, audit: AuditLog):
        self.storage = storage
        self.registry = registry
        self.audit = audit

    def create(
        self,
        *,
        title: str,
        assigned_role: str,
        input_data: dict[str, Any] | None = None,
        status: TaskStatus = TaskStatus.BACKLOG,
        parent_task_id: str | None = None,
        workflow_run_id: str | None = None,
        is_demo: bool = False,
        actor: str = "coordinator",
    ) -> Task:
        self.registry.get(assigned_role)
        task_id = str(uuid4())
        now = utc_now()
        with self.storage.connection() as connection:
            connection.execute(
                """
                INSERT INTO tasks(
                    id, title, assigned_role, status, input_json, output_json,
                    parent_task_id, workflow_run_id, is_demo, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, '{}', ?, ?, ?, ?, ?)
                """,
                (
                    task_id,
                    title,
                    assigned_role,
                    status.value,
                    json_dumps(sanitize(input_data or {})),
                    parent_task_id,
                    workflow_run_id,
                    int(is_demo),
                    now,
                    now,
                ),
            )
            connection.execute(
                """
                INSERT INTO task_transitions(id, task_id, from_status, to_status, actor, reason, created_at)
                VALUES (?, ?, NULL, ?, ?, 'Создание задачи', ?)
                """,
                (str(uuid4()), task_id, status.value, actor, now),
            )
        self.audit.record(
            actor=actor,
            action="task.created",
            object_type="task",
            object_id=task_id,
            details={"title": title, "role": assigned_role, "status": status.value, "demo": is_demo},
        )
        return self.get(task_id)

    def get(self, task_id: str) -> Task:
        with self.storage.connection() as connection:
            row = connection.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            raise KeyError(f"Задача не найдена: {task_id}")
        return self._to_task(row)

    def list(
        self,
        *,
        status: TaskStatus | None = None,
        workflow_run_id: str | None = None,
        limit: int = 100,
    ) -> list[Task]:
        clauses: list[str] = []
        parameters: list[Any] = []
        if status:
            clauses.append("status = ?")
            parameters.append(status.value)
        if workflow_run_id:
            clauses.append("workflow_run_id = ?")
            parameters.append(workflow_run_id)
        query = "SELECT * FROM tasks"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY created_at, rowid LIMIT ?"
        parameters.append(limit)
        with self.storage.connection() as connection:
            rows = connection.execute(query, tuple(parameters)).fetchall()
        return [self._to_task(row) for row in rows]

    def transition(
        self,
        task_id: str,
        target: TaskStatus,
        *,
        actor: str,
        reason: str = "",
    ) -> Task:
        current_task = self.get(task_id)
        validate_transition(current_task.status, target)
        now = utc_now()
        with self.storage.connection() as connection:
            cursor = connection.execute(
                "UPDATE tasks SET status = ?, updated_at = ? WHERE id = ? AND status = ?",
                (target.value, now, task_id, current_task.status.value),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("Статус задачи был изменён конкурентно")
            connection.execute(
                """
                INSERT INTO task_transitions(
                    id, task_id, from_status, to_status, actor, reason, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid4()),
                    task_id,
                    current_task.status.value,
                    target.value,
                    actor,
                    reason,
                    now,
                ),
            )
        self.audit.record(
            actor=actor,
            action="task.transitioned",
            object_type="task",
            object_id=task_id,
            details={"from": current_task.status.value, "to": target.value, "reason": reason},
        )
        return self.get(task_id)

    def set_output(self, task_id: str, output_data: dict[str, Any], *, actor: str) -> Task:
        safe_output = sanitize(output_data)
        now = utc_now()
        with self.storage.connection() as connection:
            cursor = connection.execute(
                "UPDATE tasks SET output_json = ?, updated_at = ? WHERE id = ?",
                (json_dumps(safe_output), now, task_id),
            )
            if cursor.rowcount != 1:
                raise KeyError(f"Задача не найдена: {task_id}")
        self.audit.record(
            actor=actor,
            action="task.output_saved",
            object_type="task",
            object_id=task_id,
            details={"output_keys": sorted(safe_output.keys())},
        )
        return self.get(task_id)

    def add_dependency(self, task_id: str, depends_on_task_id: str) -> None:
        self.get(task_id)
        self.get(depends_on_task_id)
        with self.storage.connection() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO task_dependencies(task_id, depends_on_task_id) VALUES (?, ?)",
                (task_id, depends_on_task_id),
            )

    def dependencies_complete(self, task_id: str) -> bool:
        with self.storage.connection() as connection:
            rows = connection.execute(
                """
                SELECT t.status FROM task_dependencies d
                JOIN tasks t ON t.id = d.depends_on_task_id
                WHERE d.task_id = ?
                """,
                (task_id,),
            ).fetchall()
        return all(row["status"] == TaskStatus.DONE.value for row in rows)

    def make_ready_if_unblocked(self, task_id: str, *, actor: str = "workflow_engine") -> Task:
        task = self.get(task_id)
        if task.status != TaskStatus.BACKLOG:
            return task
        if not self.dependencies_complete(task_id):
            return task
        return self.transition(task_id, TaskStatus.READY, actor=actor, reason="Зависимости завершены")

    @staticmethod
    def _to_task(row: Any) -> Task:
        return Task(
            id=row["id"],
            title=row["title"],
            assigned_role=row["assigned_role"],
            status=TaskStatus(row["status"]),
            input_data=json_loads(row["input_json"]),
            output_data=json_loads(row["output_json"]),
            parent_task_id=row["parent_task_id"],
            workflow_run_id=row["workflow_run_id"],
            is_demo=bool(row["is_demo"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

