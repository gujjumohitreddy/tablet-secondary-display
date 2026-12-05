@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Creating Python virtual environment...
    python -m venv .venv
    if errorlevel 1 (
        echo Failed to create virtual environment. Make sure Python 3.10+ is installed.
        pause
        exit /b 1
    )
    echo Installing required packages...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)

echo Starting Tablet Display Host...
".venv\Scripts\python.exe" main.py %*
pause
