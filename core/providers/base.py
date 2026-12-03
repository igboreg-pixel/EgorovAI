from __future__ import annotations

from abc import ABC, abstractmethod

from ..models import ProviderRequest, ProviderResponse


class ProviderDisabledError(RuntimeError):
    pass


class ProviderAdapter(ABC):
    name: str

    @abstractmethod
    def generate(self, request: ProviderRequest) -> ProviderResponse:
        """Return a structured role result."""

