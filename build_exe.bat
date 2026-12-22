@echo off
REM Builds dist\FileFinder\FileFinder.exe (a folder, not one file: starts faster and upsets antivirus less)
cd /d "%~dp0"
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean --noconsole --name FileFinder launcher.py --add-data "fonts;fonts" --hidden-import PySide6.QtSvg --collect-submodules filefinder --collect-submodules watchdog --hidden-import win32timezone --hidden-import win32service --hidden-import win32serviceutil --hidden-import win32security --hidden-import win32api
if errorlevel 1 (echo Build failed. & pause & exit /b 1)
REM 0.1.6: the small service program for the USN journal (no window parts), kept in dist\FileFinder\service
python -m PyInstaller --noconfirm --clean --noconsole --name FileFinderService service_main.py --hidden-import filefinder.usn_win --hidden-import win32timezone --hidden-import servicemanager --hidden-import win32service --hidden-import win32serviceutil --hidden-import win32pipe --hidden-import win32file --hidden-import win32security --hidden-import win32event --exclude-module PySide6 --exclude-module watchdog --exclude-module pptx --exclude-module openpyxl --exclude-module docx --exclude-module pypdf
if errorlevel 1 (echo Build of the service failed. & pause & exit /b 1)
if exist dist\FileFinder\service rmdir /S /Q dist\FileFinder\service
xcopy /E /I /Y /Q dist\FileFinderService dist\FileFinder\service >nul
if errorlevel 1 (echo Build failed. & pause & exit /b 1)
if exist config.json copy /Y config.json dist\FileFinder\config.json >nul
echo.
echo Built: dist\FileFinder\FileFinder.exe
echo Next: run install_to_c.bat
pause
