from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .approvals import ApprovalManager, ApprovalRequired
from .audit import AuditLog
from .budget import (
    BudgetExceededError,
    BudgetManager,
    InvalidPaidRequestPermit,
    PaidRequestPermit,
)
from .executions import ExecutionHistory, ExecutorBusyError
from .memory import MemoryManager
from .models import ProviderRequest
from .permissions import PermissionManager
from .providers.base import ProviderDisabledError
from .providers.codex_adapter import CodexAdapter, CodexExecutionError
from .registry import AgentRegistry
from .security import sanitize
from .statuses import TaskStatus
from .tasks import TaskManager


ROLE_PRIMARY_ACTION: dict[str, str] = {
    "coordinator": "manage_tasks",
    "market_research": "research_market",
    "competitor_analyst": "analyze_competitors",
    "producer": "plan_project",
    "game_designer": "design_game",
    "developer": "develop_code",
    "art_audio": "specify_assets",
    "qa": "report_defects",
    "release_manager": "prepare_release",
    "monetization": "design_monetization",
    "business_analyst": "analyze_business",
}


@dataclass(frozen=True, slots=True)
class AgentExecutionResult:
    run_id: str
    task_id: str
    role_id: str
    mode: str
    status: str
    estimated_usd: float | None
    actual_usd: float | None
    cost_status: str
    usage: dict[str, Any] = field(default_factory=dict)
    output: dict[str, Any] = field(default_factory=dict)


