@echo off
rem ClipForge one-command start (Windows): creates .venv, installs, serves on http://127.0.0.1:8766
setlocal
cd /d "%~dp0"
where python >nul 2>nul || (echo Python 3.10+ is required: https://www.python.org/downloads/ & exit /b 1)
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" || (echo Python 3.10+ is required. & exit /b 1)
if not exist .venv\Scripts\python.exe (
  echo Creating .venv...
  python -m venv .venv || exit /b 1
)
echo Installing / updating dependencies (first run downloads ~150 MB)...
.venv\Scripts\python.exe -m pip install -q --upgrade pip
.venv\Scripts\python.exe -m pip install -q -r requirements.txt || exit /b 1
where node >nul 2>nul || where deno >nul 2>nul || echo Note: install Node.js or Deno for reliable YouTube downloads.
if "%PORT%"=="" set PORT=8766
echo ClipForge -^> http://127.0.0.1:%PORT%
.venv\Scripts\python.exe server.py
