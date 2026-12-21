@echo off
REM ============================================================
REM  MuteNoise.exe banano (Windows laptop-ei chalate hobe)
REM  PyInstaller diye single-file exe hobe, Python lagbe na pore.
REM  Note: VB-CABLE tokhono alada install korte hobe (driver).
REM ============================================================
cd /d %~dp0
set PY=
where py >nul 2>nul && set PY=py -3
if not defined PY ( where python >nul 2>nul && set PY=python )
if not defined PY ( echo Python nai! Age setup.bat chalao. & pause & exit /b )
if not exist rnnoise.dll ( echo rnnoise.dll nai! Age setup.bat / build_windows.bat chalao. & pause & exit /b )
echo PyInstaller install korchi...
%PY% -m pip install pyinstaller
echo Exe banacchi... koyek minute lagte pare.
%PY% -m PyInstaller --onefile --windowed --name MuteNoise --add-binary "rnnoise.dll;." --add-data "logo.png;." --add-data "donate-mfs-qr.jpg;." --add-data "donate-crypto-qr.jpg;." --hidden-import sounddevice --hidden-import pystray app.py
if exist dist\MuteNoise.exe (
  echo.
  echo ===== Hoye geche! =====
  echo Exe: dist\MuteNoise.exe
  echo Ei ekta file-i onno PC-te cholbe ^(VB-CABLE alada lagbe^).
) else (
  echo Exe banano fail. Uporer error dekho.
)
pause
