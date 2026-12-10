"""Síntesis de voz gratuita en streaming por frases con Edge-TTS."""

from __future__ import annotations

import re

import edge_tts

SPANISH_VOICES: list[dict[str, str]] = [
    {"id": "es-PE-CamilaNeural", "label": "Camila (Perú)"},
    {"id": "es-MX-DaliaNeural", "label": "Dalia (México)"},
    {"id": "es-ES-ElviraNeural", "label": "Elvira (España)"},
    {"id": "es-CO-SalomeNeural", "label": "Salomé (Colombia)"},
    {"id": "es-AR-ElenaNeural", "label": "Elena (Argentina)"},
]

_MARKDOWN_RE = re.compile(r"(`{1,3}|[*_~#>]+)")
_MULTI_SPACE_RE = re.compile(r"\s+")
_STRONG_PUNCT = {"!", "?", "\n"}


def clean_text_for_speech(text: str) -> str:
    """Limpia marcas Markdown básicas para que la voz suene natural."""
    cleaned = _MARKDOWN_RE.sub("", text or "")
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
    return _MULTI_SPACE_RE.sub(" ", cleaned).strip()


class SentenceBuffer:
    """Acumula deltas en streaming y emite frases completas apenas llegan."""

    def __init__(self, min_period_chars: int = 18) -> None:
        self.min_period_chars = min_period_chars
        self._buffer: list[str] = []

    def push(self, delta: str) -> list[str]:
        if not delta:
            return []
        self._buffer.append(delta)
        text = "".join(self._buffer)
        sentences: list[str] = []

        while True:
            split_idx = -1
            for idx, ch in enumerate(text):
                if ch in _STRONG_PUNCT:
                    split_idx = idx + 1
                    break
                if ch == "." and idx >= self.min_period_chars:
                    next_ch = text[idx + 1] if idx + 1 < len(text) else " "
                    if next_ch.isspace() or idx + 1 == len(text):
                        split_idx = idx + 1
                        break

            if split_idx == -1:
                break

            candidate = clean_text_for_speech(text[:split_idx])
            text = text[split_idx:].lstrip()
            if candidate:
                sentences.append(candidate)

        self._buffer = [text] if text else []
        return sentences

    def flush(self) -> list[str]:
        remaining = clean_text_for_speech("".join(self._buffer))
        self._buffer.clear()
        return [remaining] if remaining else []


class EdgeTTSEngine:
    """Motor TTS gratuito usando voces neurales de Edge-TTS."""

    def __init__(self, voice: str = "es-PE-CamilaNeural") -> None:
        self._voice = (voice or "es-PE-CamilaNeural").strip()

    @property
    def current_voice(self) -> str:
        return self._voice

    def set_voice(self, voice: str) -> None:
        cleaned = (voice or "").strip()
        if cleaned:
            self._voice = cleaned

    def list_voices(self) -> list[dict[str, str]]:
        voices = list(SPANISH_VOICES)
        if self._voice and all(v["id"] != self._voice for v in voices):
            voices.insert(0, {"id": self._voice, "label": self._voice})
        return voices

    async def synthesize(self, text: str) -> bytes:
        clean = clean_text_for_speech(text)
        if not clean:
            return b""
        comm = edge_tts.Communicate(clean, voice=self._voice)
        chunks: list[bytes] = []
        async for item in comm.stream():
            if item.get("type") == "audio" and item.get("data"):
                chunks.append(item["data"])
        return b"".join(chunks)
