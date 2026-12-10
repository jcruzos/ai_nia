"""Cliente CLI ligero para probar Nia por WebSocket con encendido/apagado bajo demanda."""

from __future__ import annotations

import asyncio
import json
import sys

import websockets

from core.config import load_settings


async def _receiver(ws: websockets.ClientConnection) -> None:
    try:
        async for raw in ws:
            msg = json.loads(raw)
            mtype = msg.get("type")
            if mtype == "assistant_state":
                model_str = f" | modelo: {msg.get('model')}" if msg.get("model") else ""
                print(
                    f"\n[estado: {msg.get('state')} | backend: {msg.get('backend')}{model_str}]",
                    flush=True,
                )
            elif mtype == "thought":
                print(f"\n[pensamiento] {msg.get('content')}", flush=True)
            elif mtype == "tool_call":
                print(
                    f"\n[herramienta] {msg.get('name')} {json.dumps(msg.get('args', {}), ensure_ascii=False)}",
                    flush=True,
                )
            elif mtype == "assistant_token":
                sys.stdout.write(msg.get("delta", ""))
                sys.stdout.flush()
            elif mtype == "done":
                print("\n", flush=True)
            elif mtype == "error":
                print(f"\n[error] {msg.get('message')}", flush=True)
    except websockets.ConnectionClosed:
        print("\n[desconectado del servidor]", flush=True)


async def run_cli() -> None:
    settings = load_settings()
    ws_url = f"ws://{settings.host}:{settings.port}/ws/assistant"
    print(f"Conectando a {ws_url}...")
    print("Comandos: /wake, /sleep, /backend antigravity|ollama, /model [id], /quit")

    ws_proxy = None if settings.host in {"127.0.0.1", "localhost", "::1"} else True
    async with websockets.connect(ws_url, proxy=ws_proxy) as ws:
        recv_task = asyncio.create_task(_receiver(ws))
        try:
            while True:
                line = await asyncio.to_thread(input, "Tú> ")
                text = line.strip()
                if not text:
                    continue
                if text in {"/quit", "/exit"}:
                    break
                if text == "/wake":
                    await ws.send(json.dumps({"type": "activate"}))
                    continue
                if text == "/sleep":
                    await ws.send(json.dumps({"type": "deactivate", "reason": "cli_manual"}))
                    continue
                if text.startswith("/backend "):
                    target = text.split(" ", 1)[1].strip()
                    await ws.send(json.dumps({"type": "switch_backend", "backend": target}))
                    continue
                if text == "/model" or text.startswith("/model "):
                    target_model = text[6:].strip()
                    await ws.send(json.dumps({"type": "switch_model", "model": target_model}))
                    continue

                await ws.send(json.dumps({"type": "user_message", "text": text}))
        finally:
            recv_task.cancel()


if __name__ == "__main__":
    asyncio.run(run_cli())
