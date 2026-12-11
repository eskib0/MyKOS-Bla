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
import re
import shlex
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
AUDIT_LOG_FILE = DATA_DIR / "shell_audit.log"

_LOCK = threading.Lock()
_TIMERS: list[dict[str, Any]] = []
_FIRED_ALERTS: list[dict[str, Any]] = []
_TIMER_SEQ = 0
_PENDING_CMDS: list[dict[str, Any]] = []
_SHELL_HISTORY: list[dict[str, Any]] = []
_CMD_SEQ = 0

# --- Seguridad Terminal Local de MyKOS-Bla (3 niveles: Verde / Ámbar / Rojo) ---
_RED_PATTERNS = [
    re.compile(r"(?:^|[;&|(\s`{])(sudo|su|pkexec|doas)(?:\s|$|[)`};&|])", re.I),
    re.compile(r"\brm\s+-[a-z]*r[a-z]*f|\brm\s+-[a-z]*f[a-z]*r|\brm\s+-rf\b|\brm\s+-fr\b", re.I),
    re.compile(r"\b(mkfs(?:\.\w+)?|dd|shred|wipefs|fdisk|parted|sfdisk)\b", re.I),
    re.compile(r"\b(shutdown|reboot|poweroff|halt)\b|systemctl\s+(poweroff|reboot|halt)", re.I),
    re.compile(r"\b(chmod|chown)\b.*(?:\s--recursive\b|\s-[a-zA-Z]*R)", re.I),
    re.compile(r":\(\)\s*\{|>\s*/dev/(sd|nvme|hd)", re.I),
    re.compile(r"\b(curl|wget)\b.*\|\s*(sh|bash|zsh|python\d*)", re.I),
    re.compile(r"\bshutil\.rmtree\s*\(", re.I),
    re.compile(
        r"(?:^|[/\s\"'=])\.(?:ssh|gnupg|aws|kube)(?:$|[/\s\"'])"
        r"|(?:^|[/\s\"'=])(?:\.docker/config\.json|\.netrc|\.git-credentials|\.npmrc|\.pypirc|\.pgpass|\.my\.cnf)(?:$|[/\s\"'])"
        r"|(?:^|[/\s\"'=])\.config/(?:gh/hosts\.yml|gcloud|rclone)(?:$|[/\s\"'])"
        r"|(?:^|[/\s\"'=])\.(?:bash_history|zsh_history|history)(?:$|[/\s\"'])"
        r"|/etc/(?:shadow|gshadow|sudoers)\b"
        r"|\b(?:id_rsa|id_ed25519|id_ecdsa|id_dsa|authorized_keys)\b"
        r"|(?:^|[/\s\"'=])\.env(?:\.[a-z0-9_.-]+)?(?=$|[/\s\"'])",
        re.I,
    ),
]

_SHELL_META_RE = re.compile(r"[;&|`$><\n\r]")

