@echo off
chcp 65001 >nul
title Ze Buscador Casa - Bot Telegram
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
    echo [ERRO] Ambiente virtual .venv nao encontrado em %CD%
    pause
    exit /b 1
)
echo Iniciando assistente privado @zebuscadorcasabot...
".venv\Scripts\python.exe" -m src.cli bot
echo.
echo Bot encerrado (codigo %ERRORLEVEL%).
pause
