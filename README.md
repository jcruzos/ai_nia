# AI NIA — Asistente Personal Local

Orquestador local en **FastAPI + WebSockets** con **0 consumo en Standby**, conectado a tu cuenta de **Antigravity CLI (`agy`)** (sin API keys) o a **Ollama** local, con pipeline de voz gratuito, avatar **3D VRM** estilo Open Amica y control seguro del PC mediante **MCP (`pc_world_mcp`)**.

## Funcionalidades implementadas

* **Fase 1 — Orquestador y Cerebro (`core/`, `agent/`, `api/`):**
  * Arranque en modo **Standby (0 consumo)**, botones **Llamar a Nia** (`Ctrl+Shift+N`) y **Activar / Desactivar**, más auto-apagado configurable por inactividad (`NIA_IDLE_SLEEP_MINUTES`).
  * Streaming en tiempo real por WebSocket (`/ws/assistant`) con `agy.exe` (sin API keys), selector de modelos/orquestadores y router hacia **Ollama** local.
* **Fase 2 — Pipeline de Voz gratuito (`voice/`):**
  * **STT local:** `faster-whisper` (`small`, `int8`) con carga perezosa (0 RAM en reposo) y opción configurable a Groq Whisper.
  * **TTS en streaming:** `edge-tts` por frases (`es-PE-CamilaNeural` por defecto).
  * **Push-to-Talk (`🎙️ Hablar`)**, **Manos libres (`"Nia"`)** con VAD local en navegador e interrupción instantánea (**barge-in**).
* **Fase 3 — Control seguro del PC vía MCP (`mcp_servers/`):**
  * Servidor `pc_world_mcp` (`stdio`) registrado en `agy` con auditoría local en `logs/pc_world_audit.jsonl`.
  * Herramientas: lista permitida de apps (`open_app`), multimedia/volumen (`control_media`), portapapeles, ventanas abiertas, notificaciones, estado del sistema (CPU/RAM/disco/batería) y captura de pantalla bajo demanda.
* **Fase 5 — Avatar 3D VRM (`api/static/avatar.js`):**
  * Visor **Three.js + `@pixiv/three-vrm`** con carga/arrastre de archivos `.vrm`, *lip-sync* en tiempo real sobre el audio TTS, parpadeo automático, animación *idle* y detector emocional (`core/emotion.py`).

## Instalación y uso rápido (Windows)

1. Crear entorno virtual e instalar dependencias:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\pip.exe install -r requirements.txt
   ```
2. Copiar `.env.example` a `.env` y ajustar preferencias si deseas (opcional).
3. Iniciar y detener:
   * Doble clic en `start_nia.bat` / `stop_nia.bat`, o:
   ```powershell
   .\.venv\Scripts\python.exe main.py
   ```
4. Abrir en el navegador: `http://127.0.0.1:8765`.
5. *(Opcional)* Registrar `pc_world_mcp` en `agy`:
   ```powershell
   agy mcp add pc_world_mcp C:\Proyectos\ai_nia\.venv\Scripts\python.exe C:\Proyectos\ai_nia\mcp_servers\pc_world_mcp.py
   ```

## Pruebas

```powershell
.\.venv\Scripts\pytest.exe -v
```
