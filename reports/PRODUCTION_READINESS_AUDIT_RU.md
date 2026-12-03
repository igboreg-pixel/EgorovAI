# READ-ONLY аудит готовности Egorov AI к автономному игровому производству

Дата аудита: 28.11.2026  
Объект: `D:\EgorovAI`  
Итоговый статус: **не готово к автономному production; готов локальный DEMO-фундамент оркестрации**.

## Метод и ограничения проверки

Проверены все исполняемые исходники проекта: 29 файлов Python в `core/`, `integrations/`, `tests/` и `applications/`, единственный PowerShell-скрипт в Starter, реестр ролей, ролевые инструкции, производственные документы, каталоги игр и существующая SQLite-база. Сеть, Codex, GDevelop, MCP, DeskPilot и платные API не запускались. Пакеты не устанавливались, тестовые игры не создавались.

Тесты намеренно не запускались в рамках READ-ONLY-аудита. Дополнительно `py -3.14` сообщил `No installed Python found`, поэтому актуальный чистый прогон Python-кода на этой машине всё равно не подтверждён. База `data/egorov_ai.db` была прочитана через `node:sqlite` в режиме `readOnly`; `PRAGMA integrity_check` вернул `ok`.

Единственное создаваемое изменение — этот запрошенный отчёт. Скрипт `applications/EgorovGamesAgent/scripts/Check-EgorovGamesEnvironment.ps1` не запускался: несмотря на формулировку «read-only», его строки 7 и 63 создают каталог и перезаписывают `environment-report.txt`.

### Ключевой вывод

Система не является командой из 11 работающих AI-исполнителей. В текущем виде это:

- локальная инфраструктура SQLite для реестра, задач, статусов, памяти, approvals, бюджета и аудита;
- один жёстко заданный DEMO-маршрут из четырёх специализированных ролей;
- фиксированные ответы из Python-словаря вместо исследования или работы модели;
- десять специализированных ролей как записи реестра и Markdown-инструкции, из которых только четыре участвуют в DEMO;
- статические GDD/ТЗ/чек-листы без конвейера разработки игры.

Регистрация роли в `agents/registry.json` означает только наличие метаданных и разрешений. Она не создаёт исполнителя, не загружает инструкцию в модель и не подключает инструменты.

## 1. Реально работающие компоненты

Ниже «работает» означает наличие реального кода, а не производственную готовность всей студии. Для текущей машины чистый повторный запуск не подтверждён из-за отсутствия интерпретатора Python.

### 1.1. Сборка локального приложения

`core/app.py:34`, функция `create_app()`, действительно соединяет хранилище, аудит, реестр, задачи, память, approvals, permissions, бюджет, workflow и Coordinator в объект `EgorovApp`. Это не декларация: компоненты получают реальные ссылки друг на друга.

Ограничение: `create_app()` всегда вызывает `SQLiteStorage.initialize()` и `AgentRegistry.sync_from_file()` (`core/app.py:40-44`). Поэтому даже команды CLI с внешне читающим назначением (`roles`, `doctor`, `budget`, `audit`) открывают рабочую базу на запись, синхронизируют реестр и добавляют audit-событие. Полноценного read-only режима приложения нет.

### 1.2. SQLite-хранилище

`core/storage.py` содержит реальную схему из 11 таблиц и класс `SQLiteStorage`:

- `SQLiteStorage.connection()` (`core/storage.py:143`) включает foreign keys и WAL;
- `SQLiteStorage.initialize()` (`core/storage.py:156`) создаёт схему и безопасный начальный бюджет `$0`;
- таблицы покрывают роли, workflow, задачи, зависимости, переходы, память, approvals, бюджет и аудит.

Read-only-проверка существующей `data/egorov_ai.db` показала:

- 11 записей агентов;
- 1 `workflow_run` со статусом `DONE`, обязательно `is_demo=1`;
- 5 задач: Coordinator, Market Research, Competitor Analyst, Producer, Game Designer — все `is_demo=1`;
- 4 записи памяти и 4 записи бюджета `LOCAL_ZERO_COST` от `demo-local`;
- 0 approvals;
- 40 audit-событий;
- целостность SQLite — `ok`.

