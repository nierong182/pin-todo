@echo off
setlocal
cd /d "%~dp0"
title PinTodo - Build EXE

echo ====================================
echo   PinTodo - Build EXE
echo ====================================
echo.

echo [1/3] Checking Python...
python --version >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python not found. Please install Python 3.8+ and tick "Add Python to PATH".
    echo.
    pause
    exit /b 1
)

python -c "import tkinter" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] tkinter is missing. Please reinstall Python with tkinter enabled.
    echo.
    pause
    exit /b 1
)

if not exist "pintodo.ico" (
    echo [ERROR] pintodo.ico not found.
    pause
    exit /b 1
)

echo.
echo [2/3] Checking PyInstaller...
python -c "import PyInstaller" >nul 2>nul
if errorlevel 1 (
    echo PyInstaller not found, installing...
    python -m pip install --disable-pip-version-check pyinstaller
    if errorlevel 1 (
        echo [ERROR] Failed to install PyInstaller. Check network / proxy and try again.
        echo.
        pause
        exit /b 1
    )
) else (
    echo PyInstaller is already installed.
)

echo.
echo [3/3] Building executable...
rem Module name is PyInstaller (case-sensitive), not pyinstaller
python -m PyInstaller --noconfirm --clean --onefile --windowed --name "PinTodo" --icon "pintodo.ico" --add-data "pintodo.ico;." --distpath "dist" --workpath "build" --specpath "." "pintodo.py"
if errorlevel 1 (
    echo.
    echo [ERROR] Build failed. Please check the messages above.
    pause
    exit /b 1
)

if not exist "dist\PinTodo.exe" (
    echo [ERROR] Build finished but dist\PinTodo.exe was not found.
    pause
    exit /b 1
)

echo.
echo ====================================
echo   Build complete!
echo   Output: %~dp0dist\PinTodo.exe
echo ====================================
echo.
pause
exit /b 0
