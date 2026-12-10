"""Backend local open-weights vía Ollama (/api/chat) sin proxy para loopback."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

import httpx

from agent.base import BrainBackend, BrainEvent


class OllamaBackend(BrainBackend):
    """Cliente asíncrono en streaming para modelos locales ejecutados con Ollama."""

    name = "ollama"

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        model: str = "llama3.2",
        system_instructions: str = "",
        max_history_messages: int = 20,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.system_instructions = system_instructions
        self.max_history_messages = max_history_messages
        self._client: httpx.AsyncClient | None = None
        self._history: list[dict[str, str]] = []

    @property
    def is_active(self) -> bool:
        return self._client is not None

    @property
    def current_model(self) -> str:
        return self.model

    def set_model(self, model: str) -> None:
        cleaned = model.strip()
        if cleaned:
            self.model = cleaned

    async def list_models(self) -> list[dict[str, str]]:
        fallback = [{"id": self.model, "label": f"{self.model} (configurado)"}]
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url,
                timeout=2.0,
                trust_env=False,
            ) as client:
                resp = await client.get("/api/tags")
                if resp.status_code == 200:
                    data = resp.json()
                    items = data.get("models") or []
                    models: list[dict[str, str]] = []
                    seen: set[str] = set()
                    for item in items:
                        name = str(item.get("name") or "").strip()
                        if name and name not in seen:
                            seen.add(name)
                            models.append({"id": name, "label": name})
                    if self.model and self.model not in seen:
                        models.insert(0, {"id": self.model, "label": f"{self.model} (configurado)"})
                    if models:
                        return models
        except Exception:
            pass
        return fallback

    async def start(self) -> None:
        if self._client is None:
            # trust_env=False evita que HTTP(S)_PROXY intercepte localhost/127.0.0.1
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=httpx.Timeout(connect=5.0, read=120.0, write=30.0, pool=5.0),
                trust_env=False,
            )

    async def stop(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def clear_history(self) -> None:
        self._history.clear()

    def _build_messages(self, prompt: str) -> list[dict[str, str]]:
        messages: list[dict[str, str]] = []
        if self.system_instructions:
            messages.append({"role": "system", "content": self.system_instructions})
        messages.extend(self._history[-self.max_history_messages :])
        messages.append({"role": "user", "content": prompt})
        return messages

    async def stream_chat(self, prompt: str) -> AsyncIterator[BrainEvent]:
        if self._client is None:
            await self.start()
        assert self._client is not None

        payload = {
            "model": self.model,
            "messages": self._build_messages(prompt),
            "stream": True,
        }
        collected: list[str] = []

        try:
            async with self._client.stream("POST", "/api/chat", json=payload) as resp:
                if resp.status_code >= 400:
                    body = await resp.aread()
                    detail = body.decode("utf-8", errors="replace")[:300]
                    yield BrainEvent(
                        type="error",
                        data={
                            "message": (
                                f"Ollama respondió con error ({resp.status_code}) en {self.base_url}: {detail}"
                            )
                        },
                    )
                    return

                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        continue

                    if chunk.get("error"):
                        yield BrainEvent(
                            type="error",
                            data={"message": f"Error de Ollama ({self.model}): {chunk['error']}"},
                        )
                        return

                    msg = chunk.get("message") or {}
                    delta = msg.get("content") or ""
                    if delta:
                        collected.append(delta)
                        yield BrainEvent(type="token", data={"delta": delta})

                    if chunk.get("done"):
                        break

        except httpx.ConnectError:
            yield BrainEvent(
                type="error",
                data={
                    "message": (
                        f"No se pudo conectar a Ollama en {self.base_url}. "
                        "Enciende Ollama localmente (o cambia al backend 'antigravity')."
                    )
                },
            )
            return
        except httpx.TimeoutException:
            yield BrainEvent(
                type="error",
                data={
                    "message": f"Tiempo de espera agotado hablando con Ollama ({self.model}) en {self.base_url}."
                },
            )
            return
        except Exception as exc:
            yield BrainEvent(
                type="error",
                data={"message": f"Error inesperado con Ollama: {exc}"},
            )
            return

        full_text = "".join(collected)
        if full_text:
            self._history.append({"role": "user", "content": prompt})
            self._history.append({"role": "assistant", "content": full_text})
            if len(self._history) > self.max_history_messages:
                self._history = self._history[-self.max_history_messages :]
