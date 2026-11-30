@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0" || goto failed
if exist ".venv\Scripts\python.exe" (
  call :compatible ".venv\Scripts\python.exe"
  if not errorlevel 1 goto dependencies
)
set "base="
for %%V in (3.12 3.11 3.10) do if not defined base call :candidate py -%%V
if not defined base call :candidate python
for %%V in (312 311 310) do (
  if not defined base call :candidate "%LocalAppData%\Programs\Python\Python%%V\python.exe"
  if not defined base call :candidate "%SystemDrive%\Python%%V\python.exe"
  if not defined base call :candidate "%ProgramFiles%\Python%%V\python.exe"
)
if defined base goto prepare
echo Install 64-bit Python 3.12, 3.11 or 3.10 with Tcl/Tk, then rerun install.bat.
echo You can keep other Python versions installed.
pause
exit /b 1

:compatible
%* -c "import struct,sys,tkinter; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,12) and struct.calcsize('P') == 8 else 1)" >nul 2>nul
exit /b %errorlevel%

:candidate
call :compatible %*
if not errorlevel 1 set "base=%*"
exit /b 0

:prepare
if not exist ".venv" goto create
:choose_backup
set "backup=.venv-backup-%RANDOM%-%RANDOM%"
if exist "%backup%" goto choose_backup
ren ".venv" "%backup%" || goto failed
echo Previous environment saved as %backup%.
:create
%base% -m venv .venv || goto failed
:dependencies
".venv\Scripts\python.exe" --version || goto failed
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto failed
".venv\Scripts\python.exe" -c "import tkinter, PIL, numpy, cv2, win32api, win32gui, win32ui; from rapidocr_onnxruntime import RapidOCR; RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)" || goto failed
echo Installation complete. Open start_windows.bat.
pause
exit /b 0
:failed
echo Installation failed. Check the error above and run install.bat again.
pause
exit /b 1
