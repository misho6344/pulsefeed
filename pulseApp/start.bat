@echo off
cd /d "%~dp0"
if not exist .venv (
  python -m venv .venv || (echo Python 3.11+ ar aris dayenebuli & pause & exit /b 1)
)
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt
if not exist .env copy .env.example .env >nul
python -m app
pause
