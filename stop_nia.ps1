$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$PidFile = Join-Path $Root ".nia.pid"

if (-not (Test-Path $PidFile)) {
    Write-Host "No hay archivo .nia.pid activo. AI NIA parece apagado."
    exit 0
}

$TargetPid = Get-Content $PidFile -ErrorAction SilentlyContinue
if ($TargetPid) {
    $Proc = Get-Process -Id $TargetPid -ErrorAction SilentlyContinue
    if ($Proc) {
        Stop-Process -Id $TargetPid -Force
        Write-Host "AI NIA detenido completamente (PID $TargetPid)."
    } else {
        Write-Host "El proceso $TargetPid ya no estaba activo."
    }
}

Remove-Item $PidFile -Force -ErrorAction SilentlyContinue

$PortConns = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue
foreach ($Conn in $PortConns) {
    if ($Conn.OwningProcess -and $Conn.OwningProcess -ne $PID) {
        Stop-Process -Id $Conn.OwningProcess -Force -ErrorAction SilentlyContinue
        Write-Host "Proceso escuchando en puerto 8765 detenido (PID $($Conn.OwningProcess))."
    }
}
