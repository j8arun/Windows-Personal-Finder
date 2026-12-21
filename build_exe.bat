@echo off
REM Builds dist\FileFinder\FileFinder.exe (a folder, not one file: starts faster and upsets antivirus less)
cd /d "%~dp0"
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean --noconsole --name FileFinder launcher.py --collect-submodules filefinder --collect-submodules watchdog
if errorlevel 1 (echo Build failed. & pause & exit /b 1)
if exist config.json copy /Y config.json dist\FileFinder\config.json >nul
echo.
echo Built: dist\FileFinder\FileFinder.exe
echo Next: run install_to_c.bat
pause
