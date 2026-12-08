@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

echo ==================================================
echo   DONG GOI THREADS TOOL - RELEASE\THREADSTOOL.EXE
echo ==================================================
echo.

if not exist ".venv\Scripts\pyinstaller.exe" (
    echo [Loi] Chua cai PyInstaller trong .venv
    pause
    exit /b 1
)

echo [1/2] Dang dong goi ung dung Python thanh .exe (PyInstaller)...
".venv\Scripts\pyinstaller.exe" --noconfirm --clean --onedir --windowed ^
  --name "ThreadsToolApp" ^
  --add-data "ui;ui" ^
  --add-data "config.yaml;." ^
  --collect-all "imageio_ffmpeg" ^
  --collect-all "playwright" ^
  --collect-all "edge_tts" ^
  --collect-all "gtts" ^
  --hidden-import "uvicorn.logging" ^
  --hidden-import "uvicorn.loops" ^
  --hidden-import "uvicorn.loops.auto" ^
  --hidden-import "uvicorn.protocols" ^
  --hidden-import "uvicorn.protocols.http" ^
  --hidden-import "uvicorn.protocols.http.auto" ^
  --hidden-import "uvicorn.protocols.websockets" ^
  --hidden-import "uvicorn.protocols.websockets.auto" ^
  --hidden-import "uvicorn.lifespan" ^
  --hidden-import "uvicorn.lifespan.on" ^
  app.py

if errorlevel 1 (
    echo [Loi] PyInstaller dong goi that bai
    pause
    exit /b 1
)

echo.
echo [2/2] Dang tao bo cai dat Next-Next-Install (Inno Setup)...
set "ISCC="
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if exist "C:\Program Files\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files\Inno Setup 6\ISCC.exe"

if not defined ISCC (
    echo [Loi] Khong tim thay Inno Setup 6
    pause
    exit /b 1
)

"!ISCC!" "installer\ThreadsTool.iss"
if errorlevel 1 (
    echo [Loi] Inno Setup bien dich that bai
    pause
    exit /b 1
)

echo.
echo ==================================================
echo   THANH CONG - Bo cai dat da tao xong tai:
echo   release\ThreadsTool.exe
echo ==================================================
echo.
if "%~1" NEQ "--no-pause" pause
