# Архитектура Egorov AI

## Контекст

```text
Owner
  -> Egorov AI Core / Coordinator
       -> Agent Registry (11 инструкций)
       -> Task + Workflow + Memory
       -> Approval + Budget + Audit
       -> SQLite
       -> AgentExecutor (один последовательный LIVE lock)
            -> Provider Adapter
                 -> DemoProvider (работает локально)
                 -> CodexAdapter (`codex exec --json`, DRY-RUN по умолчанию)
       -> DeskPilotAdapter (заглушка, DeskPilot не найден)
       -> GDevelop (только спецификация, проект не изменён)
```

## Реализованные компоненты

| Компонент | Файл | Состояние |
|---|---|---|
| Coordinator | `core/coordinator.py` | Рабочий DEMO-сценарий |
| Agent Registry | `core/registry.py`, `agents/registry.json` | 11 ролей, валидация |
| Task Manager | `core/tasks.py` | CRUD, зависимости, статусы |
| Workflow Engine | `core/workflow.py` | Последовательная передача 4 ролям |
| Memory Manager | `core/memory.py` | Персистентные namespace/key |
| SQLite Storage | `core/storage.py` | Схема v3, WAL, foreign keys |
| Approval Manager | `core/approvals.py` | Запрос/решение/блокировка |
| Budget Manager | `core/budget.py` | Лимит, атомарный резерв, одноразовые paid permits |
| Audit Log | `core/audit.py` | События и маскирование секретов |
| Provider Adapter | `core/providers/base.py` | Абстрактный интерфейс |
| Execution History | `core/executions.py` | История provider runs и единственный LIVE lock |
| Agent Executor | `core/executor.py` | Последовательная передача выбранной роли |
| Codex Adapter | `core/providers/codex_adapter.py` | Безопасный subprocess, JSONL, timeout, read-only sandbox |

## Границы процессов

Core не управляет рабочим столом и GDevelop. Codex Executor передаёт prompt через stdin и не хранит его в execution history. LIVE требует одноразового owner approval, положительной оценки, атомарно выданного Budget Manager permit, свободного бюджета и незанятого singleton lock. Обычный CLI-флаг или строка не являются полномочием. В будущем DeskPilot должен быть отдельным Windows-исполнителем с узкими командами, allowlist путей и подтверждениями.

## Персистентность

Основная база: `data/egorov_ai.db`. Соединения краткоживущие, включены foreign keys и WAL. JSON хранится как UTF-8 TEXT. После перезапуска задачи, результаты, память, подтверждения, бюджет и аудит читаются из той же базы.

## Совместимость

Целевая версия — Python 3.14.6, только стандартная библиотека. `pyproject.toml` ограничивает Python веткой 3.14. В задании №003 локально подтверждены Python 3.14.6, SQLite 3.50.4 и Codex CLI 0.172.0; реальный `codex exec` не запускался.

