from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from .audit import AuditLog
from .budget import BudgetManager
from .memory import MemoryManager
from .models import ProviderRequest
from .permissions import PermissionManager
from .providers.base import ProviderAdapter
from .statuses import TaskStatus
from .storage import SQLiteStorage
from .tasks import TaskManager
from .util import json_dumps, utc_now


NICHE_WORKFLOW: tuple[tuple[str, str, str], ...] = (
    ("market_research", "research_market", "Исследовать гипотезу игровой ниши"),
    ("competitor_analyst", "analyze_competitors", "Оценить конкурентов и оригинальность механики"),
    ("producer", "plan_project", "Оценить рамки и риски проекта"),
    ("game_designer", "design_game", "Сформировать концепцию и рамки GDD"),
)


@dataclass(frozen=True, slots=True)
class WorkflowResult:
    run_id: str
    parent_task_id: str
    child_task_ids: tuple[str, ...]
    report_path: Path
    status: str
    is_demo: bool


class WorkflowEngine:
    def __init__(
        self,
        *,
        storage: SQLiteStorage,
        tasks: TaskManager,
        memory: MemoryManager,
        permissions: PermissionManager,
        budget: BudgetManager,
        audit: AuditLog,
        report_dir: Path,
    ):
        self.storage = storage
        self.tasks = tasks
        self.memory = memory
        self.permissions = permissions
        self.budget = budget
        self.audit = audit
        self.report_dir = report_dir

    def run_niche_discovery(
        self,
        *,
        game_title: str,
        brief: str,
        provider: ProviderAdapter,
        is_demo: bool,
    ) -> WorkflowResult:
        if not is_demo:
            raise ValueError("На этапе 001 разрешён только демонстрационный workflow")
        run_id = str(uuid4())
        now = utc_now()
        workflow_input = {"game_title": game_title, "brief": brief, "mode": "DEMO"}
        with self.storage.connection() as connection:
            connection.execute(
                """
                INSERT INTO workflow_runs(
                    id, workflow_name, status, is_demo, input_json, output_json, created_at, updated_at
                ) VALUES (?, 'niche_discovery', 'IN_PROGRESS', 1, ?, '{}', ?, ?)
                """,
                (run_id, json_dumps(workflow_input), now, now),
            )
        parent = self.tasks.create(
            title=f"DEMO: исследование ниши — {game_title}",
            assigned_role="coordinator",
            input_data=workflow_input,
            status=TaskStatus.READY,
            workflow_run_id=run_id,
            is_demo=True,
        )
        self.tasks.transition(
            parent.id,
            TaskStatus.IN_PROGRESS,
            actor="coordinator",
            reason="Запущен последовательный DEMO workflow",
        )
        child_ids: list[str] = []
        previous_id: str | None = None
        for role_id, _action, title in NICHE_WORKFLOW:
            child = self.tasks.create(
                title=f"DEMO: {title}",
                assigned_role=role_id,
                input_data=workflow_input,
                parent_task_id=parent.id,
                workflow_run_id=run_id,
                is_demo=True,
            )
            if previous_id:
                self.tasks.add_dependency(child.id, previous_id)
            child_ids.append(child.id)
            previous_id = child.id

        context: list[dict[str, Any]] = []
        try:
            for (role_id, action, _title), task_id in zip(NICHE_WORKFLOW, child_ids, strict=True):
                self.permissions.require(role_id, action)
                task = self.tasks.make_ready_if_unblocked(task_id)
                if task.status != TaskStatus.READY:
                    raise RuntimeError(f"Зависимости задачи {task_id} не завершены")
                self.tasks.transition(
                    task_id,
                    TaskStatus.IN_PROGRESS,
                    actor="workflow_engine",
                    reason=f"Работа передана роли {role_id}",
                )
                self.budget.reserve(
                    provider=provider.name,
                    estimated_usd=0.0,
                    task_id=task_id,
                    note="DEMO local dry-run",
                )
                response = provider.generate(
                    ProviderRequest(
                        role_id=role_id,
                        task_id=task_id,
                        title=task.title,
                        input_data=workflow_input,
                        context=tuple(context),
                    )
                )
                if not response.is_demo or response.actual_cost_usd != 0:
                    raise RuntimeError("Dry-run provider вернул недопустимый не-DEMO или платный результат")
                self.tasks.set_output(task_id, response.content, actor=role_id)
                self.memory.remember(
                    f"workflow:{run_id}",
                    role_id,
                    response.content,
                    source_task_id=task_id,
                    actor=role_id,
                )
                self.tasks.transition(
                    task_id,
                    TaskStatus.REVIEW,
                    actor=role_id,
                    reason="Структурированный DEMO результат сохранён",
                )
                self.tasks.transition(
                    task_id,
                    TaskStatus.DONE,
                    actor="coordinator",
                    reason="DEMO результат принят для сводного отчёта",
                )
                context.append(response.content)

            report_path = self._write_report(run_id, game_title, brief, context, child_ids)
            parent_output = {
                "label": "DEMO",
                "demo": True,
                "workflow_run_id": run_id,
                "child_task_ids": child_ids,
                "report_path": str(report_path),
                "warning": "Не является результатом реального исследования рынка.",
            }
            self.tasks.set_output(parent.id, parent_output, actor="coordinator")
            self.tasks.transition(
                parent.id,
                TaskStatus.REVIEW,
                actor="coordinator",
                reason="Сводный DEMO отчёт сформирован",
            )
            self.tasks.transition(
                parent.id,
                TaskStatus.DONE,
                actor="coordinator",
                reason="Последовательный DEMO workflow завершён",
            )
            with self.storage.connection() as connection:
                connection.execute(
                    """
                    UPDATE workflow_runs SET status = 'DONE', output_json = ?, updated_at = ? WHERE id = ?
                    """,
                    (json_dumps(parent_output), utc_now(), run_id),
                )
            self.audit.record(
                actor="coordinator",
                action="workflow.completed",
                object_type="workflow_run",
                object_id=run_id,
                details={"mode": "DEMO", "child_task_count": len(child_ids)},
            )
            return WorkflowResult(
                run_id=run_id,
                parent_task_id=parent.id,
                child_task_ids=tuple(child_ids),
                report_path=report_path,
                status="DONE",
                is_demo=True,
            )
        except Exception as exc:
            self._mark_failed(run_id, parent.id, child_ids, str(exc))
            raise

    def _mark_failed(self, run_id: str, parent_id: str, child_ids: list[str], reason: str) -> None:
        for task_id in reversed(child_ids):
            task = self.tasks.get(task_id)
            if task.status in {
                TaskStatus.BACKLOG,
                TaskStatus.READY,
                TaskStatus.IN_PROGRESS,
                TaskStatus.REVIEW,
            }:
                self.tasks.transition(task_id, TaskStatus.FAILED, actor="workflow_engine", reason=reason)
        parent = self.tasks.get(parent_id)
        if parent.status in {TaskStatus.IN_PROGRESS, TaskStatus.REVIEW}:
            self.tasks.transition(parent_id, TaskStatus.FAILED, actor="workflow_engine", reason=reason)
        with self.storage.connection() as connection:
            connection.execute(
                "UPDATE workflow_runs SET status = 'FAILED', output_json = ?, updated_at = ? WHERE id = ?",
                (json_dumps({"error": reason}), utc_now(), run_id),
            )
        self.audit.record(
            actor="workflow_engine",
            action="workflow.failed",
            object_type="workflow_run",
            object_id=run_id,
            details={"error": reason},
            severity="CRITICAL",
        )

    def _write_report(
        self,
        run_id: str,
        game_title: str,
        brief: str,
        context: list[dict[str, Any]],
        child_ids: list[str],
    ) -> Path:
        self.report_dir.mkdir(parents=True, exist_ok=True)
        report_path = self.report_dir / f"demo_niche_{run_id}.md"
        lines = [
            "# DEMO — отчёт последовательного исследования ниши",
            "",
            "> ВНИМАНИЕ: это демонстрационные данные без внешнего исследования. Не использовать как рыночные факты.",
            "",
            f"- Игра: {game_title}",
            f"- Workflow: `{run_id}`",
            "- Режим: `DEMO / NO API / ZERO COST`",
            f"- Задание: {brief}",
            "",
        ]
        for result, task_id in zip(context, child_ids, strict=True):
            lines.extend(
                [
                    f"## {result['role_id']} — DEMO",
                    "",
                    f"Задача: `{task_id}`",
                    "",
                    result["summary"],
                    "",
                ]
            )
            lines.extend(f"- {finding}" for finding in result["findings"])
            lines.extend(["", f"Передача: {result['handoff']}", ""])
        lines.extend(
            [
                "## Решение",
                "",
                "Производственное решение не принято. Нужны реальное исследование с датированными источниками и подтверждение владельца.",
                "",
            ]
        )
        report_path.write_text("\n".join(lines), encoding="utf-8")
        return report_path