Это подтверждает, что DEMO-сценарий ранее действительно записал состояние в базу. Это не подтверждает работу реального AI или текущую возможность повторного запуска.

### 1.3. Реестр ролей

`AgentRegistry.sync_from_file()` (`core/registry.py:33`) читает `agents/registry.json`, валидирует ровно 11 уникальных ролей и сохраняет метаданные в SQLite. `AgentRegistry._validate_payload()` (`core/registry.py:73`) проверяет номера 1–11 и существование файла инструкции.

Существенная граница: runtime не читает содержание ролевых Markdown-файлов. В production-коде путь инструкции только валидируется через `instruction.is_file()` (`core/registry.py:89-95`) и сохраняется. Чтение текста ролевых инструкций есть лишь в тесте заголовков `tests/test_registry_and_tasks.py:18-36`. Prompt builder отсутствует.

### 1.4. Задачи, зависимости и статусы

В `core/tasks.py` реализованы реальные операции:

- `TaskManager.create()` — создание задачи и первого перехода;
- `TaskManager.transition()` — проверяемая смена статуса с защитой от конкурентного обновления;
- `TaskManager.set_output()` — сохранение структурированного результата;
- `TaskManager.add_dependency()` и `dependencies_complete()` — зависимости;
- `TaskManager.make_ready_if_unblocked()` — перевод в `READY` после завершения предшественников.

Допустимые переходы заданы и проверяются `validate_transition()` в `core/statuses.py:44`. Ограничения достаточны для фиксированного DEMO-маршрута, но общего планировщика задач, worker loop, очереди исполнения, восстановления незавершённого run и проверки циклов зависимостей нет.

### 1.5. Память и аудит

`MemoryManager.remember()`, `recall()` и `list_namespace()` в `core/memory.py` действительно сохраняют JSON-значения в SQLite. В текущем workflow это память одного run, а не обучаемая долговременная память или векторный поиск.

`AuditLog.record()` и `AuditLog.list()` в `core/audit.py` записывают события. Функция `sanitize()` маскирует значения полей, чьи имена похожи на password/token/API key/cookie. Это полезный базовый контроль, но он не ищет секреты внутри обычных строк и не заменяет secret scanner.

### 1.6. Approvals и ролевые permissions

`ApprovalManager.request()`, `decide()` и `require_approved()` (`core/approvals.py`) реализуют запрос и решение владельца; активная задача переводится в `WAITING_APPROVAL`, затем в `IN_PROGRESS` или `BLOCKED`. `PermissionManager.require()` (`core/permissions.py:16`) сверяет действие с `allowed_actions` роли и требует approval для критических действий.

CLI умеет регистрировать и решать approvals через `approval-request` и `approval-decide` (`core/cli.py:57-67`, `139-153`). Фактических исполнителей критических действий за этим шлюзом нет, поэтому сейчас approval защищает в основном будущие возможности.

### 1.7. Бюджетный стоп

`BudgetManager.evaluate()` и `reserve()` (`core/budget.py:51`, `80`) реально блокируют положительную стоимость при текущей политике. В базе установлено:

- `hard_limit_usd = 0`;
- `paid_external_requests_enabled = false`;
- `last_known_balance_usd = 14.99`;
- `balance_status = UNKNOWN_CURRENT_BALANCE`.

`BudgetManager.commit()` и `release()` реализуют завершение/освобождение резерва, а `configure()` требует approval `change_budget_policy`. Таким образом, случайный положительный расход через этот класс сейчас блокируется.

### 1.8. DEMO-оркестрация

`Coordinator.run_demo_niche_research()` (`core/coordinator.py:11`) реально запускает `WorkflowEngine.run_niche_discovery()`.

`WorkflowEngine` (`core/workflow.py`) создаёт parent/child-задачи, зависимости, последовательно передаёт контекст, сохраняет output и memory, проводит переходы `READY -> IN_PROGRESS -> REVIEW -> DONE`, обрабатывает исключение и пишет Markdown-отчёт через `_write_report()`.

