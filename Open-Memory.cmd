@echo off
setlocal
cd /d "%~dp0" || exit /b 1
python -B em.py open
if errorlevel 1 pause
