@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Run setup.bat first.& exit /b 1)
if "%~1"=="" (echo Usage: run_backtest.bat import data\history.json ^| run& exit /b 2)
.venv\Scripts\python.exe -m metalpilot.backtest_cli %*
