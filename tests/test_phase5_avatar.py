from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

from fastapi.testclient import TestClient

from agent.base import BrainBackend, BrainEvent
from agent.router import BackendRouter
from api.app import create_app
from core.config import Settings
from core.emotion import detect_emotion, strip_emotion_tags
from core.lifecycle import NiaLifecycleManager


class MockAvatarBrain(BrainBackend):
    name = "antigravity"

    def __init__(self) -> None:
        self._active = False

    @property
    def is_active(self) -> bool:
        return self._active

    async def start(self) -> None:
        self._active = True

    async def stop(self) -> None:
        self._active = False

    async def stream_chat(self, prompt: str) -> AsyncIterator[BrainEvent]:
        yield BrainEvent(type="token", data={"delta": "¡Qué excelente noticia! "})
        yield BrainEvent(type="token", data={"delta": "Todo funciona perfecto."})


def test_emotion_detection_and_tag_stripping() -> None:
    assert detect_emotion("[happy] Hola!") == "happy"
    assert detect_emotion("[emotion:surprised] Vaya") == "surprised"
    assert detect_emotion("Lo siento, ocurrió un problema.") == "sad"
    assert detect_emotion("¡Todo funciona excelente!") == "happy"
    assert detect_emotion("¿Qué opinas?") == "thinking"
    assert strip_emotion_tags("[happy] Hola mundo") == "Hola mundo"


def test_avatar_upload_list_and_serving(tmp_path: Path) -> None:
    brain = MockAvatarBrain()
    router = BackendRouter({"antigravity": brain}, default_backend="antigravity")
    settings = Settings(idle_sleep_minutes=0, tts_enabled=False)
    manager = NiaLifecycleManager(router=router, settings=settings)
    app = create_app(manager=manager, settings=settings, avatars_dir=tmp_path)

    with TestClient(app) as client:
        # Lista inicial vacía
        r_list = client.get("/api/avatar/list")
        assert r_list.status_code == 200
        assert r_list.json()["avatars"] == []

        # Rechaza extensión distinta a .vrm
        r_bad = client.post(
            "/api/avatar/upload",
            files={"file": ("malware.exe", b"nope", "application/octet-stream")},
        )
        assert r_bad.status_code == 400

        # Sube un .vrm válido
        r_up = client.post(
            "/api/avatar/upload",
            files={"file": ("nia_v1.vrm", b"glTFbinarydata", "model/gltf-binary")},
        )
        assert r_up.status_code == 200
        assert r_up.json() == {"name": "nia_v1.vrm", "url": "/api/avatar/files/nia_v1.vrm"}

        # Aparece en la lista y se sirve correctamente
        r_list2 = client.get("/api/avatar/list")
        assert len(r_list2.json()["avatars"]) == 1

        r_file = client.get("/api/avatar/files/nia_v1.vrm")
        assert r_file.status_code == 200
        assert r_file.content == b"glTFbinarydata"

        # Bloquea path traversal o extensiones inválidas
        r_trav = client.get("/api/avatar/files/..secret.txt")
        assert r_trav.status_code == 400


def test_static_avatar_js_and_emotion_events_on_ws(tmp_path: Path) -> None:
    brain = MockAvatarBrain()
    router = BackendRouter({"antigravity": brain}, default_backend="antigravity")
    settings = Settings(idle_sleep_minutes=0, tts_enabled=False)
    manager = NiaLifecycleManager(router=router, settings=settings)
    app = create_app(manager=manager, settings=settings, avatars_dir=tmp_path)

    with TestClient(app) as client:
        r_index = client.get("/")
        assert r_index.status_code == 200
        assert "@pixiv/three-vrm" in r_index.text
        assert "avatarStage" in r_index.text

        r_js = client.get("/static/avatar.js")
        assert r_js.status_code == 200
        assert "NiaAvatarStage" in r_js.text

        with client.websocket_connect("/ws/assistant") as ws:
            ws.receive_json()  # connected
            ws.send_json({"type": "user_message", "text": "Cuéntame"})
            emotions = []
            while True:
                msg = ws.receive_json()
                if msg["type"] == "emotion":
                    emotions.append(msg["name"])
                if msg["type"] == "done":
                    break
            assert "thinking" in emotions
            assert "happy" in emotions
