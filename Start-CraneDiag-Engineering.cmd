@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
  echo Run Setup-CraneDiag.cmd first.
  pause
  popd
  exit /b 2
)
set "PYTHONPATH=%~dp0src"
".venv\Scripts\python.exe" -m cranediag gui --edition engineering
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" pause
popd
exit /b %RC%
