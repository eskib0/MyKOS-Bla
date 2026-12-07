#!/usr/bin/env python3
"""
MyKOS-Bla · Asistente de Voz tipo Alexa 100% Local.
Orquesta de forma integrada llama.cpp (Qwen 4 / GGUF) + speech.cpp (Qwen3-ASR + Qwen3-TTS + Silero-VAD).
Zero dependencias Python externas: funciona con Python 3 estándar tras clonar el repo.
"""

from __future__ import annotations

import argparse
import atexit
import base64
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional

from bootstrap import bootstrap_all
import tools_alexa as ta

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"

SYSTEM_PROMPT = (
    "Eres MyKOS-Bla, un asistente de voz tipo Alexa 100% local que corre en el ordenador del usuario. "
    "Responde SIEMPRE en español natural, directo, cercano y conciso (máximo 2 o 3 frases cortas, pensado para escucharse en voz alta). "
    "NUNCA uses markdown, asteriscos, viñetas, emojis ni bloques de código en tus respuestas. "
    "Cuando el usuario pregunte la hora, el estado del PC o la gráfica, pida un temporizador, una nota, un cálculo o el clima, "
    "usa SIEMPRE la herramienta correspondiente y resume el resultado con palabras claras."
)


def _clean_for_speech(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    text = re.sub(r"[*_`#~\[\]]+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _http_json(url: str, payload: Optional[dict] = None, timeout: int = 60) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _post_multipart_wav(url: str, wav_bytes: bytes, language: str = "es", timeout: int = 30) -> dict:
    boundary = f"----MyKOSBla{uuid.uuid4().hex}"
    parts = [
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="language"\r\n\r\n{language}\r\n'.encode("utf-8"),
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="audio.wav"\r\n'
        f"Content-Type: audio/wav\r\n\r\n".encode("utf-8") + wav_bytes + b"\r\n",
        f"--{boundary}--\r\n".encode("utf-8"),
    ]
    body = b"".join(parts)
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


class EngineSupervisor:
    """Arranca y vigila los dos motores C++ locales integrados: speech.cpp y llama.cpp."""

    def __init__(self, cfg: dict, speech_port: int = 8796, llama_port: int = 8797, speech_device: str = "auto"):
        self.cfg = cfg
        self.speech_port = speech_port
        self.llama_port = llama_port
        self.speech_device = speech_device
        self.speech_url = f"http://127.0.0.1:{speech_port}"
        self.llama_url = f"http://127.0.0.1:{llama_port}"
        self.speech_proc: Optional[subprocess.Popen] = None
        self.llama_proc: Optional[subprocess.Popen] = None
        self.model_name = Path(cfg["gguf_path"]).name
        self.history: list[dict[str, Any]] = []
        self.hist_lock = threading.Lock()
        self.logs_dir = ROOT / "data"
        self.logs_dir.mkdir(parents=True, exist_ok=True)

    def _wait_health(self, url: str, name: str, timeout_s: int = 120) -> None:
        t0 = time.time()
        while time.time() - t0 < timeout_s:
            try:
                with urllib.request.urlopen(url, timeout=2) as r:
                    if r.status == 200:
                        print(f"   ✅ {name} listo en {time.time() - t0:.1f} s ({url})", flush=True)
                        return
            except Exception:
                pass
            time.sleep(0.5)
        raise RuntimeError(f"Tiempo agotado esperando a {name} en {url}")

    def start(self) -> None:
        # 1) Arrancar speech.cpp (Qwen3-ASR-0.6B + Qwen3-TTS-0.6B + Silero-VAD)
        speech_cmd = [
            self.cfg["speech_bin"], "serve",
            "qwen3-asr-0.6b", "qwen3-tts-0.6b", "silero-vad",
            "--device", self.speech_device,
            "--host", "127.0.0.1",
            "--port", str(self.speech_port),
            "--language", "es",
            "--cors-origin", "*",
        ]
        print(f"🔊 Arrancando speech.cpp ({self.speech_device}) en :{self.speech_port}...", flush=True)
        speech_log = open(self.logs_dir / "speech.log", "wb")
        self.speech_proc = subprocess.Popen(speech_cmd, stdout=speech_log, stderr=subprocess.STDOUT)
        self._wait_health(f"{self.speech_url}/health", "speech.cpp", timeout_s=90)

        # 2) Arrancar llama-server (llama.cpp con Qwen 4 / GGUF)
        llama_cmd = [
            self.cfg["llama_bin"],
            "-m", self.cfg["gguf_path"],
            "--host", "127.0.0.1",
            "--port", str(self.llama_port),
            "--jinja",
            *self.cfg["gguf_args"],
        ]
        env = os.environ.copy()
        env.update(self.cfg.get("llama_env") or {})
        print(f"🧠 Arrancando llama.cpp ({self.model_name}) en :{self.llama_port}...", flush=True)
        llama_log = open(self.logs_dir / "llama.log", "wb")
        self.llama_proc = subprocess.Popen(llama_cmd, env=env, stdout=llama_log, stderr=subprocess.STDOUT)
        self._wait_health(f"{self.llama_url}/health", f"llama.cpp ({self.model_name})", timeout_s=150)

    def stop(self) -> None:
        for name, proc in (("speech.cpp", self.speech_proc), ("llama.cpp", self.llama_proc)):
            if proc and proc.poll() is None:
                print(f"🛑 Deteniendo {name}...", flush=True)
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()

    def transcribe(self, wav_bytes: bytes) -> tuple[str, int]:
        t0 = time.perf_counter()
        res = _post_multipart_wav(f"{self.speech_url}/v1/audio/transcriptions", wav_bytes, language="es")
        ms = int((time.perf_counter() - t0) * 1000)
        return str(res.get("text") or "").strip(), ms

    def synthesize(self, text: str, voice: str = "ryan") -> tuple[bytes, int]:
        t0 = time.perf_counter()
        payload = json.dumps({
            "input": text,
            "voice": voice,
            "language": "es",
            "response_format": "wav",
        }).encode("utf-8")
        req = urllib.request.Request(
            f"{self.speech_url}/v1/audio/speech",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=45) as r:
            wav = r.read()
        ms = int((time.perf_counter() - t0) * 1000)
        return wav, ms

    def ask_llm(self, user_text: str) -> tuple[str, list[dict[str, Any]], int]:
        t0 = time.perf_counter()
        tool_events: list[dict[str, Any]] = []

        with self.hist_lock:
            # Mantener contexto compacto (últimos 8 turnos) para respuestas ultrarrápidas en 8 GB
            messages = [{"role": "system", "content": SYSTEM_PROMPT}]
            messages.extend(self.history[-8:])
            messages.append({"role": "user", "content": user_text})

        reply_text = ""
        for _step in range(3):
            payload = {
                "model": self.model_name,
                "messages": messages,
                "tools": ta.OPENAI_TOOLS,
                "tool_choice": "auto",
                "temperature": 0.4,
                "max_tokens": 220,
            }
            resp = _http_json(f"{self.llama_url}/v1/chat/completions", payload, timeout=60)
            msg = resp["choices"][0]["message"]
            tcalls = msg.get("tool_calls") or []
            if tcalls:
                messages.append({
                    "role": "assistant",
                    "content": msg.get("content") or "",
                    "tool_calls": tcalls,
                })
                for tc in tcalls:
                    fn_name = tc["function"]["name"]
                    raw_args = tc["function"].get("arguments") or "{}"
                    try:
                        args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                    except Exception:
                        args = {}
                    result = ta.execute_tool(fn_name, args)
                    tool_events.append({"name": fn_name, "args": args, "result": result})
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.get("id") or f"call_{fn_name}",
                        "name": fn_name,
                        "content": json.dumps(result, ensure_ascii=False),
                    })
                continue

            reply_text = _clean_for_speech(str(msg.get("content") or ""))
            break

        if not reply_text:
            reply_text = "Listo, acción completada."

        with self.hist_lock:
            self.history.append({"role": "user", "content": user_text})
            self.history.append({"role": "assistant", "content": reply_text})
            self.history = self.history[-12:]

        ms = int((time.perf_counter() - t0) * 1000)
        return reply_text, tool_events, ms


