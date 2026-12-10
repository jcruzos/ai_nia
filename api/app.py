"""Servidor FastAPI + WebSocket para el orquestador local AI NIA (Texto + Voz)."""

from __future__ import annotations

import asyncio
import base64
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError

from agent.antigravity_backend import AntigravityBackend
from agent.ollama_backend import OllamaBackend
from agent.router import BackendRouter
from core.config import BASE_DIR, Settings, load_settings
from core.emotion import detect_emotion
from core.events import (
    ActivateEvent,
    AssistantStateEvent,
    AssistantTokenEvent,
    AudioChunkEvent,
    AudioInputEvent,
    DeactivateEvent,
    DoneEvent,
    EmotionEvent,
    ErrorEvent,
    InterruptEvent,
    InterruptedEvent,
    PingEvent,
    PongEvent,
    SwitchBackendEvent,
    SwitchModelEvent,
    ThoughtEvent,
    ToolCallEvent,
    TranscriptEvent,
    UserMessageEvent,
    VoiceConfigEvent,
)
from core.lifecycle import NiaLifecycleManager
from voice.stt import STTEngine
from voice.tts import EdgeTTSEngine, SentenceBuffer
from voice.vad import extract_after_wake_word, is_meaningful_transcript

STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_AVATARS_DIR = BASE_DIR / "assets" / "avatars"


class ActivateBody(BaseModel):
    backend: str | None = None
    reason: str = "http_api"


class DeactivateBody(BaseModel):
    reason: str = "http_api"


class SwitchBackendBody(BaseModel):
    backend: str


class SwitchModelBody(BaseModel):
    model: str = ""


class VoiceConfigBody(BaseModel):
    tts_enabled: bool | None = None
    tts_voice: str | None = None
    wake_word: str | None = None


class TranscribeBody(BaseModel):
    audio_b64: str
    mime_type: str = "audio/webm"


def build_default_manager(settings: Settings | None = None) -> NiaLifecycleManager:
    cfg = settings or load_settings()
    router = BackendRouter(
        backends={
            "antigravity": AntigravityBackend(
                system_instructions=cfg.system_instructions,
                workspace_dir=cfg.workspace_dir,
                agy_bin=cfg.agy_bin,
                model=cfg.agy_model,
                effort=cfg.agy_effort,
            ),
            "ollama": OllamaBackend(
                base_url=cfg.ollama_base_url,
                model=cfg.ollama_model,
                system_instructions=cfg.system_instructions,
            ),
        },
        default_backend=cfg.default_backend,
    )
    return NiaLifecycleManager(router=router, settings=cfg)


