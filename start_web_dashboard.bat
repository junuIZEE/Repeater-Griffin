@echo off
rem Open the web dashboard (ranks the recorded CSV; no live measurement needed).
cd /d "%~dp0"
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" scripts\web_dashboard.py
if errorlevel 1 pause
