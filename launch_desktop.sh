#!/usr/bin/env bash
set -euo pipefail

URL="http://127.0.0.1:8795/"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG="$ROOT/data/desktop_launcher.log"
PID_FILE="$ROOT/data/server.pid"
mkdir -p "$(dirname "$LOG")"
chmod 700 "$(dirname "$LOG")" 2>/dev/null || true

is_mykos_pid() {
    local pid="$1"
    [[ -n "$pid" && "$pid" =~ ^[0-9]+$ && -r "/proc/$pid/cmdline" ]] || return 1
    tr '\0' ' ' < "/proc/$pid/cmdline" | grep -q "server\.py"
}

if [[ "${1:-}" == "--stop" ]]; then
    if [[ -f "$PID_FILE" ]]; then
        PID="$(cat "$PID_FILE" 2>/dev/null || true)"
        if is_mykos_pid "$PID"; then
            kill "$PID" 2>/dev/null || true
            for _ in $(seq 1 15); do
                kill -0 "$PID" 2>/dev/null || break
                sleep 0.2
            done
        fi
        rm -f "$PID_FILE"
    fi
    notify-send -u normal "MyKOS-Bla" "🛑 MyKOS-Bla apagado · VRAM de la GPU liberada" || true
    exit 0
fi

if curl -sf --max-time 2 "${URL}api/health" | grep -q '"mykos-bla"'; then
    xdg-open "$URL" >/dev/null 2>&1 &
    exit 0
fi

notify-send -u normal "MyKOS-Bla" "🎙️ Arrancando MyKOS-Bla (auto-apagado activo al cerrar ventana)..." || true
nohup "$ROOT/start.sh" --port 8795 --speech-device Vulkan0 --auto-shutdown-idle 8 >"$LOG" 2>&1 &

for _ in $(seq 1 45); do
    if curl -sf --max-time 1 "${URL}api/health" | grep -q '"mykos-bla"'; then
        notify-send -u normal "MyKOS-Bla" "✅ Listo en ${URL} (se apagará solo al cerrar la pestaña)" || true
        xdg-open "$URL" >/dev/null 2>&1 &
        exit 0
    fi
    sleep 1
done

notify-send -u critical "MyKOS-Bla" "⚠️ Tardó demasiado en arrancar. Revisa $LOG" || true
exit 1