Это работающая механика оркестрации, но не работающий рыночный или игровой production pipeline. Вход в недемонстрационный режим прямо запрещён (`core/workflow.py:66-67`), а маршрут `NICHE_WORKFLOW` содержит только четыре роли (`core/workflow.py:20-25`).

### 1.9. Тестовый код

В `tests/` есть 11 осмысленных `unittest`-сценариев:

- реестр, persistence задач, статусы и зависимости — `tests/test_registry_and_tasks.py`;
- последовательный DEMO и нулевая стоимость — `tests/test_workflow.py`;
- бюджетный стоп, approvals, permissions, маскирование и отключённый Codex — `tests/test_controls.py`.

Это покрытие локального фундамента, а не исследовательского или игрового конвейера. Тесты не проверяют сеть, AI-модель, GDevelop, игру, браузер, экспорт или HTML5-сборку. Актуальный запуск тестов в данном аудите не выполнялся; `reports/IMPLEMENTATION_REPORT_RU.md:24-28` также честно сообщает, что прежний Python-прогон не состоялся.

## 2. DEMO и заглушки

### 2.1. Все содержательные результаты четырёх ролей — фиксированный DEMO

`core/providers/demo.py:9-46` содержит словарь `DEMO_RESULTS` с заранее написанными текстами для Market Research, Competitor Analyst, Producer и Game Designer. `DemoProvider.generate()` (`core/providers/demo.py:52`) выбирает запись по `role_id`, добавляет метки и возвращает стоимость `$0`.

Provider не анализирует `brief`, `input_data` или накопленный `context` по существу. Существующий `reports/demo_niche_888b11e0-07f2-4f99-8441-b4a5cff099ca.md` дословно воспроизводит эти шаблоны. Следовательно:

- исследование рынка не выполняется;
- конкуренты не находятся;
- потенциал ниши не оценивается;
- концепции не сравниваются;
- GDD не генерируется этим workflow.

### 2.2. Codex Adapter — намеренно неисполняющая заглушка

`CodexAdapter.availability()` (`core/providers/codex_adapter.py:16`) только вызывает `shutil.which("codex")` и возвращает `execution_enabled=False`. Версия `0.172.0` — строковая константа, она не проверяется.

- `build_command()` всегда выбрасывает `ProviderDisabledError` (`core/providers/codex_adapter.py:26`);
- `generate()` всегда выбрасывает `ProviderDisabledError` (`core/providers/codex_adapter.py:31`);
- `Coordinator` создаёт только `DemoProvider`, а не `CodexAdapter` (`core/coordinator.py:17-21`).

Исторический Starter-файл `applications/EgorovGamesAgent/manager/diagnostics/environment-report.txt:12` утверждает, что `codex.ps1` был найден 12.11.2026. Более новый `reports/IMPLEMENTATION_REPORT_RU.md:28` утверждает обратное, а текущий shell-аудит также не получил путь команды. Эти сведения конфликтуют и устарели. Но даже установленный CLI ничего не меняет: Core его не запускает.

### 2.3. Настоящие AI-модели

**Ни одна функция проекта не вызывает настоящую AI-модель.** Доказательства:

- `pyproject.toml:6` — список зависимостей пуст;
- единственный рабочий provider — `DemoProvider.generate()`;
- `CodexAdapter.generate()` всегда отказывает;
- OpenAI/другого SDK, HTTP-клиента, выбора модели, prompt assembly и разбора model usage в коде нет;
- сеть в исполняемом коде не реализована.

Starter описывает ручной сценарий: владелец запускает `codex`, вручную передаёт prompt и использует ChatGPT-авторизацию (`applications/EgorovGamesAgent/START_HERE_RU.md:41-70`). Этот сценарий не связан с `core/`, SQLite-задачами или Budget Manager и потому не является автоматической интеграцией.

### 2.4. DeskPilot — явная заглушка

`DeskPilotAdapter.status()` (`integrations/deskpilot.py:13`) всегда возвращает `available=false`, а `execute()` (`integrations/deskpilot.py:21`) всегда выбрасывает `DeskPilotUnavailable`. Документ `docs/DESKPILOT_INTEGRATION_RU.md` описывает только будущий контракт.

