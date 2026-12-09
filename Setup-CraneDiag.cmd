@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" py -3.12-64 -m venv .venv
if not exist ".venv\Scripts\python.exe" goto failed
set "CD_WHEELS=%~1"
if not defined CD_WHEELS if exist "wheelhouse\requirements-hashed.txt" set "CD_WHEELS=wheelhouse"
if defined CD_WHEELS (
  ".venv\Scripts\python.exe" packaging\setup_offline.py "%CD_WHEELS%"
  if errorlevel 1 goto failed
  goto ready
)
".venv\Scripts\python.exe" -m pip install -r requirements-gui.lock
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip install --no-deps -e .
if errorlevel 1 goto failed
:ready
".venv\Scripts\python.exe" packaging\create_shortcuts.py
if errorlevel 1 (
  echo Dependencies installed. Shortcut creation failed. The Start-CraneDiag .cmd launchers are available.
) else (
  echo Ready. Open Start-CraneDiag-Service.lnk or Start-CraneDiag-Engineering.lnk.
)
if "%~1"=="" pause
popd
exit /b 0
:failed
echo Setup failed. Check Python 3.12 x64 and the selected dependency source.
if "%~1"=="" pause
popd
exit /b 1
