param(
    [switch]$Remover,
    [string[]]$Horarios = @("09:00", "18:00")
)

$ErrorActionPreference = "Stop"
$TaskName = "ZeBuscadorCasa_CicloDiario"

if ($Remover) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Tarefa '$TaskName' removida do Agendador de Tarefas." -ForegroundColor Yellow
    } else {
        Write-Host "Tarefa '$TaskName' não estava registrada." -ForegroundColor Gray
    }
    exit 0
}

$RepoRoot = Split-Path -Parent $PSScriptRoot
$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    Write-Error "Ambiente virtual .venv não encontrado em $PythonExe"
    exit 1
}

$Action = New-ScheduledTaskAction `
    -Execute $PythonExe `
    -Argument "-m src.cli run-cycle --notify-drops --push" `
    -WorkingDirectory $RepoRoot

$Triggers = @()
foreach ($Hora in $Horarios) {
    $Triggers += New-ScheduledTaskTrigger -Daily -At $Hora
}

$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Triggers `
    -Settings $Settings `
    -Description "Atualiza preços monitorados, histórico diário, site comparador e envia alertas privados de queda no Zé Buscador Casa." `
    -Force | Out-Null

Write-Host "Tarefa '$TaskName' registrada com sucesso para os horários: $($Horarios -join ', ')." -ForegroundColor Green
Write-Host "Para remover depois: .\scripts\instalar_agendamento.ps1 -Remover" -ForegroundColor Gray
