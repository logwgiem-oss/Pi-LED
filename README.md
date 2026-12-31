# Pi-LED — Mohuan / BJ_LED controller

A Raspberry Pi desktop and touchscreen app for a MohuanLED / BJ_LED Bluetooth LED strip.

## Features

- Touchscreen-friendly control dashboard
- Bluetooth scan button that searches for the exact device name `BJ_LED`
- Desktop application-menu entry and optional desktop shortcut
- Custom SVG app icon
- Installer creates a Python virtual environment and installs dependencies

**Hardware-control status:** The power, colour, brightness and effect controls are currently UI placeholders. The Bluetooth scan can discover the device, but the GATT services, writable characteristic and command format still need to be identified before the app can control the strip.

## Install on Raspberry Pi OS Desktop

From a terminal, in the cloned repository folder:

```bash
git clone https://github.com/logwgiem-oss/Pi-LED.git
cd Pi-LED
bash install.sh
```

After installation, launch **Pi-LED** from the Applications menu or the desktop shortcut (if the Desktop folder exists).

The installer uses a per-app Python virtual environment rather than modifying system Python. Raspberry Pi OS documents virtual environments as the supported approach for pip-installed packages on Bookworm and later.

## Development

- `app.py` — Tkinter interface and BLE discovery
- `requirements.txt` — Python package dependencies
- `install.sh` — Raspberry Pi OS installer
- `assets/pi-led.svg` — app icon

The app runs locally on the Raspberry Pi. GitHub hosts the source code; GitHub Pages is not required.
