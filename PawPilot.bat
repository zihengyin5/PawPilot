@echo off
chcp 65001 >nul
title PawPilot
rem Double-click to launch the PawPilot GUI. No terminal typing needed.
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo [PawPilot] Python not found. Install Python 3.11+ from python.org first.
    pause
    exit /b 1
)

rem First run only: install GUI + agent dependencies if missing.
python -c "import PySide6, pyautogui, PIL" >nul 2>nul
if errorlevel 1 (
    echo [PawPilot] First run: installing dependencies, please wait...
    python -m pip install -r requirements.txt -r requirements-gui.txt
    if errorlevel 1 (
        echo [PawPilot] Install failed. Check your network and try again.
        pause
        exit /b 1
    )
)

rem Launch without a console window when pythonw is available.
where pythonw >nul 2>nul
if errorlevel 1 (
    python pawpilot_gui.py
) else (
    start "" pythonw pawpilot_gui.py
)
