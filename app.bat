@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Lan dau chay - dang tu dong cai dat moi truong va thu vien can thiet...
    call setup.bat --no-pause
    if errorlevel 1 exit /b 1
)

echo Dang khoi dong Thread Video Studio...
".venv\Scripts\python.exe" app.py
pause
