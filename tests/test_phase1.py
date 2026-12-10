from __future__ import annotations

from collections.abc import AsyncIterator
import asyncio

from fastapi.testclient import TestClient

from agent.antigravity_backend import (
    AntigravityBackend,
    parse_agy_models_output,
    parse_agy_stream_line,
    resolve_agy_binary,
)
from agent.base import BrainBackend, BrainEvent
from agent.ollama_backend import OllamaBackend
from agent.router import BackendRouter
from api.app import create_app
from core.config import Settings
from core.lifecycle import NiaLifecycleManager


class MockBackend(BrainBackend):
    def __init__(self, name: str) -> None:
        self.name = name
        self._active = False
        self._model = ""
        self.start_calls = 0
        self.stop_calls = 0
        self.prompts: list[str] = []

    @property
    def is_active(self) -> bool:
        return self._active

    @property
    def current_model(self) -> str:
        return self._model

    def set_model(self, model: str) -> None:
        self._model = model.strip()

    async def list_models(self) -> list[dict[str, str]]:
        return [
            {"id": "", "label": "Por defecto"},
            {"id": "gemini-4-hydrogen-low", "label": "Gemini 4 Hydrogen (Low)"},
            {"id": "gemini-pro-orchestrator-neon", "label": "Orchestrator (Neon)"},
        ]

    async def start(self) -> None:
        self.start_calls += 1
        self._active = True

    async def stop(self) -> None:
        self.stop_calls += 1
        self._active = False

    async def stream_chat(self, prompt: str) -> AsyncIterator[BrainEvent]:
        self.prompts.append(prompt)
        yield BrainEvent(type="thought", data={"content": f"Analizando: {prompt}"})
        yield BrainEvent(type="tool_call", data={"name": "list_projects", "args": {"workspace": "AINIA"}})
        yield BrainEvent(type="token", data={"delta": f"[{self.name}] "})
        yield BrainEvent(type="token", data={"delta": "Hola desde Nia"})


def _build_test_app() -> tuple[object, MockBackend, MockBackend, NiaLifecycleManager]:
    agy = MockBackend("antigravity")
    ollama = MockBackend("ollama")
    router = BackendRouter({"antigravity": agy, "ollama": ollama}, default_backend="antigravity")
    settings = Settings(idle_sleep_minutes=0, auto_wake_on_message=True, tts_enabled=False)
    manager = NiaLifecycleManager(router=router, settings=settings)
    app = create_app(manager=manager, settings=settings)
    return app, agy, ollama, manager


def test_starts_in_standby_and_toggles_power() -> None:
    app, agy, ollama, _ = _build_test_app()

    with TestClient(app) as client:
        # 0 consumo al arrancar
        status_res = client.get("/api/assistant/status")
        assert status_res.status_code == 200
        data = status_res.json()
        assert data["state"] == "standby"
        assert data["is_active"] is False
        assert agy.start_calls == 0
        assert ollama.start_calls == 0

        # Activar bajo demanda
        act_res = client.post("/api/assistant/activate", json={})
        assert act_res.status_code == 200
        assert act_res.json()["state"] == "active"
        assert act_res.json()["is_active"] is True
        assert agy.start_calls == 1

        # Desactivar -> vuelve a standby (0 consumo)
        deact_res = client.post("/api/assistant/deactivate", json={})
        assert deact_res.status_code == 200
        assert deact_res.json()["state"] == "standby"
        assert deact_res.json()["is_active"] is False
        assert agy.stop_calls == 1


def test_websocket_auto_wake_and_streaming() -> None:
    app, agy, _, _ = _build_test_app()

    with TestClient(app) as client:
        with client.websocket_connect("/ws/assistant") as ws:
            initial = ws.receive_json()
            assert initial["type"] == "assistant_state"
            assert initial["state"] == "standby"

            # Con auto_wake=False en standby no debe despertar el backend
            ws.send_json({"type": "user_message", "text": "Hola", "auto_wake": False})
            err = ws.receive_json()
            assert err["type"] == "error"
            assert agy.start_calls == 0

            # Con auto_wake por defecto (True) despierta y hace streaming completo
            ws.send_json({"type": "user_message", "text": "Revisa AINIA"})
            events = []
            while True:
                msg = ws.receive_json()
                events.append(msg)
                if msg["type"] == "done":
                    break

            types = [e["type"] for e in events]
            assert "assistant_state" in types
            assert "thought" in types
            assert "tool_call" in types
            assert "assistant_token" in types
            assert events[-1]["type"] == "done"
            assert events[-1]["full_text"] == "[antigravity] Hola desde Nia"
            assert agy.start_calls == 1

            # Apagar manualmente desde WS
            ws.send_json({"type": "deactivate", "reason": "test"})
            deactivating = ws.receive_json()
            standby = ws.receive_json()
            assert deactivating["state"] == "deactivating"
            assert standby["state"] == "standby"
            assert agy.stop_calls == 1