_GREEN_BINARIES = {
    "nvidia-smi", "ps", "free", "df", "uptime", "uname", "ls", "pwd", "whoami",
    "hostname", "date", "cal", "sensors", "lscpu", "lsblk", "lsusb", "lspci",
    "ss", "du", "wc", "head", "tail", "find", "grep", "rg", "which",
    "whereis", "file", "stat", "cat", "top", "nproc",
}
_GREEN_GIT_ALWAYS_RO = {"status", "log", "diff", "show", "rev-parse"}
_GREEN_GIT_BRANCH_RO_FLAGS = {"-a", "--all", "-r", "--remotes", "-v", "-vv", "--verbose", "--show-current", "--list"}
_GREEN_IP_OBJECTS = {"addr", "address", "a", "link", "l", "route", "r", "neigh", "n", "rule"}
_GREEN_IP_RO_ACTIONS = {"show", "list", "ls", "get"}
_GREEN_SYSTEMCTL_SUBS = {"status", "is-active", "list-units", "list-timers"}
_GREEN_PACTL_SUBS = {"get-sink-volume", "get-sink-mute", "get-default-sink", "list", "info"}
_GREEN_WPCTL_SUBS = {"get-volume", "status"}
_FIND_WRITE_FLAGS = {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprint0", "-fprintf", "-fls"}
_FILE_READER_BINS = {"cat", "head", "tail", "grep", "rg", "find", "stat", "file", "wc"}


def _resolve_rm_target(raw: str) -> Path:
    """Resuelve un objetivo de rm respecto al cwd real ($HOME) expandiendo ~/$HOME y quitando glob final."""
    home = Path.home().resolve()
    s = raw.strip()
    s = s.replace("${HOME}", str(home)).replace("$HOME", str(home))
    while s.endswith("/*") or s.endswith("/**") or s.endswith("/.*"):
        s = s[: s.rfind("/")] or "/"
    if s == "~":
        return home
    if s.startswith("~/"):
        s = str(home / s[2:])
    p = Path(s)
    if not p.is_absolute():
        p = home / p
    return p.resolve(strict=False)


def _has_destructive_rm(cmd: str) -> bool:
    """Detecta rm destructivo por tokens aunque haya wrappers (env -i/-S) o flags separadas/largas."""
    home = Path.home().resolve()
    root = Path("/")
    normalized = re.sub(r"\$\(|[`(){}]", " ; ", cmd)
    for seg in re.split(r"[;\n&|]+", normalized):
        seg = seg.strip()
        if not seg:
            continue
        try:
            toks = shlex.split(seg)
        except ValueError:
            toks = seg.split()
        if not toks:
            continue
        i = 0
        while i < len(toks):
            base_tok = Path(toks[i]).name
            if base_tok in ("env", "command", "nohup", "nice", "ionice"):
                i += 1
                while i < len(toks) and toks[i].startswith("-"):
                    flag = toks[i]
                    i += 1
                    if flag == "--":
                        break
                    if base_tok == "env" and (flag in ("-S", "--split-string") or flag.startswith("--split-string=")):
                        split_arg = flag.split("=", 1)[1] if "=" in flag else (toks[i] if i < len(toks) else "")
                        if "=" not in flag and i < len(toks):
                            i += 1
                        try:
                            expanded = shlex.split(split_arg)
                        except ValueError:
                            expanded = split_arg.split()
                        toks = toks[:i] + expanded + toks[i:]
                        break
                    if flag in ("-u", "-C", "-n", "-c", "--unset", "--chdir"):
                        i += 1
                continue
            if "=" in toks[i] and not toks[i].startswith("-"):
                i += 1
                continue
            break
        if i >= len(toks) or Path(toks[i]).name != "rm":
            continue
        has_rec = False
        has_force = False
        targets: list[str] = []
        end_opts = False
        for t in toks[i + 1:]:
            if not end_opts and t == "--":
                end_opts = True
                continue
            if not end_opts and t.startswith("--"):
                if t == "--recursive":
                    has_rec = True
                elif t == "--force":
                    has_force = True
            elif not end_opts and t.startswith("-") and len(t) > 1:
                chars = set(t[1:])
                if "r" in chars or "R" in chars:
                    has_rec = True
                if "f" in chars:
                    has_force = True
            else:
                targets.append(t)
        if has_rec and has_force:
            return True
        if has_rec:
            for t in targets:
                if t in ("/", "/*", "~", "~/", "~/*", "~/.*", "$HOME", "$HOME/", "${HOME}", "${HOME}/", ".", "./", "*", ".*", "./*", "./.*"):
                    return True
                resolved = _resolve_rm_target(t)
                if resolved in (root, home):
                    return True
    return False


def _has_hidden_dotpath(args: list[str]) -> bool:
    """Detecta referencias a archivos/carpetas ocultas (dotfiles) en argumentos de lectura."""
    for tok in args:
        if not tok or tok.startswith("-"):
            continue
        # Ignorar patrones simples como '*.py'
        if "*" in tok and "/" not in tok and not tok.startswith("."):
            continue
        for part in tok.replace("\\", "/").split("/"):
            if part.startswith(".") and part not in (".", ".."):
                return True
    return False


def _is_broad_recursive_search(prog: str, tokens: list[str]) -> bool:
    """Evita escaneos recursivos de todo $HOME o / en verde (p. ej. grep -r password ~)."""
    if prog not in ("grep", "rg"):
        return False
    args = tokens[1:]
    is_rec = prog == "rg" or any(
        t == "--recursive" or (t.startswith("-") and not t.startswith("--") and ("r" in t[1:] or "R" in t[1:]))
        for t in args
    )
    if not is_rec:
        return False
    home = Path.home().resolve()
    root = Path("/")
    non_flags = [t for t in args if not t.startswith("-")]
    if len(non_flags) <= 1:
        # Sin ruta explícita -> busca en cwd ($HOME)
        return True
    for target in non_flags[1:]:
        if target in ("~", "~/", "$HOME", "$HOME/", "${HOME}", ".", "./", "/"):
            return True
        if _resolve_rm_target(target) in (home, root):
            return True
    return False


def _is_green_ip(tokens: list[str]) -> bool:
    """Solo permite consultas de lectura con ip (nunca set/add/del/change/replace/flush)."""
    args = tokens[1:]
    idx = 0
    while idx < len(args) and args[idx].startswith("-"):
        idx += 1
    if idx >= len(args):
        return False
    obj = args[idx]
    if obj not in _GREEN_IP_OBJECTS:
        return False
    rest = args[idx + 1:]
    if not rest:
        return True
    return rest[0] in _GREEN_IP_RO_ACTIONS


def _is_green_git(tokens: list[str]) -> bool:
    """Solo permite subcomandos y flags de solo lectura en git."""
    args = tokens[1:]
    idx = 0
    while idx < len(args) and args[idx].startswith("-"):
        flag = args[idx]
        if flag == "-C" and idx + 1 < len(args):
            idx += 2
            continue
        return False
    if idx >= len(args):
        return False
    sub = args[idx]
    rest = args[idx + 1:]
    if any(t == "--output" or t.startswith("--output=") for t in rest):
        return False
    if sub in _GREEN_GIT_ALWAYS_RO:
        return True
    if sub == "branch":
        return all(t in _GREEN_GIT_BRANCH_RO_FLAGS for t in rest)
    if sub == "remote":
        if not rest or all(t in ("-v", "--verbose") for t in rest):
            return True
        return rest[0] in ("show", "get-url")
    return False


def _audit_shell(level: str, command: str, status: str, exit_code: int | None = None, output: str = "") -> dict[str, Any]:
    entry = {
        "ts": dt.datetime.now().strftime("%H:%M:%S"),
        "level": level,
        "command": command,
        "status": status,
        "exit_code": exit_code,
        "output": output[:1200],
    }
    with _LOCK:
        _SHELL_HISTORY.append(entry)
        if len(_SHELL_HISTORY) > 20:
            del _SHELL_HISTORY[:-20]
    try:
        with AUDIT_LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps({**entry, "date": dt.datetime.now().isoformat(timespec="seconds")}, ensure_ascii=False) + "\n")
    except Exception:
        pass
    return entry


