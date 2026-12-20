#!/usr/bin/env python3
"""
MyKOS-Bla · Microservicio local de voz neuronal Phonon-40M-ES (CPU · 0 MiB VRAM).
Expone /health, /voices y /v1/audio/speech (WAV PCM 16-bit 24 kHz) con 24 voces en español.
"""

from __future__ import annotations

import argparse
import io
import json
import shutil
import subprocess
import sys
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import ptts

SPANISH_VOICES = [
    # Castellano de España — Masculinas
    {"id": "Iker", "label": "Iker · España (M · cercano)", "group": "España · Masculinas"},
    {"id": "Borja", "label": "Borja · España (M · locutor)", "group": "España · Masculinas"},
    {"id": "Guillermo", "label": "Guillermo · España (M · grave)", "group": "España · Masculinas"},
    {"id": "Izan", "label": "Izan · España (M · directo)", "group": "España · Masculinas"},
    {"id": "Nuno", "label": "Nuno · España (M · tranquilo)", "group": "España · Masculinas"},
    {"id": "Igor", "label": "Igor · España (M · barítono)", "group": "España · Masculinas"},
    # Castellano de España — Femeninas
    {"id": "Noa", "label": "Noa · España (F · juvenil)", "group": "España · Femeninas"},
    {"id": "Alba", "label": "Alba · España (F · dulce)", "group": "España · Femeninas"},
    {"id": "Candela", "label": "Candela · España (F · entusiasta)", "group": "España · Femeninas"},
    {"id": "Lucía-Sol", "label": "Lucía-Sol · España (F · alegre)", "group": "España · Femeninas"},
    {"id": "Celia", "label": "Celia · España (F · nítida)", "group": "España · Femeninas"},
    {"id": "Alicia", "label": "Alicia · España (F · cálida)", "group": "España · Femeninas"},
    {"id": "Nerea", "label": "Nerea · España (F · suave)", "group": "España · Femeninas"},
    {"id": "Rebeca", "label": "Rebeca · España (F · firme)", "group": "España · Femeninas"},
    # Español Neutro / México
    {"id": "Regina", "label": "Regina · MX (F · segura)", "group": "Latino / Neutro"},
    {"id": "Jimena", "label": "Jimena · MX (F · ágil)", "group": "Latino / Neutro"},
    {"id": "Ximena", "label": "Ximena · MX (F · expresiva)", "group": "Latino / Neutro"},
    {"id": "Danae", "label": "Danae · MX (F · clara)", "group": "Latino / Neutro"},
    {"id": "Azucena", "label": "Azucena · MX (F · serena)", "group": "Latino / Neutro"},
    {"id": "Lalo", "label": "Lalo · MX (M · cálido)", "group": "Latino / Neutro"},
    {"id": "Aldo", "label": "Aldo · MX (M · podcast)", "group": "Latino / Neutro"},
    {"id": "Yael", "label": "Yael · MX (M · simpático)", "group": "Latino / Neutro"},
    {"id": "Ulises", "label": "Ulises · MX (M · grave)", "group": "Latino / Neutro"},
    {"id": "Leonel", "label": "Leonel · MX (M · suave)", "group": "Latino / Neutro"},
    {"id": "Nico", "label": "Nico · MX (M · directo)", "group": "Latino / Neutro"},
    # Especial Retro / Sci-Fi
    {"id": "Loquendo", "label": "Loquendo · España (Retro 2006)", "group": "Especial · Retro / Sci-Fi"},
    {"id": "Ciber-IA", "label": "Ciber-IA · Robótica (Sci-Fi)", "group": "Especial · Retro / Sci-Fi"},
    {"id": "Casco-Táctico", "label": "Casco-Táctico · Radio (Guardián)", "group": "Especial · Retro / Sci-Fi"},
]

VALID_VOICE_IDS = {v["id"] for v in SPANISH_VOICES} | {"default"}