class AgentExecutor:
    def __init__(
        self,
        *,
        project_root: Path,
        registry: AgentRegistry,
        tasks: TaskManager,
        memory: MemoryManager,
        approvals: ApprovalManager,
        permissions: PermissionManager,
        budget: BudgetManager,
        audit: AuditLog,
        history: ExecutionHistory,
    ):
        self.project_root = project_root.resolve()
        self.registry = registry
        self.tasks = tasks
        self.memory = memory
        self.approvals = approvals
        self.permissions = permissions
        self.budget = budget
        self.audit = audit
        self.history = history

    def run_role_task(
        self,
        *,
        role_id: str,
        title: str,
        input_data: dict[str, Any] | None = None,
        context_task_ids: tuple[str, ...] = (),
        live: bool = False,
        approval_id: str | None = None,
        estimated_usd: float | None = None,
        timeout_seconds: int = 900,
        adapter: CodexAdapter | None = None,
    ) -> AgentExecutionResult:
        if live:
            if not approval_id:
                raise ApprovalRequired(
                    "LIVE-запуск требует одноразовое APPROVED owner-подтверждение из Approval Manager"
                )
            if estimated_usd is None or not math.isfinite(estimated_usd) or estimated_usd <= 0:
                raise BudgetExceededError(
                    "LIVE-запуск требует достоверную положительную предварительную оценку --estimated-usd"
                )
        elif estimated_usd not in (None, 0.0):
            raise ValueError("DRY-RUN не резервирует платный бюджет")

        role = self.registry.get(role_id)
        action = ROLE_PRIMARY_ACTION.get(role_id)
        if action is None:
            raise KeyError(f"Для роли не задано основное действие: {role_id}")
        self.permissions.require(role_id, action)

        instruction_path = (self.project_root / role.instruction_path).resolve()
        try:
            instruction_path.relative_to(self.project_root)
        except ValueError as exc:
            raise ValueError("Инструкция роли находится вне рабочей папки") from exc
        role_instruction = instruction_path.read_text(encoding="utf-8")

        context: list[dict[str, Any]] = []
        for context_task_id in context_task_ids:
            context_task = self.tasks.get(context_task_id)
            if context_task.status != TaskStatus.DONE:
                raise RuntimeError(
                    f"Контекстная задача {context_task_id} не завершена: {context_task.status.value}"
                )
            context.append(
                {
                    "task_id": context_task.id,
                    "role_id": context_task.assigned_role,
                    "output": context_task.output_data,
                }
            )

        safe_input = sanitize(input_data or {})
        task = self.tasks.create(
            title=title,
            assigned_role=role_id,
            input_data={
                **safe_input,
                "context_task_ids": list(context_task_ids),
                "execution_mode": "LIVE" if live else "DRY_RUN",
            },
            status=TaskStatus.BACKLOG,
            is_demo=False,
            actor="coordinator",
        )
        for context_task_id in context_task_ids:
            self.tasks.add_dependency(task.id, context_task_id)
        task = self.tasks.make_ready_if_unblocked(task.id, actor="agent_executor")
        if task.status != TaskStatus.READY:
            raise RuntimeError("Задача не разблокирована завершённым контекстом")

        request = ProviderRequest(
            role_id=role_id,
            task_id=task.id,
            title=title,
            input_data=task.input_data,
            context=tuple(context),
            role_instruction=role_instruction,
        )
        codex = adapter or CodexAdapter(
            project_root=self.project_root,
            timeout_seconds=timeout_seconds,
        )
        preview = codex.preview(request)
        mode = "LIVE" if live else "DRY_RUN"
        initial_status = "PLANNED" if live else "DRY_RUN"
        run = self.history.create(
            task_id=task.id,
            provider=codex.name,
            role_id=role_id,
            mode=mode,
            status=initial_status,
            command=tuple(preview["command"]),
            working_directory=str(preview["working_directory"]),
            prompt_sha256=str(preview["prompt_sha256"]),
            estimated_usd=estimated_usd,
            cost_status="ESTIMATED_ONLY" if live else "NOT_APPLICABLE",
        )

        if not live:
            finished = self.history.finish(
                run.id,
                status="DRY_RUN",
                cost_status="NOT_APPLICABLE",
                response={
                    "would_execute": True,
                    "sandbox": preview["sandbox"],
                    "timeout_seconds": preview["timeout_seconds"],
                },
            )
            return self._result(finished)

        lock_acquired = False
        reservation_id: str | None = None
        permit: PaidRequestPermit | None = None
        try:
            self.history.acquire_lock(run.id)
            lock_acquired = True
            codex.verify()
            permit = self.budget.issue_paid_request_permit(
                provider=codex.name,
                estimated_usd=float(estimated_usd),
                task_id=task.id,
                approval_id=str(approval_id),
                approvals=self.approvals,
                note=f"Codex LIVE estimate for provider_run {run.id}",
            )
            reservation_id = permit.reservation_id
            self.history.attach_reservation(run.id, reservation_id)
            self.tasks.transition(
                task.id,
                TaskStatus.IN_PROGRESS,
                actor="agent_executor",
                reason="Запущен один последовательный Codex LIVE executor",
            )
            self.history.mark_running(run.id)
            response = codex.generate(request, permit)
            cost_status = str(response.metadata["cost_status"])
            output = {
                **response.content,
                "execution": {
                    "provider": response.provider,
                    "provider_run_id": run.id,
                    "estimated_usd": estimated_usd,
                    "actual_usd": response.actual_cost_usd,
                    "cost_status": cost_status,
                    "cost_source": response.metadata.get("cost_source"),
                    "usage": response.metadata.get("usage", {}),
                },
            }
            output = sanitize(output)
            self.tasks.set_output(task.id, output, actor=role_id)
            self.memory.remember(
                "role-results",
                task.id,
                output,
                source_task_id=task.id,
                actor=role_id,
            )
            self.tasks.transition(
                task.id,
                TaskStatus.REVIEW,
                actor=role_id,
                reason="Структурированный LIVE-результат сохранён",
            )
            self.tasks.transition(
                task.id,
                TaskStatus.DONE,
                actor="coordinator",
                reason="Результат принят в последовательную передачу",
            )
            finished = self.history.finish(
                run.id,
                status="SUCCEEDED",
                actual_usd=response.actual_cost_usd,
                cost_status=cost_status,
                usage=response.metadata.get("usage", {}),
                response=output,
                exit_code=response.metadata.get("exit_code"),
            )
            return self._result(finished)
        except BudgetExceededError as exc:
            self._fail_task(task.id, str(exc))
            self.history.finish(
                run.id,
                status="BLOCKED_BUDGET",
                cost_status="ESTIMATED_ONLY",
                error_text=str(exc),
            )
            raise
        except ExecutorBusyError as exc:
            self._fail_task(task.id, str(exc))
            self.history.finish(
                run.id,
                status="BLOCKED_POLICY",
                cost_status="ESTIMATED_ONLY",
                error_text=str(exc),
            )
            raise
        except (ProviderDisabledError, ApprovalRequired, InvalidPaidRequestPermit) as exc:
            self._fail_task(task.id, str(exc))
            self.history.finish(
                run.id,
                status="BLOCKED_POLICY",
                cost_status="ESTIMATED_ONLY",
                error_text=str(exc),
            )
            raise
        except CodexExecutionError as exc:
            self._fail_task(task.id, str(exc))
            self.history.finish(
                run.id,
                status=exc.status,
                actual_usd=exc.actual_cost_usd,
                cost_status=exc.cost_status or "ESTIMATED_ONLY",
                usage=exc.usage,
                error_text=str(exc),
                exit_code=exc.exit_code,
            )
            raise
        except Exception as exc:
            self._fail_task(task.id, str(exc))
            self.history.finish(
                run.id,
                status="FAILED",
                cost_status="ESTIMATED_ONLY",
                error_text=str(exc),
            )
            raise
        finally:
            if lock_acquired:
                self.history.release_lock(run.id)

    def _fail_task(self, task_id: str, reason: str) -> None:
        task = self.tasks.get(task_id)
        if task.status in {
            TaskStatus.BACKLOG,
            TaskStatus.READY,
            TaskStatus.IN_PROGRESS,
            TaskStatus.REVIEW,
        }:
            self.tasks.transition(
                task_id,
                TaskStatus.FAILED,
                actor="agent_executor",
                reason=reason[:500],
            )

    @staticmethod
    def _result(run: Any) -> AgentExecutionResult:
        return AgentExecutionResult(
            run_id=run.id,
            task_id=run.task_id,
            role_id=run.role_id,
            mode=run.mode,
            status=run.status,
            estimated_usd=run.estimated_usd,
            actual_usd=run.actual_usd,
            cost_status=run.cost_status,
            usage=run.usage,
            output=run.response,
        )
