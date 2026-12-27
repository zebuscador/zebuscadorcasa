@echo off
chcp 65001 >nul
title Ze Buscador Casa - Painel Web Local
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
    echo [ERRO] Ambiente virtual .venv nao encontrado em %CD%
    pause
    exit /b 1
)
echo Iniciando Painel Web Local em http://127.0.0.1:8765 ...
".venv\Scripts\python.exe" -m src.cli painel
echo.
echo Painel encerrado (codigo %ERRORLEVEL%).
pause