### 2.5. GDevelop — только спецификация и ручные prompts

`docs/GDEVELOP_INTEGRATION_RU.md:3` прямо маркирован как спецификация: проект не открывался, не изменялся, MCP не подключался. JSON в строках 38-50 — пример контракта, а не файл игры.

`applications/EgorovGamesAgent/prompts/02_VERIFY_GDEVELOP_MCP.md` и `03_GDEVELOP_SAFE_TEST.md` — инструкции человеку/Codex для будущих ручных сессий. Исполняемого GDevelop adapter, MCP client, проекта, scene/event generator или export runner нет.

Поля `network_used=False` и `gdevelop_modified=False` в `core/cli.py:105-106` жёстко напечатаны командой `doctor`; это не результаты реальной проверки.

### 2.6. GDD, MVP, ТЗ, QA и release — статические документы

В проекте есть содержательные документы:

- `docs/LAST_NODE_GDD_RU.md` — GDD версии 0.1, явно «игра не создана»;
- `docs/LAST_NODE_MVP_RU.md` — план, явно «не реализация»;
- `docs/GDEVELOP_INTEGRATION_RU.md` — техническая спецификация;
- `applications/EgorovGamesAgent/games/egorov-puzzle/design/GDD.md` — незаполненный шаблон;
- `applications/EgorovGamesAgent/games/egorov-puzzle/tests/TEST_PLAN.md` — непроведённый checklist;
- `applications/EgorovGamesAgent/docs/YANDEX_GAMES_RELEASE_CHECKLIST.md` — предварительный непроведённый checklist.

Наличие этих файлов полезно для pre-production, но код не генерирует, не валидирует и не утверждает их. В частности, DEMO Game Designer лишь ссылается на уже существующие файлы (`core/providers/demo.py:37-44`).

## 3. Отсутствующие компоненты

### 3.1. Исследование и выбор ниши

Отсутствуют:

- сетевые collectors/connectors к каталогам, поисковым сигналам и открытым источникам;
- локальный кэш сырых страниц/ответов с URL, датой, хэшем и provenance;
- parser/deduplication/normalization игровых карточек и отзывов;
- проверка актуальности и качества источников;
- вычисляемая модель спроса, конкуренции, производственной сложности и риска;
- матрица сравнения конкурентов;
- генерация нескольких концепций и независимая критика;
- функция ранжирования и формализованный `GO/HOLD/STOP`;
- контроль того, что вывод опирается только на собранные факты.

`docs/NICHE_DISCOVERY_RU.md:3` честно подтверждает статус `DEMO / DESK HYPOTHESIS`.

### 3.2. AI execution layer

Отсутствуют:

- загрузка `agents/roles/*.md` и сборка системного prompt;
- реальный Codex/LLM runner;
- выбор модели и fallback;
- JSON Schema для входа/выхода каждой роли;
- валидация ссылок, цитат, фактов и handoff;
- timeout, cancellation, retry с idempotency и resume;
- учёт токенов, rate limits и фактического model usage;
- prompt/version registry и воспроизводимость результата;
- изоляция рабочего каталога и allowlist инструментов для каждого запуска.

### 3.3. Производственный workflow

Нет маршрута после Game Designer. Роли Developer, Art & Audio, QA, Release Manager, Monetization и Business Analyst никогда не включаются в workflow. Нет автоматических этапов:

- утверждение выбранной концепции;
- генерация/проверка полного GDD и технического backlog;
- декомпозиция на игровые задачи;
- создание/изменение GDevelop-проекта;
- производство и лицензирование ассетов;
- сборка, тестирование, defect loop и regression;
- HTML5 export, проверка ZIP и release candidate;
- SDK/analytics/monetization integration;
- post-release analytics и бизнес-решения.

### 3.4. Игровые исходники и сборки