def test_backend_switching_and_prefix_routing() -> None:
    app, agy, ollama, _ = _build_test_app()

    with TestClient(app) as client:
        # Cambiar de backend mientras está en standby NO debe activarlo
        res = client.post("/api/assistant/backend", json={"backend": "ollama"})
        assert res.status_code == 200
        assert res.json()["state"] == "standby"
        assert res.json()["backend"] == "ollama"
        assert ollama.start_calls == 0

        # Activar usa el backend seleccionado (ollama)
        client.post("/api/assistant/activate", json={})
        assert ollama.start_calls == 1
        assert agy.start_calls == 0

        # Cambiar a antigravity estando activo detiene ollama e inicia antigravity
        res2 = client.post("/api/assistant/backend", json={"backend": "antigravity"})
        assert res2.status_code == 200
        assert res2.json()["state"] == "active"
        assert res2.json()["backend"] == "antigravity"
        assert ollama.stop_calls == 1
        assert agy.start_calls == 1

        # Prefijo /ollama en WS enruta al backend ollama
        with client.websocket_connect("/ws/assistant") as ws:
            ws.receive_json()  # connected state
            ws.send_json({"type": "user_message", "text": "/ollama dime algo"})
            done_msg = None
            while True:
                msg = ws.receive_json()
                if msg["type"] == "done":
                    done_msg = msg
                    break
            assert done_msg is not None
            assert done_msg["backend"] == "ollama"
            assert ollama.prompts == ["dime algo"]


def test_ollama_unreachable_returns_spanish_error() -> None:
    async def _run() -> list[BrainEvent]:
        backend = OllamaBackend(base_url="http://127.0.0.1:19999", model="llama3.2")
        events = [ev async for ev in backend.stream_chat("hola")]
        await backend.stop()
        return events

    events = asyncio.run(_run())
    assert len(events) == 1
    assert events[0].type == "error"
    assert "No se pudo conectar a Ollama" in events[0].data["message"]


def test_antigravity_cli_backend_resolution_and_ndjson_parsing() -> None:
    resolved = resolve_agy_binary()
    assert resolved.lower().endswith("agy.exe")

    backend = AntigravityBackend(system_instructions="Test", model="flash")
    cmd = backend._build_command("Hola")
    assert cmd[0] == resolved
    assert "-p" in cmd
    assert "--output-format" in cmd
    assert "stream-json" in cmd
    assert "--model" in cmd

    conv_id, evs, saw_delta = parse_agy_stream_line(
        '{"event":"init","conversation_id":"conv-123","init":{"cwd":"C:\\\\Proyectos\\\\ai_nia"}}'
    )
    assert conv_id == "conv-123"
    assert evs == []
    assert saw_delta is False

    conv_id2, evs2, saw_delta2 = parse_agy_stream_line(
        '{"event":"step_update","step_update":{"conversation_id":"conv-123","step_index":1,"state":"ACTIVE","text_delta":"Hola"}}'
    )
    assert conv_id2 == "conv-123"
    assert saw_delta2 is True
    assert len(evs2) == 1
    assert evs2[0].type == "token"
    assert evs2[0].data["delta"] == "Hola"

    conv_id3, evs3, saw_delta3 = parse_agy_stream_line(
        '{"event":"result","result":{"conversation_id":"conv-123","status":"SUCCESS","response":"Hola"}}'
    )
    assert conv_id3 == "conv-123"
    assert saw_delta3 is False
    assert len(evs3) == 1
    assert evs3[0].type == "token"

    parsed_models = parse_agy_models_output(
        "Fetching available models...\n"
        "gemini-4-hydrogen-low\tGemini 4 Hydrogen (Low)\n"
        "gemini-pro-orchestrator-neon\tOrchestrator (Neon)\n"
    )
    assert parsed_models[0]["id"] == ""
    assert parsed_models[1] == {
        "id": "gemini-4-hydrogen-low",
        "label": "Gemini 4 Hydrogen (Low)",
    }
    assert parsed_models[2] == {
        "id": "gemini-pro-orchestrator-neon",
        "label": "Orchestrator (Neon)",
    }


def test_model_listing_and_switching_without_waking() -> None:
    app, agy, _, _ = _build_test_app()

    with TestClient(app) as client:
        res = client.get("/api/assistant/models")
        assert res.status_code == 200
        body = res.json()
        assert body["backend"] == "antigravity"
        assert len(body["models"]) == 3

        # Cambiar modelo vía HTTP estando en standby NO despierta el backend
        res_post = client.post(
            "/api/assistant/model", json={"model": "gemini-pro-orchestrator-neon"}
        )
        assert res_post.status_code == 200
        assert res_post.json()["state"] == "standby"
        assert res_post.json()["model"] == "gemini-pro-orchestrator-neon"
        assert agy.start_calls == 0

        # Cambiar modelo vía WebSocket también actualiza assistant_state sin despertar
        with client.websocket_connect("/ws/assistant") as ws:
            initial = ws.receive_json()
            assert initial["model"] == "gemini-pro-orchestrator-neon"
            ws.send_json({"type": "switch_model", "model": "gemini-4-hydrogen-low"})
            updated = ws.receive_json()
            assert updated["type"] == "assistant_state"
            assert updated["state"] == "standby"
            assert updated["model"] == "gemini-4-hydrogen-low"
            assert agy.start_calls == 0
