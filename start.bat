@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
cd /d "%~dp0"

set "PY_CMD="
if exist ".venv\Scripts\python.exe" (
    set "PY_CMD=.venv\Scripts\python.exe"
) else (
    where py >nul 2>&1
    if not errorlevel 1 (
        set "PY_CMD=py -3"
    ) else (
        where python >nul 2>&1
        if not errorlevel 1 (
            set "PY_CMD=python"
        )
    )
)

if "%PY_CMD%"=="" (
    echo [ERROR] No se encontro Python 3 en el sistema.
    echo Instala Python 3.10+ desde https://www.python.org/downloads/ marcando "Add Python to PATH".
    pause
    exit /b 1
)

if "%~1"=="" (
    %PY_CMD% server.py --port 8795 --speech-device Vulkan0 --auto-shutdown-idle 8
) else (
    %PY_CMD% server.py %*
)

if errorlevel 1 (
    echo.
    echo [MyKOS-Bla] El servidor se detuvo con error. Revisa la salida anterior.
    pause
)
endlocal
