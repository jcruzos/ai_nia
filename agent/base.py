"""Interfaz común de eventos y backends conversacionales/agénticos."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal

BrainEventType = Literal["token", "thought", "tool_call", "emotion", "error"]


@dataclass(slots=True)
class BrainEvent:
    """Evento normalizado emitido por cualquier backend de Nia."""

    type: BrainEventType
    data: dict[str, Any] = field(default_factory=dict)


class BrainBackend(ABC):
    """Contrato base que implementan AntigravityBackend y OllamaBackend."""

    name: str

    @property
    @abstractmethod
    def is_active(self) -> bool:
        """Indica si hay una sesión o cliente activo consumiendo recursos."""

    @property
    def current_model(self) -> str:
        """Modelo u orquestador actualmente seleccionado (vacío = por defecto)."""
        return ""

    def set_model(self, model: str) -> None:
        """Actualiza el modelo u orquestador seleccionado."""
        return None

    async def list_models(self) -> list[dict[str, str]]:
        """Devuelve la lista de modelos disponibles como `[{'id': ..., 'label': ...}]`."""
        return []

    @abstractmethod
    async def start(self) -> None:
        """Inicializa la sesión del backend bajo demanda."""

    @abstractmethod
    async def stop(self) -> None:
        """Cierra limpiamente la sesión para quedar en 0 consumo."""

    async def cancel_current(self) -> None:
        """Interrumpe el turno actual (barge-in) sin cerrar la sesión completa."""
        return None

    @abstractmethod
    async def stream_chat(self, prompt: str) -> AsyncIterator[BrainEvent]:
        """Envía un prompt y produce eventos BrainEvent en streaming."""
        yield  # pragma: no cover
