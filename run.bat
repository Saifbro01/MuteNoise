@echo off
REM MuteNoise launcher
cd /d %~dp0
set PY=
where py >nul 2>nul && set PY=py -3
if defined PY (
  %PY% -c "import sys; raise SystemExit(1 if 'WindowsApps' in sys.executable else 0)" >nul 2>nul
  if errorlevel 1 set PY=
)
if not defined PY (
  where python >nul 2>nul && set PY=python
  if defined PY (
    %PY% -c "import sys; raise SystemExit(1 if 'WindowsApps' in sys.executable else 0)" >nul 2>nul
    if errorlevel 1 set PY=
  )
)
if not defined PY (
  echo Python paoa jay nai! Age setup.bat chalao.
  pause
  exit /b
)
if not exist app.py (
  echo app.py nai! Zip ta pura extract kore folder theke run.bat chalao.
  pause
  exit /b
)
%PY% -c "import numpy, sounddevice" >nul 2>nul
if errorlevel 1 (
  echo Library nai, install korchi...
  %PY% -m pip install --disable-pip-version-check -r requirements.txt
  if errorlevel 1 (
    echo Library install fail! Internet check kore setup.bat chalao.
    pause
    exit /b
  )
)
if not exist rnnoise.dll (
  echo rnnoise.dll nai! setup.bat chalao / README poro.
  pause
  exit /b
)
echo MuteNoise khulchi...
%PY% app.py
if errorlevel 1 (
  echo.
  echo MuteNoise bondho hoye geche error diye. Uporer lekha screenshot
  echo kore pathao, ba setup.bat abar chalao.
  pause
)
