from __future__ import annotations

import json
import subprocess
import threading
import unittest
from typing import Any

from core.approvals import ApprovalRequired, CriticalAction
from core.budget import BudgetExceededError, InvalidPaidRequestPermit
from core.cli import build_parser
from core.providers.base import ProviderDisabledError
from core.executor import ROLE_PRIMARY_ACTION
from core.models import ProviderRequest
from core.providers.codex_adapter import CodexAdapter, CodexExecutionError
from core.statuses import TaskStatus

from tests.support import TemporaryProject


def role_result(summary: str) -> dict[str, Any]:
    return {
        "summary": summary,
        "findings": [f"finding: {summary}"],
        "deliverables": [],
        "assumptions": [],
        "open_questions": [],
        "evidence": [],
        "handoff": "Передать Coordinator.",
    }


def jsonl_response(
    summary: str,
    *,
    actual_cost_usd: float | None = None,
    input_tokens: int = 100,
) -> str:
    events = [
        {"type": "thread.started", "thread_id": "fake-thread"},
        {
            "type": "item.completed",
            "item": {
                "type": "agent_message",
                "text": json.dumps(role_result(summary), ensure_ascii=False),
            },
        },
        {
            "type": "turn.completed",
            "usage": {"input_tokens": input_tokens, "output_tokens": 40},
        },
    ]
    if actual_cost_usd is not None:
        events[-1]["actual_cost_usd"] = actual_cost_usd
    return "\n".join(json.dumps(event, ensure_ascii=False) for event in events)


