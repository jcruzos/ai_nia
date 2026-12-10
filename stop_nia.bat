@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop_nia.ps1"
if errorlevel 1 (
    echo.
    echo Error al detener AI NIA.
    pause
    exit /b %errorlevel%
)
