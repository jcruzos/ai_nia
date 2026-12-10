"""Servidor MCP stdio `pc_world_mcp` para control seguro y sensores de Windows."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

# Permite ejecutar el archivo directo como script desde cualquier cwd
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer

from mcp_servers import pc_actions
from mcp_servers.audit import AuditLogger

mcp = MCPServer("pc_world_mcp")
audit = AuditLogger()


def _audited(tool_name: str, args: dict[str, Any], fn: Any) -> dict[str, Any]:
    try:
        result = fn()
        audit.log(tool_name, args, status="ok", summary=str(result))
        return result
    except Exception as exc:
        audit.log(tool_name, args, status="error", summary=str(exc))
        raise


@mcp.tool()
def list_allowed_apps() -> dict[str, Any]:
    """Lista las aplicaciones permitidas que Nia puede abrir en Windows."""
    return _audited("list_allowed_apps", {}, pc_actions.list_allowed_apps)


@mcp.tool()
def open_app(app_name: str) -> dict[str, Any]:
    """Abre una aplicación permitida de Windows (ej. notepad, calc, code, chrome, spotify)."""
    return _audited("open_app", {"app_name": app_name}, lambda: pc_actions.open_app(app_name))


@mcp.tool()
def control_media(action: str) -> dict[str, Any]:
    """Controla audio/multimedia: volume_up, volume_down, mute, play_pause, next_track, prev_track."""
    return _audited("control_media", {"action": action}, lambda: pc_actions.control_media(action))


@mcp.tool()
def get_clipboard() -> dict[str, Any]:
    """Lee el texto actual del portapapeles de Windows."""
    return _audited("get_clipboard", {}, pc_actions.get_clipboard)


@mcp.tool()
def set_clipboard(text: str) -> dict[str, Any]:
    """Copia texto al portapapeles de Windows."""
    return _audited(
        "set_clipboard",
        {"length": len(text or "")},
        lambda: pc_actions.set_clipboard(text),
    )


@mcp.tool()
def list_open_windows(limit: int = 30) -> dict[str, Any]:
    """Lista las ventanas visibles abiertas actualmente en Windows."""
    return _audited(
        "list_open_windows",
        {"limit": limit},
        lambda: pc_actions.list_open_windows(limit=limit),
    )


@mcp.tool()
def get_active_window() -> dict[str, Any]:
    """Devuelve el título y proceso de la ventana en primer plano."""
    return _audited("get_active_window", {}, pc_actions.get_active_window)


@mcp.tool()
def send_notification(title: str, message: str) -> dict[str, Any]:
    """Envía una notificación visual en Windows."""
    return _audited(
        "send_notification",
        {"title": title, "message": message},
        lambda: pc_actions.send_notification(title, message),
    )


@mcp.tool()
def get_system_status() -> dict[str, Any]:
    """Consulta uso de CPU, RAM, disco C:, batería y ventana activa."""
    return _audited("get_system_status", {}, pc_actions.get_system_status)


@mcp.tool()
def capture_screen() -> dict[str, Any]:
    """Toma una captura de pantalla bajo demanda y devuelve la ruta PNG."""
    return _audited("capture_screen", {}, pc_actions.capture_screen)


@mcp.tool()
def get_audit_log(limit: int = 20) -> dict[str, Any]:
    """Consulta las últimas acciones registradas en la auditoría local de pc_world_mcp."""
    return {"entries": audit.read_recent(limit=limit)}


if __name__ == "__main__":
    mcp.run()
