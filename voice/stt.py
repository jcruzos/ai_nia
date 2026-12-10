"""Motores de transcripción Speech-to-Text (faster-whisper local gratis y Groq opcional)."""

from __future__ import annotations

import asyncio
import io
import os
import threading
from typing import Any


class LocalWhisperSTT:
    """Transcripción 100% local y gratuita con carga perezosa (0 RAM en Standby)."""

    def __init__(
        self,
        model_size: str = "small",
        device: str = "cpu",
        compute_type: str = "int8",
    ) -> None:
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self._model: Any = None
        self._load_lock = threading.Lock()

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def _ensure_model(self) -> Any:
        if self._model is not None:
            return self._model
        with self._load_lock:
            if self._model is None:
                from faster_whisper import WhisperModel

                self._model = WhisperModel(
                    self.model_size,
                    device=self.device,
                    compute_type=self.compute_type,
                )
        return self._model

    def unload(self) -> None:
        with self._load_lock:
            self._model = None

    def _transcribe_sync(self, audio_bytes: bytes) -> str:
        model = self._ensure_model()
        segments, _info = model.transcribe(
            io.BytesIO(audio_bytes),
            language="es",
            beam_size=1,
            vad_filter=True,
        )
        return " ".join(seg.text.strip() for seg in segments if seg.text).strip()

    async def transcribe(self, audio_bytes: bytes, mime_type: str = "audio/webm") -> str:
        if not audio_bytes:
            return ""
        return await asyncio.to_thread(self._transcribe_sync, audio_bytes)


class GroqWhisperSTT:
    """Motor STT opcional vía Groq Whisper API (solo si se configura NIA_STT_ENGINE=groq)."""

    def __init__(self, model: str = "whisper-large-v3-turbo") -> None:
        self.model = model

    def _transcribe_sync(self, audio_bytes: bytes, mime_type: str) -> str:
        from groq import Groq

        ext = "webm"
        if "wav" in mime_type:
            ext = "wav"
        elif "ogg" in mime_type:
            ext = "ogg"
        elif "mp3" in mime_type or "mpeg" in mime_type:
            ext = "mp3"

        api_key = os.environ.get("GROQ_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError(
                "GROQ_API_KEY no configurada. Usa NIA_STT_ENGINE=faster-whisper para STT local gratuito."
            )

        client = Groq(api_key=api_key)
        buf = io.BytesIO(audio_bytes)
        buf.name = f"audio.{ext}"
        res = client.audio.transcriptions.create(
            file=buf,
            model=self.model,
            language="es",
        )
        return (getattr(res, "text", "") or "").strip()

    async def transcribe(self, audio_bytes: bytes, mime_type: str = "audio/webm") -> str:
        if not audio_bytes:
            return ""
        return await asyncio.to_thread(self._transcribe_sync, audio_bytes, mime_type)


class STTEngine:
    """Selector de motor STT con prioridad en faster-whisper gratuito y local."""

    def __init__(
        self,
        engine: str = "faster-whisper",
        whisper_model: str = "small",
        whisper_device: str = "cpu",
        whisper_compute_type: str = "int8",
    ) -> None:
        self.engine_name = (engine or "faster-whisper").strip().lower()
        self.local = LocalWhisperSTT(
            model_size=whisper_model,
            device=whisper_device,
            compute_type=whisper_compute_type,
        )
        self.groq = GroqWhisperSTT()

    async def transcribe(self, audio_bytes: bytes, mime_type: str = "audio/webm") -> str:
        if self.engine_name == "groq":
            return await self.groq.transcribe(audio_bytes, mime_type=mime_type)
        return await self.local.transcribe(audio_bytes, mime_type=mime_type)

    def unload(self) -> None:
        self.local.unload()