Каталоги `games/`, `research/` и `backups/` содержат только `.gitkeep`. В `applications/EgorovGamesAgent/games/egorov-puzzle/` есть только Markdown и пустые каталоги assets/builds/reports. Во всём репозитории отсутствуют `.html`, `.js`, `.ts`, `.gdg`, `.zip`, изображения и аудиофайлы.

Следовательно, не существует:

- GDevelop project/source;
- реализованной сцены или события;
- игровой логики;
- ассетов;
- HTML5-сборки;
- release candidate;
- результата игрового QA.

### 3.5. QA и build automation

Python unit tests проверяют только Core. Нет game tests, browser automation, screenshot comparison, performance budgets, accessibility checks, mobile viewport matrix, save/load tests, SDK mocks, build hash, artifact manifest или воспроизводимой export-команды.

### 3.6. Бюджетный контур production-уровня

Текущий стоп безопасен, но заявленная политика реализована не полностью:

- `ProviderAdapter` имеет только `generate()` (`core/providers/base.py:12-17`), отдельной оценки стоимости до вызова нет;
- workflow всегда резервирует `estimated_usd=0.0` до provider call (`core/workflow.py:123-128`);
- workflow затем отклоняет любой non-DEMO/платный ответ (`core/workflow.py:138-139`);
- `BudgetManager.reserve()` не принимает и не проверяет approval `paid_external_request`, хотя `docs/API_BUDGET_POLICY_RU.md:19-21` это требует;
- `BudgetManager.evaluate()` не блокирует расход из-за `UNKNOWN_CURRENT_BALANCE`, хотя документ называет это stop-условием;
- фактические токены, тариф, model ID и provider usage нигде не сохраняются;
- approval не имеет срока, одноразовости или признака consumed;
- CLI не предоставляет команды `budget-configure`, `budget-commit` или `budget-release`.

До устранения этих расхождений включать положительный hard limit нельзя.

### 3.7. Надёжность и эксплуатация

Отсутствуют backup/restore SQLite (`docs/DATABASE_SCHEMA_RU.md:27-29`), миграции выше v1, scheduler/daemon, блокировка единственного worker, health monitoring, crash resume и очистка зависших reservations.

Git инициализирован на ветке `main`, но `HEAD` отсутствует, а все файлы показаны как untracked. Поэтому заявленные Git checkpoints и откат фактически недоступны.

### 3.8. Конфликт двух каталогов ролей

Корневой реестр использует `Competitor Analyst` и объединённый `Business Analyst`; Starter в `applications/EgorovGamesAgent/agents/README.md` использует отдельные `Analytics` и `Business`, но не отдельного Competitor Analyst. Автоматической синхронизации нет. Нужно выбрать один канонический набор и мигрировать документы, иначе Coordinator будет опираться на разные модели команды.

## 4. Состояние всех 11 ролей

