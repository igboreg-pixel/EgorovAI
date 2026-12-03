from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .statuses import TaskStatus


@dataclass(frozen=True, slots=True)
class AgentRole:
    id: str
    order_index: int
    name: str
    instruction_path: str
    tools: tuple[str, ...]
    allowed_actions: tuple[str, ...]
    active: bool = True


@dataclass(frozen=True, slots=True)
class Task:
    id: str
    title: str
    assigned_role: str
    status: TaskStatus
    input_data: dict[str, Any] = field(default_factory=dict)
    output_data: dict[str, Any] = field(default_factory=dict)
    parent_task_id: str | None = None
    workflow_run_id: str | None = None
    is_demo: bool = False
    created_at: str = ""
    updated_at: str = ""


@dataclass(frozen=True, slots=True)
class ProviderRequest:
    role_id: str
    task_id: str
    title: str
    input_data: dict[str, Any]
    context: tuple[dict[str, Any], ...] = ()
    role_instruction: str = ""


@dataclass(frozen=True, slots=True)
class ProviderResponse:
    provider: str
    content: dict[str, Any]
    estimated_cost_usd: float = 0.0
    actual_cost_usd: float | None = 0.0
    is_demo: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

