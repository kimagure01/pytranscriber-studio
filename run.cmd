@echo off
setlocal
cd /d "%~dp0"

set "PYEXE="

if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" (
    "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" -c "import customtkinter" >nul 2>nul
    if not errorlevel 1 set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
)

if not defined PYEXE (
    where py >nul 2>nul
    if not errorlevel 1 (
        py -3.12 -c "import customtkinter" >nul 2>nul
        if not errorlevel 1 set "PYEXE=py -3.12"
    )
)

if not defined PYEXE (
    where py >nul 2>nul
    if not errorlevel 1 (
        py -3 -c "import customtkinter" >nul 2>nul
        if not errorlevel 1 set "PYEXE=py -3"
    )
)

if not defined PYEXE (
    where python >nul 2>nul
    if not errorlevel 1 (
        python -c "import customtkinter" >nul 2>nul
        if not errorlevel 1 set "PYEXE=python"
    )
)

if not defined PYEXE (
    echo [ERROR] Python with required packages was not found.
    echo Please run: python -m pip install -r requirements.txt
    pause
    exit /b 1
)

echo Starting PyTranscriber Studio using: %PYEXE%
%PYEXE% "%~dp0app.py"
if errorlevel 1 (
    echo.
    echo [ERROR] App exited with an error. Check messages above.
    pause
    exit /b 1
)
endlocal
