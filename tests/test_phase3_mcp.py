from __future__ import annotations

from pathlib import Path

import pytest

from mcp_servers import pc_actions, pc_world_mcp
from mcp_servers.audit import AuditLogger


def test_audit_logger_writes_and_reads(tmp_path: Path) -> None:
    logger = AuditLogger(log_path=tmp_path / "audit.jsonl")
    logger.log("get_system_status", {}, status="ok", summary="cpu 5%")
    logger.log("open_app", {"app_name": "evil"}, status="error", summary="denied")

    recent = logger.read_recent(limit=10)
    assert len(recent) == 2
    assert recent[0]["tool"] == "get_system_status"
    assert recent[1]["status"] == "error"


def test_open_app_rejects_non_allowlisted_commands() -> None:
    allowed = pc_actions.list_allowed_apps()["allowed_apps"]
    assert "notepad" in allowed

    for forbidden in ("cmd", "powershell", "format", "evil.exe"):
        with pytest.raises(ValueError):
            pc_actions.open_app(forbidden)


def test_system_status_and_windows_sensors() -> None:
    status = pc_actions.get_system_status()
    assert "cpu_percent" in status
    assert "ram" in status
    assert "disk_c" in status
    assert "active_window" in status

    wins = pc_actions.list_open_windows(limit=10)
    assert isinstance(wins["windows"], list)


def test_capture_screen_saves_png(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from PIL import Image

    monkeypatch.setattr(
        pc_actions.ImageGrab,
        "grab",
        lambda: Image.new("RGB", (64, 48), color="indigo"),
    )
    res = pc_actions.capture_screen(save_dir=tmp_path)
    out = Path(res["path"])
    assert out.is_file()
    assert out.suffix == ".png"
    assert out.stat().st_size > 0
    assert res["width"] == 64
    assert res["height"] == 48


def test_pc_world_mcp_server_exposes_tools() -> None:
    assert pc_world_mcp.mcp is not None
    assert callable(pc_world_mcp.get_system_status)
    assert callable(pc_world_mcp.open_app)
    assert callable(pc_world_mcp.capture_screen)