class FakeCodexRunner:
    def __init__(
        self,
        responses: list[subprocess.CompletedProcess[str]] | None = None,
        *,
        version: str = "0.172.0",
    ):
        self.responses = list(responses or [])
        self.version = version
        self.calls: list[tuple[list[str], dict[str, Any]]] = []

    def __call__(self, command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append((list(command), dict(kwargs)))
        if command[1:] == ["--version"]:
            return subprocess.CompletedProcess(command, 0, f"codex-cli {self.version}\n", "")
        if len(command) > 1 and command[1] == "exec":
            if not self.responses:
                raise AssertionError("Unexpected Codex exec call")
            return self.responses.pop(0)
        raise AssertionError(f"Unexpected command: {command}")

    @property
    def exec_calls(self) -> list[tuple[list[str], dict[str, Any]]]:
        return [call for call in self.calls if len(call[0]) > 1 and call[0][1] == "exec"]


class ExecutorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.project = TemporaryProject()
        self.app = self.project.app()

    def tearDown(self) -> None:
        self.project.cleanup()

    def adapter(self, runner: FakeCodexRunner, *, live: bool = True) -> CodexAdapter:
        return CodexAdapter(
            project_root=self.project.root,
            executable="codex",
            timeout_seconds=30,
            runner=runner,
        )

    def approved_paid_action(self, *, task_id: str | None = None) -> str:
        approval_id = self.app.approvals.request(
            action=CriticalAction.PAID_EXTERNAL_REQUEST.value,
            description="One-use Codex LIVE test approval",
            requested_by="coordinator",
            task_id=task_id,
        )
        self.app.approvals.decide(approval_id, approved=True, decided_by="owner")
        return approval_id

    def run_live(
        self,
        runner: FakeCodexRunner,
        *,
        role_id: str = "market_research",
        title: str = "Test role execution",
        estimated_usd: float = 0.25,
        context_task_ids: tuple[str, ...] = (),
    ):
        approval_id = self.approved_paid_action()
        return self.app.coordinator.run_role_task(
            role_id=role_id,
            title=title,
            input_data={"brief": "Use only provided evidence"},
            context_task_ids=context_task_ids,
            live=True,
            approval_id=approval_id,
            estimated_usd=estimated_usd,
            adapter=self.adapter(runner),
        )

    def test_dry_run_is_default_and_never_invokes_process(self) -> None:
        runner = FakeCodexRunner()
        result = self.app.coordinator.run_role_task(
            role_id="market_research",
            title="Preview research",
            input_data={"brief": "Preview only"},
            adapter=self.adapter(runner, live=False),
        )
        self.assertEqual("DRY_RUN", result.status)
        self.assertEqual([], runner.calls)
        self.assertEqual(TaskStatus.READY, self.app.tasks.get(result.task_id).status)
        restored = self.app.executions.get(result.run_id)
        self.assertEqual("read-only", restored.response["sandbox"])
        self.assertEqual(64, len(restored.prompt_sha256))

    def test_every_registered_role_has_one_primary_executor_action(self) -> None:
        role_ids = {role.id for role in self.app.registry.list()}
        self.assertEqual(role_ids, set(ROLE_PRIMARY_ACTION))
        for role_id, action in ROLE_PRIMARY_ACTION.items():
            self.app.permissions.require(role_id, action)

    def test_live_exec_is_safe_structured_and_records_actual_cost(self) -> None:
        runner = FakeCodexRunner(
            [subprocess.CompletedProcess([], 0, jsonl_response("real result", actual_cost_usd=0.12), "")]
        )
        result = self.run_live(runner)

        self.assertEqual("SUCCEEDED", result.status)
        self.assertEqual(0.12, result.actual_usd)
        self.assertEqual("ACTUAL_REPORTED", result.cost_status)
        self.assertEqual(TaskStatus.DONE, self.app.tasks.get(result.task_id).status)
        self.assertEqual("real result", self.app.tasks.get(result.task_id).output_data["summary"])
        self.assertEqual(0.12, self.app.budget.summary()["committed_usd"])

        self.assertEqual(1, len(runner.exec_calls))
        command, kwargs = runner.exec_calls[0]
        self.assertEqual(
            [
                "codex",
                "exec",
                "--json",
                "--sandbox",
                "read-only",
                "--skip-git-repo-check",
                "-",
            ],
            command,
        )
        self.assertFalse(kwargs["shell"])
        self.assertEqual(str(self.project.root.resolve()), kwargs["cwd"])
        self.assertIn("# 02 — Market Research", kwargs["input"])
        self.assertNotIn(kwargs["input"], " ".join(command))

    def test_results_are_passed_to_next_role_sequentially(self) -> None:
        first_runner = FakeCodexRunner(
            [subprocess.CompletedProcess([], 0, jsonl_response("first evidence", actual_cost_usd=0.05), "")]
        )
        first = self.run_live(first_runner, estimated_usd=0.10)

        second_runner = FakeCodexRunner(
            [subprocess.CompletedProcess([], 0, jsonl_response("second analysis", actual_cost_usd=0.07), "")]
        )
        second = self.run_live(
            second_runner,
            role_id="competitor_analyst",
            title="Analyze accepted research",
            estimated_usd=0.10,
            context_task_ids=(first.task_id,),
        )

        self.assertEqual("SUCCEEDED", second.status)
        prompt = second_runner.exec_calls[0][1]["input"]
        self.assertIn("first evidence", prompt)
        with self.app.storage.connection() as connection:
            dependency = connection.execute(
                "SELECT depends_on_task_id FROM task_dependencies WHERE task_id = ?",
                (second.task_id,),
            ).fetchone()[0]
        self.assertEqual(first.task_id, dependency)

    def test_unknown_actual_cost_keeps_estimate_reserved_and_stops_next_live(self) -> None:
        first_runner = FakeCodexRunner(
            [subprocess.CompletedProcess([], 0, jsonl_response("unknown cost"), "")]
        )
        first = self.run_live(first_runner, estimated_usd=0.25)
        self.assertEqual("ESTIMATED_ONLY", first.cost_status)
        self.assertIsNone(first.actual_usd)
        self.assertEqual(0.25, self.app.budget.summary()["reserved_usd"])

        second_runner = FakeCodexRunner(
            [subprocess.CompletedProcess([], 0, jsonl_response("must not run"), "")]
        )
        with self.assertRaises(BudgetExceededError):
            self.run_live(second_runner, estimated_usd=0.01)
        self.assertEqual([], second_runner.exec_calls)
        self.assertEqual("BLOCKED_BUDGET", self.app.executions.list(1)[0].status)

    def test_cli_accepts_brief_without_json_escaping(self) -> None:
        args = build_parser().parse_args(
            [
                "agent-run",
                "--role",
                "market_research",
                "--title",
                "Research",
                "--brief",
                "Проверить рынок",
            ]
        )
        self.assertEqual("Проверить рынок", args.brief)
        self.assertFalse(args.live)

    def test_direct_adapter_call_without_budget_permit_is_blocked(self) -> None:
        runner = FakeCodexRunner(
            [subprocess.CompletedProcess([], 0, jsonl_response("must not run"), "")]
        )
        request = ProviderRequest(
            role_id="market_research",
            task_id="direct-call",
            title="Direct call",
            input_data={},
            role_instruction="Research safely.",
        )
        with self.assertRaises(InvalidPaidRequestPermit):
            self.adapter(runner).generate(request)
        with self.assertRaises(InvalidPaidRequestPermit):
            self.adapter(runner).generate(request, "LIVE_CODEX_EXEC")  # type: ignore[arg-type]
        self.assertEqual([], runner.calls)

    def test_non_owner_approval_cannot_issue_paid_permit(self) -> None:
        task = self.app.tasks.create(
            title="Reject non-owner approval",
            assigned_role="market_research",
            status=TaskStatus.READY,
        )
        approval_id = self.app.approvals.request(
            action=CriticalAction.PAID_EXTERNAL_REQUEST.value,
            description="Invalid decision authority",
            requested_by="coordinator",
            task_id=task.id,
        )
        self.app.approvals.decide(approval_id, approved=True, decided_by="not-owner")
        with self.assertRaises(ApprovalRequired):
            self.app.budget.issue_paid_request_permit(
                provider="codex-cli",
                estimated_usd=0.10,
                task_id=task.id,
                approval_id=approval_id,
                approvals=self.app.approvals,
            )

    def test_low_level_exec_without_internal_gate_is_blocked(self) -> None:
        runner = FakeCodexRunner(
            [subprocess.CompletedProcess([], 0, jsonl_response("must not run"), "")]
        )
        adapter = self.adapter(runner)
        with self.assertRaises(InvalidPaidRequestPermit):
            adapter._run_process(
                ("codex", "exec", "--json", "-"),
                input_text="do not run",
                timeout_seconds=30,
            )
        self.assertEqual([], runner.calls)

    def test_paid_permit_is_one_use(self) -> None:
        task = self.app.tasks.create(
            title="One-use permit",
            assigned_role="market_research",
            status=TaskStatus.READY,
        )
        approval_id = self.approved_paid_action(task_id=task.id)
        permit = self.app.budget.issue_paid_request_permit(
            provider="codex-cli",
            estimated_usd=0.10,
            task_id=task.id,
            approval_id=approval_id,
            approvals=self.app.approvals,
        )
        with self.assertRaises(ApprovalRequired):
            self.app.budget.issue_paid_request_permit(
                provider="codex-cli",
                estimated_usd=0.10,
                task_id=task.id,
                approval_id=approval_id,
                approvals=self.app.approvals,
            )
        runner = FakeCodexRunner(
            [subprocess.CompletedProcess([], 0, jsonl_response("authorized", actual_cost_usd=0.05), "")]
        )
        adapter = self.adapter(runner)
        request = ProviderRequest(
            role_id="market_research",
            task_id=task.id,
            title=task.title,
            input_data={},
            role_instruction="Research safely.",
        )
        response = adapter.generate(request, permit)
        self.assertEqual("authorized", response.content["summary"])
        self.assertEqual(0.05, self.app.budget.summary()["committed_usd"])
        with self.assertRaises(InvalidPaidRequestPermit):
            adapter.generate(request, permit)
        self.assertEqual(1, len(runner.exec_calls))

    def test_concurrent_authorizations_cannot_exceed_budget(self) -> None:
        second_app = self.project.app()
        task_ids: list[str] = []
        approval_ids: list[str] = []
        for index in range(2):
            task = self.app.tasks.create(
                title=f"Concurrent {index}",
                assigned_role="market_research",
                status=TaskStatus.READY,
            )
            task_ids.append(task.id)
            approval_ids.append(self.approved_paid_action(task_id=task.id))

        barrier = threading.Barrier(2)
        successes: list[str] = []
        errors: list[Exception] = []

        def issue(app, task_id: str, approval_id: str) -> None:
            try:
                barrier.wait()
                permit = app.budget.issue_paid_request_permit(
                    provider="codex-cli",
                    estimated_usd=2.0,
                    task_id=task_id,
                    approval_id=approval_id,
                    approvals=app.approvals,
                )
                successes.append(permit.reservation_id)
            except Exception as exc:
                errors.append(exc)

        threads = [
            threading.Thread(target=issue, args=(self.app, task_ids[0], approval_ids[0])),
            threading.Thread(target=issue, args=(second_app, task_ids[1], approval_ids[1])),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(1, len(successes))
        self.assertEqual(1, len(errors))
        self.assertIsInstance(errors[0], BudgetExceededError)
        summary = self.app.budget.summary()
        self.assertLessEqual(summary["committed_usd"] + summary["reserved_usd"], 3.0)

    def test_cli_error_is_saved_without_retry_and_without_secret(self) -> None:
        runner = FakeCodexRunner(
            [subprocess.CompletedProcess([], 9, "", "failed sk-testsecret1234567890")]
        )
        with self.assertRaises(CodexExecutionError):
            self.run_live(runner)
        self.assertEqual(1, len(runner.exec_calls))
        run = self.app.executions.list(1)[0]
        self.assertEqual("FAILED", run.status)
        self.assertNotIn("sk-testsecret", run.error_text)
        self.assertIn("[REDACTED]", run.error_text)
        self.assertEqual(TaskStatus.FAILED, self.app.tasks.get(run.task_id).status)
        self.assertEqual(0.25, self.app.budget.summary()["reserved_usd"])

    def test_version_mismatch_blocks_before_exec(self) -> None:
        runner = FakeCodexRunner(version="0.171.0")
        with self.assertRaises(ProviderDisabledError):
            self.run_live(runner)
        self.assertEqual([], runner.exec_calls)
        self.assertEqual("BLOCKED_POLICY", self.app.executions.list(1)[0].status)

    def test_history_and_result_survive_restart(self) -> None:
        runner = FakeCodexRunner(
            [subprocess.CompletedProcess([], 0, jsonl_response("persistent", actual_cost_usd=0.03), "")]
        )
        result = self.run_live(runner)
        recreated = self.project.app()
        restored_run = recreated.executions.get(result.run_id)
        restored_task = recreated.tasks.get(result.task_id)
        self.assertEqual("SUCCEEDED", restored_run.status)
        self.assertEqual("persistent", restored_task.output_data["summary"])

    def test_secret_shaped_input_is_not_saved_or_sent(self) -> None:
        runner = FakeCodexRunner()
        result = self.app.coordinator.run_role_task(
            role_id="market_research",
            title="Secret redaction preview",
            input_data={"api_key": "sk-testsecret1234567890", "brief": "safe"},
            adapter=self.adapter(runner, live=False),
        )
        task = self.app.tasks.get(result.task_id)
        self.assertEqual("[REDACTED]", task.input_data["api_key"])
        run = self.app.executions.get(result.run_id)
        serialized = json.dumps(run.response, ensure_ascii=False) + json.dumps(run.command)
        self.assertNotIn("sk-testsecret", serialized)


if __name__ == "__main__":
    unittest.main()
