from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from .audit import AuditLog
from .security import redact_text, sanitize
from .storage import SQLiteStorage
from .util import json_dumps, json_loads, utc_now


class ExecutorBusyError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class ProviderRun:
    id: str
    task_id: str
    provider: str
    role_id: str
    mode: str
    status: str
    command: tuple[str, ...]
    working_directory: str
    prompt_sha256: str
    estimated_usd: float | None
    actual_usd: float | None
    cost_status: str
    reservation_id: str | None
    usage: dict[str, Any]
    response: dict[str, Any]
    error_text: str
    exit_code: int | None
    created_at: str
    started_at: str | None
    finished_at: str | None


class ExecutionHistory:
    def __init__(self, storage: SQLiteStorage, audit: AuditLog):
        self.storage = storage
        self.audit = audit

    def create(
        self,
        *,
        task_id: str,
        provider: str,
        role_id: str,
        mode: str,
        status: str,
        command: tuple[str, ...],
        working_directory: str,
        prompt_sha256: str,
        estimated_usd: float | None,
        cost_status: str,
    ) -> ProviderRun:
        run_id = str(uuid4())
        now = utc_now()
        with self.storage.connection() as connection:
            connection.execute(
                """
                INSERT INTO provider_runs(
                    id, task_id, provider, role_id, mode, status, command_json,
                    working_directory, prompt_sha256, estimated_usd, actual_usd,
                    cost_status, reservation_id, usage_json, response_json,
                    error_text, exit_code, created_at, started_at, finished_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, NULL, '{}', '{}', '', NULL, ?, NULL, NULL)
                """,
                (
                    run_id,
                    task_id,
                    provider,
                    role_id,
                    mode,
                    status,
                    json_dumps(list(command)),
                    working_directory,
                    prompt_sha256,
                    estimated_usd,
                    cost_status,
                    now,
                ),
            )
        self.audit.record(
            actor="agent_executor",
            action="provider_run.created",
            object_type="provider_run",
            object_id=run_id,
            details={"task_id": task_id, "role_id": role_id, "mode": mode, "status": status},
        )
        return self.get(run_id)

    def attach_reservation(self, run_id: str, reservation_id: str) -> None:
        with self.storage.connection() as connection:
            cursor = connection.execute(
                "UPDATE provider_runs SET reservation_id = ? WHERE id = ?",
                (reservation_id, run_id),
            )
        if cursor.rowcount != 1:
            raise KeyError(f"Запуск provider не найден: {run_id}")

    def mark_running(self, run_id: str) -> None:
        with self.storage.connection() as connection:
            cursor = connection.execute(
                """
                UPDATE provider_runs
                SET status = 'RUNNING', started_at = ?
                WHERE id = ? AND status = 'PLANNED'
                """,
                (utc_now(), run_id),
            )
        if cursor.rowcount != 1:
            raise RuntimeError("Запуск provider нельзя перевести в RUNNING")

    def finish(
        self,
        run_id: str,
        *,
        status: str,
        actual_usd: float | None = None,
        cost_status: str | None = None,
        usage: dict[str, Any] | None = None,
        response: dict[str, Any] | None = None,
        error_text: str = "",
        exit_code: int | None = None,
    ) -> ProviderRun:
        current = self.get(run_id)
        safe_usage = sanitize(usage or {})
        safe_response = sanitize(response or {})
        safe_error = redact_text(error_text)[:2000]
        with self.storage.connection() as connection:
            cursor = connection.execute(
                """
                UPDATE provider_runs
                SET status = ?, actual_usd = ?, cost_status = ?, usage_json = ?,
                    response_json = ?, error_text = ?, exit_code = ?, finished_at = ?
                WHERE id = ?
                """,
                (
                    status,
                    actual_usd,
                    cost_status or current.cost_status,
                    json_dumps(safe_usage),
                    json_dumps(safe_response),
                    safe_error,
                    exit_code,
                    utc_now(),
                    run_id,
                ),
            )
        if cursor.rowcount != 1:
            raise KeyError(f"Запуск provider не найден: {run_id}")
        self.audit.record(
            actor="agent_executor",
            action="provider_run.finished",
            object_type="provider_run",
            object_id=run_id,
            details={
                "status": status,
                "actual_usd": actual_usd,
                "cost_status": cost_status or current.cost_status,
                "exit_code": exit_code,
            },
            severity="INFO" if status in {"SUCCEEDED", "DRY_RUN"} else "WARNING",
        )
        return self.get(run_id)

    def acquire_lock(self, run_id: str) -> None:
        with self.storage.connection() as connection:
            cursor = connection.execute(
                """
                UPDATE executor_lock
                SET active_run_id = ?, acquired_at = ?
                WHERE id = 1 AND active_run_id IS NULL
                """,
                (run_id, utc_now()),
            )
        if cursor.rowcount != 1:
            raise ExecutorBusyError("Другой LIVE-запуск уже занимает единственный исполнитель")
        self.audit.record(
            actor="agent_executor",
            action="executor.lock_acquired",
            object_type="provider_run",
            object_id=run_id,
        )

    def release_lock(self, run_id: str) -> None:
        with self.storage.connection() as connection:
            cursor = connection.execute(
                """
                UPDATE executor_lock
                SET active_run_id = NULL, acquired_at = NULL
                WHERE id = 1 AND active_run_id = ?
                """,
                (run_id,),
            )
        if cursor.rowcount == 1:
            self.audit.record(
                actor="agent_executor",
                action="executor.lock_released",
                object_type="provider_run",
                object_id=run_id,
            )

    def lock_status(self) -> dict[str, Any]:
        with self.storage.connection() as connection:
            row = connection.execute("SELECT * FROM executor_lock WHERE id = 1").fetchone()
        return dict(row)

    def get(self, run_id: str) -> ProviderRun:
        with self.storage.connection() as connection:
            row = connection.execute("SELECT * FROM provider_runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(f"Запуск provider не найден: {run_id}")
        return self._to_run(row)

    def list(self, limit: int = 100) -> list[ProviderRun]:
        with self.storage.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM provider_runs ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._to_run(row) for row in rows]

    @staticmethod
    def _to_run(row: Any) -> ProviderRun:
        return ProviderRun(
            id=row["id"],
            task_id=row["task_id"],
            provider=row["provider"],
            role_id=row["role_id"],
            mode=row["mode"],
            status=row["status"],
            command=tuple(json_loads(row["command_json"])),
            working_directory=row["working_directory"],
            prompt_sha256=row["prompt_sha256"],
            estimated_usd=row["estimated_usd"],
            actual_usd=row["actual_usd"],
            cost_status=row["cost_status"],
            reservation_id=row["reservation_id"],
            usage=json_loads(row["usage_json"]),
            response=json_loads(row["response_json"]),
            error_text=row["error_text"],
            exit_code=row["exit_code"],
            created_at=row["created_at"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
        )
