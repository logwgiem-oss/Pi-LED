# Pi-LED — Mohuan Control

A Python touchscreen dashboard for a Raspberry Pi 3 and a 3.5-inch GPIO display, intended to control a MohuanLED / BJ_LED Bluetooth LED strip.

## Current status

- [x] Initial touchscreen interface
- [ ] Identify the 3.5-inch display driver and confirm screen orientation
- [ ] Identify the BJ_LED BLE service, characteristic, and command format
- [ ] Implement and test Bluetooth controls
- [ ] Add a local HTTP API for iPhone access and Siri Shortcuts
- [ ] Add authentication and safe local-network configuration

**Important:** The current interface is a UI prototype. Its buttons change the on-screen selection only; they do not yet send Bluetooth commands to the LED strip. The BLE protocol must be confirmed before hardware control is implemented.

## Run on Raspberry Pi OS

Tkinter is usually included with Raspberry Pi OS. If it is missing:

```bash
sudo apt update
sudo apt install python3-tk
```

Clone the repository and run:

```bash
git clone https://github.com/logwgiem-oss/Pi-LED.git
cd Pi-LED
python3 app.py
```

## Notes

The interface starts at 480x320, a common resolution for 3.5-inch GPIO displays. Display drivers, rotation, and touch calibration depend on the exact screen model.
