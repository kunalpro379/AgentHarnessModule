"""Extraction service registry: one service per file kind (see services.py); the suffix picks the service."""
from __future__ import annotations

from typing import Dict, List, Optional, Protocol, runtime_checkable

from Agents.DataEngine.Contracts.extraction import ExtractionResult


@runtime_checkable
class ExtractorService(Protocol):
    name: str
    suffixes: frozenset

    def extract(self, blob: bytes, suffix: str, filename: str) -> ExtractionResult: ...


class ExtractorRegistry:
    def __init__(self, default: Optional[str] = None) -> None:
        self._services: Dict[str, ExtractorService] = {}
        self.default = default

    def register(self, service: ExtractorService, *, default: bool = False) -> None:
        self._services[service.name] = service
        if default or self.default is None:
            self.default = service.name

    def names(self) -> List[str]:
        return sorted(self._services)

    def get(self, name: str) -> ExtractorService:
        try:
            return self._services[name]
        except KeyError:
            raise KeyError(f"Unknown extraction service '{name}'. Registered: {self.names()}") from None

    def resolve(self, suffix: str, service: Optional[str] = None) -> ExtractorService:
        """Explicit name wins; else the default if it supports the suffix; else first that does."""
        suffix = suffix.lower()
        if service:
            svc = self.get(service)
        else:
            svc = self._services.get(self.default or "")
            if svc is None or suffix not in svc.suffixes:
                svc = next((s for s in self._services.values() if suffix in s.suffixes), None)
                if svc is None:
                    raise ValueError(f"No extraction service handles '{suffix}'. Registered: {self.names()}")
        if suffix not in svc.suffixes:
            raise ValueError(f"Service '{svc.name}' does not support '{suffix}'.")
        return svc

    def extract(self, blob: bytes, suffix: str, filename: str, service: Optional[str] = None) -> ExtractionResult:
        return self.resolve(suffix, service).extract(blob, suffix.lower(), filename)


_default: Optional[ExtractorRegistry] = None


def default_registry() -> ExtractorRegistry:
    global _default
    if _default is None:
        from Agents.DataEngine.Extraction.services import build_registry

        _default = build_registry()
    return _default
