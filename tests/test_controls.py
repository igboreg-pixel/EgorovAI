from __future__ import annotations

import unittest

from core.approvals import ApprovalRequired, CriticalAction
from core.budget import BudgetExceededError, InvalidPaidRequestPermit
from core.permissions import ActionNotAllowed
from core.providers.codex_adapter import CodexAdapter
from core.providers.base import ProviderDisabledError
from core.models import ProviderRequest
from core.statuses import TaskStatus

from tests.support import TemporaryProject


class ControlTests(unittest.TestCase):
    def setUp(self) -> None:
        self.project = TemporaryProject()
        self.app = self.project.app()

    def tearDown(self) -> None:
        self.project.cleanup()

    def test_budget_allows_authorized_limit_then_stops_and_allows_zero_cost(self) -> None:
        task = self.app.tasks.create(
            title="Authorized paid request",
            assigned_role="market_research",
            status=TaskStatus.READY,
        )
        approval_id = self.app.approvals.request(
            action=CriticalAction.PAID_EXTERNAL_REQUEST.value,
            description="Authorize budget test",
            requested_by="market_research",
        )
        self.app.approvals.decide(approval_id, approved=True, decided_by="owner")
        permit = self.app.budget.issue_paid_request_permit(
            provider="external",
            estimated_usd=3.0,
            task_id=task.id,
            approval_id=approval_id,
            approvals=self.app.approvals,
        )
        self.assertTrue(permit.reservation_id)
        with self.assertRaises(InvalidPaidRequestPermit):
            self.app.budget.reserve(
                provider="external",
                estimated_usd=0.01,
                task_id=task.id,
            )
        second_task = self.app.tasks.create(
            title="Blocked paid request",
            assigned_role="market_research",
            status=TaskStatus.READY,
        )
        second_approval = self.app.approvals.request(
            action=CriticalAction.PAID_EXTERNAL_REQUEST.value,
            description="Must be blocked by existing reserve",
            requested_by="market_research",
        )
        self.app.approvals.decide(second_approval, approved=True, decided_by="owner")
        with self.assertRaises(BudgetExceededError):
            self.app.budget.issue_paid_request_permit(
                provider="external",
                estimated_usd=0.01,
                task_id=second_task.id,
                approval_id=second_approval,
                approvals=self.app.approvals,
            )
        ledger_id = self.app.budget.reserve(
            provider="local-test",
            estimated_usd=0.0,
            task_id=None,
        )
        self.assertTrue(ledger_id)

    def test_critical_permission_requires_matching_owner_approval(self) -> None:
        task = self.app.tasks.create(
            title="Будущее изменение GDevelop",
            assigned_role="developer",
            status=TaskStatus.READY,
        )
        self.app.tasks.transition(task.id, TaskStatus.IN_PROGRESS, actor="developer")
        action = CriticalAction.MODIFY_GDEVELOP_PROJECT.value
        with self.assertRaises(ApprovalRequired):
            self.app.permissions.require("developer", action)
        approval_id = self.app.approvals.request(
            action=action,
            description="Тест разрешений; действие не выполняется",
            requested_by="developer",
            task_id=task.id,
        )
        self.assertEqual(TaskStatus.WAITING_APPROVAL, self.app.tasks.get(task.id).status)
        self.app.approvals.decide(approval_id, approved=True, decided_by="owner")
        self.app.permissions.require("developer", action, approval_id, task.id)
        self.assertEqual(TaskStatus.IN_PROGRESS, self.app.tasks.get(task.id).status)

    def test_role_cannot_use_unlisted_action(self) -> None:
        with self.assertRaises(ActionNotAllowed):
            self.app.permissions.require("game_designer", "publish_game")

    def test_audit_redacts_secret_shaped_fields(self) -> None:
        self.app.audit.record(
            actor="test",
            action="redaction.test",
            object_type="test",
            details={"api_key": "must-not-appear", "nested": {"password": "hidden"}},
        )
        event = self.app.audit.list(1)[0]
        self.assertEqual("[REDACTED]", event["details"]["api_key"])
        self.assertEqual("[REDACTED]", event["details"]["nested"]["password"])

    def test_codex_adapter_cannot_execute(self) -> None:
        request = ProviderRequest(
            role_id="developer",
            task_id="demo",
            title="Не запускать",
            input_data={},
        )
        with self.assertRaises(InvalidPaidRequestPermit):
            CodexAdapter(project_root=self.project.root).generate(request)


if __name__ == "__main__":
    unittest.main()

