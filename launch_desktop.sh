#!/usr/bin/env bash
set -euo pipefail

URL="http://127.0.0.1:8795/"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG="$ROOT/data/desktop_launcher.log"
PID_FILE="$ROOT/data/server.pid"
mkdir -p "$(dirname "$LOG")"

if [[ "${1:-}" == "--stop" ]]; then
    curl -sf --max-time 2 -X POST "${URL}api/shutdown" >/dev/null 2>&1 || true
    sleep 0.6
    if [[ -f "$PID_FILE" ]]; then
        PID="$(cat "$PID_FILE" 2>/dev/null || true)"
        if [[ -n "$PID" ]] && kill -0 "$PID" 2>/dev/null; then
            kill "$PID" 2>/dev/null || true
        fi
        rm -f "$PID_FILE"
    fi
    pkill -f "$ROOT/phonon_worker.py" 2>/dev/null || true
    notify-send -u normal "MyKOS-Bla" "🛑 MyKOS-Bla apagado · VRAM de la GPU liberada" || true
    exit 0
fi

if curl -sf --max-time 2 "${URL}api/status" >/dev/null 2>&1; then
    xdg-open "$URL" >/dev/null 2>&1 &
    exit 0
fi

notify-send -u normal "MyKOS-Bla" "🎙️ Arrancando MyKOS-Bla (auto-apagado activo al cerrar ventana)..." || true
nohup "$ROOT/start.sh" --port 8795 --speech-device Vulkan0 --auto-shutdown-idle 8 >"$LOG" 2>&1 &

for _ in $(seq 1 45); do
    if curl -sf --max-time 1 "${URL}api/status" >/dev/null 2>&1; then
        notify-send -u normal "MyKOS-Bla" "✅ Listo en ${URL} (se apagará solo al cerrar la pestaña)" || true
        xdg-open "$URL" >/dev/null 2>&1 &
        exit 0
    fi
    sleep 1
done

notify-send -u critical "MyKOS-Bla" "⚠️ Tardó demasiado en arrancar. Revisa $LOG" || true
exit 1