def apply_loquendo_dsp(samples: np.ndarray) -> np.ndarray:
    """Efecto DSP ligero en NumPy puro (0 VRAM) estilo Loquendo clásico 2006 (Jorge)."""
    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    if arr.size < 64:
        return arr
    # 1. Cadencia ligeramente más ágil y metálica (1.045x)
    new_len = max(32, int(arr.size / 1.045))
    x_old = np.linspace(0.0, 1.0, arr.size, dtype=np.float32)
    x_new = np.linspace(0.0, 1.0, new_len, dtype=np.float32)
    arr = np.interp(x_new, x_old, arr).astype(np.float32)
    # 2. Textura concatenativa 12 kHz -> 24 kHz (brillo retro inconfundible)
    half = arr[::2]
    arr = np.interp(
        np.linspace(0.0, 1.0, arr.size, dtype=np.float32),
        np.linspace(0.0, 1.0, half.size, dtype=np.float32),
        half,
    ).astype(np.float32)
    # 3. Pre-énfasis consonántico + compresión suave de locución
    pre = np.empty_like(arr)
    pre[0] = arr[0]
    pre[1:] = arr[1:] - 0.52 * arr[:-1]
    arr = 0.65 * arr + 0.35 * pre
    arr = np.tanh(arr * 1.55) / np.tanh(np.float32(1.55))
    return arr.astype(np.float32)


def apply_ciber_ia_dsp(samples: np.ndarray, sample_rate: int = 24000) -> np.ndarray:
    """Voz robótica Sci-Fi (resonador metálico comb-filter + ring-mod sutil 55 Hz, 0 VRAM)."""
    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    if arr.size < 64:
        return arr
    # 1. Resonador metálico de armadura (comb filter 7.5 ms + 13 ms)
    d1 = max(1, int(sample_rate * 0.0075))
    d2 = max(1, int(sample_rate * 0.0130))
    out = arr.copy()
    if arr.size > d1:
        out[d1:] += 0.38 * arr[:-d1]
    if arr.size > d2:
        out[d2:] -= 0.24 * arr[:-d2]
    # 2. Modulación en anillo sutil (55 Hz) mezclada al 28% para mantener 100% inteligibilidad
    t = np.arange(out.size, dtype=np.float32) / float(sample_rate)
    carrier = np.sin(2.0 * np.pi * 55.0 * t).astype(np.float32)
    out = 0.72 * out + 0.28 * (out * carrier)
    # 3. Compresión limpia
    out = np.tanh(out * 1.4) / np.tanh(np.float32(1.4))
    return out.astype(np.float32)


def apply_casco_tactico_dsp(samples: np.ndarray) -> np.ndarray:
    """Efecto comunicador de casco táctico / radio futurista (bandpass + saturación cálida)."""
    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    if arr.size < 64:
        return arr
    # Paso-alto ligero (quita graves retumbones) + suavizado paso-bajo (efecto radio)
    hp = np.empty_like(arr)
    hp[0] = arr[0]
    hp[1:] = arr[1:] - 0.78 * arr[:-1]
    kernel = np.array([0.2, 0.3, 0.3, 0.2], dtype=np.float32)
    bp = np.convolve(hp, kernel, mode="same").astype(np.float32)
    out = np.tanh(bp * 2.1) / np.tanh(np.float32(2.1))
    return out.astype(np.float32)


