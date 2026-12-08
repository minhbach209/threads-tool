@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

echo ==================================================
echo   THREAD VIDEO STUDIO - CAI DAT TU DONG (1-CLICK)
echo ==================================================
echo.

set "PY_EXE="

:: 1. Tim Python that (tranh stub WindowsApps cua Microsoft Store)
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" (
    set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
) else if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" (
    set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
) else if exist "%ProgramFiles%\Python312\python.exe" (
    set "PY_EXE=%ProgramFiles%\Python312\python.exe"
) else if exist "%ProgramFiles%\Python311\python.exe" (
    set "PY_EXE=%ProgramFiles%\Python311\python.exe"
) else (
    for /f "delims=" %%P in ('where python 2^>nul') do (
        echo %%P | findstr /I "WindowsApps" >nul
        if errorlevel 1 (
            if not defined PY_EXE set "PY_EXE=%%P"
        )
    )
)

:: 2. Neu may khach chua co Python -> tu dong tai va cai Python 3.12
if not defined PY_EXE (
    echo [1/4] May chua co Python. Dang tu dong cai dat Python 3.12...
    where winget >nul 2>&1
    if !errorlevel! equ 0 (
        winget install --id Python.Python.3.12 -e --source winget --accept-package-agreements --accept-source-agreements --silent
    )
    if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" (
        set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    ) else (
        echo Dang tai bo cai Python 3.12 truc tiep tu python.org...
        powershell -NoProfile -Command "Invoke-WebRequest -Uri 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe' -OutFile '%TEMP%\py312_setup.exe'"
        if exist "%TEMP%\py312_setup.exe" (
            "%TEMP%\py312_setup.exe" /quiet InstallAllUsers=0 PrependPath=1 Include_test=0
            del /f /q "%TEMP%\py312_setup.exe" >nul 2>&1
        )
        if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" (
            set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
        )
    )
)

if not defined PY_EXE (
    echo [Loi] Khong the tu dong cai Python 3.12. Vui long kiem tra ket noi mang!
    pause
    exit /b 1
)

echo [1/4] Da tim thay Python: "%PY_EXE%"

:: 3. Tao moi truong ao .venv (neu loi hoac copy tu may khac thi tao moi sach se)
if not exist ".venv\Scripts\python.exe" (
    echo [2/4] Dang tao moi truong .venv...
    "%PY_EXE%" -m venv .venv
    if errorlevel 1 (
        echo [Loi] Khong tao duoc .venv!
        pause
        exit /b 1
    )
) else (
    echo [2/4] Da co moi truong .venv.
)

:: 4. Cai dat toan bo thu vien (Playwright, Edge-TTS, FFmpeg tich hop, FastAPI...)
echo [3/4] Dang cai dat cac goi tai nguyen (FFmpeg, Edge-TTS, Playwright, Studio UI)...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [Loi] Cai dat thu vien that bai! Hay kiem tra ket noi Internet.
    pause
    exit /b 1
)

:: 5. Kiem tra Chrome / Edge - chi tai Chromium neu may khach khong co ca 2
set "HAS_BROWSER=0"
if exist "C:\Program Files\Google\Chrome\Application\chrome.exe" set "HAS_BROWSER=1"
if exist "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe" set "HAS_BROWSER=1"
if exist "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" set "HAS_BROWSER=1"
if exist "C:\Program Files\Microsoft\Edge\Application\msedge.exe" set "HAS_BROWSER=1"

if "!HAS_BROWSER!"=="0" (
    echo [4/4] Khong thay Chrome/Edge, dang tai trinh duyet Chromium cho Playwright...
    ".venv\Scripts\playwright.exe" install chromium
) else (
    echo [4/4] Da co trinh duyet Chrome/Edge tren may.
)

:: Tao cac thu muc can thiet
if not exist "backgrounds" mkdir "backgrounds"
if not exist "music" mkdir "music"
if not exist "output" mkdir "output"
if not exist "assets\logos" mkdir "assets\logos"
if not exist "cache" mkdir "cache"

echo.
echo ==================================================
echo   CAI DAT HOAN TAT 100%%!
echo   Bay gio ban chi can bam dup vao "app.bat" de su dung.
echo ==================================================
echo.
if "%~1" NEQ "--no-pause" pause
