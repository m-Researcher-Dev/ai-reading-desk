@echo off
setlocal
cd /d "%~dp0"

echo ============================================================
echo   AI Reading Desk - Python dependencies setup
echo ============================================================
echo.
echo This script installs Python packages only.
echo It does NOT download any AI model.
echo Optional: the Pokka Mini TTS model (about 162 MB) can be
echo downloaded later from inside the app: Settings - TTS.
echo.

where uv >nul 2>nul
if not errorlevel 1 (
    echo [1/2] Creating virtual environment with uv...
    uv venv .venv
    if errorlevel 1 goto :fail
    echo [2/2] Installing dependencies...
    uv pip install --python ".venv\Scripts\python.exe" -r requirements.txt
    if errorlevel 1 goto :fail
) else (
    where python >nul 2>nul
    if errorlevel 1 (
        echo ERROR: Python not found. Install Python 3.12 or newer: https://www.python.org/downloads/
        goto :fail
    )
    echo [1/2] Creating virtual environment with python -m venv...
    python -m venv .venv
    if errorlevel 1 goto :fail
    echo [2/2] Installing dependencies...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 goto :fail
)

echo.
echo Dependencies installed successfully.
echo Run run.bat to start AI Reading Desk.
echo.
echo Note: the English-Persian dictionary is already installed in data\dictionaries.
echo To re-download or update it (needs internet), run:
echo   .venv\Scripts\python.exe scripts\install_dictionary.py
echo.
pause
exit /b 0

:fail
echo.
echo Installation failed. Review the error above.
pause
exit /b 1