def create_app(
    manager: NiaLifecycleManager | None = None,
    settings: Settings | None = None,
    stt_engine: STTEngine | Any | None = None,
    tts_engine: EdgeTTSEngine | Any | None = None,
    avatars_dir: Path | None = None,
) -> FastAPI:
    cfg = settings or (manager.settings if manager else load_settings())
    lifecycle = manager or build_default_manager(cfg)
    resolved_avatars_dir = (avatars_dir or DEFAULT_AVATARS_DIR).resolve()
    resolved_avatars_dir.mkdir(parents=True, exist_ok=True)
    stt = stt_engine or STTEngine(
        engine=cfg.stt_engine,
        whisper_model=cfg.whisper_model,
        whisper_device=cfg.whisper_device,
        whisper_compute_type=cfg.whisper_compute_type,
    )
    tts = tts_engine or EdgeTTSEngine(voice=cfg.tts_voice)
    voice_state: dict[str, Any] = {
        "tts_enabled": cfg.tts_enabled,
        "wake_word": cfg.wake_word,
    }

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        app_instance.state.lifecycle = lifecycle
        app_instance.state.stt = stt
        app_instance.state.tts = tts
        app_instance.state.avatars_dir = resolved_avatars_dir
        # Arranca estrictamente en modo Standby (0 consumo)
        yield
        await lifecycle.deactivate(reason="shutdown")

    app = FastAPI(title="AI NIA Orchestrator", version="0.3.0", lifespan=lifespan)
    app.state.lifecycle = lifecycle
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    def _voice_status_dict() -> dict[str, Any]:
        return {
            "stt_engine": cfg.stt_engine,
            "whisper_model": cfg.whisper_model,
            "tts_enabled": voice_state["tts_enabled"],
            "tts_voice": tts.current_voice,
            "wake_word": voice_state["wake_word"],
            "available_voices": tts.list_voices(),
        }

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "state": lifecycle.state,
            "backend": lifecycle.active_backend_name,
        }

    @app.get("/api/assistant/status")
    async def get_status() -> dict[str, Any]:
        return lifecycle.status_dict()

    @app.post("/api/assistant/activate")
    async def activate(body: ActivateBody | None = None) -> dict[str, Any]:
        req = body or ActivateBody()
        try:
            return await lifecycle.activate(backend_name=req.backend, reason=req.reason)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.post("/api/assistant/deactivate")
    async def deactivate(body: DeactivateBody | None = None) -> dict[str, Any]:
        req = body or DeactivateBody()
        return await lifecycle.deactivate(reason=req.reason)

    @app.post("/api/assistant/backend")
    async def switch_backend(body: SwitchBackendBody) -> dict[str, Any]:
        try:
            return await lifecycle.switch_backend(body.backend)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.get("/api/assistant/models")
    async def list_models() -> dict[str, Any]:
        return await lifecycle.list_models()

    @app.post("/api/assistant/model")
    async def switch_model(body: SwitchModelBody) -> dict[str, Any]:
        return await lifecycle.set_model(body.model)

    @app.get("/api/voice/status")
    async def voice_status() -> dict[str, Any]:
        return _voice_status_dict()

    @app.post("/api/voice/config")
    async def update_voice_config(body: VoiceConfigBody) -> dict[str, Any]:
        if body.tts_enabled is not None:
            voice_state["tts_enabled"] = body.tts_enabled
        if body.tts_voice is not None:
            tts.set_voice(body.tts_voice)
        if body.wake_word is not None and body.wake_word.strip():
            voice_state["wake_word"] = body.wake_word.strip().lower()
        return _voice_status_dict()

    @app.post("/api/voice/transcribe")
    async def transcribe_audio(body: TranscribeBody) -> dict[str, Any]:
        try:
            audio_bytes = base64.b64decode(body.audio_b64)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Audio base64 inválido: {exc}") from exc
        text = await stt.transcribe(audio_bytes, mime_type=body.mime_type)
        return {"text": text}

    @app.get("/api/avatar/list")
    async def list_avatars() -> dict[str, Any]:
        files = sorted(
            [p.name for p in resolved_avatars_dir.iterdir() if p.is_file() and p.suffix.lower() == ".vrm"]
        )
        return {
            "avatars": [
                {"name": name, "url": f"/api/avatar/files/{name}"}
                for name in files
            ]
        }

    @app.get("/api/avatar/files/{filename}")
    async def get_avatar_file(filename: str) -> FileResponse:
        safe_name = Path(filename).name
        if safe_name != filename or not safe_name.lower().endswith(".vrm"):
            raise HTTPException(status_code=400, detail="Nombre de archivo VRM inválido.")
        target = (resolved_avatars_dir / safe_name).resolve()
        if target.parent != resolved_avatars_dir or not target.is_file():
            raise HTTPException(status_code=404, detail="Avatar VRM no encontrado.")
        return FileResponse(target, media_type="model/gltf-binary")

    @app.post("/api/avatar/upload")
    async def upload_avatar(file: UploadFile = File(...)) -> dict[str, Any]:
        raw_name = Path(file.filename or "").name
        if not raw_name.lower().endswith(".vrm"):
            raise HTTPException(status_code=400, detail="Solo se permiten archivos .vrm.")
        safe_name = "".join(ch for ch in raw_name if ch.isalnum() or ch in {".", "-", "_"})
        if not safe_name.lower().endswith(".vrm"):
            safe_name = "avatar.vrm"
        target = (resolved_avatars_dir / safe_name).resolve()
        if target.parent != resolved_avatars_dir:
            raise HTTPException(status_code=400, detail="Ruta inválida.")
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail="El archivo VRM está vacío.")
        target.write_bytes(content)
        return {"name": safe_name, "url": f"/api/avatar/files/{safe_name}"}

    @app.websocket("/ws/assistant")
    async def ws_assistant(websocket: WebSocket) -> None:
        await websocket.accept()
        ws_lock = asyncio.Lock()
        current_turn_task: asyncio.Task[None] | None = None

        async def _ws_send(payload: dict[str, Any]) -> None:
            async with ws_lock:
                await websocket.send_json(payload)

        async def _send_state(event: AssistantStateEvent) -> None:
            await _ws_send(event.model_dump())

        lifecycle.add_listener(_send_state)
        await _ws_send(
            AssistantStateEvent(
                state=lifecycle.state,
                backend=lifecycle.active_backend_name,
                model=lifecycle.active_model,
                reason="connected",
            ).model_dump()
        )

        async def _emit_tts_sentence(sentence: str, seq: int) -> None:
            if not sentence:
                return
            try:
                audio_bytes = await tts.synthesize(sentence)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await _ws_send(
                    ErrorEvent(message=f"Aviso TTS (texto entregado): {exc}").model_dump()
                )
                return

            if audio_bytes:
                await lifecycle.set_voice_state("speaking", reason="tts_streaming")
                await _ws_send(
                    AudioChunkEvent(
                        audio_b64=base64.b64encode(audio_bytes).decode("ascii"),
                        mime_type="audio/mpeg",
                        sentence=sentence,
                        seq=seq,
                    ).model_dump()
                )

        async def _run_chat_turn(
            prompt: str,
            *,
            backend: str | None = None,
            auto_wake: bool | None = None,
            use_tts: bool = True,
        ) -> None:
            chunks: list[str] = []
            had_error = False
            sentence_buf = SentenceBuffer()
            tts_seq = 0
            last_emotion = ""

            try:
                async for brain_ev in lifecycle.chat_stream(
                    prompt, backend=backend, auto_wake=auto_wake
                ):
                    if brain_ev.type in {"token", "thought", "tool_call"} and not last_emotion:
                        last_emotion = "thinking"
                        await _ws_send(EmotionEvent(name="thinking").model_dump())

                    if brain_ev.type == "token":
                        delta = str(brain_ev.data.get("delta", ""))
                        chunks.append(delta)
                        await _ws_send(AssistantTokenEvent(delta=delta).model_dump())
                        for sentence in sentence_buf.push(delta):
                            emo = detect_emotion(sentence)
                            if emo != last_emotion:
                                last_emotion = emo
                                await _ws_send(EmotionEvent(name=emo).model_dump())
                            if use_tts:
                                await _emit_tts_sentence(sentence, tts_seq)
                                tts_seq += 1
                    elif brain_ev.type == "thought":
                        await _ws_send(
                            ThoughtEvent(
                                content=str(brain_ev.data.get("content", ""))
                            ).model_dump()
                        )
                    elif brain_ev.type == "tool_call":
                        await _ws_send(
                            ToolCallEvent(
                                name=str(brain_ev.data.get("name", "")),
                                args=dict(brain_ev.data.get("args") or {}),
                            ).model_dump()
                        )
                    elif brain_ev.type == "error":
                        had_error = True
                        await _ws_send(
                            ErrorEvent(
                                message=str(brain_ev.data.get("message", "Error desconocido"))
                            ).model_dump()
                        )
                        if lifecycle.state != "standby":
                            await _ws_send(EmotionEvent(name="sad").model_dump())

                if not had_error:
                    for sentence in sentence_buf.flush():
                        emo = detect_emotion(sentence)
                        if emo != last_emotion:
                            last_emotion = emo
                            await _ws_send(EmotionEvent(name=emo).model_dump())
                        if use_tts:
                            await _emit_tts_sentence(sentence, tts_seq)
                            tts_seq += 1
                    full_text = "".join(chunks)
                    final_emo = detect_emotion(full_text)
                    if final_emo != last_emotion:
                        await _ws_send(EmotionEvent(name=final_emo).model_dump())
                    await lifecycle.set_voice_state("active", reason="turn_finished")
                    await _ws_send(
                        DoneEvent(
                            full_text=full_text,
                            backend=lifecycle.active_backend_name,
                        ).model_dump()
                    )
            except asyncio.CancelledError:
                raise

        async def _cancel_active_turn(reason: str = "barge_in") -> bool:
            nonlocal current_turn_task
            had_task = current_turn_task is not None and not current_turn_task.done()
            if had_task and current_turn_task is not None:
                current_turn_task.cancel()
                try:
                    await current_turn_task
                except asyncio.CancelledError:
                    pass
                current_turn_task = None
                await lifecycle.interrupt_current_turn(reason=reason)
                return True
            current_turn_task = None
            return False

        async def _handle_audio_turn(ev: AudioInputEvent) -> None:
            prev_state = lifecycle.state
            if prev_state != "standby":
                await lifecycle.set_voice_state("listening", reason="transcribing")

            try:
                audio_bytes = base64.b64decode(ev.audio_b64)
            except Exception as exc:
                await _ws_send(ErrorEvent(message=f"Audio inválido: {exc}").model_dump())
                return

            text = await stt.transcribe(audio_bytes, mime_type=ev.mime_type)
            if not is_meaningful_transcript(text):
                await _ws_send(
                    TranscriptEvent(
                        text="",
                        accepted=False,
                        reason="silence_or_noise",
                    ).model_dump()
                )
                if lifecycle.state != "standby":
                    await lifecycle.set_voice_state("active", reason="empty_audio")
                return

            use_tts = voice_state["tts_enabled"] if ev.tts_enabled is None else ev.tts_enabled
            prompt = text

            if ev.mode == "wake":
                matched, remainder = extract_after_wake_word(
                    text, wake_word=voice_state["wake_word"]
                )
                if not matched:
                    await _ws_send(
                        TranscriptEvent(
                            text=text,
                            accepted=False,
                            reason="wake_word_not_detected",
                        ).model_dump()
                    )
                    if lifecycle.state != "standby":
                        await lifecycle.set_voice_state("active", reason="wake_ignored")
                    return

                prompt = remainder
                if not prompt:
                    # Solo dijo "Nia": despierta bajo demanda y responde corto sin gastar tokens LLM
                    if lifecycle.state == "standby":
                        await lifecycle.activate(
                            backend_name=ev.backend, reason="wake_word"
                        )
                    await _ws_send(
                        TranscriptEvent(
                            text=text,
                            accepted=True,
                            reason="wake_only",
                        ).model_dump()
                    )
                    reply = "Sí, dime."
                    await _ws_send(AssistantTokenEvent(delta=reply).model_dump())
                    if use_tts:
                        await _emit_tts_sentence(reply, 0)
                    await lifecycle.set_voice_state("active", reason="wake_ack")
                    await _ws_send(
                        DoneEvent(
                            full_text=reply,
                            backend=lifecycle.active_backend_name,
                        ).model_dump()
                    )
                    return

            await _ws_send(TranscriptEvent(text=prompt, accepted=True).model_dump())
            await _run_chat_turn(
                prompt,
                backend=ev.backend,
                auto_wake=True,
                use_tts=use_tts,
            )

        try:
            while True:
                raw = await websocket.receive_json()
                event_type = raw.get("type") if isinstance(raw, dict) else None

                try:
                    if event_type == "ping":
                        PingEvent.model_validate(raw)
                        await _ws_send(PongEvent().model_dump())

                    elif event_type == "activate":
                        ev = ActivateEvent.model_validate(raw)
                        await lifecycle.activate(backend_name=ev.backend, reason="ws_activate")

                    elif event_type == "deactivate":
                        ev = DeactivateEvent.model_validate(raw)
                        await _cancel_active_turn(reason="deactivate")
                        await lifecycle.deactivate(reason=ev.reason)

                    elif event_type == "switch_backend":
                        ev = SwitchBackendEvent.model_validate(raw)
                        await lifecycle.switch_backend(ev.backend)

                    elif event_type == "switch_model":
                        ev = SwitchModelEvent.model_validate(raw)
                        await lifecycle.set_model(ev.model)

                    elif event_type == "voice_config":
                        ev = VoiceConfigEvent.model_validate(raw)
                        if ev.tts_enabled is not None:
                            voice_state["tts_enabled"] = ev.tts_enabled
                        if ev.tts_voice is not None:
                            tts.set_voice(ev.tts_voice)
                        if ev.wake_word is not None and ev.wake_word.strip():
                            voice_state["wake_word"] = ev.wake_word.strip().lower()

                    elif event_type == "interrupt":
                        ev = InterruptEvent.model_validate(raw)
                        await _cancel_active_turn(reason=ev.reason)
                        await _ws_send(InterruptedEvent(reason=ev.reason).model_dump())

                    elif event_type == "user_message":
                        ev = UserMessageEvent.model_validate(raw)
                        await _cancel_active_turn(reason="new_user_message")
                        use_tts = bool(voice_state["tts_enabled"])
                        current_turn_task = asyncio.create_task(
                            _run_chat_turn(
                                ev.text,
                                backend=ev.backend,
                                auto_wake=ev.auto_wake,
                                use_tts=use_tts,
                            )
                        )

                    elif event_type == "audio_input":
                        ev = AudioInputEvent.model_validate(raw)
                        await _cancel_active_turn(reason="barge_in")
                        current_turn_task = asyncio.create_task(_handle_audio_turn(ev))

                    else:
                        await _ws_send(
                            ErrorEvent(
                                message=f"Tipo de evento no soportado: {event_type}"
                            ).model_dump()
                        )
                except (ValidationError, ValueError) as exc:
                    await _ws_send(ErrorEvent(message=str(exc)).model_dump())
                except Exception as exc:
                    await _ws_send(ErrorEvent(message=f"Error interno: {exc}").model_dump())

        except WebSocketDisconnect:
            pass
        finally:
            await _cancel_active_turn(reason="ws_disconnect")
            lifecycle.remove_listener(_send_state)

    return app


app = create_app()