| № | Роль | Фактическая точка исполнения | Настоящая AI-модель | Статус |
|---:|---|---|---|---|
| 1 | Coordinator | `Coordinator.run_demo_niche_research()` -> `WorkflowEngine.run_niche_discovery()` | Нет | **Частично работающий DEMO-оркестратор.** Умеет запустить только один фиксированный сценарий; не планирует динамически и не управляет всеми 11 ролями. |
| 2 | Market Research | `NICHE_WORKFLOW`; `DEMO_RESULTS["market_research"]`; `DemoProvider.generate()` | Нет | **DEMO-исполнитель.** Создаёт сохранённую задачу, но содержимое — заранее написанный текст без рынка и источников. |
| 3 | Competitor Analyst | `NICHE_WORKFLOW`; `DEMO_RESULTS["competitor_analyst"]` | Нет | **DEMO-исполнитель.** Реальных конкурентов, метрик и сравнительной матрицы нет. |
| 4 | Producer | `NICHE_WORKFLOW`; `DEMO_RESULTS["producer"]` | Нет | **DEMO-исполнитель.** Выдаёт фиксированную рамку MVP; scoring, бюджет производства и `GO/HOLD/STOP` не вычисляет. |
| 5 | Game Designer | `NICHE_WORKFLOW`; `DEMO_RESULTS["game_designer"]` | Нет | **DEMO-исполнитель.** Не создаёт GDD; только ссылается на заранее подготовленные документы. |
| 6 | Developer | Только `agents/registry.json:45-52` и `agents/roles/06_DEVELOPER_RU.md` | Нет | **Зарегистрирован, но не исполняется.** Нет workflow, Codex execution и GDevelop adapter. |
| 7 | Art & Audio | Только `agents/registry.json:53-60` и `agents/roles/07_ART_AUDIO_RU.md` | Нет | **Инструкция/заглушка.** Нет asset pipeline, генератора, файлов, license validator или handoff в Developer. |
| 8 | QA | Только `agents/registry.json:61-68` и `agents/roles/08_QA_RU.md` | Нет | **Инструкция/заглушка.** Unit tests Core не являются работой QA-роли над игрой; игровой test plan пуст. |
| 9 | Release Manager | Только `agents/registry.json:69-76` и `agents/roles/09_RELEASE_MANAGER_RU.md` | Нет | **Инструкция/заглушка.** Нет HTML5 export, artifact validation, упаковки и release candidate. |
| 10 | Monetization | Только `agents/registry.json:77-84` и `agents/roles/10_MONETIZATION_RU.md` | Нет | **Инструкция/заглушка.** Нет экономики, SDK, рекламных событий или тестов. |
| 11 | Business Analyst | Только `agents/registry.json:85-92` и `agents/roles/11_BUSINESS_ANALYST_RU.md` | Нет | **Инструкция/заглушка.** Нет ingestion метрик, plan/fact, dashboard или автоматического решения. |

Итого: 1 частичный DEMO-координатор, 4 роли с исполняемой оболочкой и фиксированным DEMO-ответом, 6 ролей только зарегистрированы. Production-ready AI-исполнителей: **0 из 11**.

## 5. Готовность к автоматическому поиску ниш

Статус: **не готово**.

Что уже можно переиспользовать:

- последовательность Market Research -> Competitor Analyst -> Producer -> Game Designer;
- task IDs, зависимости, статусы, память, аудит и итоговый Markdown;
- безопасная маркировка DEMO и нулевая бюджетная политика.

Что система реально делает сейчас:

1. принимает название и brief;
2. создаёт четыре задачи;
3. извлекает четыре готовых блока из `DEMO_RESULTS`;
4. сохраняет их как будто результаты ролей;
5. пишет DEMO-отчёт.

Что необходимо для заявленной цели:

1. разрешённый и кэшируемый сбор датированных публичных данных;
2. нормализованная база игр/категорий/отзывов/наблюдаемых метрик;
3. provenance каждого факта;
4. детерминированные формулы оценки спроса, насыщенности, сложности и риска;
5. генерация нескольких концепций только после получения evidence;
6. независимый critic и проверка выводов по источникам;
7. ranking и owner gate перед производством.

Без этих компонентов текущий отчёт нельзя использовать для инвестиционного или производственного решения. Его собственное заключение `HOLD FOR EVIDENCE` в `docs/NICHE_DISCOVERY_RU.md:42-44` корректно.

## 6. Готовность к автоматической разработке игр

Статус: **не готово; автоматизировано только хранение подготовительных задач**.

| Этап | Фактическое состояние |
|---|---|
| Выбор концепции | Нет алгоритма/решения; только DEMO-гипотеза. |
| GDD | Один статический GDD 0.1 и один пустой шаблон; автоматической генерации и validation нет. |
| Техническое задание | Статический документ `docs/GDEVELOP_INTEGRATION_RU.md`; к проекту не применяется. |
| Планирование разработки | Нет backlog generator, estimates или production workflow. |
| GDevelop | Нет проекта, adapter/MCP client и функций чтения/изменения. |
| Код и игровые сцены | Отсутствуют. |
| Art & Audio | Отсутствуют. |
| QA игры | Только пустой checklist; нет запусков и доказательств. |
| HTML5 export | Отсутствует. |
| Проверка площадки | Только предварительный checklist без актуальной проверки. |
| Release candidate | Отсутствует. |
| Монетизация и аналитика | Только документы и разрешения в реестре. |
| Координация 11 ролей | Один фиксированный workflow на 4 роли; остальные не подключены. |

