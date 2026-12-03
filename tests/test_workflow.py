from __future__ import annotations

import unittest

from core.statuses import TaskStatus
from core.workflow import NICHE_WORKFLOW

from tests.support import TemporaryProject


class WorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.project = TemporaryProject()
        self.app = self.project.app()

    def tearDown(self) -> None:
        self.project.cleanup()

    def test_demo_workflow_passes_results_sequentially(self) -> None:
        result = self.app.coordinator.run_demo_niche_research()
        self.assertEqual("DONE", result.status)
        self.assertTrue(result.is_demo)
        self.assertTrue(result.report_path.is_file())
        self.assertEqual(4, len(result.child_task_ids))

        tasks = [self.app.tasks.get(task_id) for task_id in result.child_task_ids]
        self.assertEqual([item[0] for item in NICHE_WORKFLOW], [task.assigned_role for task in tasks])
        self.assertTrue(all(task.status == TaskStatus.DONE for task in tasks))
        self.assertTrue(all(task.output_data["demo"] for task in tasks))
        self.assertTrue(all(task.output_data["label"] == "DEMO" for task in tasks))

        parent = self.app.tasks.get(result.parent_task_id)
        self.assertEqual(TaskStatus.DONE, parent.status)
        self.assertIn("Не является результатом", parent.output_data["warning"])
        self.assertEqual(4, len(self.app.memory.list_namespace(f"workflow:{result.run_id}")))

        report = result.report_path.read_text(encoding="utf-8")
        self.assertIn("DEMO", report)
        self.assertIn("без внешнего исследования", report)

    def test_demo_workflow_records_zero_cost_operations(self) -> None:
        self.app.coordinator.run_demo_niche_research()
        summary = self.app.budget.summary()
        self.assertEqual(0.0, summary["committed_usd"])
        with self.app.storage.connection() as connection:
            count = connection.execute(
                "SELECT COUNT(*) FROM budget_ledger WHERE kind = 'LOCAL_ZERO_COST'"
            ).fetchone()[0]
        self.assertEqual(4, count)


if __name__ == "__main__":
    unittest.main()

