"""Acciones seguras de Windows y sensores de contexto para pc_world_mcp."""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

import psutil
from PIL import ImageGrab
import win32clipboard
import win32con
import win32gui
import win32process

BASE_DIR = Path(__file__).resolve().parent.parent
ALLOWED_APPS_FILE = BASE_DIR / "allowed_apps.json"

DEFAULT_ALLOWED_APPS: dict[str, list[str]] = {
    "notepad": ["notepad.exe"],
    "calc": ["calc.exe"],
    "explorer": ["explorer.exe"],
    "code": ["code"],
    "chrome": ["chrome.exe"],
    "msedge": ["msedge.exe"],
    "wt": ["wt.exe"],
    "spotify": ["spotify.exe"],
    "discord": ["discord.exe"],
}

_MEDIA_VK_CODES: dict[str, int] = {
    "volume_up": 0xAF,
    "volume_down": 0xAE,
    "mute": 0xAD,
    "play_pause": 0xB3,
    "next_track": 0xB0,
    "prev_track": 0xB1,
}


def load_allowed_apps() -> dict[str, list[str]]:
    """Combina la lista segura por defecto con `allowed_apps.json` si existe."""
    apps = dict(DEFAULT_ALLOWED_APPS)
    if ALLOWED_APPS_FILE.is_file():
        try:
            extra = json.loads(ALLOWED_APPS_FILE.read_text(encoding="utf-8"))
            if isinstance(extra, dict):
                for key, cmd in extra.items():
                    if isinstance(key, str) and isinstance(cmd, list) and cmd:
                        apps[key.strip().lower()] = [str(x) for x in cmd]
        except Exception:
            pass
    return apps


def list_allowed_apps() -> dict[str, Any]:
    apps = load_allowed_apps()
    return {"allowed_apps": sorted(apps.keys())}


def open_app(app_name: str) -> dict[str, Any]:
    """Abre únicamente aplicaciones registradas en la lista permitida (sin shell)."""
    key = (app_name or "").strip().lower()
    apps = load_allowed_apps()
    if key not in apps:
        allowed = ", ".join(sorted(apps.keys()))
        raise ValueError(
            f"Aplicación '{app_name}' no está en la lista permitida. Permitidas: {allowed}"
        )

    cmd = apps[key]
    proc = subprocess.Popen(cmd, shell=False)
    return {"opened": key, "pid": proc.pid}


def control_media(action: str) -> dict[str, Any]:
    """Controla volumen o reproducción multimedia en Windows mediante teclas virtuales."""
    key = (action or "").strip().lower()
    if key not in _MEDIA_VK_CODES:
        valid = ", ".join(sorted(_MEDIA_VK_CODES.keys()))
        raise ValueError(f"Acción multimedia inválida '{action}'. Válidas: {valid}")

    vk = _MEDIA_VK_CODES[key]
    user32 = ctypes.windll.user32
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, 2, 0)  # KEYEVENTF_KEYUP
    return {"action": key, "ok": True}


def get_clipboard() -> dict[str, Any]:
    """Lee texto actual del portapapeles de Windows."""
    win32clipboard.OpenClipboard()
    try:
        if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
            text = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
        else:
            text = ""
    finally:
        win32clipboard.CloseClipboard()
    return {"text": str(text)}


def set_clipboard(text: str) -> dict[str, Any]:
    """Escribe texto en el portapapeles de Windows."""
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardText(text, win32con.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()
    return {"ok": True, "length": len(text)}


def _window_info(hwnd: int) -> dict[str, Any]:
    title = win32gui.GetWindowText(hwnd) or ""
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    proc_name = ""
    try:
        proc_name = psutil.Process(pid).name()
    except Exception:
        pass
    return {"hwnd": hwnd, "title": title, "pid": pid, "process": proc_name}


def get_active_window() -> dict[str, Any]:
    """Obtiene el título y proceso de la ventana activa en primer plano."""
    hwnd = win32gui.GetForegroundWindow()
    if not hwnd:
        return {"title": "", "process": "", "pid": 0}
    return _window_info(hwnd)


def list_open_windows(limit: int = 30) -> dict[str, Any]:
    """Lista ventanas visibles con título en Windows."""
    windows: list[dict[str, Any]] = []

    def _enum_cb(hwnd: int, _extra: Any) -> bool:
        if win32gui.IsWindowVisible(hwnd):
            title = win32gui.GetWindowText(hwnd)
            if title and title.strip():
                windows.append(_window_info(hwnd))
        return len(windows) < max(1, limit)

    win32gui.EnumWindows(_enum_cb, None)
    return {"count": len(windows), "windows": windows[:limit]}


def send_notification(title: str, message: str) -> dict[str, Any]:
    """Muestra una notificación en la bandeja de Windows sin bloquear."""
    ps_script = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$n = New-Object System.Windows.Forms.NotifyIcon; "
        "$n.Icon = [System.Drawing.SystemIcons]::Information; "
        "$n.BalloonTipTitle = $env:NIA_NOTIF_TITLE; "
        "$n.BalloonTipText = $env:NIA_NOTIF_BODY; "
        "$n.Visible = $true; "
        "$n.ShowBalloonTip(4000); "
        "Start-Sleep -Milliseconds 1200; "
        "$n.Dispose()"
    )
    env = os.environ.copy()
    env["NIA_NOTIF_TITLE"] = (title or "AI NIA")[:100]
    env["NIA_NOTIF_BODY"] = (message or "")[:250]
    subprocess.Popen(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
        env=env,
        shell=False,
    )
    return {"sent": True, "title": env["NIA_NOTIF_TITLE"]}


def get_system_status() -> dict[str, Any]:
    """Devuelve CPU, RAM, disco C:, batería (si existe) y ventana activa."""
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage("C:\\")
    battery = psutil.sensors_battery()
    return {
        "cpu_percent": psutil.cpu_percent(interval=0.1),
        "ram": {
            "total_gb": round(vm.total / (1024**3), 2),
            "used_gb": round(vm.used / (1024**3), 2),
            "percent": vm.percent,
        },
        "disk_c": {
            "total_gb": round(disk.total / (1024**3), 2),
            "free_gb": round(disk.free / (1024**3), 2),
            "percent": disk.percent,
        },
        "battery": (
            {
                "percent": battery.percent,
                "plugged": battery.power_plugged,
            }
            if battery is not None
            else None
        ),
        "active_window": get_active_window(),
    }


def capture_screen(save_dir: Path | None = None) -> dict[str, Any]:
    """Captura la pantalla actual bajo demanda y la guarda en PNG."""
    target_dir = (save_dir or (BASE_DIR / "logs" / "screenshots")).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    out_path = target_dir / f"screen_{stamp}.png"
    try:
        img = ImageGrab.grab()
    except OSError as exc:
        raise RuntimeError(
            f"No se pudo capturar la pantalla (sesión bloqueada o sin escritorio activo): {exc}"
        ) from exc
    img.save(out_path, format="PNG")
    return {"path": str(out_path), "width": img.width, "height": img.height}
