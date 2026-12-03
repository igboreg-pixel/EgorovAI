# Схема данных SQLite

Схема создаётся `core/storage.py`, версия — `3`.

| Таблица | Назначение | Ключевые связи |
|---|---|---|
| `schema_migrations` | версия схемы | — |
| `agents` | 11 ролей и разрешения | `id` используется задачами |
| `workflow_runs` | экземпляры workflow | родитель задач |
| `tasks` | очередь, входы и выходы | role, parent, workflow |
| `task_dependencies` | DAG зависимостей | task → task |
| `task_transitions` | история статусов | task |
| `memories` | проектный контекст | optional source task |
| `approvals` | решения владельца | optional task |
| `budget_config` | действующая политика | singleton id=1 |
| `budget_ledger` | резервы и факты | optional task |
| `audit_events` | неизменяемый журнал | логическая ссылка на объект |
| `provider_runs` | DRY/LIVE история Codex и стоимость | task, role, optional reservation |
| `executor_lock` | singleton lock одного LIVE executor | active provider run |

В v3 `approvals.consumed_at` делает owner approval одноразовым. `budget_ledger.approval_id`, `permit_hash` и `permit_consumed_at` связывают резерв с approval и permit. В базе хранится только SHA-256 permit, raw capability существует только в памяти процесса.

## JSON-поля

`input_json`, `output_json`, `value_json`, `tools_json`, `allowed_actions_json`, `details_json`, `command_json`, `usage_json`, `response_json`. Код сериализует их с `ensure_ascii=false`; секретоподобные поля задач, памяти, результатов и аудита маскируются.

## Целостность

Включены `PRAGMA foreign_keys=ON`, ограничения статусов, неотрицательные суммы и уникальность памяти `(namespace,key)`. Обновление статуса использует условие на прежний статус для обнаружения конкурентного изменения.

## Резервирование

Согласованную копию работающей базы следует создавать штатным SQLite backup API. Автоматическая ротация в `backups/` пока не реализована.

