# Спецификация агентов

Машиночитаемый источник реестра — `agents/registry.json`, полные инструкции — `agents/roles/*.md`.

| № | ID | Роль | Основной результат | Следующая роль |
|---:|---|---|---|---|
| 01 | `coordinator` | Coordinator | план и сводка | назначенная роль / владелец |
| 02 | `market_research` | Market Research | карточка ниши | Competitor Analyst |
| 03 | `competitor_analyst` | Competitor Analyst | конкурентная матрица | Producer |
| 04 | `producer` | Producer | рамки проекта | Game Designer |
| 05 | `game_designer` | Game Designer | GDD и уровни | Developer |
| 06 | `developer` | Developer | код/техпакет | QA |
| 07 | `art_audio` | Art & Audio | ассеты и лицензии | Developer / QA |
| 08 | `qa` | QA | тест-отчёт | Developer / Release Manager |
| 09 | `release_manager` | Release Manager | release candidate | владелец |
| 10 | `monetization` | Monetization | модель и события | Developer / Business Analyst |
| 11 | `business_analyst` | Business Analyst | plan/fact и решение | Coordinator |

## Инварианты роли

Каждая инструкция содержит назначение, ответственность, полномочия, вход, выход, инструменты, ограничения, качество и передачу. Реестр проверяет число, уникальность, порядок 1–11 и наличие файлов. Роль не получает действия вне `allowed_actions`.

## Модель исполнения

Coordinator последовательно переключает ролевой контекст. Это не симуляция одновременной команды и не запуск отдельных моделей. Результат роли обязан быть структурирован, сохранён и принят до разблокировки следующей задачи.

