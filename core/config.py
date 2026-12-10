"""Configuración centralizada de AI NIA cargada desde variables de entorno."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "si", "on"}


def _parse_int(value: str | None, default: int) -> int:
    if value is None:
        return default
    try:
        return int(value.strip())
    except ValueError:
        return default


@dataclass(slots=True)
class Settings:
    """Parámetros de ejecución local para el orquestador y sus backends."""

    host: str = "127.0.0.1"
    port: int = 8765
    default_backend: str = "antigravity"
    auto_wake_on_message: bool = True
    idle_sleep_minutes: int = 15
    system_instructions: str = (
        "Eres Nia, una asistente personal virtual directa, útil y eficiente que corre en la PC del usuario."
    )
    workspace_dir: str = str(BASE_DIR)
    agy_bin: str = ""
    agy_model: str = ""
    agy_effort: str = ""
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "llama3.2"
    stt_engine: str = "faster-whisper"
    whisper_model: str = "small"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    tts_enabled: bool = True
    tts_voice: str = "es-PE-CamilaNeural"
    wake_word: str = "nia"


def load_settings(env_path: Path | None = None) -> Settings:
    """Carga la configuración desde `.env` (sin sobreescribir variables activas)."""
    target_env = env_path or (BASE_DIR / ".env")
    if target_env.is_file():
        load_dotenv(dotenv_path=target_env, override=False)

    backend = os.environ.get("NIA_DEFAULT_BACKEND", "antigravity").strip().lower() or "antigravity"
    return Settings(
        host=os.environ.get("NIA_HOST", "127.0.0.1").strip() or "127.0.0.1",
        port=_parse_int(os.environ.get("NIA_PORT"), 8765),
        default_backend=backend,
        auto_wake_on_message=_parse_bool(os.environ.get("NIA_AUTO_WAKE_ON_MESSAGE"), True),
        idle_sleep_minutes=max(0, _parse_int(os.environ.get("NIA_IDLE_SLEEP_MINUTES"), 15)),
        system_instructions=os.environ.get(
            "NIA_SYSTEM_INSTRUCTIONS",
            "Eres Nia, una asistente personal virtual directa, útil y eficiente que corre en la PC del usuario.",
        ).strip(),
        workspace_dir=os.environ.get("NIA_WORKSPACE_DIR", str(BASE_DIR)).strip() or str(BASE_DIR),
        agy_bin=os.environ.get("NIA_AGY_BIN", "").strip(),
        agy_model=os.environ.get("NIA_AGY_MODEL", "").strip(),
        agy_effort=os.environ.get("NIA_AGY_EFFORT", "").strip(),
        ollama_base_url=os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434").strip().rstrip("/"),
        ollama_model=os.environ.get("OLLAMA_MODEL", "llama3.2").strip() or "llama3.2",
        stt_engine=os.environ.get("NIA_STT_ENGINE", "faster-whisper").strip().lower() or "faster-whisper",
        whisper_model=os.environ.get("NIA_WHISPER_MODEL", "small").strip() or "small",
        whisper_device=os.environ.get("NIA_WHISPER_DEVICE", "cpu").strip() or "cpu",
        whisper_compute_type=os.environ.get("NIA_WHISPER_COMPUTE_TYPE", "int8").strip() or "int8",
        tts_enabled=_parse_bool(os.environ.get("NIA_TTS_ENABLED"), True),
        tts_voice=os.environ.get("NIA_TTS_VOICE", "es-PE-CamilaNeural").strip() or "es-PE-CamilaNeural",
        wake_word=os.environ.get("NIA_WAKE_WORD", "nia").strip().lower() or "nia",
    )