def make_handler(engine: EngineSupervisor):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send_json(self, obj: Any, status: int = 200):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(self, data: bytes, ctype: str, status: int = 200):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                html = (WEB_DIR / "index.html").read_bytes()
                return self._send_bytes(html, "text/html; charset=utf-8")

            if self.path == "/api/status":
                return self._send_json({
                    "ok": True,
                    "model": engine.model_name,
                    "llama_alive": engine.llama_proc is not None and engine.llama_proc.poll() is None,
                    "speech_alive": engine.speech_proc is not None and engine.speech_proc.poll() is None,
                    "gpu": ta.get_gpu_telemetry(),
                    "timers": ta.list_active_timers(),
                    "alerts": ta.pop_fired_alerts(),
                    "notes": ta.get_notes(),
                })

            return self._send_json({"error": "Not found"}, 404)

        def do_DELETE(self):
            if self.path.startswith("/api/notes/"):
                try:
                    nid = int(self.path.rsplit("/", 1)[-1])
                    return self._send_json({"ok": ta.delete_note_by_id(nid)})
                except Exception:
                    return self._send_json({"ok": False}, 400)
            if self.path.startswith("/api/timers/"):
                try:
                    tid = int(self.path.rsplit("/", 1)[-1])
                    return self._send_json({"ok": ta.cancel_timer_by_id(tid)})
                except Exception:
                    return self._send_json({"ok": False}, 400)
            return self._send_json({"error": "Not found"}, 404)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length > 0 else b""

            if self.path == "/api/reset":
                with engine.hist_lock:
                    engine.history.clear()
                return self._send_json({"ok": True})

            if self.path == "/api/speak":
                try:
                    body = json.loads(raw.decode("utf-8"))
                    text = _clean_for_speech(str(body.get("text") or ""))
                    voice = str(body.get("voice") or "ryan")
                    wav, tts_ms = engine.synthesize(text, voice=voice)
                    return self._send_json({
                        "ok": True,
                        "tts_ms": tts_ms,
                        "audio_b64": base64.b64encode(wav).decode("ascii"),
                    })
                except Exception as exc:
                    return self._send_json({"ok": False, "error": str(exc)}, 500)

            if self.path == "/api/text":
                try:
                    body = json.loads(raw.decode("utf-8"))
                    user_text = str(body.get("text") or "").strip()
                    voice = str(body.get("voice") or "ryan")
                    if not user_text:
                        return self._send_json({"ok": False, "error": "Texto vacío"}, 400)
                    reply, tools_used, llm_ms = engine.ask_llm(user_text)
                    wav, tts_ms = engine.synthesize(reply, voice=voice)
                    return self._send_json({
                        "ok": True,
                        "transcript": user_text,
                        "reply": reply,
                        "tools": tools_used,
                        "timings": {"asr_ms": 0, "llm_ms": llm_ms, "tts_ms": tts_ms, "total_ms": llm_ms + tts_ms},
                        "audio_b64": base64.b64encode(wav).decode("ascii"),
                    })
                except Exception as exc:
                    return self._send_json({"ok": False, "error": str(exc)}, 500)

            if self.path.startswith("/api/voice"):
                try:
                    voice = "ryan"
                    if "voice=" in self.path:
                        voice = self.path.split("voice=", 1)[1].split("&", 1)[0] or "ryan"
                    transcript, asr_ms = engine.transcribe(raw)
                    if not transcript or len(transcript.strip()) < 2:
                        return self._send_json({"ok": True, "empty": True, "timings": {"asr_ms": asr_ms}})
                    reply, tools_used, llm_ms = engine.ask_llm(transcript)
                    wav, tts_ms = engine.synthesize(reply, voice=voice)
                    return self._send_json({
                        "ok": True,
                        "empty": False,
                        "transcript": transcript,
                        "reply": reply,
                        "tools": tools_used,
                        "timings": {
                            "asr_ms": asr_ms,
                            "llm_ms": llm_ms,
                            "tts_ms": tts_ms,
                            "total_ms": asr_ms + llm_ms + tts_ms,
                        },
                        "audio_b64": base64.b64encode(wav).decode("ascii"),
                    })
                except Exception as exc:
                    return self._send_json({"ok": False, "error": str(exc)}, 500)

            return self._send_json({"error": "Not found"}, 404)

    return Handler


