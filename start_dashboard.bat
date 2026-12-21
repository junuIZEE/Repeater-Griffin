@echo off
rem Client laptop: open the Repeater Griffin dashboard (double-click this file).
cd /d "%~dp0"
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" src\main.py
if errorlevel 1 pause