def classify_shell_command(command: str) -> tuple[str, str]:
    """Clasifica un comando Linux en 'red' (bloqueado), 'green' (solo lectura auto) o 'amber' (confirmación 1-clic)."""
    cmd = command.strip()
    if not cmd:
        return "red", "Comando vacío."
    stripped_subst = re.sub(r"\$\(|[`(){}]", " ", cmd)
    for pat in _RED_PATTERNS:
        if pat.search(cmd) or pat.search(stripped_subst):
            return "red", "Comando bloqueado por política Nivel Rojo (destructivo, root o credenciales)."
    if _has_destructive_rm(cmd):
        return "red", "Comando bloqueado por política Nivel Rojo (borrado recursivo/forzado con rm)."

    # Si tiene pipes o encadenamientos, pasa a Nivel Ámbar para revisión humana 1-clic
    if _SHELL_META_RE.search(cmd):
        return "amber", "Contiene encadenamiento o redirección; requiere confirmación 1-clic."

    try:
        tokens = shlex.split(cmd)
    except ValueError:
        return "amber", "Sintaxis compleja; requiere confirmación 1-clic."
    if not tokens:
        return "red", "Comando vacío."

    prog = Path(tokens[0]).name
    sub = tokens[1] if len(tokens) > 1 else ""

    if prog in _GREEN_BINARIES:
        # Evitar modificaciones en find (-delete / -exec / -fprint) o top interactivo
        if prog == "find" and any(t in _FIND_WRITE_FLAGS for t in tokens):
            return "amber", "find con modificación requiere confirmación 1-clic."
        if prog == "top" and "-b" not in tokens:
            return "amber", "top interactivo requiere confirmación."
        if prog in _FILE_READER_BINS and _has_hidden_dotpath(tokens[1:]):
            return "amber", "Lectura de archivos/carpetas ocultas (dotfiles) requiere confirmación 1-clic."
        if _is_broad_recursive_search(prog, tokens):
            return "amber", "Búsqueda recursiva amplia en $HOME o raíz requiere confirmación 1-clic."
        return "green", "Solo lectura (Nivel Verde)."

    if prog == "ip" and _is_green_ip(tokens):
        return "green", "Consulta de red solo lectura (Nivel Verde)."
    if prog == "ping" and ("-c" in tokens):
        return "green", "Ping acotado de solo lectura (Nivel Verde)."
    if prog == "git" and _is_green_git(tokens):
        return "green", "Git solo lectura (Nivel Verde)."
    if prog == "systemctl" and (sub in _GREEN_SYSTEMCTL_SUBS or (sub == "--user" and len(tokens) > 2 and tokens[2] in _GREEN_SYSTEMCTL_SUBS)):
        return "green", "Systemctl consulta (Nivel Verde)."
    if prog == "pactl" and sub in _GREEN_PACTL_SUBS:
        return "green", "Consulta de audio (Nivel Verde)."
    if prog == "wpctl" and sub in _GREEN_WPCTL_SUBS:
        return "green", "Consulta de audio (Nivel Verde)."

    return "amber", "Acción de sistema (Nivel Ámbar · requiere confirmación 1-clic)."


