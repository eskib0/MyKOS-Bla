#!/usr/bin/env bash
# ==============================================================================
# Constructor de paquete Debian (.deb) para MyKOS-Bla
# Genera: dist/mykos-bla_<version>_amd64.deb
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
DIST_DIR="$ROOT_DIR/dist"

VERSION="$(python3 -c 'import json; print(json.load(open("'"$ROOT_DIR"'/version.json"))["version"])' 2>/dev/null || echo "3.0.0")"
ARCH="amd64"
PKG_NAME="mykos-bla_${VERSION}_${ARCH}"
STAGE_DIR="$ROOT_DIR/packaging/staging/$PKG_NAME"

echo "============================================================"
echo "  Construyendo paquete Debian: ${PKG_NAME}.deb"
echo "  Versión: $VERSION | Arquitectura: $ARCH"
echo "============================================================"

rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR/DEBIAN"
mkdir -p "$STAGE_DIR/opt/mykos-bla"
mkdir -p "$STAGE_DIR/usr/bin"
mkdir -p "$STAGE_DIR/usr/share/applications"
mkdir -p "$STAGE_DIR/usr/share/icons/hicolor/512x512/apps"

cat > "$STAGE_DIR/DEBIAN/control" <<EOF
Package: mykos-bla
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: ${ARCH}
Maintainer: Ruben <eskib0@github.com>
Depends: python3 (>= 3.10), python3-venv, python3-pip, curl, bash, ca-certificates, xdg-utils
Recommends: libvulkan1, libnotify-bin
Homepage: https://github.com/eskib0/MyKOS-Bla
Description: MyKOS-Bla - Asistente de Voz 100% Local en Espanol
 Asistente de voz local, soberano y en tiempo real con llama.cpp,
 speech.cpp (Qwen3-ASR + Silero-VAD), Phonon-40M-ES (28 voces en CPU,
 0 MB VRAM, incluida voz Igor), tarjeta flotante estilo Muse con avatares
 animados (Igorito, Guardian y MyKOSito 2.0), terminal segura de 3 niveles
 y boveda de memoria compatible con Obsidian.
EOF

cat > "$STAGE_DIR/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
chmod +x /opt/mykos-bla/packaging/linux/mykos-bla /opt/mykos-bla/start.sh /opt/mykos-bla/launch_desktop.sh /opt/mykos-bla/server.py /opt/mykos-bla/bootstrap.py
ln -sf /opt/mykos-bla/packaging/linux/mykos-bla /usr/bin/mykos-bla

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database -q /usr/share/applications || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
fi

echo "============================================================"
echo "  ¡MyKOS-Bla instalado con éxito!"
echo "  Ejecuta 'mykos-bla' o ábrelo desde tu menú de aplicaciones."
echo "============================================================"
exit 0
EOF
chmod 755 "$STAGE_DIR/DEBIAN/postinst"

cat > "$STAGE_DIR/DEBIAN/prerm" <<'EOF'
#!/bin/sh
set -e
pkill -f "/opt/mykos-bla/server.py" >/dev/null 2>&1 || true
pkill -f "/opt/mykos-bla/phonon_worker.py" >/dev/null 2>&1 || true
exit 0
EOF
chmod 755 "$STAGE_DIR/DEBIAN/prerm"

cat > "$STAGE_DIR/DEBIAN/postrm" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = "remove" ] || [ "$1" = "purge" ]; then
  rm -f /usr/bin/mykos-bla
  if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q /usr/share/applications || true
  fi
fi
exit 0
EOF
chmod 755 "$STAGE_DIR/DEBIAN/postrm"

echo "▶ Copiando archivos de la aplicación a /opt/mykos-bla..."
rsync -a \
  --exclude='.git' \
  --exclude='.gitignore' \
  --exclude='bin' \
  --exclude='models' \
  --exclude='data' \
  --exclude='runtime' \
  --exclude='dist' \
  --exclude='packaging/staging' \
  --exclude='packaging/windows/build' \
  --exclude='__pycache__' \
  --exclude='*.pyc' \
  --exclude='*.log' \
  --exclude='*.tmp' \
  --exclude='.env*' \
  "$ROOT_DIR/" "$STAGE_DIR/opt/mykos-bla/"

chmod +x "$STAGE_DIR/opt/mykos-bla/packaging/linux/mykos-bla"
cp "$ROOT_DIR/packaging/linux/mykos-bla.desktop" "$STAGE_DIR/usr/share/applications/mykos-bla.desktop"
cp "$ROOT_DIR/packaging/assets/mykos-bla.png" "$STAGE_DIR/usr/share/icons/hicolor/512x512/apps/mykos-bla.png"
ln -sf /opt/mykos-bla/packaging/linux/mykos-bla "$STAGE_DIR/usr/bin/mykos-bla"

mkdir -p "$DIST_DIR"
echo "▶ Empaquetando con dpkg-deb..."
dpkg-deb --build --root-owner-group "$STAGE_DIR" "$DIST_DIR/${PKG_NAME}.deb"
rm -rf "$ROOT_DIR/packaging/staging"

echo "============================================================"
echo "  ✅ Paquete Debian generado:"
echo "  $DIST_DIR/${PKG_NAME}.deb ($(du -h "$DIST_DIR/${PKG_NAME}.deb" | cut -f1))"
echo "============================================================"
