from __future__ import annotations

import asyncio
import base64
from collections.abc import AsyncIterator

from fastapi.testclient import TestClient

from agent.base import BrainBackend, BrainEvent
from agent.router import BackendRouter
from api.app import create_app
from core.config import Settings
from core.lifecycle import NiaLifecycleManager
from voice.tts import SPANISH_VOICES, EdgeTTSEngine, SentenceBuffer
from voice.vad import extract_after_wake_word, is_meaningful_transcript


class MockVoiceBrain(BrainBackend):
    name = "antigravity"

    def __init__(self, slow: bool = False) -> None:
        self._active = False
        self.slow = slow
        self.prompts: list[str] = []
        self.cancelled = False

    @property
    def is_active(self) -> bool:
        return self._active

    async def start(self) -> None:
        self._active = True

    async def stop(self) -> None:
        self._active = False

    async def cancel_current(self) -> None:
        self.cancelled = True

    async def stream_chat(self, prompt: str) -> AsyncIterator[BrainEvent]:
        self.prompts.append(prompt)
        if self.slow:
            yield BrainEvent(type="token", data={"delta": "Empezando respuesta larga. "})
            await asyncio.sleep(5.0)
            yield BrainEvent(type="token", data={"delta": "Esto no debe llegar."})
            return
        yield BrainEvent(type="token", data={"delta": "Hola! "})
        yield BrainEvent(type="token", data={"delta": "Soy Nia lista para ayudarte."})


class MockSTT:
    def __init__(self, text_to_return: str) -> None:
        self.text_to_return = text_to_return
        self.calls = 0

    async def transcribe(self, audio_bytes: bytes, mime_type: str = "audio/webm") -> str:
        self.calls += 1
        return self.text_to_return


class MockTTS:
    def __init__(self, voice: str = "es-PE-CamilaNeural") -> None:
        self._voice = voice
        self.synthesized: list[str] = []

    @property
    def current_voice(self) -> str:
        return self._voice

    def set_voice(self, voice: str) -> None:
        self._voice = voice

    def list_voices(self) -> list[dict[str, str]]:
        return list(SPANISH_VOICES)

    async def synthesize(self, text: str) -> bytes:
        self.synthesized.append(text)
        return b"ID3MOCKAUDIO"


def test_sentence_buffer_splits_and_cleans_markdown() -> None:
    buf = SentenceBuffer(min_period_chars=12)
    assert buf.push("Hola **mundo") == []
    out1 = buf.push("**! Qué tal ")
    assert out1 == ["Hola mundo!"]
    out2 = buf.push("estás hoy en Lima.")
    assert out2 == ["Qué tal estás hoy en Lima."]
    assert buf.push(" Y algo más") == []
    assert buf.flush() == ["Y algo más"]


def test_wake_word_and_meaningful_transcript() -> None:
    assert extract_after_wake_word("Nia, qué hora es") == (True, "qué hora es")
    assert extract_after_wake_word("¡Nía!") == (True, "")
    assert extract_after_wake_word("Hola Nia abre Plane") == (True, "abre Plane")
    assert extract_after_wake_word("hola mundo cómo estás") == (False, "")

    assert is_meaningful_transcript("Nia dime la hora") is True
    assert is_meaningful_transcript("...") is False
    assert is_meaningful_transcript("Subtítulos realizados por la comunidad de Amara.org") is False


def test_voice_status_and_config_endpoints() -> None:
    brain = MockVoiceBrain()
    router = BackendRouter({"antigravity": brain}, default_backend="antigravity")
    settings = Settings(idle_sleep_minutes=0, tts_enabled=True, tts_voice="es-PE-CamilaNeural")
    manager = NiaLifecycleManager(router=router, settings=settings)
    mock_tts = MockTTS()
    app = create_app(manager=manager, settings=settings, stt_engine=MockSTT(""), tts_engine=mock_tts)

    with TestClient(app) as client:
        res = client.get("/api/voice/status")
        assert res.status_code == 200
        data = res.json()
        assert data["stt_engine"] == "faster-whisper"
        assert data["tts_voice"] == "es-PE-CamilaNeural"
        assert data["tts_enabled"] is True

        upd = client.post(
            "/api/voice/config",
            json={"tts_enabled": False, "tts_voice": "es-MX-DaliaNeural", "wake_word": "nia"},
        )
        assert upd.status_code == 200
        assert upd.json()["tts_enabled"] is False
        assert upd.json()["tts_voice"] == "es-MX-DaliaNeural"


