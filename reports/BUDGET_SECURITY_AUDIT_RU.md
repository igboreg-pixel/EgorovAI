# Egorov AI — аудит защиты платных AI-вызовов

Задание: №005  
Дата: 28.11.2026  
Рабочая папка: `D:\EgorovAI`

## Итоговый вердикт

В текущих штатных путях Egorov AI не найден способ выполнить `CodexAdapter.generate()` или его низкоуровневый `codex exec` без одноразового permit, атомарно выданного Budget Manager после проверки owner approval и бюджета.

Код готов к ограниченному LIVE после резервной копии и применения schema v3 к рабочей базе. В рамках задания рабочая `data/egorov_ai.db` не изменялась и остаётся v2; миграция v3 проверена только на временных тестовых базах.

Внешний hard cap OpenAI по-прежнему не создаётся: если фактическая цена одного уже выполненного запроса окажется выше estimate, приложение обязано записать факт и заблокировать продолжение, но не может отменить уже возникший внешний расход.

## 1. Найденные обходные пути

### 1.1. Прямой `CodexAdapter.generate()`

До исправления любой Python-код мог создать `CodexAdapter` с LIVE-флагом и строкой подтверждения и вызвать `generate()` без Budget Manager. Обычная строка не являлась надёжным полномочием.

### 1.2. Прямой `_run_process()`

Даже после защиты `generate()` внутренний `_run_process()` оставался вызываемым с самостоятельно собранной командой `codex exec`. Это позволяло обойти верхний gate адаптера.

### 1.3. Положительный `BudgetManager.reserve()`

Публичный `reserve(estimated_usd > 0)` создавал платный резерв без owner approval и без capability. Кроме того, `evaluate()` и последующий `INSERT` выполнялись раздельно, поэтому два конкурентных запроса теоретически могли одновременно увидеть свободный лимит.

### 1.4. Многоразовый approval

У approvals не было `consumed_at`. Один APPROVED `paid_external_request` можно было предъявлять повторно.

### 1.5. Reconciliation находился только в AgentExecutor

Адаптер с permit мог бы быть вызван напрямую, получить ответ и не передать actual cost в Budget Manager, поскольку commit/unknown-cost handling находились в `AgentExecutor`.

### 1.6. Другие исполнители

- `DemoProvider` не выполняет платных запросов и фиксирует `$0`.
- Старый `WorkflowEngine.run_niche_discovery()` разрешает только DEMO, резервирует `$0` и отклоняет non-DEMO ответ.
- `DeskPilotAdapter` всегда недоступен и не является AI-provider.
- Других реальных AI-исполнителей в `core/` и `integrations/` нет.

## 2. Что исправлено

### 2.1. Одноразовый capability

В `core/budget.py` добавлены:

- `PaidRequestPermit` — непрозрачный capability с защищённым конструктором;
- `BudgetManager.issue_paid_request_permit()`;
- `BudgetManager.consume_paid_request_permit()`;
- `BudgetManager.settle_paid_request_permit()`;
- `InvalidPaidRequestPermit`.

Raw permit существует только в памяти. В SQLite сохраняется SHA-256 permit, но не исходный token. `repr(permit)` всегда показывает `[REDACTED]`.

### 2.2. Owner approval и резерв — одна транзакция

`issue_paid_request_permit()` выполняет `BEGIN IMMEDIATE` и в одной SQLite-транзакции:

1. проверяет действие `paid_external_request`;
2. требует `APPROVED` и `decided_by='owner'`;
3. проверяет `consumed_at IS NULL` и принадлежность задаче, если task ID задан;
4. вычисляет committed/reserved exposure;
5. блокирует при незакрытом резерве, выключенной политике или превышении `$3`;
6. помечает approval использованным;
7. создаёт резерв и SHA-256 permit.

При любой ошибке транзакция откатывается: approval и бюджет не расходуются частично.

### 2.3. Положительный reserve закрыт

`BudgetManager.reserve()` теперь принимает только `$0`-операции. Любая положительная сумма без `issue_paid_request_permit()` вызывает `InvalidPaidRequestPermit`.

### 2.4. Защищён Codex Adapter

`CodexAdapter.generate(request, permit)`:

- блокирует отсутствие permit и переданную строку;
- проверяет точную версию CLI;
- потребляет permit перед subprocess;
- после любого успеха, ошибки, invalid response или timeout сам вызывает settlement;
- при reported actual выполняет commit;
- при неизвестной стоимости сохраняет открытый резерв, блокирующий следующие LIVE-запуски.

`_run_process()` дополнительно блокирует команду, чей subcommand равен `exec`, без внутреннего execution gate. Gate передаётся только внутри `generate()` после потребления permit.