def _run_command_exec(command: str, level: str, use_shell: bool = False) -> dict[str, Any]:
    env = os.environ.copy()
    env.setdefault("DISPLAY", ":0")
    try:
        if use_shell:
            res = subprocess.run(
                ["bash", "-lc", command],
                cwd=str(Path.home()),
                env=env,
                capture_output=True,
                text=True,
                timeout=15,
            )
        else:
            tokens = shlex.split(command)
            res = subprocess.run(
                tokens,
                cwd=str(Path.home()),
                env=env,
                capture_output=True,
                text=True,
                timeout=15,
            )
        combined = ((res.stdout or "") + ("\n" + res.stderr if res.stderr else "")).strip()
        if not combined:
            combined = "(sin salida)"
        if len(combined) > 1800:
            combined = combined[:1800] + "\n...[recortado]"
        _audit_shell(level, command, "ok" if res.returncode == 0 else "error", res.returncode, combined)
        return {
            "ok": res.returncode == 0,
            "level": level,
            "command": command,
            "exit_code": res.returncode,
            "output": combined,
        }
    except subprocess.TimeoutExpired:
        _audit_shell(level, command, "timeout", -1, "Tiempo agotado (15 s)")
        return {"ok": False, "level": level, "command": command, "error": "Tiempo agotado (15 s)"}
    except Exception as exc:
        _audit_shell(level, command, "error", -1, str(exc))
        return {"ok": False, "level": level, "command": command, "error": str(exc)}


def list_pending_commands() -> list[dict[str, Any]]:
    with _LOCK:
        return list(_PENDING_CMDS)


def get_shell_history() -> list[dict[str, Any]]:
    with _LOCK:
        return list(_SHELL_HISTORY)


