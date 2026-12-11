# MyKOS-Bla 2.0

Asistente de voz **local, soberano y en tiempo real** para tu PC (diseñado para correr holgado en **4,5–5,6 GB de VRAM** en una gráfica doméstica de 8 GB), sin suscripciones ni telemetría. Todo el pipeline de voz, LLM, memoria y terminal corre en local; la única llamada externa opcional es la herramienta `consultar_clima` (`wttr.in`), solo cuando preguntas explícitamente por el tiempo.

Parte del ecosistema abierto **[MyKOS](https://github.com/eskib0/MyKOS)** — *«Tu máquina, Tus reglas»*.

---

## Qué incluye MyKOS-Bla 2.0

| Módulo | Motor / Tecnología | Detalle real |
| :--- | :--- | :--- |
| **Oído (ASR)** | `speech.cpp` (`Qwen3-ASR-0.6B` Vulkan/CPU) | Transcripción local ultrarrápida (~`58–240 ms`) en español |
| **Boca (TTS)** | `Phonon-40M-ES` (CPU · **0 MB VRAM**) | **24 voces en español** (España + neutro/México), selector en vivo |
| **Cerebro (LLM)** | `llama.cpp` (`Qwen3-4B` por defecto, `Qwen 4 35B-A3B` o cualquier GGUF) | En un clon limpio descarga `Qwen3-4B-Q4_K_M` (~2,5 GB, verificado por SHA-256); si ya tienes `Qwen 4 35B-A3B` en local lo auto-detecta (~4,5 GB VRAM) |
| **Mini-cerebro Obsidian** | `data/memoria/` (Markdown plano) | Recuerda preferencias (`perfil.md`) y conversaciones (`diario/YYYY-MM-DD.md`), compatible con Obsidian y accesible desde el botón **`🧠 Bóveda`** |
| **Manos (Terminal segura)** | 3 niveles (Verde / Ámbar / Rojo) | Solo lectura al instante, acciones sensibles con botón 1-clic, comandos destructivos bloqueados |
| **Gestión limpia de GPU** | Watchdog `--auto-shutdown-idle 8` + botón `⏻` | Al cerrar la pestaña o pulsar **Apagar y liberar GPU**, detiene los motores y libera toda la VRAM automáticamente |

---

## Instalación rápida (Linux)

```bash
git clone https://github.com/eskib0/MyKOS-Bla.git
cd MyKOS-Bla
python3 bootstrap.py
./start.sh --port 8795 --speech-device Vulkan0 --auto-shutdown-idle 8
```

Luego abre **`http://127.0.0.1:8795`** en tu navegador (o usa `./launch_desktop.sh` para lanzarlo en modo app).

---

## Mini-cerebro Obsidian (`data/memoria/`)

MyKOS-Bla guarda automáticamente tus preferencias y un registro diario limpio en `data/memoria/` (excluido de Git en `.gitignore`):

- `data/memoria/perfil.md`: preferencias y datos que le pidas recordar (*«recuerda siempre que...»*).
- `data/memoria/diario/YYYY-MM-DD.md`: resumen automático de tus conversaciones para mantener continuidad entre reinicios.
- Pulsa **`🧠 Bóveda`** en la interfaz para leer las notas o abrir la carpeta directamente en tu gestor de archivos / Obsidian.

---

## Seguridad local y terminal (3 niveles)

- **API local endurecida:** escucha únicamente en `127.0.0.1`, valida `Host`/`Origin` locales y exige un token aleatorio por arranque (`X-MyKOS-Token`) en todas las operaciones mutantes y lectura de la bóveda.
- **Bootstrap verificable:** binarios de `llama.cpp` y `speech.cpp` y modelo por defecto pineados por versión con comprobación **SHA-256** y extracción segura frente a *path traversal*.
- **Verde (automático, solo lectura):** `ls`, `df`, `free`, `ps`, `ss`, `sensors`, `ip addr/route/link show`, `git status/log/diff/branch/remote -v`, `pactl get-sink-volume`.
- **Ámbar (aprobación 1-clic en pantalla):** cambios controlados (`pactl set-sink-volume`, `xdg-open`, `ip link set`, `git branch -D`, crear carpetas).
- **Rojo (bloqueado siempre):** `sudo`/`su`/`pkexec`/`doas` (incluso dentro de `$()` o backticks), `rm` recursivo+forzado (en cualquier forma de flags o vía `env -i`/`env -S`), `rm -r` sobre `/` o `$HOME` (incluyendo `*`/`.*`), `shutil.rmtree`, `dd`, `mkfs`, `shutdown`, y acceso a credenciales (`~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.kube`, `~/.netrc`, `~/.git-credentials`, `.config/gh`, `.config/gcloud`, `.config/rclone`, historiales de shell y `.env`).
- **Política conservadora (*fail-closed*):** algunos comandos de lectura que contienen palabras reservadas sensibles como texto (p. ej. `grep sudo /var/log/auth.log` o `which su`) se bloquean por precaución de forma intencionada.

## Tests locales

```bash
python3 -m unittest discover -s tests -v
```

---

## Licencia

MIT — consulta [LICENSE](LICENSE).