### 2.5. CLI больше не использует строку-подтверждение

Удалены `LIVE_CODEX_EXEC`, `--confirm-live` и `live_confirmation`. LIVE-команда принимает `--approval-id`, но строковый ID сам по себе ничего не разрешает: Budget Manager загружает соответствующую запись из SQLite, проверяет owner/status/action/consumed и атомарно её поглощает.

### 2.6. Схема v3

`core/storage.py` обновлён до v3:

- `approvals.consumed_at`;
- `budget_ledger.approval_id`;
- `budget_ledger.permit_hash`;
- `budget_ledger.permit_consumed_at`;
- уникальный индекс SHA-256 permit.

Миграция сохраняет существующие таблицы и записи. На рабочей БД она намеренно не запускалась в этом задании.

## 3. Результаты автоматических тестов

Команда выполнялась с `PYTHONDONTWRITEBYTECODE=1`; каждый тест использовал `TemporaryProject` и временную SQLite-базу. Рабочая база не открывалась приложением.

Результат: **26 тестов, 26 OK**, 4.981 секунды.

Подтверждено:

- прямой `CodexAdapter.generate()` без permit блокируется до process runner;
- обычная строка вместо permit блокируется;
- прямой низкоуровневый `exec` без internal gate блокируется;
- non-owner approval блокируется;
- APPROVED owner approval атомарно создаёт permit и резерв;
- повторное использование approval блокируется;
- повторное использование permit блокируется до второго `exec`;
- положительный `reserve()` вне permit-flow блокируется;
- превышение лимита и незакрытая стоимость блокируют запрос;
- unknown actual оставляет резерв и останавливает следующий LIVE;
- ошибка executor вызывает ровно один `exec` в fake runner, retry отсутствует;
- reported actual фиксируется даже при прямом разрешённом вызове адаптера;
- два конкурентных permit-запроса не могут вместе превысить `$3`;
- результат, статус и история переживают перезапуск;
- API-key-shaped input/error редактируются.

Настоящий `codex exec`, сеть и платные API не запускались.

## 4. Секреты

Read-only сканирование рабочей и резервной SQLite-баз не обнаружило API-key/Bearer-паттернов. В runtime-коде, документации и отчётах реальные ключи также не обнаружены.

Два secret-shaped совпадения находятся только в `tests/test_executor.py`: это намеренно фиктивные строки, проверяющие redaction. Login/auth настройки не читались и не изменялись в задании №005.

Raw paid permit не записывается в task, memory, audit, execution history или budget ledger; сохраняется только SHA-256.

## 5. Остались ли штатные способы обойти Budget Manager

Для текущего единственного платного provider — **не найдены**:

- Coordinator/CLI идут через `AgentExecutor`;
- AgentExecutor получает permit только у Budget Manager;
- `CodexAdapter.generate()` требует permit;
- `_run_process(exec)` требует internal gate;
- positive `reserve()` закрыт;
- approval и permit одноразовые;
- конкурентная выдача сериализована SQLite `BEGIN IMMEDIATE`.

Ограничения модели угроз:

- произвольный новый Python-код с доступом к ОС всегда может самостоятельно вызвать `subprocess` вне Egorov AI; это не штатный механизм системы;
- будущий новый платный provider обязан принимать тот же capability — базовый `ProviderAdapter` сам по себе не создаёт внешнего hard sandbox;
- Python не является security boundary против кода, который намеренно использует introspection/monkeypatching приватных объектов;
- Codex CLI не предоставляет приложению гарантированный per-request USD hard cap. Приложение не авторизует exposure выше `$3`, но reported actual одного уже выполненного запроса теоретически может превысить estimate и внутренний лимит.

## 6. Готовность к первому ограниченному LIVE Research Agent

Статус: **условно готов после локального эксплуатационного шага, но не готов к немедленному LIVE на текущей v2-базе**.

Перед LIVE необходимо:

1. создать новую резервную копию `data/egorov_ai.db`;
2. выполнить `core init`, чтобы применить schema v3;
3. создать отдельный approval `paid_external_request` через `approval-request`;
4. владелец должен одобрить его через `approval-decide --approve`;
5. выполнить ровно один `agent-run --live --approval-id <ID> --estimated-usd <estimate>`;
6. не запускать следующий LIVE, если actual USD не подтверждён.

Рабочая база в задании №005 не изменена: размер 176128 байт, timestamp `2026-11-28 18:24:00 +03:00`, текущая schema v2. Все v3-проверки выполнены на временных базах.

Платных обращений в задании №005: **0**.  
`codex exec`: **0**.  
Лимит не изменён: **$3**.
