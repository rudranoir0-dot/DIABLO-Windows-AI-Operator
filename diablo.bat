@echo off
cd /d "%~dp0"
if /I "%~1"=="--cli" (
    if exist "venv\Scripts\python.exe" (
        "venv\Scripts\python.exe" agent.py
    ) else (
        python agent.py
    )
    exit /b
)
if exist "venv\Scripts\python.exe" (
    "venv\Scripts\python.exe" launch_ui.py
) else (
    python launch_ui.py
)
