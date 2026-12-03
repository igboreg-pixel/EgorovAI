from __future__ import annotations

from typing import Any

from .executor import AgentExecutionResult, AgentExecutor
from .providers.codex_adapter import CodexAdapter
from .providers.demo import DemoProvider
from .workflow import WorkflowEngine, WorkflowResult


class Coordinator:
    def __init__(self, workflow_engine: WorkflowEngine, agent_executor: AgentExecutor):
        self.workflow_engine = workflow_engine
        self.agent_executor = agent_executor

    def run_demo_niche_research(
        self,
        *,
        game_title: str = "Последний узел: Аварийный протокол",
        brief: str = "Проверить гипотезу ниши, оригинальность, рамки MVP и игровую концепцию.",
    ) -> WorkflowResult:
        return self.workflow_engine.run_niche_discovery(
            game_title=game_title,
            brief=brief,
            provider=DemoProvider(),
            is_demo=True,
        )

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
        return self.agent_executor.run_role_task(
            role_id=role_id,
            title=title,
            input_data=input_data,
            context_task_ids=context_task_ids,
            live=live,
            approval_id=approval_id,
            estimated_usd=estimated_usd,
            timeout_seconds=timeout_seconds,
            adapter=adapter,
        )