def test_wake_mode_ignores_without_wake_word_zero_llm_tokens() -> None:
    brain = MockVoiceBrain()
    router = BackendRouter({"antigravity": brain}, default_backend="antigravity")
    settings = Settings(idle_sleep_minutes=0, tts_enabled=True)
    manager = NiaLifecycleManager(router=router, settings=settings)
    stt = MockSTT("conversa cualquiera sin activación")
    tts = MockTTS()
    app = create_app(manager=manager, settings=settings, stt_engine=stt, tts_engine=tts)

    audio_b64 = base64.b64encode(b"fake-audio-bytes").decode("ascii")
    with TestClient(app) as client:
        with client.websocket_connect("/ws/assistant") as ws:
            ws.receive_json()  # connected
            ws.send_json(
                {
                    "type": "audio_input",
                    "audio_b64": audio_b64,
                    "mode": "wake",
                }
            )
            tr = ws.receive_json()
            assert tr["type"] == "transcript"
            assert tr["accepted"] is False
            assert tr["reason"] == "wake_word_not_detected"
            assert brain.prompts == []
            assert brain.is_active is False


def test_ptt_audio_streams_transcript_tokens_and_tts_chunks() -> None:
    brain = MockVoiceBrain()
    router = BackendRouter({"antigravity": brain}, default_backend="antigravity")
    settings = Settings(idle_sleep_minutes=0, tts_enabled=True)
    manager = NiaLifecycleManager(router=router, settings=settings)
    stt = MockSTT("Hola cómo estás")
    tts = MockTTS()
    app = create_app(manager=manager, settings=settings, stt_engine=stt, tts_engine=tts)

    audio_b64 = base64.b64encode(b"fake-audio-bytes").decode("ascii")
    with TestClient(app) as client:
        with client.websocket_connect("/ws/assistant") as ws:
            ws.receive_json()  # connected
            ws.send_json(
                {
                    "type": "audio_input",
                    "audio_b64": audio_b64,
                    "mode": "ptt",
                }
            )
            events = []
            while True:
                msg = ws.receive_json()
                events.append(msg)
                if msg["type"] == "done":
                    break

            types = [e["type"] for e in events]
            assert "transcript" in types
            assert "assistant_token" in types
            assert "audio_chunk" in types
            assert events[-1]["type"] == "done"
            assert len(tts.synthesized) >= 1
            assert brain.prompts == ["Hola cómo estás"]


def test_barge_in_interrupt_cancels_slow_turn() -> None:
    brain = MockVoiceBrain(slow=True)
    router = BackendRouter({"antigravity": brain}, default_backend="antigravity")
    settings = Settings(idle_sleep_minutes=0, tts_enabled=False)
    manager = NiaLifecycleManager(router=router, settings=settings)
    app = create_app(manager=manager, settings=settings, stt_engine=MockSTT(""), tts_engine=MockTTS())

    with TestClient(app) as client:
        with client.websocket_connect("/ws/assistant") as ws:
            ws.receive_json()  # connected
            ws.send_json({"type": "user_message", "text": "Cuéntame algo largo"})

            # Espera al menos el primer token antes de interrumpir
            while True:
                msg = ws.receive_json()
                if msg["type"] == "assistant_token":
                    break

            ws.send_json({"type": "interrupt", "reason": "barge_in"})
            saw_interrupted = False
            for _ in range(10):
                msg = ws.receive_json()
                if msg["type"] == "interrupted":
                    saw_interrupted = True
                    break
            assert saw_interrupted is True
            assert brain.cancelled is True


def test_live_edge_tts_camila_synthesizes_audio() -> None:
    tts = EdgeTTSEngine(voice="es-PE-CamilaNeural")
    audio = asyncio.run(tts.synthesize("Hola, soy Nia."))
    assert isinstance(audio, bytes)
    assert len(audio) > 500
