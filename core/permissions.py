from __future__ import annotations

from .approvals import ApprovalManager, CRITICAL_ACTIONS
from .registry import AgentRegistry


class ActionNotAllowed(PermissionError):
    pass


class PermissionManager:
    def __init__(self, registry: AgentRegistry, approvals: ApprovalManager):
        self.registry = registry
        self.approvals = approvals

    def require(
        self,
        role_id: str,
        action: str,
        approval_id: str | None = None,
        task_id: str | None = None,
    ) -> None:
        role = self.registry.get(role_id)
        if action not in role.allowed_actions:
            raise ActionNotAllowed(f"Роль '{role_id}' не имеет полномочия '{action}'")
        if action in CRITICAL_ACTIONS:
            self.approvals.require_approved(action, approval_id, task_id)

    def is_allowed(
        self,
        role_id: str,
        action: str,
        approval_id: str | None = None,
        task_id: str | None = None,
    ) -> bool:
        try:
            self.require(role_id, action, approval_id, task_id)
        except PermissionError:
            return False
        return True

