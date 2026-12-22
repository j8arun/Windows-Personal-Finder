@echo off
REM Copies the built program to C:\FileFinder and adds a Startup shortcut so it starts when you log in.
cd /d "%~dp0"
if not exist dist\FileFinder\FileFinder.exe (echo Run build_exe.bat first. & pause & exit /b 1)
set TARGET=C:\FileFinder
if not exist "%TARGET%" mkdir "%TARGET%"
REM 0.1.6: the File finder service (if installed) runs its own copy in Program Files, so it does not block this update.
REM Settings, Folders, Update service copies the new version there.
REM keep an existing config.json, index and notes when updating
set KEEPCFG=0
if exist "%TARGET%\config.json" (copy /Y "%TARGET%\config.json" "%TEMP%\filefinder_config.json" >nul & set KEEPCFG=1)
xcopy /E /I /Y /Q dist\FileFinder "%TARGET%" >nul
if "%KEEPCFG%"=="1" (copy /Y "%TEMP%\filefinder_config.json" "%TARGET%\config.json" >nul & echo Kept your existing config.json in %TARGET%)
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Startup')+'\File finder.lnk'); $s.TargetPath='%TARGET%\FileFinder.exe'; $s.WorkingDirectory='%TARGET%'; $s.Save()"
echo.
echo Installed in %TARGET% and added to Startup.
echo Starting it now...
start "" "%TARGET%\FileFinder.exe"
pause
