$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$PidFile = Join-Path $Root ".nia.pid"
$PythonExe = Join-Path $Root ".venv\Scripts\python.exe"

if (Test-Path $PidFile) {
    $ExistingPid = Get-Content $PidFile -ErrorAction SilentlyContinue
    if ($ExistingPid -and (Get-Process -Id $ExistingPid -ErrorAction SilentlyContinue)) {
        Write-Host "AI NIA ya esta corriendo (PID $ExistingPid) en http://127.0.0.1:8765"
        exit 0
    }
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
}

if (-not (Test-Path $PythonExe)) {
    Write-Error "No se encontro el entorno virtual en $PythonExe"
    exit 1
}

$LogDir = Join-Path $Root "logs"
if (-not (Test-Path $LogDir)) {
    New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
}
$StdoutLog = Join-Path $LogDir "nia.log"
$StderrLog = Join-Path $LogDir "nia.err.log"

$Proc = Start-Process -FilePath $PythonExe -ArgumentList "main.py" -WorkingDirectory $Root -PassThru -WindowStyle Minimized -RedirectStandardOutput $StdoutLog -RedirectStandardError $StderrLog
Set-Content -Path $PidFile -Value $Proc.Id
Write-Host "AI NIA iniciado en modo Standby (0 consumo) con PID $($Proc.Id)."
Write-Host "Abre http://127.0.0.1:8765 para usar el boton 'Llamar a Nia' o Activar/Desactivar."
