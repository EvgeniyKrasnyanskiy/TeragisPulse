@echo off
cd /d "%~dp0"
if exist "venv\Scripts\activate.bat" call "venv\Scripts\activate.bat"

:: Launch TeragisPulse with console output for diagnostics
python.exe teragis_pulse.py
