param([switch]$Reiniciar)
$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$python = (Resolve-Path (Join-Path $project '.venv/Scripts/python.exe')).Path
$runtime = Join-Path $project '.runtime'
$processFile = Join-Path $runtime 'server.pid'
$url = 'http://127.0.0.1:8077'
if (!(Test-Path -LiteralPath (Join-Path $project 'dist/index.html'))) { throw 'Primero ejecuta npm run build.' }
New-Item -ItemType Directory -Force -Path $runtime | Out-Null
Push-Location $project
try {
    docker compose up -d --wait db
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo iniciar PostgreSQL.' }
    if (Test-Path -LiteralPath $processFile) {
        $serverId = [int](Get-Content -LiteralPath $processFile)
        $running = Get-CimInstance Win32_Process -Filter "ProcessId = $serverId"
        if ($running -and $running.ExecutablePath -eq $python -and
            $running.CommandLine -match 'uvicorn\s+backend\.main:app' -and $running.CommandLine -match '--port\s+8077\b') {
            if (!$Reiniciar) { Write-Output "ORVIA ya está en $url"; return }
            taskkill.exe /PID $serverId /T /F | Out-Null
            if ($LASTEXITCODE -ne 0) { throw 'No se pudo reiniciar la instancia local de ORVIA.' }
        }
    }
    if (Get-NetTCPConnection -LocalPort 8077 -State Listen -ErrorAction SilentlyContinue) {
        throw 'El puerto 8077 está ocupado por otro proceso.'
    }
    $service = Start-Process -FilePath $python -WorkingDirectory $project -WindowStyle Hidden -PassThru `
        -ArgumentList @('-m','uvicorn','backend.main:app','--host','127.0.0.1','--port','8077','--env-file','.env') `
        -RedirectStandardOutput (Join-Path $runtime 'server.log') -RedirectStandardError (Join-Path $runtime 'server-error.log')
    Set-Content -LiteralPath $processFile -Value $service.Id
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        if ($service.HasExited) { throw 'ORVIA terminó durante el arranque. Revisa .runtime/server-error.log.' }
        try { $health = Invoke-RestMethod -Uri "$url/api/health" -TimeoutSec 2 } catch { $health = $null }
        if ($health.status -eq 'ok') { Write-Output "ORVIA disponible en $url"; return }
        Start-Sleep -Milliseconds 500
    }
    throw 'ORVIA tardó demasiado en iniciar. Revisa .runtime/server-error.log.'
} finally { Pop-Location }
