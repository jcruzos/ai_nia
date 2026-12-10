"""Router de backends intercambiables (Antigravity + LLM local Ollama)."""

from __future__ import annotations

from agent.base import BrainBackend


class BackendRouter:
    """Administra el registro y selección de backends disponibles."""

    def __init__(
        self,
        backends: dict[str, BrainBackend],
        default_backend: str = "antigravity",
    ) -> None:
        if not backends:
            raise ValueError("BackendRouter requiere al menos un backend registrado.")
        self._backends = {name.lower(): backend for name, backend in backends.items()}
        selected = default_backend.lower()
        if selected not in self._backends:
            selected = next(iter(self._backends))
        self._selected_name = selected

    @property
    def available_backends(self) -> list[str]:
        return list(self._backends.keys())

    @property
    def selected_backend_name(self) -> str:
        return self._selected_name

    @property
    def is_active(self) -> bool:
        return any(backend.is_active for backend in self._backends.values())

    def get_backend(self, name: str | None = None) -> BrainBackend:
        key = (name or self._selected_name).strip().lower()
        if key not in self._backends:
            valid = ", ".join(self.available_backends)
            raise ValueError(f"Backend desconocido '{key}'. Opciones válidas: {valid}")
        return self._backends[key]

    def select_backend(self, name: str) -> BrainBackend:
        backend = self.get_backend(name)
        self._selected_name = backend.name.lower()
        return backend

    def resolve_prompt_backend(
        self, prompt: str, explicit_backend: str | None = None
    ) -> tuple[str, str]:
        """Permite prefijos rápidos `/ollama ...` o `/agy ...` además de selección explícita."""
        stripped = prompt.strip()
        lowered = stripped.lower()

        if lowered.startswith("/ollama "):
            return "ollama", stripped[8:].strip()
        if lowered == "/ollama":
            return "ollama", ""
        if lowered.startswith("/agy "):
            return "antigravity", stripped[5:].strip()
        if lowered == "/agy":
            return "antigravity", ""
        if lowered.startswith("/antigravity "):
            return "antigravity", stripped[13:].strip()
        if lowered == "/antigravity":
            return "antigravity", ""

        if explicit_backend:
            backend = self.get_backend(explicit_backend)
            return backend.name.lower(), stripped

        return self._selected_name, stripped

    async def stop_all(self) -> None:
        for backend in self._backends.values():
            if backend.is_active:
                await backend.stop()
