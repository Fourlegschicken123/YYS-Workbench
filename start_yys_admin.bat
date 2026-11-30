@echo off
setlocal
set "YYS_START=%~dp0start_windows.bat"
powershell.exe -NoProfile -Command "try { Start-Process -FilePath $env:YYS_START -Verb RunAs -ErrorAction Stop } catch { Write-Error $_; exit 1 }"
if not errorlevel 1 exit /b 0
pause
exit /b 1
