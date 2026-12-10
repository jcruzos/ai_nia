"""Punto de entrada principal del orquestador local AI NIA."""

from __future__ import annotations

import uvicorn

from api.app import app
from core.config import load_settings

if __name__ == "__main__":
    settings = load_settings()
    uvicorn.run("api.app:app", host=settings.host, port=settings.port, reload=False)
