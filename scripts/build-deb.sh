#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PKG_NAME="gdrive-linux"
VERSION="1.0.1"
ARCH="all"
STAGE_DIR="$ROOT_DIR/build/deb-stage"
DIST_DIR="$ROOT_DIR/dist"
DEB_PATH="$DIST_DIR/${PKG_NAME}_${VERSION}_${ARCH}.deb"

rm -rf "$STAGE_DIR"
mkdir -p \
  "$STAGE_DIR/DEBIAN" \
  "$STAGE_DIR/usr/lib/gdrive-linux/gdrive_linux" \
  "$STAGE_DIR/usr/bin" \
  "$STAGE_DIR/usr/share/applications" \
  "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps" \
  "$DIST_DIR"

cp "$ROOT_DIR/packaging/deb/control.in" "$STAGE_DIR/DEBIAN/control"
cp "$ROOT_DIR/src/gdrive_linux/"*.py "$STAGE_DIR/usr/lib/gdrive-linux/gdrive_linux/"
cp "$ROOT_DIR/packaging/desktop/gdrive-linux.desktop" "$STAGE_DIR/usr/share/applications/"
cp "$ROOT_DIR/packaging/icons/gdrive-linux.svg" "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/"

cat > "$STAGE_DIR/usr/bin/gdrive-linux" << 'EOF'
#!/usr/bin/env bash
export PYTHONPATH="/usr/lib/gdrive-linux${PYTHONPATH:+:$PYTHONPATH}"
exec /usr/bin/python3 -m gdrive_linux.cli "$@"
EOF

cat > "$STAGE_DIR/usr/bin/gdrive-linux-gui" << 'EOF'
#!/usr/bin/env bash
export PYTHONPATH="/usr/lib/gdrive-linux${PYTHONPATH:+:$PYTHONPATH}"
exec /usr/bin/python3 -m gdrive_linux.app "$@"
EOF

cat > "$STAGE_DIR/usr/bin/gdrive-linux-mount" << 'EOF'
#!/usr/bin/env bash
export PYTHONPATH="/usr/lib/gdrive-linux${PYTHONPATH:+:$PYTHONPATH}"
exec /usr/bin/python3 -m gdrive_linux.mount_runner "$@"
EOF

chmod 0755 \
  "$STAGE_DIR/usr/bin/gdrive-linux" \
  "$STAGE_DIR/usr/bin/gdrive-linux-gui" \
  "$STAGE_DIR/usr/bin/gdrive-linux-mount"

cat > "$STAGE_DIR/DEBIAN/postinst" << 'EOF'
#!/usr/bin/env bash
set -e
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database -q /usr/share/applications || true
fi
EOF
chmod 0755 "$STAGE_DIR/DEBIAN/postinst"

dpkg-deb --build --root-owner-group "$STAGE_DIR" "$DEB_PATH"
echo "Built package: $DEB_PATH"