def apply_igor_wav_dsp(wav_bytes: bytes, sample_rate: int = 24000) -> bytes:
    """Timbre barítono limpio de estudio sobre Nuno (ffmpeg + librubberband en memoria, 0 VRAM)."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin or not wav_bytes:
        return wav_bytes
    af = (
        "rubberband=pitch=0.92:tempo=0.95:formant=preserved:pitchq=quality,"
        "highpass=f=60,"
        "equalizer=f=95:t=q:w=1.0:g=3.5,"
        "equalizer=f=270:t=q:w=1.4:g=-3.5,"
        "equalizer=f=3600:t=q:w=1.5:g=2.5,"
        "acompressor=threshold=-20dB:ratio=2.5:attack=15:release=150:makeup=2,"
        "alimiter=limit=0.95"
    )
    try:
        popen_kw = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if sys.platform == "win32" else {}
        res = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-i", "pipe:0", "-af", af, "-ar", str(sample_rate), "-ac", "1", "-f", "wav", "pipe:1"],
            input=wav_bytes,
            capture_output=True,
            timeout=10,
            **popen_kw,
        )
        if res.returncode == 0 and len(res.stdout) > 44:
            return res.stdout
    except Exception:
        pass
    return wav_bytes


def pcm_float_to_wav(samples: np.ndarray, sample_rate: int) -> bytes:
    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    if arr.size > 0:
        peak = float(np.max(np.abs(arr)))
        if peak > 0.98:
            arr = arr * (0.95 / peak)
    pcm16 = np.clip(arr * 32767.0, -32768, 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8798)
    args = parser.parse_args()
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("Por seguridad, Phonon-40M-ES solo puede escuchar en loopback (127.0.0.1 / localhost / ::1).")

    t0 = time.time()
    tts = ptts.TTS("hf://ldenoue/phonon-40m-es", lang="es", device="cpu")
    sr = int(tts.sample_rate)
    synth_lock = threading.Lock()
    print(f"✅ Phonon-40M-ES cargado en CPU ({sr} Hz, 0 MiB VRAM) en {time.time() - t0:.2f} s", flush=True)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *a):
            pass

        def _guard_loopback(self) -> bool:
            port = self.server.server_address[1]
            if (self.headers.get("Host") or "") not in (f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"):
                self._send_json({"ok": False, "error": "Host no permitido"}, 403)
                return False
            origin = self.headers.get("Origin")
            if origin and origin not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
                self._send_json({"ok": False, "error": "Origin no permitido"}, 403)
                return False
            return True

        def _send_json(self, obj, status=200):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self._guard_loopback():
                return
            if self.path == "/health":
                return self._send_json({"ok": True, "engine": "phonon-40m-es", "device": "cpu", "sample_rate": sr})
            if self.path == "/voices":
                return self._send_json({"ok": True, "voices": SPANISH_VOICES})
            return self._send_json({"error": "Not found"}, 404)

        def do_POST(self):
            if not self._guard_loopback():
                return
            if self.path != "/v1/audio/speech":
                return self._send_json({"error": "Not found"}, 404)
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._send_json({"ok": False, "error": "Content-Length inválido"}, 400)
            if length < 0 or length > 16384:
                return self._send_json({"ok": False, "error": "Cuerpo demasiado grande (máx. 16 KiB)"}, 413 if length > 16384 else 400)
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
                text = str(body.get("input") or "").strip()[:1800]
                voice = str(body.get("voice") or "Iker").strip()
                if voice not in VALID_VOICE_IDS:
                    voice = "Iker"
                if not text:
                    text = "Listo."
                with synth_lock:
                    if voice == "Loquendo":
                        audio = apply_loquendo_dsp(tts.synth(text, voice="Borja"))
                    elif voice == "Ciber-IA":
                        audio = apply_ciber_ia_dsp(tts.synth(text, voice="Guillermo"), sr)
                    elif voice == "Casco-Táctico":
                        audio = apply_casco_tactico_dsp(tts.synth(text, voice="Guillermo"))
                    elif voice == "Igor":
                        audio = tts.synth(text, voice="Nuno")
                    else:
                        audio = tts.synth(text, voice=voice)
                wav_bytes = pcm_float_to_wav(audio, sr)
                if voice == "Igor":
                    wav_bytes = apply_igor_wav_dsp(wav_bytes, sr)
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(wav_bytes)))
                self.end_headers()
                self.wfile.write(wav_bytes)
            except Exception as exc:
                return self._send_json({"ok": False, "error": str(exc)}, 500)

    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"🎙️ Phonon-40M-ES escuchando en http://{args.host}:{args.port}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
