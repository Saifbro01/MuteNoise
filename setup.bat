@echo off
REM ============================================================
REM  MuteNoise setup - ekbar chalalei hobe (run once)
REM  1) Python check/install  2) library install
REM  3) rnnoise.dll check    4) VB-CABLE guide
REM ============================================================
cd /d %~dp0
echo.
echo ===== MuteNoise Setup =====
echo.

REM --- Python ache kina (Microsoft Store stub bad diye) ---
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
  echo [1/4] Python paoa jay nai.
  where winget >nul 2>nul
  if not errorlevel 1 (
    echo Winget diye Python 3.12 install korchi... ektu somoy lagbe.
    winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
    echo.
    echo Install shesh. Ekhon ei window bondho kore setup.bat abar chalao.
    echo ^(Notun window-e PATH kaj korbe.^)
    pause
    exit /b
  ) else (
    echo Browser-e python.org khulchi. Python download kore install koro,
    echo install er somoy "Add python.exe to PATH" tick dite bhulba na!
    start https://www.python.org/downloads/
    pause
    exit /b
  )
)
echo [1/4] Python ache: %PY%
%PY% --version
%PY% -c "import struct,sys; print('Python', struct.calcsize('P')*8, 'bit'); raise SystemExit(0 if struct.calcsize('P')==8 else 1)"
if errorlevel 1 (
  echo.
  echo PROBLEM: Python 32-bit, kintu rnnoise.dll 64-bit - cholbe na.
  echo python.org theke 64-bit Python install kore setup.bat abar chalao.
  start https://www.python.org/downloads/
  pause
  exit /b
)
%PY% -c "import tkinter" >nul 2>nul
if errorlevel 1 (
  echo PROBLEM: Ei Python-e tkinter nai. python.org theke Python
  echo install koro ^(tcl/tk option shoho^), tarpor setup.bat abar chalao.
  pause
  exit /b
)

REM --- Library install ---
echo.
echo [2/4] Library install korchi (numpy, sounddevice)...
%PY% -m pip --version >nul 2>nul
if errorlevel 1 %PY% -m ensurepip --upgrade
%PY% -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo Library install fail! Internet ache kina check kore abar chalao.
  pause
  exit /b
)
%PY% -c "import numpy, sounddevice, tkinter; print('Library OK')"
if errorlevel 1 (
  echo Library install hoise kintu import hocche na. setup.bat abar chalao.
  pause
  exit /b
)

REM --- rnnoise.dll ---
echo.
if exist rnnoise.dll (
  echo [3/4] rnnoise.dll ache. Load test korchi...
  %PY% -c "from rnnoise import RNNoise; d=RNNoise(); d.close(); print('rnnoise.dll OK')"
  if errorlevel 1 (
    echo rnnoise.dll load hoilo na! Uporer error dekho.
    echo Shadharon karon: Python 32-bit. 64-bit Python lagbe.
    pause
    exit /b
  )
) else (
  echo [3/4] rnnoise.dll nai! build_windows.bat chaliye banate hobe
  echo       ^(MinGW gcc lagbe^), ba notun zip download koro jekhane dll ache.
)

REM --- VB-CABLE ---
echo.
echo [4/4] VB-CABLE check korchi...
powershell -NoProfile -Command "if (Get-PnpDevice -ErrorAction SilentlyContinue | Where-Object { $_.FriendlyName -match 'VB-Audio|CABLE' }) { exit 0 } else { exit 1 }"
if not errorlevel 1 (
  echo VB-CABLE install ache. OK.
) else (
  echo VB-CABLE paoa jay nai. Browser-e download page khulchi:
  echo   1. VB-CABLE zip download koro ^(free, "New Package"^)
  echo   2. Zip khule VBCABLE_Setup_x64.exe - right click - Run as administrator
  echo   3. Install shesh hole PC RESTART dao
  start https://vb-audio.com/Cable/
)

echo.
echo ===== Setup shesh! =====
echo Ekhon run.bat double-click kore MuteNoise chalao.
echo Zoom/Discord-e mic hishebe "CABLE Output" select korte hobe.
echo.
pause
