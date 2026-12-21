@echo off
REM ============================================================
REM  rnnoise.dll banano (shudhu dll na thakle lagbe)
REM  MinGW-w64 gcc lagbe: https://winlibs.com theke nao, PATH-e add koro
REM  Model file na thakle nijei download kore nibe (internet lagbe)
REM ============================================================
cd /d %~dp0
where gcc >nul 2>nul
if errorlevel 1 (
  echo gcc paoa jay nai!
  echo https://winlibs.com theke MinGW-w64 download kore PATH-e add koro,
  echo tarpor abar chalao. Ba ready zip nao jekhane rnnoise.dll ache.
  pause
  exit /b
)
if not exist rnnoise-src\src\rnnoise_data.c (
  echo Model file download korchi...
  curl -L -o rnnoise_model.tar.gz https://media.xiph.org/rnnoise/models/rnnoise_data-0a8755f8e2d834eff6a54714ecc7d75f9932e845df35f8b59bc52a7cfe6e8b37.tar.gz
  tar -xzf rnnoise_model.tar.gz -C rnnoise-src
  del rnnoise_model.tar.gz
)
echo rnnoise.dll banacchi... ektu somoy lagbe.
gcc -O2 -shared -static-libgcc -I rnnoise-src\include -I rnnoise-src\src -o rnnoise.dll ^
  rnnoise-src\src\denoise.c rnnoise-src\src\rnn.c rnnoise-src\src\pitch.c ^
  rnnoise-src\src\kiss_fft.c rnnoise-src\src\celt_lpc.c rnnoise-src\src\nnet.c ^
  rnnoise-src\src\nnet_default.c rnnoise-src\src\parse_lpcnet_weights.c ^
  rnnoise-src\src\rnnoise_tables.c rnnoise-src\src\rnnoise_data.c -lm
if exist rnnoise.dll (echo rnnoise.dll toiri! Ekhon run.bat chalao.) else (echo FAIL - uporer error dekho)
pause
