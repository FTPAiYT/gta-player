@echo off
setlocal
cd /d "%~dp0"
if not exist "runtime\python.exe" (
  echo Extract the whole GTA Player ZIP first, then open Start GTA from the extracted folder.
  pause
  exit /b 1
)
set "MONTY_BIN=%~dp0runtime\Scripts\monty.exe"
"%~dp0runtime\python.exe" "%~dp0agent\start_pc.py" %*
set "gameResult=%errorlevel%"
if not "%gameResult%"=="0" if /i not "%~1"=="--check" pause
exit /b %gameResult%
