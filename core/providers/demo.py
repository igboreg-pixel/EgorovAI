from __future__ import annotations

from typing import Any

from ..models import ProviderRequest, ProviderResponse
from .base import ProviderAdapter


DEMO_RESULTS: dict[str, dict[str, Any]] = {
    "market_research": {
        "summary": "DEMO: сформирована гипотеза ниши диагностических логических игр.",
        "findings": [
            "DEMO: сочетание дедукции, ограниченных проверок и причинно-следственных цепочек принято как гипотеза интереса.",
            "DEMO: приоритет русскоязычного HTML5-релиза задан владельцем, а не подтверждён рынком.",
            "DEMO: до решения о производстве нужны реальные источники, поисковые сигналы и данные каталога Яндекс Игр.",
        ],
        "handoff": "Передать гипотезы Competitor Analyst; не считать спрос доказанным.",
    },
    "competitor_analyst": {
        "summary": "DEMO: выполнена концептуальная, не рыночная проверка оригинальности.",
        "findings": [
            "DEMO: известные классы механик — дедукция по журналам, ремонт систем и ограниченный бюджет диагностик.",
            "DEMO: предполагаемое отличие — восстановление одной первопричины по каскаду симптомов, а не обычная починка узлов.",
            "DEMO: список реальных конкурентов и сравнительные метрики намеренно не выдуманы.",
        ],
        "handoff": "Передать Producer риски сходства и требование реального исследования конкурентов.",
    },
    "producer": {
        "summary": "DEMO: предложен ограниченный MVP без решения о публикации.",
        "findings": [
            "DEMO: объём MVP — 8–10 уровней, одна станция, повторно используемый интерфейс диагностики.",
            "DEMO: главные риски — читаемость причинных связей, стоимость контента и отсутствие подтверждённого спроса.",
            "DEMO: переход к прототипу возможен только после утверждения владельца и проверки оригинальности по источникам.",
        ],
        "handoff": "Передать Game Designer утверждённые рамки MVP и открытые риски.",
    },
    "game_designer": {
        "summary": "DEMO: рамки концепции преобразованы в проектный пакет GDD/MVP.",
        "findings": [
            "DEMO: цикл — изучить симптомы, выбрать ограниченные проверки, построить причинную цепь, назвать первопричину, восстановить системы.",
            "DEMO: прогрессия строится от одной очевидной связи к ложным корреляциям и нескольким взаимозависимым подсистемам.",
            "DEMO: подробности зафиксированы в LAST_NODE_GDD_RU.md и LAST_NODE_MVP_RU.md; сама игра не создана.",
        ],
        "handoff": "Передать итог Coordinator для сводного отчёта и решения владельца.",
    },
}


class DemoProvider(ProviderAdapter):
    name = "demo-local"

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        template = DEMO_RESULTS.get(
            request.role_id,
            {
                "summary": f"DEMO: локальный результат роли {request.role_id}.",
                "findings": ["DEMO: результат не основан на внешних данных."],
                "handoff": "Передать результат Coordinator.",
            },
        )
        content = {
            "label": "DEMO",
            "demo": True,
            "role_id": request.role_id,
            "task_id": request.task_id,
            **template,
            "source_policy": "NO_EXTERNAL_SOURCES_DEMO_ONLY",
        }
        return ProviderResponse(
            provider=self.name,
            content=content,
            estimated_cost_usd=0.0,
            actual_cost_usd=0.0,
            is_demo=True,
        )

