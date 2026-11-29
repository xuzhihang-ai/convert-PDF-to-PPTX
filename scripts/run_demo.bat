@echo off
chcp 65001 >nul
cd /d "%~dp0.."
if not exist .venv\Scripts\python.exe (
  echo Please create .venv and install requirements.txt first.
  exit /b 1
)
echo Starting demo at http://127.0.0.1:8000
.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
