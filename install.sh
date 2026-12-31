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
REQUIRED_PACKAGES=(python3-venv python3-full python3-tk bluez git alsa-utils ffmpeg openssl)
MISSING=()
for package in "${REQUIRED_PACKAGES[@]}"; do
  dpkg -s "$package" >/dev/null 2>&1 || MISSING+=("$package")
done
if (("${#MISSING[@]}" > 0)); then
  sudo apt update
  sudo apt install -y "${MISSING[@]}"
fi

mkdir -p "$INSTALL_DIR" "$ICON_DIR" "$APPS_DIR"

# Keep a copy of the currently installed app files before replacing them.
if [[ -f "$INSTALL_DIR/app.py" ]]; then
  BACKUP_DIR="$HOME/.local/share/pi-led-backups/$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$BACKUP_DIR"
  for file in app.py mohuan.py remote.py xbox_control.py requirements.txt; do
    [[ -f "$INSTALL_DIR/$file" ]] && cp -p "$INSTALL_DIR/$file" "$BACKUP_DIR/$file"
  done
  echo "Previous app files backed up to: $BACKUP_DIR"
fi

if [[ "$SOURCE_DIR" != "$INSTALL_DIR" ]]; then
  cp "$SOURCE_DIR/app.py" "$INSTALL_DIR/app.py"
  cp "$SOURCE_DIR/mohuan.py" "$INSTALL_DIR/mohuan.py"
  cp "$SOURCE_DIR/remote.py" "$INSTALL_DIR/remote.py"
  cp "$SOURCE_DIR/xbox_control.py" "$INSTALL_DIR/xbox_control.py"
  cp "$SOURCE_DIR/requirements.txt" "$INSTALL_DIR/requirements.txt"
  mkdir -p "$INSTALL_DIR/assets"
  cp "$SOURCE_DIR/assets/pi-led.svg" "$INSTALL_DIR/assets/pi-led.svg"
  if [[ -f "$SOURCE_DIR/Alarm.m4a" ]]; then cp "$SOURCE_DIR/Alarm.m4a" "$INSTALL_DIR/Alarm.m4a"; fi
fi

python3 -m venv "$VENV"
"$VENV/bin/python" -m pip install --upgrade pip
"$VENV/bin/python" -m pip install -r "$INSTALL_DIR/requirements.txt"

cp "$INSTALL_DIR/assets/pi-led.svg" "$ICON_DIR/pi-led.svg"

cat > "$INSTALL_DIR/launch.sh" <<EOF
#!/usr/bin/env bash
set -e
SOURCE_DIR="$SOURCE_DIR"
INSTALL_DIR="$INSTALL_DIR"
VENV="$VENV"
# Refresh the app from its local Git checkout when internet is available.
if [[ -d "\$SOURCE_DIR/.git" ]]; then
  git -C "\$SOURCE_DIR" pull --ff-only --quiet || true
  cp "\$SOURCE_DIR/app.py" "\$INSTALL_DIR/app.py"
  cp "\$SOURCE_DIR/mohuan.py" "\$INSTALL_DIR/mohuan.py"
  cp "\$SOURCE_DIR/remote.py" "\$INSTALL_DIR/remote.py"
  cp "\$SOURCE_DIR/xbox_control.py" "\$INSTALL_DIR/xbox_control.py"
  cp "\$SOURCE_DIR/requirements.txt" "\$INSTALL_DIR/requirements.txt"
fi
# Install updated dependencies only when the Xbox SmartGlass module is missing.
exec "\$VENV/bin/python" "\$INSTALL_DIR/app.py"
EOF
chmod 755 "$INSTALL_DIR/launch.sh"

cat > "$APPS_DIR/pi-led.desktop" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=Pi-LED
Comment=Control your BJ_LED Bluetooth lights
Exec=$INSTALL_DIR/launch.sh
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
