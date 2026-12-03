from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .approvals import ApprovalManager
from .audit import AuditLog
from .budget import BudgetManager
from .coordinator import Coordinator
from .executions import ExecutionHistory
from .executor import AgentExecutor
from .memory import MemoryManager
from .permissions import PermissionManager
from .registry import AgentRegistry
from .storage import SQLiteStorage
from .tasks import TaskManager
from .util import utc_now
from .workflow import WorkflowEngine


@dataclass(frozen=True, slots=True)
class EgorovApp:
    project_root: Path
    storage: SQLiteStorage
    audit: AuditLog
    registry: AgentRegistry
    tasks: TaskManager
    memory: MemoryManager
    approvals: ApprovalManager
    permissions: PermissionManager
    budget: BudgetManager
    executions: ExecutionHistory
    executor: AgentExecutor
    workflow: WorkflowEngine
    coordinator: Coordinator


def create_app(
    project_root: Path | None = None,
    database_path: Path | None = None,
) -> EgorovApp:
    root = (project_root or Path(__file__).resolve().parents[1]).resolve()
    database = database_path or root / "data" / "egorov_ai.db"
    storage = SQLiteStorage(database)
    storage.initialize(utc_now())
    audit = AuditLog(storage)
    registry = AgentRegistry(storage, audit, root)
    registry.sync_from_file()
    tasks = TaskManager(storage, registry, audit)
    memory = MemoryManager(storage, audit)
    approvals = ApprovalManager(storage, audit, tasks)
    permissions = PermissionManager(registry, approvals)
    budget = BudgetManager(storage, audit)
    executions = ExecutionHistory(storage, audit)
    executor = AgentExecutor(
        project_root=root,
        registry=registry,
        tasks=tasks,
        memory=memory,
        approvals=approvals,
        permissions=permissions,
        budget=budget,
        audit=audit,
        history=executions,
    )
    workflow = WorkflowEngine(
        storage=storage,
        tasks=tasks,
        memory=memory,
        permissions=permissions,
        budget=budget,
        audit=audit,
        report_dir=root / "reports",
    )
    coordinator = Coordinator(workflow, executor)
    return EgorovApp(
        project_root=root,
        storage=storage,
        audit=audit,
        registry=registry,
        tasks=tasks,
        memory=memory,
        approvals=approvals,
        permissions=permissions,
        budget=budget,
        executions=executions,
        executor=executor,
        workflow=workflow,
        coordinator=coordinator,
    )

