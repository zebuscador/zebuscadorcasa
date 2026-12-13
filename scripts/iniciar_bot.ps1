$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    Write-Error "Ambiente virtual .venv não encontrado em $PythonExe"
    exit 1
}

Write-Host "Iniciando assistente privado @zebuscadorcasabot..." -ForegroundColor Cyan
& $PythonExe -m src.cli bot
