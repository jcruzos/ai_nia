"""Registro de auditoría JSONL local para cada acción ejecutada por pc_world_mcp."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class AuditLogger:
    """Guarda un historial inmutable (JSONL) de herramientas ejecutadas o denegadas."""

    def __init__(self, log_path: Path | None = None) -> None:
        base_dir = Path(__file__).resolve().parent.parent
        self.log_path = log_path or (base_dir / "logs" / "pc_world_audit.jsonl")

    def log(
        self,
        tool: str,
        args: dict[str, Any] | None = None,
        *,
        status: str = "ok",
        summary: str = "",
    ) -> dict[str, Any]:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "tool": tool,
            "args": args or {},
            "status": status,
            "summary": summary[:300],
        }
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def read_recent(self, limit: int = 20) -> list[dict[str, Any]]:
        if not self.log_path.is_file() or limit <= 0:
            return []
        lines = self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        out: list[dict[str, Any]] = []
        for raw in lines[-limit:]:
            try:
                out.append(json.loads(raw))
            except json.JSONDecodeError:
                continue
        return out
