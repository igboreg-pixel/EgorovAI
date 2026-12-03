from __future__ import annotations

import unittest

from core.statuses import InvalidStatusTransition, TaskStatus

from tests.support import TemporaryProject


class RegistryAndTasksTests(unittest.TestCase):
    def setUp(self) -> None:
        self.project = TemporaryProject()
        self.app = self.project.app()

    def tearDown(self) -> None:
        self.project.cleanup()

    def test_exactly_eleven_ordered_roles_with_complete_instructions(self) -> None:
        roles = self.app.registry.list()
        self.assertEqual(11, len(roles))
        self.assertEqual(list(range(1, 12)), [role.order_index for role in roles])
        required_headings = (
            "## Назначение",
            "## Зона ответственности",
            "## Полномочия",
            "## Входные данные",
            "## Выходные данные",
            "## Доступные инструменты",
            "## Ограничения",
            "## Критерии качества",
            "## Передача результата",
        )
        for role in roles:
            content = (self.project.root / role.instruction_path).read_text(encoding="utf-8")
            for heading in required_headings:
                self.assertIn(heading, content, f"{role.id}: {heading}")

    def test_task_state_is_persistent_after_app_restart(self) -> None:
        task = self.app.tasks.create(
            title="Проверить сохранение",
            assigned_role="qa",
            status=TaskStatus.READY,
        )
        self.app.tasks.transition(task.id, TaskStatus.IN_PROGRESS, actor="qa")
        recreated = self.project.app()
        restored = recreated.tasks.get(task.id)
        self.assertEqual(TaskStatus.IN_PROGRESS, restored.status)
        self.assertEqual("qa", restored.assigned_role)

    def test_invalid_transition_is_rejected(self) -> None:
        task = self.app.tasks.create(title="Нельзя пропускать этап", assigned_role="producer")
        with self.assertRaises(InvalidStatusTransition):
            self.app.tasks.transition(task.id, TaskStatus.DONE, actor="producer")

    def test_dependency_unlocks_only_after_predecessor_done(self) -> None:
        first = self.app.tasks.create(title="Первая", assigned_role="market_research")
        second = self.app.tasks.create(title="Вторая", assigned_role="competitor_analyst")
        self.app.tasks.add_dependency(second.id, first.id)
        self.assertEqual(TaskStatus.BACKLOG, self.app.tasks.make_ready_if_unblocked(second.id).status)
        self.app.tasks.transition(first.id, TaskStatus.READY, actor="coordinator")
        self.app.tasks.transition(first.id, TaskStatus.IN_PROGRESS, actor="market_research")
        self.app.tasks.transition(first.id, TaskStatus.REVIEW, actor="market_research")
        self.app.tasks.transition(first.id, TaskStatus.DONE, actor="coordinator")
        self.assertEqual(TaskStatus.READY, self.app.tasks.make_ready_if_unblocked(second.id).status)


if __name__ == "__main__":
    unittest.main()