def main():
    parser = argparse.ArgumentParser(description="MyKOS-Bla — Tu Alexa 100% Local (llama.cpp + speech.cpp)")
    parser.add_argument("--port", type=int, default=8795, help="Puerto web de MyKOS-Bla (default: 8795)")
    parser.add_argument("--model", type=str, default=None, help="Ruta a modelo .gguf (auto-detecta Qwen 4 o descarga 4B)")
    parser.add_argument("--portable", action="store_true", help="Fuerza descarga portable de binarios en ./bin/")
    parser.add_argument("--speech-device", type=str, default="Vulkan0", help="Dispositivo para speech.cpp (auto/Vulkan0/CPU)")
    args = parser.parse_args()

    print("============================================================", flush=True)
    print("  🎙️  MyKOS-Bla · Tu Alexa 100% Local (llama.cpp + speech.cpp)", flush=True)
    print("============================================================", flush=True)

    cfg = bootstrap_all(prefer_portable=args.portable, model_path=args.model)
    engine = EngineSupervisor(cfg, speech_device=args.speech_device)
    atexit.register(engine.stop)

    def _sig_handler(signum, frame):
        engine.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, _sig_handler)
    signal.signal(signal.SIGTERM, _sig_handler)

    engine.start()
    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(engine))
    print(f"\n✨ MyKOS-Bla listo en: http://127.0.0.1:{args.port}/", flush=True)
    print("   Pulsa Ctrl+C para detener limpiamente todos los motores.\n", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
