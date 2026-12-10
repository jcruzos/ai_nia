"""Gestor de ciclo de vida Standby/Active para garantizar 0 consumo en reposo."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from agent.base import BrainEvent
from agent.router import BackendRouter
from core.config import Settings
from core.events import AssistantStateEvent, AssistantStateName

StateListener = Callable[[AssistantStateEvent], Awaitable[None]]


class NiaLifecycleManager:
    """Controla el encendido bajo demanda, apagado inmediato y auto-sleep por inactividad."""

    def __init__(self, router: BackendRouter, settings: Settings) -> None:
        self.router = router
        self.settings = settings
        self._state: AssistantStateName = "standby"
        self._lock = asyncio.Lock()
        self._idle_task: asyncio.Task[None] | None = None
        self._listeners: set[StateListener] = set()
        self._active_turns = 0

    @property
    def state(self) -> AssistantStateName:
        return self._state

    @property
    def active_backend_name(self) -> str:
        return self.router.selected_backend_name

    @property
    def active_model(self) -> str:
        return self.router.get_backend(self.router.selected_backend_name).current_model

    def add_listener(self, listener: StateListener) -> None:
        self._listeners.add(listener)

    def remove_listener(self, listener: StateListener) -> None:
        self._listeners.discard(listener)

    def status_dict(self) -> dict[str, Any]:
        return {
            "state": self._state,
            "backend": self.router.selected_backend_name,
            "model": self.active_model,
            "available_backends": self.router.available_backends,
            "is_active": self.router.is_active,
            "idle_sleep_minutes": self.settings.idle_sleep_minutes,
            "auto_wake_on_message": self.settings.auto_wake_on_message,
        }

    async def _broadcast_state(self, state: AssistantStateName, reason: str = "") -> None:
        self._state = state
        event = AssistantStateEvent(
            state=state,
            backend=self.router.selected_backend_name,
            model=self.active_model,
            reason=reason,
        )
        for listener in list(self._listeners):
            try:
                await listener(event)
            except Exception:
                self._listeners.discard(listener)

    def _cancel_idle_timer(self) -> None:
        if self._idle_task and not self._idle_task.done():
            self._idle_task.cancel()
        self._idle_task = None

    def _reset_idle_timer(self) -> None:
        self._cancel_idle_timer()
        minutes = self.settings.idle_sleep_minutes
        if minutes <= 0 or self._state == "standby":
            return

        async def _auto_sleep() -> None:
            try:
                await asyncio.sleep(minutes * 60)
                if self._active_turns == 0 and self._state != "standby":
                    await self.deactivate(reason="idle_timeout")
            except asyncio.CancelledError:
                return

        self._idle_task = asyncio.create_task(_auto_sleep())

    async def activate(
        self, backend_name: str | None = None, reason: str = "manual"
    ) -> dict[str, Any]:
        """Activa el backend seleccionado bajo demanda."""
        async with self._lock:
            target = backend_name or self.router.selected_backend_name
            current = self.router.get_backend(self.router.selected_backend_name)

            if self._state == "active" and current.is_active and target == current.name:
                self._reset_idle_timer()
                return self.status_dict()

            await self._broadcast_state("activating", reason=reason)
            try:
                if current.is_active and target != current.name:
                    await current.stop()
                self.router.select_backend(target)
                new_backend = self.router.get_backend(self.router.selected_backend_name)
                if not new_backend.is_active:
                    await new_backend.start()
                await self._broadcast_state("active", reason=reason)
                self._reset_idle_timer()
                return self.status_dict()
            except Exception:
                await self._broadcast_state("standby", reason="activation_failed")
                raise

    async def deactivate(self, reason: str = "manual") -> dict[str, Any]:
        """Cierra cualquier sesión activa y vuelve a modo Standby (0 consumo)."""
        async with self._lock:
            self._cancel_idle_timer()
            if self._state == "standby" and not self.router.is_active:
                return self.status_dict()

            await self._broadcast_state("deactivating", reason=reason)
            await self.router.stop_all()
            await self._broadcast_state("standby", reason=reason)
            return self.status_dict()

    async def switch_backend(self, backend_name: str) -> dict[str, Any]:
        """Cambia de backend; si Nia está dormida no la despierta."""
        async with self._lock:
            target_backend = self.router.get_backend(backend_name)
            was_active = self._state != "standby" or self.router.is_active
            if not was_active:
                self.router.select_backend(target_backend.name)
                await self._broadcast_state("standby", reason="backend_switched")
                return self.status_dict()

            if target_backend.name == self.router.selected_backend_name and target_backend.is_active:
                return self.status_dict()

            await self._broadcast_state("activating", reason="backend_switched")
            try:
                await self.router.stop_all()
                self.router.select_backend(target_backend.name)
                await target_backend.start()
                await self._broadcast_state("active", reason="backend_switched")
                self._reset_idle_timer()
                return self.status_dict()
            except Exception:
                await self._broadcast_state("standby", reason="switch_failed")
                raise

    async def set_voice_state(
        self, state: AssistantStateName, reason: str = ""
    ) -> None:
        """Actualiza el estado conversacional (`listening`, `speaking`, `active`) si no está dormida."""
        if self._state == "standby":
            return
        await self._broadcast_state(state, reason=reason)
        if state == "active":
            self._reset_idle_timer()

    async def interrupt_current_turn(self, reason: str = "barge_in") -> dict[str, Any]:
        """Cancela el turno actual sin poner a Nia en standby."""
        backend = self.router.get_backend(self.router.selected_backend_name)
        await backend.cancel_current()
        self._active_turns = 0
        if self._state != "standby":
            await self._broadcast_state("active", reason=reason)
            self._reset_idle_timer()
        return self.status_dict()

    async def set_model(self, model: str) -> dict[str, Any]:
        """Cambia el modelo u orquestador del backend actual sin despertar a Nia."""
        async with self._lock:
            backend = self.router.get_backend(self.router.selected_backend_name)
            backend.set_model(model)
            await self._broadcast_state(self._state, reason="model_switched")
            return self.status_dict()

    async def list_models(self) -> dict[str, Any]:
        """Devuelve los modelos disponibles del backend seleccionado."""
        backend = self.router.get_backend(self.router.selected_backend_name)
        models = await backend.list_models()
        return {
            "backend": backend.name,
            "current_model": backend.current_model,
            "models": models,
        }

    async def chat_stream(
        self,
        text: str,
        *,
        backend: str | None = None,
        auto_wake: bool | None = None,
    ) -> AsyncIterator[BrainEvent]:
        """Procesa un mensaje en streaming activando Nia bajo demanda si corresponde."""
        cleaned = text.strip()
        if not cleaned:
            yield BrainEvent(type="error", data={"message": "El mensaje no puede estar vacío."})
            return

        resolved_name, clean_prompt = self.router.resolve_prompt_backend(cleaned, backend)
        if not clean_prompt:
            yield BrainEvent(type="error", data={"message": "Escribe un mensaje después del comando."})
            return

        allow_wake = self.settings.auto_wake_on_message if auto_wake is None else auto_wake

        if self._state == "standby" or not self.router.get_backend(resolved_name).is_active:
            if not allow_wake:
                yield BrainEvent(
                    type="error",
                    data={
                        "message": "Nia está dormida (0 consumo). Presiona 'Llamar a Nia' o 'Activar Nia' primero."
                    },
                )
                return
            await self.activate(backend_name=resolved_name, reason="on_demand")
        elif resolved_name != self.router.selected_backend_name:
            await self.switch_backend(resolved_name)

        active_backend = self.router.get_backend(self.router.selected_backend_name)
        self._cancel_idle_timer()
        self._active_turns += 1
        await self._broadcast_state("thinking", reason="processing_prompt")

        try:
            async for event in active_backend.stream_chat(clean_prompt):
                yield event
        finally:
            self._active_turns = max(0, self._active_turns - 1)
            if self._state != "standby":
                next_state: AssistantStateName = "active" if active_backend.is_active else "standby"
                await self._broadcast_state(next_state, reason="turn_finished")
                if next_state == "active":
                    self._reset_idle_timer()
