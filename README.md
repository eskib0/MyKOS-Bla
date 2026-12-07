# 🎙️ MyKOS-Bla — Tu Alexa 100% Local en 8 GB VRAM

**Asistente de voz conversacional tipo Alexa que corre 100% en tu máquina, sin nube, sin API keys y sin tener que instalar manualmente `llama.cpp` ni `speech.cpp`.**

Proyecto del canal **[Tu máquina, Tus reglas](https://github.com/eskib0/MyKOS)** — diseñado para funcionar en una GPU doméstica de **8 GB de VRAM** con **cero dependencias Python externas** (solo Python 3 estándar).

## Qué lleva integrado (auto-descargable al primer arranque)
Al ejecutar `./start.sh` (Linux/macOS) o `start.bat` (Windows), `bootstrap.py` detecta tu sistema y GPU y descarga de forma **portable** dentro de `./bin/`:
- **Cerebro (`ggml-org/llama.cpp`):** `llama-server` precompilado (Vulkan / CUDA / Metal / CPU). Soporta **Qwen 4 35B-A3B (`--cpu-moe`)** en `2,89 GiB` VRAM (~44 tok/s con 32–64 GB RAM) o un modelo compacto **4B GGUF** si tienes 16 GB RAM.
- **Oído + Boca (`nyosegawa/speech.cpp`):** `Qwen3-ASR-0.6B` (~160 ms en español) + `Qwen3-TTS-0.6B` (~0,8 s en español) + `Silero-VAD` en **`2,07 GiB` VRAM**.
- **Los 4 motores vivos a la vez en 8 GB VRAM:** `~4,96 GiB` de VRAM reales en RTX 5060 8 GB.

## Habilidades locales incluidas (100% sin root)
- ⏰ Hora y fecha en español natural
- ⏱️ Temporizadores y cuentas atrás reales con **aviso hablado automático** al terminar
- 💻 Telemetría real de tu PC y gráfica (`nvidia-smi`: temperatura, VRAM usada/libre, consumo, RAM, disco)
- 📝 Notas y lista de tareas persistentes en `data/notes.json`
- 🧮 Calculadora aritmética exacta (AST seguro)
- 🌤️ Consulta opcional del clima (`wttr.in`)
- 🎧 **Modo Manos Libres** (VAD en el navegador) o pulsar esfera / barra espaciadora

## Arranque en 2 comandos

```bash
git clone https://github.com/eskib0/MyKOS-Bla.git
cd MyKOS-Bla
./start.sh
```

Abre **`http://127.0.0.1:8795/`** en tu navegador y empieza a hablar con **MyKOS-Bla**.

### Opciones útiles
```bash
# Forzar descarga 100% portable de llama.cpp y speech.cpp dentro de ./bin/
./start.sh --portable

# Usar un modelo .gguf concreto de tu disco
./start.sh --model ~/models/qwen4-35b-a3b-q4_K_M.gguf

# Cambiar puerto o dispositivo de speech.cpp (Vulkan0, auto, CPU)
./start.sh --port 8795 --speech-device Vulkan0
```

## Licencia
MIT — Tu máquina, Tus reglas.
