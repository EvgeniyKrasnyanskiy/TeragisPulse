@echo off
cd /d "%~dp0"
if exist "venv\Scripts\activate.bat" call "venv\Scripts\activate.bat"

:: Launch GUI without console window using pythonw.exe (fallback to python.exe)
where pythonw.exe >nul 2>&1
if %errorlevel%==0 (
    start "" /b pythonw.exe teragis_pulse.py
) else (
    start "" /b python.exe teragis_pulse.py
)
