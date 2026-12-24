@echo off
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m app.main
) else (
    where python >nul 2>nul
    if errorlevel 1 (
        echo Python was not found and .venv does not exist.
        echo Please run install.bat first.
        pause
        exit /b 1
    )
    python -m app.main
)

if errorlevel 1 (
    echo.
    echo The app closed with an error. See data\logs\reading_desk.log
    pause
)
endlocal
