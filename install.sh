#!/usr/bin/env bash
set -euo pipefail

APP_NAME="Pi-LED"
REPO_URL="https://github.com/logwgiem-oss/Pi-LED.git"
SOURCE_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_DIR="$HOME/.local/share/pi-led"
VENV="$INSTALL_DIR/.venv"
ICON_DIR="$HOME/.local/share/icons"
APPS_DIR="$HOME/.local/share/applications"
DESKTOP_DIR="$HOME/Desktop"

echo "Installing Pi-LED for the current user…"
sudo apt update
sudo apt install -y python3-venv python3-full python3-tk bluez git alsa-utils

mkdir -p "$INSTALL_DIR" "$ICON_DIR" "$APPS_DIR"
if [[ "$SOURCE_DIR" != "$INSTALL_DIR" ]]; then
  cp "$SOURCE_DIR/app.py" "$INSTALL_DIR/app.py"
  cp "$SOURCE_DIR/requirements.txt" "$INSTALL_DIR/requirements.txt"
  mkdir -p "$INSTALL_DIR/assets"
  cp "$SOURCE_DIR/assets/pi-led.svg" "$INSTALL_DIR/assets/pi-led.svg"
fi

python3 -m venv "$VENV"
"$VENV/bin/python" -m pip install --upgrade pip
"$VENV/bin/python" -m pip install -r "$INSTALL_DIR/requirements.txt"

cp "$INSTALL_DIR/assets/pi-led.svg" "$ICON_DIR/pi-led.svg"

cat > "$APPS_DIR/pi-led.desktop" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=Pi-LED
Comment=Control your BJ_LED Bluetooth lights
Exec=$VENV/bin/python $INSTALL_DIR/app.py
Path=$INSTALL_DIR
Icon=$ICON_DIR/pi-led.svg
Terminal=false
Categories=Utility;
StartupNotify=true
EOF
chmod 644 "$APPS_DIR/pi-led.desktop"

if [[ -d "$DESKTOP_DIR" ]]; then
  cp "$APPS_DIR/pi-led.desktop" "$DESKTOP_DIR/pi-led.desktop"
  chmod 755 "$DESKTOP_DIR/pi-led.desktop"
fi

echo
echo "Pi-LED has been installed."
echo "Find Pi-LED in the Applications menu"
if [[ -d "$DESKTOP_DIR" ]]; then
  echo "and on your Desktop."
fi
echo "The installer does not change Bluetooth pairing or LED settings."
