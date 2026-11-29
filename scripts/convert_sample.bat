@echo off
chcp 65001 >nul
cd /d "%~dp0.."
if not exist .venv\Scripts\python.exe (
  echo Please create .venv and install requirements.txt first.
  exit /b 1
)
echo Converting samples\测试3.pdf ...
.venv\Scripts\python.exe -m app.cli convert samples\测试3.pdf -o output\测试3.pptx
echo.
echo Done. Output: output\测试3.pptx
