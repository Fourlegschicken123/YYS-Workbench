@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if exist ".venv\Scripts\python.exe" goto start
echo Run install.bat first.
pause
exit /b 1
:start
".venv\Scripts\python.exe" main.py
if not errorlevel 1 exit /b 0
pause
exit /b 1
