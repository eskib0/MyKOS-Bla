#!/usr/bin/env python3
"""
MyKOS-Bla · Herramientas locales tipo Alexa (100% sin root, seguras y multiplataforma).
Incluye: hora/fecha, estado real de GPU/CPU/RAM/disco, temporizadores reales,
notas/tareas persistentes, calculadora segura por AST y clima opcional.
"""

from __future__ import annotations

import ast
import datetime as dt
import json
import math
import operator
import os
import platform
import shutil
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
NOTES_FILE = DATA_DIR / "notes.json"

_LOCK = threading.Lock()
_TIMERS: list[dict[str, Any]] = []
_FIRED_ALERTS: list[dict[str, Any]] = []
_TIMER_SEQ = 0

DIAS_ES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES_ES = [
    "", "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]


def _load_notes() -> list[dict[str, Any]]:
    if not NOTES_FILE.exists():
        return []
    try:
        return json.loads(NOTES_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []


def _save_notes(notes: list[dict[str, Any]]) -> None:
    NOTES_FILE.write_text(json.dumps(notes, indent=2, ensure_ascii=False), encoding="utf-8")


def get_gpu_telemetry() -> dict[str, Any]:
    """Lee métricas reales de NVIDIA GPU vía nvidia-smi (sin privilegios)."""
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.used,memory.free,memory.total,utilization.gpu,temperature.gpu,power.draw",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=3,
        ).strip()
        line = out.splitlines()[0]
        parts = [p.strip() for p in line.split(",")]
        return {
            "available": True,
            "name": parts[0],
            "vram_used_mib": int(float(parts[1])),
            "vram_free_mib": int(float(parts[2])),
            "vram_total_mib": int(float(parts[3])),
            "gpu_util_pct": int(float(parts[4])),
            "temp_c": int(float(parts[5])),
            "power_w": round(float(parts[6]), 1),
        }
    except Exception:
        return {"available": False}


def get_system_snapshot() -> dict[str, Any]:
    gpu = get_gpu_telemetry()
    ram_total_gb = None
    ram_avail_gb = None
    try:
        if Path("/proc/meminfo").exists():
            kv = {}
            for ln in Path("/proc/meminfo").read_text().splitlines():
                if ":" in ln:
                    k, v = ln.split(":", 1)
                    kv[k.strip()] = int(v.strip().split()[0])
            ram_total_gb = round(kv.get("MemTotal", 0) / (1024 * 1024), 1)
            ram_avail_gb = round(kv.get("MemAvailable", 0) / (1024 * 1024), 1)
    except Exception:
        pass

    du = shutil.disk_usage(str(Path.home()))
    return {
        "os": platform.system(),
        "hostname": platform.node(),
        "gpu": gpu,
        "ram_total_gb": ram_total_gb,
        "ram_avail_gb": ram_avail_gb,
        "disk_free_gb": round(du.free / (1024 ** 3), 1),
        "disk_total_gb": round(du.total / (1024 ** 3), 1),
    }


def list_active_timers() -> list[dict[str, Any]]:
    now = time.time()
    out = []
    with _LOCK:
        remaining = []
        for t in _TIMERS:
            rem = t["end_ts"] - now
            if rem <= 0:
                _FIRED_ALERTS.append({
                    "id": t["id"],
                    "label": t["label"],
                    "message": f"Atención, ha terminado tu temporizador: {t['label']}.",
                    "fired_at": now,
                })
            else:
                remaining.append(t)
                out.append({
                    "id": t["id"],
                    "label": t["label"],
                    "remaining_s": int(math.ceil(rem)),
                    "total_s": t["total_s"],
                })
        _TIMERS[:] = remaining
    return out


def pop_fired_alerts() -> list[dict[str, Any]]:
    list_active_timers()
    with _LOCK:
        alerts = list(_FIRED_ALERTS)
        _FIRED_ALERTS.clear()
        return alerts


def cancel_timer_by_id(tid: int) -> bool:
    with _LOCK:
        before = len(_TIMERS)
        _TIMERS[:] = [t for t in _TIMERS if t["id"] != tid]
        return len(_TIMERS) < before


def delete_note_by_id(nid: int) -> bool:
    with _LOCK:
        notes = _load_notes()
        new_notes = [n for n in notes if n.get("id") != nid]
        if len(new_notes) != len(notes):
            _save_notes(new_notes)
            return True
        return False


def get_notes() -> list[dict[str, Any]]:
    with _LOCK:
        return _load_notes()


# --- Calculadora segura vía AST ---
_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _safe_eval(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        left = _safe_eval(node.left)
        right = _safe_eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 1000:
            raise ValueError("Exponente demasiado grande")
        return _OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_safe_eval(node.operand))
    raise ValueError("Operación no permitida")


# --- Definición OpenAI Tools para Qwen 4 / llama.cpp ---
OPENAI_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "obtener_hora_fecha",
            "description": "Devuelve la hora y fecha local actual en español.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "estado_sistema",
            "description": "Lee el estado real del ordenador local: temperatura de la GPU, memoria VRAM usada y libre, consumo eléctrico, RAM disponible y disco libre.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "crear_temporizador",
            "description": "Crea una cuenta atrás / temporizador real que avisará por voz cuando termine.",
            "parameters": {
                "type": "object",
                "properties": {
                    "minutos": {"type": "integer", "description": "Minutos del temporizador (0 si solo son segundos)."},
                    "segundos": {"type": "integer", "description": "Segundos adicionales del temporizador."},
                    "etiqueta": {"type": "string", "description": "Nombre corto del temporizador, p. ej. 'café' o 'horno'."},
                },
                "required": ["etiqueta"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "listar_temporizadores",
            "description": "Muestra cuánto tiempo queda en los temporizadores activos.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "agregar_nota",
            "description": "Guarda una nota o recordatorio en la lista local persistente del usuario.",
            "parameters": {
                "type": "object",
                "properties": {
                    "texto": {"type": "string", "description": "Contenido de la nota o tarea."},
                },
                "required": ["texto"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "leer_notas",
            "description": "Lee todas las notas o tareas guardadas por el usuario.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calcular",
            "description": "Evalúa una operación matemática aritmética exacta.",
            "parameters": {
                "type": "object",
                "properties": {
                    "expresion": {"type": "string", "description": "Expresión matemática como '125 * 4 + 18'."},
                },
                "required": ["expresion"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "consultar_clima",
            "description": "Consulta el tiempo actual en una ciudad usando wttr.in (solo si el usuario pregunta explícitamente por el clima).",
            "parameters": {
                "type": "object",
                "properties": {
                    "ciudad": {"type": "string", "description": "Nombre de la ciudad, ej. Madrid, Valencia, Barcelona."},
                },
                "required": ["ciudad"],
            },
        },
    },
]


def execute_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    global _TIMER_SEQ
    try:
        if name == "obtener_hora_fecha":
            now = dt.datetime.now()
            return {
                "hora": now.strftime("%H:%M"),
                "fecha": f"{DIAS_ES[now.weekday()]} {now.day} de {MESES_ES[now.month]} de {now.year}",
            }

        if name == "estado_sistema":
            return get_system_snapshot()

        if name == "crear_temporizador":
            mins = max(0, int(args.get("minutos") or 0))
            secs = max(0, int(args.get("segundos") or 0))
            total = mins * 60 + secs
            if total <= 0:
                total = 60
            etiqueta = str(args.get("etiqueta") or "Temporizador").strip()[:80]
            with _LOCK:
                _TIMER_SEQ += 1
                tid = _TIMER_SEQ
                _TIMERS.append({
                    "id": tid,
                    "label": etiqueta,
                    "total_s": total,
                    "end_ts": time.time() + total,
                })
            return {"ok": True, "id": tid, "etiqueta": etiqueta, "total_segundos": total}

        if name == "listar_temporizadores":
            return {"temporizadores": list_active_timers()}

        if name == "agregar_nota":
            texto = str(args.get("texto") or "").strip()
            if not texto:
                return {"ok": False, "error": "Nota vacía"}
            with _LOCK:
                notes = _load_notes()
                nid = max((n.get("id", 0) for n in notes), default=0) + 1
                item = {
                    "id": nid,
                    "texto": texto,
                    "creada": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
                }
                notes.append(item)
                _save_notes(notes)
            return {"ok": True, "nota": item, "total_notas": len(notes)}

        if name == "leer_notas":
            return {"notas": get_notes()}

        if name == "calcular":
            expr = str(args.get("expresion") or "").replace(",", ".").strip()
            tree = ast.parse(expr, mode="eval")
            val = _safe_eval(tree.body)
            if isinstance(val, float) and val.is_integer():
                val = int(val)
            elif isinstance(val, float):
                val = round(val, 4)
            return {"expresion": expr, "resultado": val}

        if name == "consultar_clima":
            ciudad = str(args.get("ciudad") or "Madrid").strip()
            url = f"https://wttr.in/{urllib.parse.quote(ciudad)}?format=j1"
            req = urllib.request.Request(url, headers={"User-Agent": "curl/8.0"})
            with urllib.request.urlopen(req, timeout=5) as r:
                data = json.loads(r.read().decode("utf-8"))
            cc = data["current_condition"][0]
            return {
                "ciudad": ciudad,
                "temp_c": cc.get("temp_C"),
                "sensacion_c": cc.get("FeelsLikeC"),
                "humedad_pct": cc.get("humidity"),
                "viento_kmh": cc.get("windspeedKmph"),
                "estado": (cc.get("weatherDesc") or [{}])[0].get("value", ""),
            }

        return {"ok": False, "error": f"Herramienta desconocida: {name}"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
