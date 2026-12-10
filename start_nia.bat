@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_nia.ps1"
if errorlevel 1 (
    echo.
    echo Error al iniciar AI NIA. Revisa logs\nia.err.log si existe.
    pause
    exit /b %errorlevel%
)
