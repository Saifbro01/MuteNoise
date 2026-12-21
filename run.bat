@echo off
REM MuteNoise launcher
cd /d %~dp0
set PY=
where py >nul 2>nul && set PY=py -3
if not defined PY ( where python >nul 2>nul && set PY=python )
if not defined PY (
  echo Python paoa jay nai! Age setup.bat chalao.
  pause
  exit /b
)
%PY% -c "import numpy, sounddevice" >nul 2>nul
if errorlevel 1 (
  echo Library nai, install korchi...
  %PY% -m pip install -r requirements.txt
)
if not exist rnnoise.dll (
  echo rnnoise.dll nai! setup.bat chalao / README poro.
  pause
  exit /b
)
%PY% app.py
if errorlevel 1 pause
