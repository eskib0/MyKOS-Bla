#!/usr/bin/env python3
"""
MyKOS-Bla · Bootstrap portable de binarios C++ (llama.cpp + speech.cpp) y modelos.
Permite clonar el repositorio y arrancar sin tener llama.cpp ni speech.cpp instalados.
Zero dependencias externas (solo biblioteca estándar de Python 3).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent


def resolve_state_dir() -> Path:
    custom = os.environ.get("MYKOS_BLA_HOME", "").strip()
    if custom:
        return Path(custom).expanduser().resolve()
    if os.access(ROOT, os.W_OK):
        return ROOT
    if platform.system() == "Windows":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return (base / "MyKOS-Bla").resolve()
    base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return (base / "mykos-bla").resolve()


STATE_DIR = resolve_state_dir()
BIN_DIR = STATE_DIR / "bin"
LLAMA_DIR = BIN_DIR / "llama"
SPEECH_DIR = BIN_DIR / "speech"
MODELS_DIR = STATE_DIR / "models"

USER_AGENT = "MyKOS-Bla-Bootstrap/1.0"

# Versiones pineadas y checksums SHA-256 oficiales (protección cadena de suministro)
LLAMA_RELEASE_TAG = "b13171"
LLAMA_ASSET_SHA256 = {
    f"llama-{LLAMA_RELEASE_TAG}-bin-ubuntu-vulkan-x64.tar.gz": "40233e459624654c2d05cc4e43df51c3072be4ac255e3d83e69380fe1a2708b0",
    f"llama-{LLAMA_RELEASE_TAG}-bin-ubuntu-x64.tar.gz": "9dfd06783e12d2d03db426fa77497f380acea847b8b3ce1c24b9d6b11b401e9b",
    f"llama-{LLAMA_RELEASE_TAG}-bin-win-vulkan-x64.zip": "71436f810fce3195ce5f90603184cc14da31f5401c60d1624ef8c723ff74a0cd",
    f"llama-{LLAMA_RELEASE_TAG}-bin-win-cpu-x64.zip": "5d91f747a77f5418ba825ec7f6b7a51c31fdbada720a51ad6ba3c3982525fbef",
    f"llama-{LLAMA_RELEASE_TAG}-bin-macos-arm64.tar.gz": "2aabc6be47f7287c30c734c6af2118a765b8e1db17bde84af3a34c134561d84b",
    f"llama-{LLAMA_RELEASE_TAG}-bin-macos-x64.tar.gz": "bae9cd399cb4d676a85c736edbc7c0ef4e186a5be615efd0b8d17bdaaff04b86",
}

SPEECH_RELEASE_TAG = "v0.16.0"
SPEECH_ASSET_SHA256 = {
    "speech-0.16.0-linux-x64-vulkan.zip": "648ca4fc78330e371d146bf29ea830a2f40a2d6835d3813749b17be00f5c30e2",
    "speech-0.16.0-linux-x64-cpu.zip": "b6dc6d57304e4cafdcef8ffcea8b66b461200bbbb4f6492da6e35fad3f7d1c67",
    "speech-0.16.0-windows-x64-vulkan.zip": "b659f3cefd35909c14749cb8f7fff4c75550dd4bd510e0954d0b8393412e6e03",
    "speech-0.16.0-macos-arm64-metal.zip": "1b497df376b99171ad392009ba8dcd8cc76e6a8ef5443b4e1bed6d043c8cc6b8",
}

# Modelos recomendados según RAM/VRAM del usuario
MODEL_PRESETS = {
    "qwen4-35b-a3b": {
        "name": "Qwen 4 35B-A3B (Q4_K_M · MoE 3B activos)",
        "hint": "Ideal para 8 GB VRAM + 32/64 GB RAM (usa --cpu-moe -> ~2,9 GiB VRAM · ~44 tok/s)",
        "local_candidates": [
            Path.home() / ".cache" / "huggingface" / "hub" / "models--ggml-org--Qwen4-35B-A3B-GGUF" / "snapshots" / "d41263c4956a3c8eaec6b6f3b7139b0f82fb7f2e" / "Qwen4-35B-A3B-Q4_K_M-00001-of-00003.gguf",
            Path.home() / "models" / "qwen4-35b-a3b-q4_K_M.gguf",
            MODELS_DIR / "qwen4-35b-a3b-q4_K_M.gguf",
        ],
        "extra_args": ["--cpu-moe", "--ctx-size", "8192", "-fa", "on", "-ctk", "q4_0", "-ctv", "q4_0", "-b", "1024", "-ub", "256", "--reasoning-budget", "0"],
    },
    "qwen3-4b-compact": {
        "name": "Modelo compacto 4B GGUF (para 8 GB VRAM + 16 GB RAM)",
        "hint": "Cabe entero en GPU sin necesitar 32+ GB de RAM del sistema",
        "local_candidates": [
            MODELS_DIR / "qwen3-4b-q4_k_m.gguf",
        ],
        "hf_url": "https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/bc640142c66e1fdd12af0bd68f40445458f3869b/Qwen3-4B-Q4_K_M.gguf",
        "sha256": "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5",
        "filename": "qwen3-4b-q4_k_m.gguf",
        "extra_args": ["-ngl", "99", "--ctx-size", "8192"],
    },
}


def _http_json(url: str, timeout: int = 20):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _download_file(url: str, dst: Path, label: str = "", expected_sha256: Optional[str] = None) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    print(f"⬇️  Descargando {label or dst.name}...", flush=True)
    hasher = hashlib.sha256()
    try:
        with urllib.request.urlopen(req, timeout=60) as resp, open(tmp, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            last_pct = -1
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                out.write(chunk)
                hasher.update(chunk)
                done += len(chunk)
                if total > 0:
                    pct = int(done * 100 / total)
                    if pct >= last_pct + 10 or pct == 100:
                        print(f"   {pct:3d}% ({done/1e6:.1f} / {total/1e6:.1f} MB)", flush=True)
                        last_pct = pct
        actual_sha = hasher.hexdigest().lower()
        if expected_sha256:
            exp = expected_sha256.lower().removeprefix("sha256:")
            if not hmac.compare_digest(actual_sha, exp):
                tmp.unlink(missing_ok=True)
                raise RuntimeError(
                    f"SHA-256 inválido para {dst.name}: esperado {exp}, obtenido {actual_sha}"
                )
            print(f"   🔐 SHA-256 verificado ({actual_sha[:12]}...)", flush=True)
        tmp.replace(dst)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return dst


def _is_within_dir(base: Path, target: Path) -> bool:
    try:
        target.resolve().relative_to(base.resolve())
        return True
    except ValueError:
        return False


def _extract_tar_memberwise(tf: tarfile.TarFile, base: Path) -> None:
    """Extracción miembro a miembro segura frente a escapes por symlink en varias etapas (<3.12)."""
    for member in tf.getmembers():
        if member.isdev() or member.isfifo():
            raise RuntimeError(f"Entrada especial no permitida en tar: {member.name}")
        target = (base / member.name).resolve()
        if not _is_within_dir(base, target) or not _is_within_dir(base, target.parent):
            raise RuntimeError(f"Path traversal detectado en tar: {member.name}")
        if member.issym() or member.islnk():
            link_target = (target.parent / member.linkname).resolve() if member.issym() else (base / member.linkname).resolve()
            if not _is_within_dir(base, link_target):
                raise RuntimeError(f"Enlace fuera de destino en tar: {member.name} -> {member.linkname}")
        tf.extract(member, base)


def _extract_archive(archive: Path, dst_dir: Path) -> None:
    dst_dir.mkdir(parents=True, exist_ok=True)
    base = dst_dir.resolve()
    name = archive.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive, "r") as zf:
            for info in zf.infolist():
                if stat.S_ISLNK(info.external_attr >> 16):
                    raise RuntimeError(f"Entrada symlink no permitida en zip: {info.filename}")
                target = (base / info.filename).resolve()
                if not _is_within_dir(base, target):
                    raise RuntimeError(f"Path traversal detectado en zip: {info.filename}")
            zf.extractall(base)
    elif name.endswith(".tar.gz") or name.endswith(".tgz"):
        with tarfile.open(archive, "r:gz") as tf:
            if hasattr(tarfile, "data_filter"):
                tf.extractall(base, filter="data")
            else:
                _extract_tar_memberwise(tf, base)
    else:
        raise RuntimeError(f"Formato no soportado: {archive}")


def _make_executable(path: Path) -> None:
    if platform.system() != "Windows" and path.exists():
        path.chmod(0o755)


def _configure_stdio_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _find_nvidia_smi() -> Optional[str]:
    found = shutil.which("nvidia-smi")
    if found:
        return found
    if platform.system() == "Windows":
        for cand in (
            Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvidia-smi.exe",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "NVIDIA Corporation" / "NVSMI" / "nvidia-smi.exe",
        ):
            if cand.exists():
                return str(cand)
    return None


def _bin_env_for_dir(bin_dir: Path) -> dict:
    env: dict[str, str] = {}
    sys_name = platform.system()
    if sys_name == "Linux":
        env["LD_LIBRARY_PATH"] = f"{bin_dir}:{os.environ.get('LD_LIBRARY_PATH', '')}".rstrip(":")
    elif sys_name == "Windows":
        env["PATH"] = f"{bin_dir};{os.environ.get('PATH', '')}".rstrip(";")
    return env


def detect_hardware() -> dict:
    sys_name = platform.system().lower()
    arch = platform.machine().lower()
    has_nvidia = _find_nvidia_smi() is not None
    has_vulkan = False
    if sys_name == "linux":
        has_vulkan = any(
            Path(p).exists()
            for p in (
                "/usr/lib/x86_64-linux-gnu/libvulkan.so.1",
                "/usr/lib/libvulkan.so.1",
                "/usr/lib64/libvulkan.so.1",
            )
        )
    elif sys_name == "windows":
        has_vulkan = True
    return {
        "os": sys_name,
        "arch": arch,
        "has_nvidia": has_nvidia,
        "has_vulkan": has_vulkan,
    }


def _find_in_tree(base: Path, names: tuple[str, ...]) -> Optional[Path]:
    if not base.exists():
        return None
    for p in base.rglob("*"):
        if p.is_file() and p.name in names:
            return p
    return None


def find_existing_llama_server(prefer_portable: bool = False) -> Optional[tuple[Path, dict]]:
    """Localiza llama-server portable en ./bin/llama o en rutas conocidas del sistema."""
    exe_names = ("llama-server.exe",) if platform.system() == "Windows" else ("llama-server",)
    portable = _find_in_tree(LLAMA_DIR, exe_names)
    if portable:
        return portable, _bin_env_for_dir(portable.parent)

    if prefer_portable:
        return None

    # Ruta conocida de Ollama en Linux con backends CUDA v13 + Zen4 (probada con Qwen 4)
    if platform.system() == "Linux":
        ollama_llama = Path("/usr/local/lib/ollama/llama-server")
        if ollama_llama.exists():
            cuda_so = Path("/usr/local/lib/ollama/cuda_v13/libggml-cuda.so")
            env = {}
            if cuda_so.exists():
                env["GGML_BACKEND_PATH"] = str(cuda_so)
                env["LD_LIBRARY_PATH"] = "/usr/local/lib/ollama/cuda_v13:/usr/local/lib/ollama"
            return ollama_llama, env

    which_srv = shutil.which("llama-server")
    if which_srv:
        p = Path(which_srv)
        return p, _bin_env_for_dir(p.parent)
    return None


def ensure_llama_server(prefer_portable: bool = False) -> tuple[Path, dict]:
    found = find_existing_llama_server(prefer_portable=prefer_portable)
    if found:
        print(f"✅ llama-server listo: {found[0]}", flush=True)
        return found

    hw = detect_hardware()
    tag = LLAMA_RELEASE_TAG
    print(f"🔎 Descargando release verificada de ggml-org/llama.cpp ({tag})...", flush=True)

    # Selección automática de plataforma (Vulkan funciona en NVIDIA/AMD/Intel sin toolkit CUDA)
    patterns = []
    if hw["os"] == "linux" and hw["arch"] in ("x86_64", "amd64"):
        if hw["has_vulkan"]:
            patterns.append(f"llama-{tag}-bin-ubuntu-vulkan-x64.tar.gz")
        patterns.append(f"llama-{tag}-bin-ubuntu-x64.tar.gz")
    elif hw["os"] == "windows":
        patterns.extend([
            f"llama-{tag}-bin-win-vulkan-x64.zip",
            f"llama-{tag}-bin-win-cpu-x64.zip",
        ])
    elif hw["os"] == "darwin":
        if "arm" in hw["arch"] or "aarch64" in hw["arch"]:
            patterns.append(f"llama-{tag}-bin-macos-arm64.tar.gz")
        patterns.append(f"llama-{tag}-bin-macos-x64.tar.gz")

    chosen = next((p for p in patterns if p in LLAMA_ASSET_SHA256), None)
    if not chosen:
        raise RuntimeError(f"No hay binario verificado de llama.cpp {tag} para {hw}.")

    url = f"https://github.com/ggml-org/llama.cpp/releases/download/{tag}/{chosen}"
    archive = LLAMA_DIR / chosen
    _download_file(url, archive, f"llama.cpp {tag} ({chosen})", expected_sha256=LLAMA_ASSET_SHA256[chosen])
    _extract_archive(archive, LLAMA_DIR)
    archive.unlink(missing_ok=True)

    exe_names = ("llama-server.exe",) if hw["os"] == "windows" else ("llama-server",)
    srv = _find_in_tree(LLAMA_DIR, exe_names)
    if not srv:
        raise RuntimeError("Se extrajo llama.cpp pero no se encontró el binario llama-server.")
    _make_executable(srv)
    env = _bin_env_for_dir(srv.parent)
    print(f"✅ llama.cpp {tag} instalado de forma portable en {srv}", flush=True)
    return srv, env


def find_existing_speech(prefer_portable: bool = False) -> Optional[Path]:
    exe_names = ("speech.exe",) if platform.system() == "Windows" else ("speech",)
    portable = _find_in_tree(SPEECH_DIR, exe_names)
    if portable:
        return portable
    if prefer_portable:
        return None
    local_bin = Path.home() / ".local" / "bin" / ("speech.exe" if platform.system() == "Windows" else "speech")
    if local_bin.exists():
        return local_bin
    w = shutil.which("speech")
    return Path(w) if w else None


def ensure_speech(prefer_portable: bool = False) -> Path:
    found = find_existing_speech(prefer_portable=prefer_portable)
    if found:
        print(f"✅ speech.cpp listo: {found}", flush=True)
        return found

    hw = detect_hardware()
    tag = SPEECH_RELEASE_TAG
    ver = tag.lstrip("v")
    print(f"🔎 Descargando release verificada de nyosegawa/speech.cpp ({tag})...", flush=True)

    patterns = []
    if hw["os"] == "linux":
        if hw["has_vulkan"]:
            patterns.append(f"speech-{ver}-linux-x64-vulkan.zip")
        patterns.append(f"speech-{ver}-linux-x64-cpu.zip")
    elif hw["os"] == "windows":
        patterns.append(f"speech-{ver}-windows-x64-vulkan.zip")
    elif hw["os"] == "darwin":
        patterns.append(f"speech-{ver}-macos-arm64-metal.zip")

    chosen = next((p for p in patterns if p in SPEECH_ASSET_SHA256), None)
    if not chosen:
        raise RuntimeError(f"No hay binario verificado de speech.cpp {tag} para {hw}.")

    url = f"https://github.com/nyosegawa/speech.cpp/releases/download/{tag}/{chosen}"
    archive = SPEECH_DIR / chosen
    _download_file(url, archive, f"speech.cpp {tag} ({chosen})", expected_sha256=SPEECH_ASSET_SHA256[chosen])
    _extract_archive(archive, SPEECH_DIR)
    archive.unlink(missing_ok=True)

    exe_names = ("speech.exe",) if hw["os"] == "windows" else ("speech",)
    exe = _find_in_tree(SPEECH_DIR, exe_names)
    if not exe:
        raise RuntimeError("Se extrajo speech.cpp pero no se encontró el binario speech.")
    _make_executable(exe)
    print(f"✅ speech.cpp {tag} instalado de forma portable en {exe}", flush=True)
    return exe


def ensure_speech_models(speech_bin: Path) -> None:
    """Asegura que silero-vad, qwen3-asr-0.6b y qwen3-tts-0.6b estén descargados."""
    env = os.environ.copy()
    env.update(_bin_env_for_dir(speech_bin.parent))
    for model_id in ("silero-vad", "qwen3-asr-0.6b", "qwen3-tts-0.6b"):
        print(f"🔊 Verificando modelo de voz '{model_id}'...", flush=True)
        subprocess.run([str(speech_bin), "pull", model_id], env=env, check=True)


def resolve_llm_model(explicit_path: Optional[str] = None) -> tuple[Path, list[str]]:
    if explicit_path:
        p = Path(explicit_path).expanduser().resolve()
        if not p.exists():
            raise FileNotFoundError(f"No existe el modelo GGUF: {p}")
        extra = ["--cpu-moe", "--ctx-size", "8192", "-fa", "on", "-ctk", "q4_0", "-ctv", "q4_0", "-b", "1024", "-ub", "256", "--reasoning-budget", "0"] if "qwen4" in p.name.lower() or "35b" in p.name.lower() else ["-ngl", "99", "--ctx-size", "8192"]
        return p, extra

    # Buscar Qwen 4 35B-A3B local primero
    for cand in MODEL_PRESETS["qwen4-35b-a3b"]["local_candidates"]:
        if cand.exists():
            return cand, list(MODEL_PRESETS["qwen4-35b-a3b"]["extra_args"])

    # Buscar cualquier .gguf dentro de ./models/
    if MODELS_DIR.exists():
        ggufs = sorted(MODELS_DIR.glob("*.gguf"))
        if ggufs:
            return ggufs[0], ["-ngl", "99", "--ctx-size", "8192"]

    # Descargar modelo compacto por defecto si el usuario clonó el repo desde cero
    compact = MODEL_PRESETS["qwen3-4b-compact"]
    dst = MODELS_DIR / compact["filename"]
    _download_file(compact["hf_url"], dst, compact["name"], expected_sha256=compact.get("sha256"))
    return dst, list(compact["extra_args"])


def has_local_llm_model(explicit_path: Optional[str] = None) -> bool:
    if explicit_path:
        return Path(explicit_path).expanduser().exists()
    for cand in MODEL_PRESETS["qwen4-35b-a3b"]["local_candidates"]:
        if cand.exists():
            return True
    if MODELS_DIR.exists() and any(MODELS_DIR.glob("*.gguf")):
        return True
    return False


def is_bootstrapped(prefer_portable: bool = False, model_path: Optional[str] = None) -> bool:
    if find_existing_llama_server(prefer_portable=prefer_portable) is None:
        return False
    if find_existing_speech(prefer_portable=prefer_portable) is None:
        return False
    if not has_local_llm_model(model_path):
        return False
    return True


def _has_phonon_ready() -> bool:
    is_win = platform.system() == "Windows"
    venv_sub = ("Scripts", "python.exe") if is_win else ("bin", "python")
    cands = [
        STATE_DIR / ".venv" / venv_sub[0] / venv_sub[1],
        ROOT / ".venv" / venv_sub[0] / venv_sub[1],
        Path.home() / ".config" / "VoiceStudio" / "runtime" / "project" / ".venv" / "bin" / "python",
        Path(sys.executable),
    ]
    kw = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if is_win and getattr(subprocess, "CREATE_NO_WINDOW", 0) else {}
    for py in cands:
        if not py.exists():
            continue
        try:
            r = subprocess.run([str(py), "-c", "import ptts"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, **kw)
            if r.returncode == 0:
                return True
        except Exception:
            pass
    return False


def ensure_phonon_venv() -> None:
    """Instala opcionalmente ptts (Phonon-40M-ES · 24 voces ES en CPU, sin PyTorch) en STATE_DIR/.venv."""
    if _has_phonon_ready():
        print("✅ Phonon-40M-ES (ptts · 24 voces ES · 0 VRAM) disponible.", flush=True)
        return
    is_win = platform.system() == "Windows"
    venv_dir = STATE_DIR / ".venv"
    venv_py = venv_dir / ("Scripts" if is_win else "bin") / ("python.exe" if is_win else "python")
    try:
        print("🎙️ Preparando entorno ligero para Phonon-40M-ES (24 voces ES en CPU · 0 VRAM)...", flush=True)
        if not venv_py.exists():
            subprocess.run([sys.executable, "-m", "venv", str(venv_dir)], check=True, timeout=60)
        subprocess.run([str(venv_py), "-m", "pip", "install", "--quiet", "ptts==0.6.0"], check=True, timeout=180)
        print("✅ Phonon-40M-ES instalado correctamente.", flush=True)
    except Exception as exc:
        print(f"   ℹ️ Phonon-40M-ES opcional omitido ({exc}); se usará Qwen3-TTS integrado en speech.cpp.", flush=True)


def bootstrap_all(prefer_portable: bool = False, model_path: Optional[str] = None, skip_speech_pull: bool = False) -> dict:
    llama_bin, llama_env = ensure_llama_server(prefer_portable=prefer_portable)
    speech_bin = ensure_speech(prefer_portable=prefer_portable)
    if not skip_speech_pull:
        ensure_speech_models(speech_bin)
        ensure_phonon_venv()
    gguf_path, gguf_args = resolve_llm_model(model_path)
    return {
        "state_dir": str(STATE_DIR),
        "llama_bin": str(llama_bin),
        "llama_env": llama_env,
        "speech_bin": str(speech_bin),
        "speech_env": _bin_env_for_dir(speech_bin.parent),
        "gguf_path": str(gguf_path),
        "gguf_args": gguf_args,
    }


if __name__ == "__main__":
    _configure_stdio_utf8()
    portable_flag = "--portable" in sys.argv
    if "--check" in sys.argv:
        sys.exit(0 if is_bootstrapped(prefer_portable=portable_flag) else 1)
    cfg = bootstrap_all(prefer_portable=portable_flag)
    print("\n✨ Bootstrap completado:")
    print(json.dumps(cfg, indent=2, ensure_ascii=False))
