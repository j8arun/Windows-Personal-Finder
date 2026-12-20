@echo off
REM Test run without building an exe. First time only: pip install -r requirements.txt
cd /d "%~dp0"
where python >nul 2>nul || (echo Python was not found. Install Python 3.10 or newer first. & pause & exit /b 1)
python -m filefinder --no-supervisor
if errorlevel 1 pause
