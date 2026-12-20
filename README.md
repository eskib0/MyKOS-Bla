# MyKOS-Bla 3.0

> 🌐 **Web oficial:** **[eskib0.github.io/MyKOS-Bla](https://eskib0.github.io/MyKOS-Bla/)** · 📦 **Descargas 1-clic:** **[Release v3.0.0 (Linux `.deb` / Windows `.exe`)](https://github.com/eskib0/MyKOS-Bla/releases/tag/v3.0.0)**

Asistente de voz **local, soberano y en tiempo real** para **Linux y Windows 10/11** (diseñado para correr holgado en **4,5–5,6 GB de VRAM** en una gráfica doméstica de 8 GB), sin suscripciones ni telemetría.

Todo el pipeline de voz (ASR + TTS), LLM, avatar animado, memoria Markdown y terminal corre 100 % en tu máquina. Las consultas a internet (noticias RSS/web de solo lectura y clima) son opcionales y pueden apagarse por completo con un clic en **`🔒 100% Offline`** o arrancando con `--offline`.

Parte del ecosistema abierto **[MyKOS](https://github.com/eskib0/MyKOS)** — *«Tu máquina, Tus reglas»*.

---

## Qué incluye MyKOS-Bla 3.0

| Módulo | Motor / Tecnología | Detalle real |
| :--- | :--- | :--- |
| **Oído (ASR)** | `speech.cpp` (`Qwen3-ASR-0.6B` + `Silero-VAD`, Vulkan/CPU) | Transcripción local ultrarrápida (~`58–240 ms`) en español y modo `🎧 Manos Libres` |
| **Boca (TTS)** | `Phonon-40M-ES` (CPU · **0 MB VRAM**) | **28 voces en español** (incluida la voz barítono `Igor`, España, neutro/México y efectos DSP) con prueba en vivo |
| **Cerebro (LLM)** | `llama.cpp` (`Qwen3-4B` por defecto, `Qwen 4 35B-A3B` o cualquier GGUF) | Descarga verificada por **SHA-256** en clon limpio; auto-detecta `Qwen 4 35B-A3B` si ya lo tienes en local |
| **Ventana Muse y Avatares** | **Igorito (4 estados)**, **Guardián** y **MyKOSito 2.0** (`0 MB VRAM`) | Tarjeta flotante 7:12 redimensionable estilo Muse con *crossfade* de 500 ms, sincronía vocal RMS sin saltos de pose y orbe de espectro |
| **Interfaz v3.0** | Viewport fijo `100vh` + metadatos de chat + 2 paneles retráctiles | Mensajes con fecha, hora y modelo activo; controles/voces a la izquierda (`🎛️`) y telemetría/terminal a la derecha (`📊`) |
| **Web Solo Lectura / Offline** | Bing News RSS + Google News + Wikipedia + DDG (o Brave opcional) | Escudo anti-SSRF con fijación de IP en socket, IDs cortos de lectura y botón **`🌐 Web: ON / 🔒 100% Offline`** |
| **Mini-cerebro Obsidian** | `data/memoria/` (Markdown plano) | Recuerda preferencias (`perfil.md`) y conversaciones (`diario/YYYY-MM-DD.md`), accesible desde **`🧠 Bóveda Obsidian`** |
| **Manos (Terminal 3 niveles)** | Clasificador nativo Linux y Windows (Verde / Ámbar / Rojo) | Solo lectura acotada en Verde, acciones sensibles con botón 1-clic en Ámbar, comandos destructivos bloqueados en Rojo |
| **Gestión limpia de GPU** | Watchdog `--auto-shutdown-idle 8` + botón `⏻ Apagar GPU` | Al cerrar la pestaña o pulsar apagar, detiene todos los motores y libera toda la VRAM al instante |

---

## Instalación en 1 clic (Releases oficiales)

Descarga el instalador de tu sistema desde **[GitHub Releases](https://github.com/eskib0/MyKOS-Bla/releases)**:

### Windows 10 / 11 (`MyKOS-Bla-Setup-3.0.0.exe`)
1. Ejecuta **`MyKOS-Bla-Setup-3.0.0.exe`** (no requiere permisos de administrador; instala en `%LOCALAPPDATA%\Programs\MyKOS-Bla`).
2. Crea accesos directos con icono oficial en el **Escritorio** y **Menú Inicio** (*MyKOS-Bla*, *Apagar y liberar GPU*, *Bóveda Obsidian* y *Desinstalar*).
3. Si tu PC no tiene Python 3.10+, el lanzador nativo `MyKOS-Bla.exe` descarga y verifica por **SHA-256** Python 3.12 portable oficial automáticamente, y en el primer arranque descarga los motores C++ y el modelo local mostrando el progreso en pantalla.

### Linux Debian / Ubuntu / Mint (`mykos-bla_3.0.0_amd64.deb`)
```bash
sudo apt install ./mykos-bla_3.0.0_amd64.deb
mykos-bla
```
También aparecerá **MyKOS-Bla** en tu menú de aplicaciones. El código queda en `/opt/mykos-bla` y tus modelos, notas y bóveda Obsidian se guardan aislados en `~/.local/share/mykos-bla` (con permisos `0700`).

---

## Instalación desde código fuente (Linux y Windows)

### Linux
```bash
git clone https://github.com/eskib0/MyKOS-Bla.git
cd MyKOS-Bla
python3 bootstrap.py
./start.sh --port 8795 --speech-device Vulkan0 --auto-shutdown-idle 8
```
*(O usa `./launch_desktop.sh` para arrancarlo en segundo plano y abrir el navegador automáticamente).*

### Windows (PowerShell / CMD)
```bat
git clone https://github.com/eskib0/MyKOS-Bla.git
cd MyKOS-Bla
python bootstrap.py
start.bat
```
*(O haz doble clic en `launch_windows.bat` para arrancarlo sin consola y abrir `http://127.0.0.1:8795`).*

Para arrancar sin ninguna conexión saliente desde el primer segundo (ni siquiera comprobación de modelos de voz):
```bash
python3 server.py --port 8795 --offline
```

---

## Mini-cerebro Obsidian (`data/memoria/`)

MyKOS-Bla mantiene tu memoria local en Markdown plano (excluida de Git y creada con permisos privados `0700`/`0600` en sistemas POSIX):

- `data/memoria/perfil.md`: preferencias y datos que le pidas recordar.
- `data/memoria/diario/YYYY-MM-DD.md`: registro resumido de tus conversaciones para mantener continuidad entre sesiones.
- Pulsa **`🧠 Bóveda Obsidian`** en el panel izquierdo (`🎛️`) para consultar las notas o abrir la carpeta directamente en tu explorador / Obsidian.

---

## Seguridad y modelo de amenazas

- **Modelo de amenazas (escritorio monousuario):** MyKOS-Bla está diseñado como asistente personal para un equipo de escritorio monousuario (igual que Ollama o LM Studio). Todos los servicios escuchan exclusivamente en `127.0.0.1`. La validación estricta de `Host`/`Origin`, las cabeceras anti-clickjacking (`X-Frame-Options: DENY`, `Content-Security-Policy: frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`) y el token aleatorio por arranque (`X-MyKOS-Token` exigido en `/api/status`, `/api/memory` y todas las rutas mutantes) protegen frente a páginas web externas abiertas en el navegador (CSRF, clickjacking y DNS rebinding). No está pensado para compartirse en servidores multiusuario no confiables.
- **Barrera determinista anti-prompt-injection y anti-exfiltración:** si en un turno el asistente lee contenido externo (`buscar_web`, `leer_web`, `consultar_clima`), el servidor bloquea técnicamente `guardar_recuerdo` (evitando envenenar `perfil.md`) y fuerza cualquier comando de terminal a **Nivel Ámbar (confirmación 1-clic)**. Inversamente, si un turno lee datos locales sensibles (terminal, notas, memoria o procesos), bloquea consultas web salientes en ese mismo turno.
- **Escudo anti-SSRF sin TOCTOU:** las lecturas web fijan la conexión TCP/TLS directamente a la IP pública ya validada (impidiendo *DNS rebinding* con `TTL=0`), desactivan proxies de entorno, bloquean downgrades `https → http`, limitan la respuesta a 256 KiB y rechazan feeds XML con `DOCTYPE`/`ENTITY` o codificaciones UTF-16/32.
- **Cadena de suministro verificada:** binarios de `llama.cpp`, `speech.cpp`, modelo GGUF compacto por defecto y Python portable de Windows pineados por versión con verificación criptográfica **SHA-256** y extracción segura frente a *path traversal* y *symlinks*.
- **Terminal local en 3 niveles (Linux y Windows):**
  - 🟢 **Verde (solo lectura acotada, sin shell y con `PATH`/entorno saneado sin claves API):** binarios del sistema sin ruta explícita (`ls`, `df`, `free`, `ps` sin entorno, `ss`, `git status/log/diff` con `core.fsmonitor=false` y sin `--ext-diff`, `ping` acotado a ≤5 paquetes; en Windows `dir`, `tasklist`, `systeminfo`, `ipconfig` de lectura, `netstat`, `ping -n`). Flags con capacidad de ejecución o escritura (`rg --pre`, `file -C`, `tail -f`, rutas a dotfiles) nunca pasan en Verde.
  - 🟡 **Ámbar (aprobación humana 1-clic con caducidad de 10 min):** acciones sensibles (`pactl set-sink-volume`, `xdg-open`, `explorer`, `ipconfig /flushdns`, redirecciones o pipes). Muestra siempre el comando exacto completo antes de ejecutar.
  - 🔴 **Rojo (bloqueado siempre, incluso ofuscado con comillas):** `sudo`/`su`/`pkexec`/`doas`/`runas`, borrados recursivos/forzados (`rm -rf`, `del /s /q`, `rmdir /s /q`, `Remove-Item -Recurse -Force`), formateo/particionado (`mkfs`, `dd`, `format C:`, `diskpart`, `bcdedit`), apagado del sistema, ejecución remota (`curl|sh`, `irm|iex`), `/proc/*/environ` y credenciales (`~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.kube`, `.netrc`, `.git-credentials`, `.env`, `cmdkey`).

---

## Tests y empaquetado reproducible

```bash
# Ejecutar la suite completa de seguridad y regresión (27 tests, zero dependencias externas)
python3 -m unittest discover -s tests -v

# Construir paquete Linux (.deb) en dist/
./packaging/linux/build-deb.sh

# Construir ejecutables Windows (MyKOS-Bla.exe + Setup.exe) desde Linux con Go
./packaging/windows/build-windows.sh
```

---

## Licencia

MIT — consulta [LICENSE](LICENSE).
