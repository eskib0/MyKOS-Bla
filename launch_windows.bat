@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
cd /d "%~dp0"

set "URL=http://127.0.0.1:8795/"
set "LOG_DIR=%~dp0data"
set "LOG_FILE=%LOG_DIR%\desktop_launcher.log"
set "PID_FILE=%LOG_DIR%\server.pid"
if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

if /I "%~1"=="--stop" (
    if exist "%PID_FILE%" (
        set /p SRV_PID=<"%PID_FILE%"
        if not "%SRV_PID%"=="" (
            taskkill /PID %SRV_PID% /T /F >nul 2>&1
        )
        del /f /q "%PID_FILE%" >nul 2>&1
    )
    echo MyKOS-Bla detenido y VRAM liberada.
    exit /b 0
)

powershell -NoProfile -Command "try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8795/api/health' -TimeoutSec 2; if ($r.StatusCode -eq 200 -and $r.Content -match 'mykos-bla') { exit 0 } else { exit 1 } } catch { exit 1 }"
if not errorlevel 1 (
    start "" "%URL%"
    exit /b 0
)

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
    echo [ERROR] No se encontro Python 3. Instala Python 3.10+ y marca "Add Python to PATH".
    pause
    exit /b 1
)

echo Arrancando MyKOS-Bla en segundo plano (auto-apagado GPU activo)...
start "MyKOS-Bla" /B cmd /c "%PY_CMD% server.py --port 8795 --speech-device Vulkan0 --auto-shutdown-idle 8 > \"%LOG_FILE%\" 2>&1"

for /L %%i in (1,1,60) do (
    powershell -NoProfile -Command "try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8795/api/health' -TimeoutSec 1; if ($r.StatusCode -eq 200 -and $r.Content -match 'mykos-bla') { exit 0 } else { exit 1 } } catch { exit 1 }"
    if not errorlevel 1 (
        start "" "%URL%"
        exit /b 0
    )
    timeout /t 1 /nobreak >nul
)

echo [AVISO] MyKOS-Bla tardo demasiado en responder. Revisa %LOG_FILE%
pause
exit /b 1
