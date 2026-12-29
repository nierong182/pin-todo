@echo off
setlocal
cd /d "%~dp0"
set "APP=%~dp0pintodo.py"

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python not found. Please install Python 3.8+ and tick "Add Python to PATH".
    pause
    exit /b 1
)

where pythonw >nul 2>nul
if errorlevel 1 (
    start "" python "%APP%"
) else (
    start "" pythonw "%APP%"
)
exit /b 0
