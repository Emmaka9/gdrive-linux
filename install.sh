#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
"$ROOT_DIR/scripts/build-deb.sh"

DEB_FILE="$(ls -1t "$ROOT_DIR"/dist/gdrive-linux_*_all.deb | head -n 1)"
echo "Installing $DEB_FILE (apt will install any missing system dependencies)..."
sudo apt-get update
sudo apt-get install -y "$DEB_FILE"

echo
echo "Installed! Launch 'Google Drive for Linux' from your app menu, or run:"
echo "  gdrive-linux-gui"
echo "  gdrive-linux setup"