Наличие `docs/LAST_NODE_GDD_RU.md`, `docs/LAST_NODE_MVP_RU.md` и `docs/GDEVELOP_INTEGRATION_RU.md` сокращает будущую pre-production работу, но не доказывает способность системы самостоятельно создать игру.

## 7. Необходимые доработки

### P0 — доказать и укрепить локальный фундамент без расходов API

1. Установить/обнаружить согласованный Python runtime и получить чистый зелёный прогон всех тестов; зафиксировать версию среды.
2. Создать первый Git commit и нормальный checkpoint-процесс; не считать инициализированный пустой Git резервной копией.
3. Добавить настоящий read-only режим CLI, чтобы `doctor`, `roles`, `budget` и `audit` не изменяли базу.
4. Реализовать SQLite backup/restore, migration tests и crash recovery.
5. Выбрать один канонический реестр 11 ролей и убрать конфликт со Starter.
6. Добавить JSON Schema для task input/output и валидировать handoff до `DONE`.

### P1 — превратить роли в исполнителей

1. Реализовать `PromptBuilder`, который загружает конкретную инструкцию роли, версию prompt, вход задачи, разрешённые инструменты и проверенный контекст.
2. Реализовать рабочий Codex provider: обнаружение и фактическая проверка версии, безопасная команда, изолированный cwd, timeout/cancel, структурированный JSON, stderr handling и запрет интерактивного входа в автоматическом run.
3. Не включать paid API на первом шаге: использовать Codex через уже согласованный план, если это подтверждено владельцем и действующими условиями.
4. Добавить provider contract `estimate -> approve/reserve -> execute -> reconcile`; сохранять model ID, тариф, tokens, estimate и actual usage.
5. Связать `paid_external_request` approval с `BudgetManager.reserve()`, проверять неизвестный баланс, делать approvals одноразовыми/срочными.
6. Добавить fixture provider для бесплатных интеграционных тестов и не использовать настоящую модель в CI.

### P2 — реальное исследование и выбор концепции

1. Создать source collector с allowlist доменов, robots/TOS review, датой, URL, хэшем и локальным immutable cache.
2. Отделить сбор фактов от LLM-анализа; парсить и нормализовать максимум детерминированным кодом.
3. Реализовать конкурентную матрицу и прозрачную scoring-модель.
4. Требовать минимум источников и уровень confidence; запрещать вывод при недостатке evidence.
5. Генерировать 3–5 концепций, затем отдельным проходом критиковать и ранжировать их.
6. Оставить `GO/HOLD/STOP` подтверждением владельца.

### P3 — GDD и производственное планирование

1. Генерировать GDD и техническое задание из выбранной концепции по версиям шаблонов.
2. Добавить rule-based проверки полноты, внутренних противоречий, scope и acceptance criteria.
3. Преобразовывать утверждённый GDD в dependency-aware backlog Developer/Art/QA/Release.
4. Подключить роли Producer и Game Designer к итерациям review, а не автоматически принимать результат Coordinator-ом.

### P4 — GDevelop в изолированной копии

1. Сначала реализовать read-only inventory открытого тестового проекта.
2. После отдельного approval — узкий adapter/MCP client с allowlist операций, проверкой project identity и audit trail.
3. Всегда работать в копии/ветке, делать backup до изменения и diff после него.
4. Автоматизировать маленькие операции: сцена, объект, переменная, event/function, затем Preview.
5. Не давать модели свободный desktop control, пока структурированные GDevelop-команды достаточны.

### P5 — QA, build и release

1. Реализовать повторяемый HTML5 export и manifest артефакта.
2. Валидировать `index.html`, относительные ресурсы, размер, forbidden network calls, version и SHA-256.
3. Добавить бесплатные локальные smoke/regression tests браузера, viewport matrix, save/load и performance budgets.
4. Связать defect loop `QA -> Developer -> QA`; запретить release при открытых blocker/critical.
5. Проверять правила площадки датированными источниками непосредственно перед релизом.
6. Сохранять release candidate, QA evidence и owner approval; публикацию оставить отдельным критическим действием.

