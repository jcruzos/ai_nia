"""Backend principal conectado a la CLI oficial de Antigravity (`agy.exe`) sin API keys."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from agent.base import BrainBackend, BrainEvent


def resolve_agy_binary(explicit: str = "") -> str:
    """Localiza `agy.exe` en ruta explícita, PATH o instalación local estándar."""
    candidates: list[Path] = []
    if explicit.strip():
        candidates.append(Path(explicit.strip()))

    which_path = shutil.which("agy")
    if which_path:
        candidates.append(Path(which_path))

    candidates.append(Path.home() / "AppData" / "Local" / "agy" / "bin" / "agy.exe")

    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)

    raise FileNotFoundError(
        "No se encontró el binario 'agy'. Instálalo o define NIA_AGY_BIN en .env."
    )


def parse_agy_models_output(raw: str) -> list[dict[str, str]]:
    """Convierte la salida de `agy models` en opciones `{id, label}`."""
    models: list[dict[str, str]] = [{"id": "", "label": "Por defecto (agy)"}]
    seen: set[str] = {""}
    for raw_line in raw.splitlines():
        line = raw_line.strip()
        if not line or line.lower().startswith("fetching "):
            continue
        if "\t" in line:
            model_id, label = line.split("\t", 1)
        else:
            parts = line.split(None, 1)
            model_id = parts[0]
            label = parts[1] if len(parts) > 1 else parts[0]
        model_id = model_id.strip()
        label = label.strip() or model_id
        if model_id and model_id not in seen:
            seen.add(model_id)
            models.append({"id": model_id, "label": label})
    return models


def parse_agy_stream_line(
    raw_line: str,
) -> tuple[str | None, list[BrainEvent], bool]:
    """Convierte una línea NDJSON de `agy --output-format stream-json` en eventos BrainEvent.

    Devuelve `(conversation_id, events, emitted_text_delta)`.
    """
    line = raw_line.strip()
    if not line:
        return None, [], False

    try:
        payload = json.loads(line)
    except json.JSONDecodeError:
        return None, [], False

    if not isinstance(payload, dict):
        return None, [], False

    events: list[BrainEvent] = []
    emitted_text = False
    conv_id: str | None = payload.get("conversation_id")
    event_kind = payload.get("event")

    if event_kind == "init":
        return conv_id, events, False

    if event_kind == "step_update":
        su = payload.get("step_update") or {}
        if isinstance(su, dict):
            conv_id = su.get("conversation_id") or conv_id

            thought_chunk = (
                su.get("thinking_delta")
                or su.get("thought_delta")
                or su.get("thought")
            )
            if thought_chunk:
                events.append(
                    BrainEvent(type="thought", data={"content": str(thought_chunk)})
                )

            tool_name = su.get("tool_name")
            tool_call_obj = su.get("tool_call")
            if isinstance(tool_call_obj, dict):
                tool_name = tool_call_obj.get("name") or tool_name
                tool_args = tool_call_obj.get("args") or su.get("tool_args") or {}
                if tool_name:
                    events.append(
                        BrainEvent(
                            type="tool_call",
                            data={"name": str(tool_name), "args": dict(tool_args)},
                        )
                    )
            elif tool_name:
                tool_args = su.get("tool_args") or su.get("args") or {}
                events.append(
                    BrainEvent(
                        type="tool_call",
                        data={"name": str(tool_name), "args": dict(tool_args)},
                    )
                )

            text_delta = su.get("text_delta")
            if text_delta:
                emitted_text = True
                events.append(
                    BrainEvent(type="token", data={"delta": str(text_delta)})
                )

        return conv_id, events, emitted_text

    if event_kind == "result":
        res = payload.get("result") or {}
        if isinstance(res, dict):
            conv_id = res.get("conversation_id") or conv_id
            status = res.get("status")
            if status not in (None, "SUCCESS"):
                err_msg = res.get("error") or res.get("message") or f"Estado {status}"
                events.append(
                    BrainEvent(
                        type="error",
                        data={"message": f"Antigravity CLI ({status}): {err_msg}"},
                    )
                )
            else:
                response_text = res.get("response")
                if response_text:
                    events.append(
                        BrainEvent(type="token", data={"delta": str(response_text)})
                    )
        return conv_id, events, False

    return conv_id, events, False


class AntigravityBackend(BrainBackend):
    """Gestiona turnos en streaming con `agy.exe -p ... --output-format stream-json`."""

    name = "antigravity"

    def __init__(
        self,
        system_instructions: str = "",
        workspace_dir: str | None = None,
        agy_bin: str = "",
        model: str = "",
        effort: str = "",
    ) -> None:
        self.system_instructions = system_instructions.strip()
        self.workspace_dir = workspace_dir or str(Path(__file__).resolve().parent.parent)
        self.agy_bin = agy_bin.strip()
        self.model = model.strip()
        self.effort = effort.strip()
        self._resolved_bin: str | None = None
        self._active = False
        self._conversation_id: str | None = None
        self._current_proc: asyncio.subprocess.Process | None = None
        self._lock = asyncio.Lock()
        self._models_cache: list[dict[str, str]] | None = None

    @property
    def is_active(self) -> bool:
        return self._active

    @property
    def current_model(self) -> str:
        return self.model

    def set_model(self, model: str) -> None:
        self.model = model.strip()

    async def list_models(self) -> list[dict[str, str]]:
        if self._models_cache is not None:
            return list(self._models_cache)
        fallback = [{"id": "", "label": "Por defecto (agy)"}]
        if self.model:
            fallback.append({"id": self.model, "label": self.model})
        try:
            binary = self._resolved_bin or resolve_agy_binary(self.agy_bin)
            proc = await asyncio.create_subprocess_exec(
                binary,
                "models",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout_data, _ = await asyncio.wait_for(proc.communicate(), timeout=15.0)
            if proc.returncode == 0:
                parsed = parse_agy_models_output(
                    stdout_data.decode("utf-8", errors="replace")
                )
                if len(parsed) > 1:
                    self._models_cache = parsed
                    return list(parsed)
        except Exception:
            pass
        return fallback

    async def start(self) -> None:
        async with self._lock:
            self._resolved_bin = resolve_agy_binary(self.agy_bin)
            self._active = True

    async def stop(self) -> None:
        async with self._lock:
            proc = self._current_proc
            self._current_proc = None
            if proc is not None and proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=3.0)
                except asyncio.TimeoutError:
                    proc.kill()
                    await proc.wait()
            self._conversation_id = None
            self._active = False

    async def cancel_current(self) -> None:
        """Termina el subproceso `agy` en curso sin perder la conversación activa."""
        proc = self._current_proc
        self._current_proc = None
        if proc is not None and proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()

    def _build_command(self, prompt: str) -> list[str]:
        binary = self._resolved_bin or resolve_agy_binary(self.agy_bin)
        if self._conversation_id is None and self.system_instructions:
            prompt_to_send = (
                f"[Instrucciones de sistema]\n{self.system_instructions}\n\n"
                f"[Mensaje del usuario]\n{prompt}"
            )
        else:
            prompt_to_send = prompt

        cmd = [binary, "-p", prompt_to_send, "--output-format", "stream-json"]
        if self._conversation_id:
            cmd.extend(["--conversation", self._conversation_id])
        if self.model:
            cmd.extend(["--model", self.model])
        if self.effort:
            cmd.extend(["--effort", self.effort])
        return cmd

    async def stream_chat(self, prompt: str) -> AsyncIterator[BrainEvent]:
        if not self._active:
            await self.start()

        cmd = self._build_command(prompt)
        emitted_text = False
        emitted_error = False

        env = os.environ.copy()
        env.setdefault("PYTHONIOENCODING", "utf-8")

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=self.workspace_dir,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
                limit=1024 * 1024,
            )
            self._current_proc = proc
            assert proc.stdout is not None

            while True:
                raw_bytes = await proc.stdout.readline()
                if not raw_bytes:
                    break
                line = raw_bytes.decode("utf-8", errors="replace")
                conv_id, events, saw_delta = parse_agy_stream_line(line)
                if conv_id:
                    self._conversation_id = conv_id

                for ev in events:
                    # Evita duplicar la respuesta final si ya llegó vía text_delta
                    if (
                        ev.type == "token"
                        and not saw_delta
                        and emitted_text
                    ):
                        continue
                    if ev.type == "token" and saw_delta:
                        emitted_text = True
                    if ev.type == "error":
                        emitted_error = True
                    yield ev

            returncode = await proc.wait()
            if returncode != 0 and not emitted_error:
                stderr_data = b""
                if proc.stderr is not None:
                    stderr_data = await proc.stderr.read()
                err_text = stderr_data.decode("utf-8", errors="replace").strip()
                yield BrainEvent(
                    type="error",
                    data={
                        "message": (
                            f"Antigravity CLI terminó con código {returncode}"
                            + (f": {err_text[:400]}" if err_text else ".")
                        )
                    },
                )
        except asyncio.CancelledError:
            if self._current_proc and self._current_proc.returncode is None:
                self._current_proc.terminate()
            raise
        except Exception as exc:
            yield BrainEvent(
                type="error",
                data={"message": f"Error ejecutando Antigravity CLI (agy): {exc}"},
            )
        finally:
            self._current_proc = None
