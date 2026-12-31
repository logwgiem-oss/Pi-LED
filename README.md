# Pi-LED — Mohuan / BJ_LED controller

A Raspberry Pi touchscreen app for controlling a MohuanLED / BJ_LED Bluetooth LED strip.

## Features

- Touchscreen-friendly power, brightness and colour controls
- Bluetooth discovery and device selection
- Built-in Rainbow and Colour Jump effects
- Local-network control for Apple Siri Shortcuts (no cloud API or subscription)
- Token-protected HTTP endpoint; token stored in `~/.config/pi-led/remote-token`

## Install on Raspberry Pi OS Desktop

```bash
git clone https://github.com/logwgiem-oss/Pi-LED.git
cd Pi-LED
bash install.sh
```

Launch **Pi-LED** from the Applications menu or desktop shortcut. The local Siri-control server starts automatically on port 8765. The Pi and iPhone must be on the same trusted Wi-Fi network.

## Set up Siri Shortcuts

1. Open Pi-LED on the Raspberry Pi and tap **SIRI** in the bottom bar.
2. On the iPhone, open **Shortcuts**, create a new shortcut, and add **Get Contents of URL**.
3. Set the URL to the address shown in Pi-LED, ending in `/api/command`.
4. Set the method to **POST**.
5. Set the request body to **JSON**.
6. Add a request header: key `Authorization`, value `Bearer YOUR_TOKEN` (replace with the token shown in Pi-LED).
7. Use one of the JSON request bodies below. Name the shortcut, then run it by asking Siri for that shortcut's name.

| Action | JSON body |
|---|---|
| Turn on | `{"command":"power","on":true}` |
| Turn off | `{"command":"power","on":false}` |
| Red | `{"command":"colour","hex":"#ff0000"}` |
| Blue | `{"command":"colour","hex":"#0000ff"}` |
| Set brightness to 50% | `{"command":"brightness","value":50}` |
| Rainbow effect | `{"command":"effect","name":"rainbow"}` |
| Colour jump | `{"command":"effect","name":"colour_jump"}` |
| Stop effects/audio | `{"command":"stop"}` |

The Pi must already have the LED selected in the Pi-LED app. If the Pi's Wi-Fi address changes, update the shortcut URL. A DHCP reservation in the router can keep that address stable.

## Xbox One wake and Gaming Time

The Pi can discover an awake Xbox One on the same local network, save its
SmartGlass Live ID and last-known address in
`~/.config/pi-led/xbox.json`, and use that saved identity for later wake
requests. The first discovery must be run while the Xbox is awake and in
Sleep/Standby mode must be enabled for network wake to work.

Send these commands to the existing `/api/command` endpoint:

| Action | JSON body |
|---|---|
| Discover and remember Xbox (run once while awake) | `{"command":"xbox_discover"}` |
| Wake remembered Xbox | `{"command":"xbox_wake"}` |
| Wake Xbox and turn LEDs on | `{"command":"gaming_time"}` |

The saved identity persists across Pi-LED restarts. If the console is reset or
its network identity changes, run discovery again. The wake request is local
SmartGlass UDP traffic; the Pi and Xbox must be on the same LAN.

## Security note

This lightweight local endpoint uses a secret bearer token but plain HTTP. Use it only on a trusted private Wi-Fi network, keep the token private, and do not expose port 8765 to the internet. The token file is created with owner-only permissions.

## Project files

- `app.py` — touchscreen interface and Bluetooth control
- `mohuan.py` — BLE packet transport
- `remote.py` — authenticated local Siri-control server
- `install.sh` — Raspberry Pi OS installer
- `requirements.txt` — Python dependencies
- `assets/pi-led.svg` — application icon