## 8. Оптимальная последовательность реализации с минимальными расходами API

### Шаг 1. Нулевая стоимость: воспроизводимая база

Python, тесты, Git baseline, backup/restore, схемы данных и read-only CLI. Все проверки — локальные. Не подключать модель.

### Шаг 2. Нулевая стоимость: контракты ролей

Создать JSON Schema, prompt templates, fixture inputs/outputs и интеграционные тесты на `FakeProvider`. Добиться прохождения полного 11-ролевого маршрута на фикстурах, не выдавая его за production.

### Шаг 3. Уже оплаченный канал: один рабочий Codex adapter

Подтвердить доступность и условия Codex через ChatGPT-план. Подключить одну последовательную сессию, а не 11 параллельных моделей. Сначала дать ей только локальные задачи Game Designer/Developer на копии и измерить фактические лимиты.

### Шаг 4. Нулевая/минимальная стоимость: данные рынка без модели

Собирать разрешённые публичные данные детерминированными collectors, хранить их локально, дедуплицировать и пересчитывать только изменившиеся источники. Модель не должна тратить токены на загрузку и повторное чтение одинаковых страниц.

### Шаг 5. Один пакетный AI-проход на нишу

Передавать модели компактную нормализованную таблицу, а не сырые страницы. Один проход — синтез Market Research + competitor matrix; второй короткий независимый проход — critic/fact consistency. Producer scoring считать кодом. Это дешевле четырёх повторных полнотекстовых вызовов.

### Шаг 6. Концепции и документы только для top-кандидатов

Не создавать GDD для каждой идеи. Сначала дешёвый scoring, затем 3 концепции, owner gate и только после него полный GDD/ТЗ для одной концепции. Все неизменившиеся фрагменты кэшировать по content hash.

### Шаг 7. Локальный вертикальный срез

Реализовать в GDevelop одну механику, 1–2 уровня и placeholder-ассеты. Использовать структурированные команды и локальные тесты; AI вызывать только для изменения логики, которое нельзя безопасно получить из шаблона.

### Шаг 8. Автоматический QA до расширения контента

Сначала export/smoke/save/load/viewport tests, затем масштабирование до MVP. Исправление архитектуры после 9 уровней дороже и по API, и по времени.

### Шаг 9. Art/Audio, Monetization и Business — после доказательства механики

До успешного playtest не генерировать массовые ассеты и не проектировать сложную монетизацию. Analytics events можно специфицировать заранее, но внешнюю отправку и рекламный SDK подключать только после актуальной проверки площадки.

### Шаг 10. Платный API — последняя, ограниченная опция

Включать только после полного budget/approval/reconciliation-контура. Установить лимиты на run и роль, stop-on-unknown-price, кеширование, максимальное число retries и ручное подтверждение повышения лимита. Не использовать 11 постоянных агентов: последовательная маршрутизация одной модели соответствует текущей архитектуре и минимизирует расходы.

## Краткое заключение

Egorov AI имеет аккуратный локальный фундамент управления задачами: SQLite, статусы, зависимости, память, approvals, permissions, бюджетный стоп, audit log и один записанный в базе DEMO workflow. Это реальная инженерная заготовка, а не только документация.

Однако система **не умеет самостоятельно исследовать рынок, анализировать реальных конкурентов, выбирать нишу, вызывать AI, разрабатывать в GDevelop, тестировать игру или выпускать HTML5-сборку**. Из 11 ролей ни одна не является production-ready AI-исполнителем; четыре специализированные роли возвращают фиксированный DEMO-текст, шесть существуют только в реестре/инструкциях, а Coordinator управляет лишь одним четырёхшаговым DEMO.

Ближайшая правильная цель — не «запустить все 11 ролей», а сначала доказать локальный runtime, версионирование и схемы результатов, затем подключить один безопасный Codex provider и реальный evidence pipeline. Только после этого имеет смысл автоматизировать GDevelop, QA и HTML5 release.
