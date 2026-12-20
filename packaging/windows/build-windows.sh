#!/usr/bin/env bash
# ==============================================================================
# Constructor nativo (cross-compile desde Linux con Go) de los ejecutables Windows:
#   1) MyKOS-Bla.exe (lanzador GUI sin ventana negra + auto-bootstrap SHA-256)
#   2) dist/MyKOS-Bla-Setup-<version>.exe (instalador Windows 10/11 sin admin)
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
DIST_DIR="$ROOT_DIR/dist"
BUILD_DIR="$SCRIPT_DIR/build"

GO_BIN="${GO_BIN:-$(command -v go || echo /home/ruben/.local/bin/go)}"
if [[ ! -x "$GO_BIN" ]]; then
    echo "❌ No se encontró el compilador Go." >&2
    exit 1
fi

VERSION="$(python3 -c 'import json; print(json.load(open("'"$ROOT_DIR"'/version.json"))["version"])' 2>/dev/null || echo "3.0.0")"
SETUP_NAME="MyKOS-Bla-Setup-${VERSION}.exe"

echo "============================================================"
echo "  Construyendo ejecutables Windows x64: $SETUP_NAME"
echo "  Versión: $VERSION | Compilador: $($GO_BIN version)"
echo "============================================================"

rm -rf "$BUILD_DIR" "$SCRIPT_DIR/installer/payload.zip"
mkdir -p "$BUILD_DIR" "$DIST_DIR"

# 1. Generar recursos PE (.syso) con icono oficial multi-resolución y manifiesto asInvoker
ICO_FILE="$ROOT_DIR/packaging/assets/mykos-bla.ico"
python3 "$SCRIPT_DIR/make_syso.py" "$ICO_FILE" "$SCRIPT_DIR/launcher/rsrc_windows_amd64.syso"
cp "$SCRIPT_DIR/launcher/rsrc_windows_amd64.syso" "$SCRIPT_DIR/installer/rsrc_windows_amd64.syso"

trap 'rm -f "$SCRIPT_DIR/launcher/rsrc_windows_amd64.syso" "$SCRIPT_DIR/installer/rsrc_windows_amd64.syso" "$SCRIPT_DIR/installer/payload.zip"; rm -rf "$BUILD_DIR"' EXIT

# 2. Compilar lanzador nativo MyKOS-Bla.exe
echo "▶ Compilando lanzador nativo MyKOS-Bla.exe (windows/amd64)..."
(
    cd "$SCRIPT_DIR"
    GOOS=windows GOARCH=amd64 CGO_ENABLED=0 "$GO_BIN" build \
        -trimpath -ldflags="-H=windowsgui -s -w" \
        -o "$BUILD_DIR/MyKOS-Bla.exe" ./launcher
)

# 3. Empaquetar payload limpio de la app en payload.zip (máxima compresión deflate)
echo "▶ Empaquetando payload de la aplicación..."
python3 - "$ROOT_DIR" "$BUILD_DIR/MyKOS-Bla.exe" "$SCRIPT_DIR/installer/payload.zip" <<'PY'
import sys, zipfile
from pathlib import Path

root = Path(sys.argv[1]).resolve()
launcher_exe = Path(sys.argv[2]).resolve()
out_zip = Path(sys.argv[3]).resolve()

include_files = [
    "server.py",
    "bootstrap.py",
    "tools_alexa.py",
    "phonon_worker.py",
    "start.bat",
    "launch_windows.bat",
    "README.md",
    "LICENSE",
    "version.json",
    "packaging/assets/mykos-bla.ico",
    "packaging/assets/mykos-bla.png",
]

with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
    zf.write(launcher_exe, "MyKOS-Bla.exe")
    for rel in include_files:
        p = root / rel
        if p.is_file():
            zf.write(p, rel)
    for folder in ("web", "assets"):
        base = root / folder
        if base.is_dir():
            for fp in sorted(base.rglob("*")):
                if fp.is_file() and not fp.name.endswith((".pyc", ".tmp", ".log")):
                    zf.write(fp, fp.relative_to(root).as_posix())
PY

# 4. Compilar instalador final auto-contenido MyKOS-Bla-Setup-<version>.exe
echo "▶ Compilando instalador final $SETUP_NAME (windows/amd64)..."
(
    cd "$SCRIPT_DIR"
    GOOS=windows GOARCH=amd64 CGO_ENABLED=0 "$GO_BIN" build \
        -trimpath -ldflags="-H=windowsgui -s -w" \
        -o "$DIST_DIR/$SETUP_NAME" ./installer
)

echo "============================================================"
echo "  ✅ Instalador Windows generado:"
echo "  $DIST_DIR/$SETUP_NAME ($(du -h "$DIST_DIR/$SETUP_NAME" | cut -f1))"
echo "============================================================"
