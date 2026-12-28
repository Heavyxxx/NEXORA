@echo off
chcp 65001 >nul
cd /d "%~dp0"
title NEXORA - Limpiador de datos

if not exist backend\.venv\Scripts\python.exe (
  echo Preparando Python por primera vez...
  python -m venv backend\.venv || goto error
)
backend\.venv\Scripts\python -c "import nexora_api, rapidfuzz, pdfplumber, pyreadstat" 2>nul || (
  echo Instalando el motor...
  backend\.venv\Scripts\python -m pip install -r backend\requirements.lock || goto error
  backend\.venv\Scripts\python -m pip install --no-deps -e backend || goto error
)
if not exist frontend\dist\index.html (
  echo Preparando la interfaz por primera vez...
  pushd frontend
  call npm ci || goto error
  call npm run build || goto error
  popd
)

echo.
echo NEXORA está en http://localhost:8000
echo Deje esta ventana abierta. Para salir, ciérrela.
start "" /b cmd /c "timeout /t 3 >nul & start http://localhost:8000"
backend\.venv\Scripts\python -m uvicorn nexora_api.main:app --port 8000
goto :eof

:error
echo.
echo Algo falló. Revise que tenga Python 3.12+ y Node.js 20+ instalados.
pause
