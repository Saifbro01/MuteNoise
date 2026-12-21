@echo off
REM MuteNoise launcher - app khulei ei window bondho hoye jabe.
REM pythonw.exe diye chalano hoy, tai kalo CMD window thakbe na.
cd /d %~dp0
set PY=
set PYW=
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
REM --- Console-chara launcher khujo: pyw / pythonw ---
if "%PY%"=="py -3" (
  where pyw >nul 2>nul && set PYW=pyw -3
)
if not defined PYW (
  where pythonw >nul 2>nul && set PYW=pythonw
)
if defined PYW (
  REM Detached start: app cholbe, ei CMD window ekhoni bondho hobe.
  REM Error hole app nijei mutenoise-error.log-e likhe dialog dekhabe.
  start "" %PYW% app.py
  exit /b
)
REM pythonw na thakle (khub rare) minimized console-e chalao.
start "" /min %PY% app.py
exit /b