def approve_pending_command(cmd_id: int) -> dict[str, Any]:
    target = None
    with _LOCK:
        for i, item in enumerate(_PENDING_CMDS):
            if item["id"] == cmd_id:
                target = _PENDING_CMDS.pop(i)
                break
    if not target:
        return {"ok": False, "error": "Comando no encontrado o ya resuelto."}
    # Re-validar por seguridad que nunca sea rojo
    level, reason = classify_shell_command(target["command"])
    if level == "red":
        _audit_shell("red", target["command"], "blocked", -1, reason)
        return {"ok": False, "error": reason}
    # Para xdg-open / apps gráficas, lanzamos desacoplado si es apertura de ventana/URL
    cmd_str = target["command"].strip()
    if cmd_str.startswith("xdg-open "):
        env = os.environ.copy()
        env.setdefault("DISPLAY", ":0")
        subprocess.Popen(["bash", "-lc", cmd_str], cwd=str(Path.home()), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _audit_shell("amber", cmd_str, "ok", 0, "Lanzado en segundo plano.")
        return {"ok": True, "level": "amber", "command": cmd_str, "exit_code": 0, "output": "Acción lanzada correctamente."}
    return _run_command_exec(cmd_str, "amber", use_shell=True)


def reject_pending_command(cmd_id: int) -> bool:
    with _LOCK:
        for i, item in enumerate(_PENDING_CMDS):
            if item["id"] == cmd_id:
                removed = _PENDING_CMDS.pop(i)
                break
        else:
            return False
    _audit_shell("amber", removed["command"], "rejected", None, "Cancelado por el usuario.")
    return True


def get_gpu_and_top_processes() -> dict[str, Any]:
    """Lee procesos reales en GPU (compute + gráficos) y top 5 procesos en RAM/CPU."""
    gpu_procs: list[dict[str, Any]] = []
    try:
        out = subprocess.check_output(["nvidia-smi"], text=True, timeout=3)
        in_procs = False
        for ln in out.splitlines():
            if "Processes:" in ln:
                in_procs = True
                continue
            if in_procs and "MiB" in ln and "|" in ln:
                parts = ln.strip("| ").split()
                if len(parts) >= 6:
                    gpu_procs.append({
                        "pid": parts[3],
                        "type": parts[4],
                        "name": Path(parts[5]).name,
                        "vram": parts[-1],
                    })
    except Exception:
        pass

    top_ram: list[dict[str, Any]] = []
    try:
        out = subprocess.check_output(
            ["ps", "-eo", "pid,comm,%cpu,%mem,rss", "--sort=-rss"],
            text=True,
            timeout=3,
        )
        for ln in out.splitlines()[1:6]:
            parts = ln.split()
            if len(parts) >= 5:
                top_ram.append({
                    "pid": parts[0],
                    "name": parts[1],
                    "cpu_pct": parts[2],
                    "ram_mb": round(int(parts[4]) / 1024),
                })
    except Exception:
        pass
    _audit_shell("green", "nvidia-smi + ps top-ram", "ok", 0, f"{len(gpu_procs)} procs GPU · {len(top_ram)} top RAM")
    return {"gpu_processes": gpu_procs, "top_ram_processes": top_ram}

DIAS_ES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES_ES = [
    "", "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]


def _load_notes() -> list[dict[str, Any]]:
    if not NOTES_FILE.exists():
        return []
    try:
        data = json.loads(NOTES_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        try:
            backup = NOTES_FILE.with_suffix(f".corrupt.{int(time.time())}.json")
            shutil.copy2(NOTES_FILE, backup)
        except Exception:
            pass
        return []


def _save_notes(notes: list[dict[str, Any]]) -> None:
    NOTES_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = NOTES_FILE.with_suffix(".json.tmp")
    payload = json.dumps(notes, indent=2, ensure_ascii=False)
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, NOTES_FILE)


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


def peek_fired_alerts() -> list[dict[str, Any]]:
    list_active_timers()
    with _LOCK:
        return list(_FIRED_ALERTS)


def ack_fired_alerts(alert_ids: list[int]) -> int:
    id_set = {int(x) for x in alert_ids}
    with _LOCK:
        before = len(_FIRED_ALERTS)
        _FIRED_ALERTS[:] = [a for a in _FIRED_ALERTS if a.get("id") not in id_set]
        return before - len(_FIRED_ALERTS)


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
            "name": "procesos_sistema",
            "description": "Lista qué procesos exactos están ocupando memoria VRAM en la RTX 5060 y el top 5 de procesos con más consumo de RAM/CPU.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ejecutar_terminal",
            "description": (
                "Ejecuta un comando Linux de forma segura con 3 niveles: "
                "Nivel Verde (solo lectura: ls, ps, df, free, ss, sensors, git status, find, cat, pactl get-sink-volume) se ejecuta al instante; "
                "Nivel Ámbar (cambiar volumen con pactl, abrir carpetas/apps con xdg-open, crear carpetas, lanzar grabadora NVENC) queda pendiente de aprobación 1-clic en pantalla; "
                "Nivel Rojo (sudo, rm -rf, dd, shutdown, ~/.ssh) se bloquea siempre."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "comando": {"type": "string", "description": "Comando exacto de Linux a ejecutar, p. ej. 'df -h /home' o 'pactl set-sink-volume @DEFAULT_SINK@ 60%'."},
                    "motivo": {"type": "string", "description": "Explicación corta en español de qué hace el comando."},
                },
                "required": ["comando"],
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
    {
        "type": "function",
        "function": {
            "name": "guardar_recuerdo",
            "description": "Guarda un hecho importante, preferencia del usuario o dato en el mini-cerebro Obsidian (data/memoria/*.md) para recordarlo en futuras conversaciones.",
            "parameters": {
                "type": "object",
                "properties": {
                    "titulo": {"type": "string", "description": "Título breve o 'perfil' si es un dato personal/preferencia fija del usuario."},
                    "contenido": {"type": "string", "description": "Texto claro a recordar."},
                    "etiquetas": {"type": "string", "description": "Etiquetas opcionales separadas por comas, ej. 'preferencias, proyecto'."},
                },
                "required": ["titulo", "contenido"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "buscar_recuerdos",
            "description": "Busca en el mini-cerebro Obsidian (data/memoria/*.md) recuerdos, preferencias o conversaciones pasadas.",
            "parameters": {
                "type": "object",
                "properties": {
                    "consulta": {"type": "string", "description": "Palabra clave o tema a buscar en la memoria."},
                },
                "required": ["consulta"],
            },
        },
    },
]

MEMORIA_DIR = Path(__file__).resolve().parent / "data" / "memoria"
DIARIO_DIR = MEMORIA_DIR / "diario"


def _ensure_memory_vault() -> None:
    MEMORIA_DIR.mkdir(parents=True, exist_ok=True)
    DIARIO_DIR.mkdir(parents=True, exist_ok=True)
    perfil = MEMORIA_DIR / "perfil.md"
    if not perfil.exists():
        perfil.write_text("# Perfil y Preferencias\n\n- Asistente: [[MyKOS-Bla]] (100% local)\n", encoding="utf-8")


def save_memory_note(titulo: str, contenido: str, etiquetas: str = "") -> dict[str, Any]:
    _ensure_memory_vault()
    now = dt.datetime.now()
    ts = now.strftime("%Y-%m-%d %H:%M")
    tags = " ".join(f"#{t.strip().lstrip('#').replace(' ', '_')}" for t in etiquetas.split(",") if t.strip())
    is_profile = titulo.strip().lower() in ("perfil", "usuario", "preferencia", "preferencias")
    if is_profile:
        target = MEMORIA_DIR / "perfil.md"
        line = f"- [{ts}] {contenido.strip()}" + (f" {tags}" if tags else "") + "\n"
        with _LOCK:
            with open(target, "a", encoding="utf-8") as f:
                f.write(line)
        return {"ok": True, "archivo": "perfil.md", "guardado": contenido.strip()}

    slug = re.sub(r"[^a-zA-Z0-9áéíóúñÁÉÍÓÚÑ _-]+", "", titulo).strip()[:50] or now.strftime("%Y-%m-%d")
    target = MEMORIA_DIR / f"{slug}.md"
    entry = f"\n## {ts} · {titulo.strip()}\n{contenido.strip()}\n" + (f"\n{tags}\n" if tags else "")
    with _LOCK:
        if not target.exists():
            target.write_text(f"# {titulo.strip()}\n\nVinculado a [[perfil]]\n{entry}", encoding="utf-8")
        else:
            with open(target, "a", encoding="utf-8") as f:
                f.write(entry)
    return {"ok": True, "archivo": target.name, "guardado": contenido.strip()}


def append_conversation_turn(user_text: str, reply_text: str) -> None:
    try:
        _ensure_memory_vault()
        now = dt.datetime.now()
        day_file = DIARIO_DIR / f"{now.strftime('%Y-%m-%d')}.md"
        ts = now.strftime("%H:%M")
        u_clean = " ".join((user_text or "").split())[:220]
        r_clean = " ".join((reply_text or "").split())[:260]
        if not u_clean and not r_clean:
            return
        with _LOCK:
            if not day_file.exists():
                day_file.write_text(f"# Conversaciones {now.strftime('%Y-%m-%d')}\n\n[[perfil]]\n\n", encoding="utf-8")
            with open(day_file, "a", encoding="utf-8") as f:
                f.write(f"- **{ts}** · Usuario: {u_clean} | MyKOS-Bla: {r_clean}\n")
    except Exception:
        pass


def search_memory_notes(consulta: str, max_hits: int = 6) -> dict[str, Any]:
    _ensure_memory_vault()
    terms = [t.lower() for t in re.findall(r"[a-zA-Z0-9áéíóúñÁÉÍÓÚÑ]{2,}", consulta or "")]
    hits: list[dict[str, Any]] = []
    files = sorted(MEMORIA_DIR.rglob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    for fp in files:
        try:
            text = fp.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        rel = str(fp.relative_to(MEMORIA_DIR))
        for line in text.splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            low = s.lower()
            if not terms or any(t in low for t in terms):
                hits.append({"nota": rel, "texto": s[:240]})
                if len(hits) >= max_hits:
                    return {"ok": True, "consulta": consulta, "resultados": hits}
    return {"ok": True, "consulta": consulta, "resultados": hits}


def build_memory_context(max_chars: int = 1400) -> str:
    _ensure_memory_vault()
    chunks: list[str] = []
    perfil = MEMORIA_DIR / "perfil.md"
    if perfil.exists():
        ptxt = perfil.read_text(encoding="utf-8", errors="ignore").strip()
        if ptxt:
            chunks.append(ptxt[:650])
    recent_days = sorted(DIARIO_DIR.glob("*.md"), reverse=True)[:2]
    for df in recent_days:
        lines = [ln.strip() for ln in df.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip().startswith("- ")]
        if lines:
            chunks.append(f"Recientes ({df.stem}):\n" + "\n".join(lines[-4:]))
    joined = "\n\n".join(chunks).strip()
    return joined[:max_chars]


def execute_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    global _TIMER_SEQ, _CMD_SEQ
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

        if name == "guardar_recuerdo":
            titulo = str(args.get("titulo") or "recuerdo").strip()
            contenido = str(args.get("contenido") or "").strip()
            etiquetas = str(args.get("etiquetas") or "").strip()
            if not contenido:
                return {"ok": False, "error": "Contenido vacío"}
            return save_memory_note(titulo, contenido, etiquetas)

        if name == "buscar_recuerdos":
            consulta = str(args.get("consulta") or "").strip()
            return search_memory_notes(consulta)

        if name == "calcular":
            expr = str(args.get("expresion") or "").replace(",", ".").strip()
            tree = ast.parse(expr, mode="eval")
            val = _safe_eval(tree.body)
            if isinstance(val, float) and val.is_integer():
                val = int(val)
            elif isinstance(val, float):
                val = round(val, 4)
            return {"expresion": expr, "resultado": val}

        if name == "procesos_sistema":
            return get_gpu_and_top_processes()

        if name == "ejecutar_terminal":
            cmd = str(args.get("comando") or "").strip()
            motivo = str(args.get("motivo") or "Comando del sistema").strip()[:120]
            level, reason = classify_shell_command(cmd)
            if level == "red":
                _audit_shell("red", cmd, "blocked", -1, reason)
                return {"ok": False, "level": "red", "blocked": True, "error": reason}
            if level == "green":
                return _run_command_exec(cmd, "green", use_shell=False)
            with _LOCK:
                _CMD_SEQ += 1
                item = {
                    "id": _CMD_SEQ,
                    "command": cmd,
                    "reason": motivo,
                    "level": "amber",
                    "created": dt.datetime.now().strftime("%H:%M:%S"),
                }
                _PENDING_CMDS.append(item)
            return {
                "ok": True,
                "pending_approval": True,
                "level": "amber",
                "id": item["id"],
                "command": cmd,
                "mensaje": "Comando de Nivel Ámbar enviado a pantalla para confirmación 1-clic del usuario.",
            }

        if name == "consultar_clima":
            ciudad = str(args.get("ciudad") or "Madrid").strip()
            if not re.fullmatch(r"[\w\s,.'áéíóúüñÁÉÍÓÚÜÑ-]{1,60}", ciudad):
                return {"ok": False, "error": "Nombre de ciudad inválido."}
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
