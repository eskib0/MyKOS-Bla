#!/usr/bin/env python3
"""
MyKOS-Bla · Bootstrap portable de binarios C++ (llama.cpp + speech.cpp) y modelos.
Permite clonar el repositorio y arrancar sin tener llama.cpp ni speech.cpp instalados.
Zero dependencias externas (solo biblioteca estándar de Python 3).
"""

from __future__ import annotations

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
BIN_DIR = ROOT / "bin"
LLAMA_DIR = BIN_DIR / "llama"
SPEECH_DIR = BIN_DIR / "speech"
MODELS_DIR = ROOT / "models"

USER_AGENT = "MyKOS-Bla-Bootstrap/1.0"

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
        "hf_url": "https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/main/Qwen3-4B-Q4_K_M.gguf",
        "filename": "qwen3-4b-q4_k_m.gguf",
        "extra_args": ["-ngl", "99", "--ctx-size", "8192"],
    },
}


def _http_json(url: str, timeout: int = 20):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _download_file(url: str, dst: Path, label: str = "") -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    print(f"⬇️  Descargando {label or dst.name}...", flush=True)
    with urllib.request.urlopen(req, timeout=60) as resp, open(tmp, "wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        last_pct = -1
        while True:
            chunk = resp.read(1024 * 256)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if total > 0:
                pct = int(done * 100 / total)
                if pct >= last_pct + 10 or pct == 100:
                    print(f"   {pct:3d}% ({done/1e6:.1f} / {total/1e6:.1f} MB)", flush=True)
                    last_pct = pct
    tmp.replace(dst)
    return dst


def _extract_archive(archive: Path, dst_dir: Path) -> None:
    dst_dir.mkdir(parents=True, exist_ok=True)
    name = archive.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive, "r") as zf:
            zf.extractall(dst_dir)
    elif name.endswith(".tar.gz") or name.endswith(".tgz"):
        with tarfile.open(archive, "r:gz") as tf:
            tf.extractall(dst_dir)
    else:
        raise RuntimeError(f"Formato no soportado: {archive}")


def _make_executable(path: Path) -> None:
    if platform.system() != "Windows" and path.exists():
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def detect_hardware() -> dict:
    sys_name = platform.system().lower()
    arch = platform.machine().lower()
    has_nvidia = shutil.which("nvidia-smi") is not None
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
        env = {}
        if platform.system() == "Linux":
            env["LD_LIBRARY_PATH"] = f"{portable.parent}:{os.environ.get('LD_LIBRARY_PATH', '')}".rstrip(":")
        return portable, env

    if prefer_portable:
        return None

    # Ruta conocida de Ollama con backends CUDA v13 + Zen4 (probada con Qwen 4)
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
        return Path(which_srv), {}
    return None


def ensure_llama_server(prefer_portable: bool = False) -> tuple[Path, dict]:
    found = find_existing_llama_server(prefer_portable=prefer_portable)
    if found:
        print(f"✅ llama-server listo: {found[0]}", flush=True)
        return found

    hw = detect_hardware()
    print("🔎 Buscando última release oficial de ggml-org/llama.cpp con binarios precompilados...", flush=True)
    releases = _http_json("https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=8")
    target_release = None
    for rel in releases:
        assets = rel.get("assets", [])
        if any(a["name"].startswith("llama-") and ("bin-" in a["name"]) for a in assets):
            target_release = rel
            break
    if not target_release:
        raise RuntimeError("No se encontró una release precompilada de ggml-org/llama.cpp.")

    tag = target_release["tag_name"]
    assets = {a["name"]: a["browser_download_url"] for a in target_release["assets"]}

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

    chosen = next((p for p in patterns if p in assets), None)
    if not chosen:
        raise RuntimeError(f"No hay binario compatible de llama.cpp {tag} para {hw}.")

    archive = LLAMA_DIR / chosen
    _download_file(assets[chosen], archive, f"llama.cpp {tag} ({chosen})")
    _extract_archive(archive, LLAMA_DIR)
    archive.unlink(missing_ok=True)

    exe_names = ("llama-server.exe",) if hw["os"] == "windows" else ("llama-server",)
    srv = _find_in_tree(LLAMA_DIR, exe_names)
    if not srv:
        raise RuntimeError("Se extrajo llama.cpp pero no se encontró el binario llama-server.")
    _make_executable(srv)
    env = {}
    if hw["os"] == "linux":
        env["LD_LIBRARY_PATH"] = f"{srv.parent}:{os.environ.get('LD_LIBRARY_PATH', '')}".rstrip(":")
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
    print("🔎 Buscando última release oficial de nyosegawa/speech.cpp...", flush=True)
    rel = _http_json("https://api.github.com/repos/nyosegawa/speech.cpp/releases/latest")
    tag = rel["tag_name"]
    ver = tag.lstrip("v")
    assets = {a["name"]: a["browser_download_url"] for a in rel.get("assets", [])}

    patterns = []
    if hw["os"] == "linux":
        if hw["has_vulkan"]:
            patterns.append(f"speech-{ver}-linux-x64-vulkan.zip")
        patterns.append(f"speech-{ver}-linux-x64-cpu.zip")
    elif hw["os"] == "windows":
        patterns.append(f"speech-{ver}-windows-x64-vulkan.zip")
    elif hw["os"] == "darwin":
        patterns.append(f"speech-{ver}-macos-arm64-metal.zip")

    chosen = next((p for p in patterns if p in assets), None)
    if not chosen:
        raise RuntimeError(f"No hay binario compatible de speech.cpp {tag} para {hw}.")

    archive = SPEECH_DIR / chosen
    _download_file(assets[chosen], archive, f"speech.cpp {tag} ({chosen})")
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
    for model_id in ("silero-vad", "qwen3-asr-0.6b", "qwen3-tts-0.6b"):
        print(f"🔊 Verificando modelo de voz '{model_id}'...", flush=True)
        subprocess.run([str(speech_bin), "pull", model_id], check=True)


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
    _download_file(compact["hf_url"], dst, compact["name"])
    return dst, list(compact["extra_args"])


def bootstrap_all(prefer_portable: bool = False, model_path: Optional[str] = None, skip_speech_pull: bool = False) -> dict:
    llama_bin, llama_env = ensure_llama_server(prefer_portable=prefer_portable)
    speech_bin = ensure_speech(prefer_portable=prefer_portable)
    if not skip_speech_pull:
        ensure_speech_models(speech_bin)
    gguf_path, gguf_args = resolve_llm_model(model_path)
    return {
        "llama_bin": str(llama_bin),
        "llama_env": llama_env,
        "speech_bin": str(speech_bin),
        "gguf_path": str(gguf_path),
        "gguf_args": gguf_args,
    }


if __name__ == "__main__":
    portable_flag = "--portable" in sys.argv
    cfg = bootstrap_all(prefer_portable=portable_flag)
    print("\n✨ Bootstrap completado:")
    print(json.dumps(cfg, indent=2, ensure_ascii=False))
