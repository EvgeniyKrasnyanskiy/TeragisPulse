@echo off
cd /d "%~dp0"

:: Prefer venv pythonw.exe directly (detached GUI process, no console window)
if exist "venv\Scripts\pythonw.exe" (
    start "" "venv\Scripts\pythonw.exe" teragis_pulse.py
    exit /b 0
)

:: Fallback to system pythonw.exe (avoid WindowsApps Store stub when possible)
for %%I in (pythonw.exe) do set "SYS_PYTHONW=%%~$PATH:I"
if defined SYS_PYTHONW (
    echo "%SYS_PYTHONW%" | findstr /I "WindowsApps" >nul
    if errorlevel 1 (
        start "" "%SYS_PYTHONW%" teragis_pulse.py
        exit /b 0
    )
)

:: Fallback to venv python.exe or system python.exe hidden via PowerShell
if exist "venv\Scripts\python.exe" (
    powershell -NoProfile -WindowStyle Hidden -Command "Start-Process -FilePath '%CD%\venv\Scripts\python.exe' -ArgumentList 'teragis_pulse.py' -WorkingDirectory '%CD%' -WindowStyle Hidden"
    exit /b 0
)

start "" python.exe teragis_pulse.py
