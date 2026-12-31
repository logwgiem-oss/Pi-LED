#!/usr/bin/env python3
"""Pi-LED: Raspberry Pi touchscreen controller and custom action buttons."""
import asyncio
import json
import math
import queue
import shutil
import subprocess
import tempfile
import threading
import tkinter as tk
import wave
from pathlib import Path
from tkinter import messagebox, scrolledtext, simpledialog
from mohuan import send_packet, make_power_packet, make_colour_packet

BG, PANEL = "#101827", "#1e293b"
TEXT, MUTED, ACCENT = "#f8fafc", "#94a3b8", "#38bdf8"
TARGET_NAME = "BJ_LED"
CONFIG_DIR = Path.home() / ".config" / "pi-led"
BUTTONS_FILE = CONFIG_DIR / "buttons.json"
SOUND_FILE = Path(tempfile.gettempdir()) / "pi-led-alarm.wav"
ACTION_LABELS = {
    "flash_red": "Fade red, then off",
    "sound": "Play alarm sound",
    "wait": "Wait 1 second",
    "stop": "Stop sequence",
}


def make_alarm_wav():
    """Create a short, moderate-volume two-tone alert using the Python standard library."""
    rate, duration, volume = 22050, 1.8, 0.22
    with wave.open(str(SOUND_FILE), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        frames = bytearray()
        for i in range(int(rate * duration)):
            t = i / rate
            freq = 660 if int(t / 0.3) % 2 == 0 else 880
            fade = min(1.0, t / 0.04, (duration - t) / 0.06)
            sample = int(32767 * volume * max(0, fade) *
                         math.sin(2 * math.pi * freq * t))
            frames.extend(sample.to_bytes(2, "little", signed=True))
        wav.writeframes(frames)


class MohuanApp:
    def __init__(self, root):
        self.root = root
        root.title("Pi-LED")
        root.configure(bg=BG)
        root.geometry("480x320")
        root.minsize(320, 240)
        self.power = False
        self.colour = "#3b82f6"
        self.effect = "Static"
        self.results = queue.Queue()
        self.busy = False
        self.device_address = None
        self.device_name = None
        self.discovered_devices = []
        self.custom_buttons = []
        self.sequence = []
        self.sequence_index = 0
        self.sequence_running = False
        self.audio_process = None
        self._load_buttons()
        self._build()
        self._refresh_custom_buttons()
        root.after(150, self._poll_results)
        root.protocol("WM_DELETE_WINDOW", self.close)

    def _load_buttons(self):
        try:
            data = json.loads(BUTTONS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                self.custom_buttons = [
                    item for item in data
                    if isinstance(item, dict) and isinstance(item.get("name"), str)
                    and isinstance(item.get("actions"), list)
                ]
        except (OSError, ValueError):
            self.custom_buttons = []

    def _save_buttons(self):
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        BUTTONS_FILE.write_text(
            json.dumps(self.custom_buttons, indent=2), encoding="utf-8"
        )

    def _build(self):
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=10, pady=(5, 0))
        tk.Label(header, text="Pi-LED", bg=BG, fg=TEXT,
                 font=("Arial", 16, "bold")).pack(side="left")
        tk.Label(header, text="MOHUAN CONTROL", bg=BG, fg=ACCENT,
                 font=("Arial", 8, "bold")).pack(side="right")

        connection = tk.Frame(self.root, bg=PANEL)
        connection.pack(fill="x", padx=8, pady=3)
        self.connection_label = tk.Label(
            connection, text="No LED selected • press SCAN", bg=PANEL, fg=MUTED,
            font=("Arial", 9, "bold"), anchor="w"
        )
        self.connection_label.pack(side="left", padx=6, pady=4, expand=True, fill="x")
        self.scan_button = tk.Button(
            connection, text="SCAN", command=self.scan_bluetooth,
            bg=ACCENT, fg="#082f49", relief="flat", font=("Arial", 8, "bold")
        )
        self.scan_button.pack(side="right", padx=3, pady=3, ipadx=4)
        self.inspect_button = tk.Button(
            connection, text="INSPECT", command=self.inspect_bluetooth,
            state="disabled", bg="#a78bfa", fg="#1e1b4b",
            relief="flat", font=("Arial", 8, "bold")
        )
        self.inspect_button.pack(side="right", padx=2, pady=3, ipadx=4)

        panel = tk.Frame(self.root, bg=PANEL)
        panel.pack(fill="x", padx=8, pady=3)
        self.power_btn = tk.Button(
            panel, text="TURN ON", command=self.toggle_power, bg="#16a34a",
            fg="white", relief="flat", font=("Arial", 11, "bold")
        )
        self.power_btn.pack(fill="x", padx=5, pady=(4, 1))
        row = tk.Frame(panel, bg=PANEL)
        row.pack(fill="x", padx=6)
        tk.Label(row, text="Brightness", bg=PANEL, fg=TEXT).pack(side="left")
        self.brightness_value = tk.Label(row, text="75%", bg=PANEL, fg=TEXT)
        self.brightness_value.pack(side="right")
        self.brightness = tk.Scale(
            panel, from_=0, to=100, orient="horizontal",
            command=self.on_brightness, showvalue=False, bg=PANEL, fg=TEXT,
            troughcolor="#475569", highlightthickness=0, sliderlength=20, bd=0
        )
        self.brightness.set(75)
        self.brightness.pack(fill="x", padx=4, pady=(0, 1))

        tk.Label(self.root, text="COLOUR", bg=BG, fg=TEXT,
                 font=("Arial", 8, "bold")).pack(anchor="w", padx=10)
        colour_row = tk.Frame(self.root, bg=BG)
        colour_row.pack(fill="x", padx=6, pady=1)
        for name, value in [
            ("Red", "#ef4444"), ("Blue", "#3b82f6"),
            ("Green", "#22c55e"), ("Purple", "#a855f7"),
            ("Amber", "#f59e0b"), ("White", "#ffffff"),
            ("Cyan", "#06b6d4"), ("Pink", "#ec4899"),
            ("Orange", "#f97316"), ("Yellow", "#eab308"),
            ("Teal", "#14b8a6"), ("Warm", "#ffcc80")
        ]:
            tk.Button(
                colour_row, text=name,
                command=lambda n=name,c=value:self.choose_colour(n,c),
                bg=value, fg="#111827" if name in ("Amber","White") else "white",
                relief="flat", font=("Arial", 7, "bold")
            ).pack(side="left", expand=True, fill="x", padx=2, ipady=3)

        custom_bar = tk.Frame(self.root, bg=BG)
        custom_bar.pack(fill="x", padx=8, pady=(3, 0))
        tk.Label(custom_bar, text="MY BUTTONS", bg=BG, fg=TEXT,
                 font=("Arial", 8, "bold")).pack(side="left")
        tk.Button(custom_bar, text="FADE RED", command=self.fade_red_action,
                  bg="#991b1b", fg="white", relief="flat",
                  font=("Arial", 8, "bold")).pack(side="right", padx=(3, 0))
        tk.Button(custom_bar, text="EDIT / ADD", command=self.open_button_editor,
                  bg="#334155", fg=TEXT, relief="flat",
                  font=("Arial", 8, "bold")).pack(side="right")
        self.custom_area = tk.Frame(self.root, bg=BG)
        self.custom_area.pack(fill="x", padx=6, pady=2)

        footer = tk.Frame(self.root, bg=BG)
        footer.pack(side="bottom", fill="x", padx=8, pady=3)
        self.status = tk.Label(footer, text="Ready • scan for BJ_LED",
                               bg=BG, fg=MUTED, font=("Arial", 7), anchor="w")
        self.status.pack(side="left", expand=True, fill="x")
        tk.Button(footer, text="STOP", command=self.stop_all,
                  bg="#b91c1c", fg="white", relief="flat",
                  font=("Arial", 9, "bold")).pack(side="right", ipadx=9)

    def _refresh_custom_buttons(self):
        for child in self.custom_area.winfo_children():
            child.destroy()
        for item in self.custom_buttons[:4]:
            tk.Button(
                self.custom_area, text=item["name"],
                command=lambda b=item:self.run_custom_button(b),
                bg=item.get("color", "#334155"), fg="white",
                relief="flat", font=("Arial", 8, "bold")
            ).pack(side="left", expand=True, fill="x", padx=2, ipady=5)
        if not self.custom_buttons:
            tk.Label(self.custom_area, text="No saved buttons yet — choose EDIT / ADD",
                     bg=BG, fg=MUTED, font=("Arial", 7)).pack(anchor="w")

    def open_button_editor(self):
        win = tk.Toplevel(self.root)
        win.title("Create a custom button")
        win.configure(bg=BG)
        win.geometry("390x300")
        tk.Label(win, text="BUTTON NAME", bg=BG, fg=TEXT,
                 font=("Arial", 9, "bold")).pack(anchor="w", padx=10, pady=(9, 2))
        name_var = tk.StringVar(value="RED ALERT")
        tk.Entry(win, textvariable=name_var, font=("Arial", 12)).pack(fill="x", padx=10)
        tk.Label(win, text="ACTIONS — add them in the order they should run",
                 bg=BG, fg=TEXT, font=("Arial", 8, "bold")).pack(anchor="w", padx=10, pady=(8, 2))
        action_var = tk.StringVar(value="Play alarm sound")
        choices = list(ACTION_LABELS.values())
        menu = tk.OptionMenu(win, action_var, *choices)
        menu.config(bg=PANEL, fg=TEXT, highlightthickness=0, relief="flat")
        menu.pack(fill="x", padx=10)
        action_list = tk.Listbox(win, height=5, bg=PANEL, fg=TEXT,
                                 selectbackground="#2563eb")
        action_list.pack(fill="both", expand=True, padx=10, pady=5)
        actions = []

        def add_action():
            label = action_var.get()
            key = next(k for k, v in ACTION_LABELS.items() if v == label)
            actions.append({"type": key})
            action_list.insert("end", f"{len(actions)}. {label}")

        def remove_action():
            selected = action_list.curselection()
            if selected:
                index = selected[0]
                action_list.delete(index)
                actions.pop(index)
                action_list.delete(0, "end")
                for i, action in enumerate(actions, 1):
                    action_list.insert("end", f"{i}. {ACTION_LABELS[action['type']]}")

        controls = tk.Frame(win, bg=BG)
        controls.pack(fill="x", padx=10, pady=3)
        tk.Button(controls, text="ADD ACTION", command=add_action,
                  bg=ACCENT, fg="#082f49", relief="flat").pack(side="left")
        tk.Button(controls, text="REMOVE", command=remove_action,
                  bg="#475569", fg=TEXT, relief="flat").pack(side="left", padx=5)

        def save():
            name = name_var.get().strip()
            if not name:
                messagebox.showinfo("Name needed", "Give your button a name.", parent=win)
                return
            if not actions:
                messagebox.showinfo("Add an action", "Add at least one action.", parent=win)
                return
            self.custom_buttons.append({
                "name": name[:22], "color": "#7f1d1d" if "ALERT" in name.upper() else "#334155",
                "actions": list(actions)
            })
            self._save_buttons()
            self._refresh_custom_buttons()
            win.destroy()
            self.status.config(text=f"Saved custom button: {name}")

        tk.Button(win, text="SAVE BUTTON", command=save, bg="#16a34a",
                  fg="white", relief="flat", font=("Arial", 9, "bold")).pack(
                      fill="x", padx=10, pady=(3, 8))

    def fade_red_action(self):
        """Run the built-in red-fade action without creating a custom button."""
        self.stop_all(update_status=False)
        self.sequence = [{"type": "flash_red"}]
        self.sequence_index = 0
        self.sequence_running = True
        self.status.config(text="Running red fade")
        self._run_next_action()

    def run_custom_button(self, button):
        self.stop_all(update_status=False)
        self.sequence = list(button.get("actions", []))
        self.sequence_index = 0
        self.sequence_running = True
        self.status.config(text=f"Running: {button['name']}")
        self._run_next_action()

    def _run_next_action(self):
        if not self.sequence_running:
            return
        if self.sequence_index >= len(self.sequence):
            self.sequence_running = False
            self.status.config(text="Custom button finished")
            return
        action = self.sequence[self.sequence_index]
        self.sequence_index += 1
        kind = action.get("type")
        if kind == "sound":
            self.play_alarm()
            self.root.after(1900, self._run_next_action)
        elif kind == "wait":
            self.root.after(1000, self._run_next_action)
        elif kind == "flash_red":
            if not self.device_address:
                self.status.config(text="Fade red needs a selected BJ_LED")
                self.sequence_running = False
                return
            from mohuan import make_effect_packet
            self._send_led_packet(make_effect_packet(0x01, speed=0x03), "red fade effect")
            self.root.after(4000, self._finish_red_fade)
        elif kind == "stop":
            self.stop_all()
        else:
            self.root.after(10, self._run_next_action)

    def _finish_red_fade(self):
        if not self.sequence_running:
            return
        self._run_next_action()

    def play_alarm(self):
        if not shutil.which("aplay"):
            self.status.config(text="Sound needs aplay (installer includes alsa-utils)")
            return
        try:
            make_alarm_wav()
            self.audio_process = subprocess.Popen(
                ["aplay", "-q", str(SOUND_FILE)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            self.status.config(text="Playing Pi-LED alert sound")
        except OSError as exc:
            self.status.config(text=f"Could not play sound: {exc}")

    def stop_all(self, update_status=True):
        self.sequence_running = False
        self.sequence = []
        self.sequence_index = 0
        if self.audio_process and self.audio_process.poll() is None:
            self.audio_process.terminate()
        self.audio_process = None
        if update_status:
            self.status.config(text="Stopped custom actions and audio")

    def scan_bluetooth(self):
        if self.busy:
            return
        self.busy = True
        self.scan_button.config(state="disabled")
        self.inspect_button.config(state="disabled")
        self.connection_label.config(text="Scanning for nearby LEDs…", fg=ACCENT)
        threading.Thread(target=self._scan_worker, daemon=True).start()

    def _scan_worker(self):
        try:
            from bleak import BleakScanner
            devices = asyncio.run(BleakScanner.discover(timeout=8.0))
            # Let the user choose from all nearby BLE devices.
            found = {}
            for device in devices:
                if device.address:
                    found[device.address] = (device.name or "Unknown device", device.address)
            self.results.put(("scan", list(found.values())))
        except Exception as exc:
            self.results.put(("error", f"Bluetooth scan failed: {exc}"))

    def _show_device_picker(self):
        win = tk.Toplevel(self.root)
        win.title("Choose an LED")
        win.configure(bg=BG)
        win.geometry("440x300")
        tk.Label(win, text="SELECT YOUR LED DEVICE", bg=BG, fg=TEXT,
                 font=("Arial", 11, "bold")).pack(anchor="w", padx=10, pady=8)
        listing = tk.Listbox(win, bg=PANEL, fg=TEXT, selectbackground="#2563eb",
                             font=("Arial", 10), height=10)
        listing.pack(fill="both", expand=True, padx=10, pady=5)
        for name, address in self.discovered_devices:
            listing.insert("end", f"{name}   •   {address}")

        def choose():
            selection = listing.curselection()
            if not selection:
                self.status.config(text="Tap a device in the list first")
                return
            self.device_name, self.device_address = self.discovered_devices[selection[0]]
            self.connection_label.config(text=f"Selected: {self.device_name}", fg="#86efac")
            self.inspect_button.config(state="normal")
            self.status.config(text=f"{self.device_name} selected • press INSPECT to examine it")
            win.destroy()

        tk.Button(win, text="USE SELECTED DEVICE", command=choose,
                  bg=ACCENT, fg="#082f49", relief="flat",
                  font=("Arial", 9, "bold")).pack(fill="x", padx=10, pady=8)

    def inspect_bluetooth(self):
        if not self.device_address or self.busy:
            return
        self.busy = True
        self.scan_button.config(state="disabled")
        self.inspect_button.config(state="disabled")
        self.connection_label.config(text=f"Connecting to {self.device_name or 'device'}…", fg=ACCENT)
        threading.Thread(target=self._inspect_worker, daemon=True).start()

    def _inspect_worker(self):
        async def inspect():
            from bleak import BleakClient
            lines = [f"Device: {self.device_name or 'Selected device'}",
                     f"Address: {self.device_address}", ""]
            async with BleakClient(self.device_address, timeout=15.0) as client:
                lines.append(f"Connected: {client.is_connected}")
                lines.append("GATT services and characteristics:")
                for service in client.services:
                    lines += ["", f"Service: {service.uuid}"]
                    for char in service.characteristics:
                        lines.append(f"  Characteristic: {char.uuid}")
                        lines.append(f"    Properties: {', '.join(char.properties)}")
            lines += ["", "No LED write commands were sent."]
            return "\n".join(lines)
        try:
            self.results.put(("inspect", asyncio.run(inspect())))
        except Exception as exc:
            self.results.put(("error", f"Could not inspect BJ_LED: {exc}"))

    def _poll_results(self):
        try:
            kind, payload = self.results.get_nowait()
        except queue.Empty:
            self.root.after(150, self._poll_results)
            return
        self.busy = False
        self.scan_button.config(state="normal")
        if kind == "scan":
            self.discovered_devices = payload
            if payload:
                self.connection_label.config(
                    text=f"{len(payload)} Bluetooth device(s) found • choose one",
                    fg="#86efac"
                )
                self.status.config(text="Choose your LED from the device list")
                self._show_device_picker()
            else:
                self.connection_label.config(text="No Bluetooth devices found", fg="#fbbf24")
                self.status.config(text="Switch on the LED and scan again")
        elif kind == "inspect":
            self.connection_label.config(text="GATT inspection complete", fg="#86efac")
            self.inspect_button.config(state="normal")
            self._show_report(payload)
        elif kind in ("command", "command_error"):
            self.status.config(text=payload)
        else:
            self.connection_label.config(text="Bluetooth operation failed", fg="#fca5a5")
            self.status.config(text=payload)
            if self.device_address:
                self.inspect_button.config(state="normal")
        self.root.after(150, self._poll_results)

    def _show_report(self, report):
        win = tk.Toplevel(self.root)
        win.title("BJ_LED Bluetooth details")
        win.configure(bg=BG)
        win.geometry("460x300")
        box = scrolledtext.ScrolledText(win, wrap="word", bg=PANEL, fg=TEXT,
                                        font=("Courier", 9), padx=8, pady=8)
        box.pack(fill="both", expand=True, padx=6, pady=6)
        box.insert("1.0", report)
        box.config(state="disabled")
        tk.Button(win, text="CLOSE", command=win.destroy, bg=ACCENT,
                  fg="#082f49", relief="flat").pack(pady=(0, 6))

    def report(self, message):
        self.status.config(text=message + " • LED commands pending protocol")

    def _send_led_packet(self, packet, description):
        if not self.device_address:
            self.status.config(text="Scan and select your BJ_LED first")
            return
        address = self.device_address
        self.status.config(text=f"Sending {description}…")

        def worker():
            try:
                asyncio.run(send_packet(address, packet))
                self.results.put(("command", f"{description} sent to {self.device_name or 'LED'}"))
            except Exception as exc:
                self.results.put(("command_error", f"{description} failed: {exc}"))

        threading.Thread(target=worker, daemon=True).start()

    def toggle_power(self):
        self.power = not self.power
        self.power_btn.config(text="TURN OFF" if self.power else "TURN ON",
                              bg="#dc4444" if self.power else "#16a34a")
        self._send_led_packet(make_power_packet(self.power),
                              "power on" if self.power else "power off")

    def on_brightness(self, value):
        percent = int(float(value))
        self.brightness_value.config(text=f"{percent}%")
        rgb = tuple(int(self.colour[i:i+2], 16) for i in (1, 3, 5))
        self._send_led_packet(make_colour_packet(rgb, int(percent * 255 / 100)),
                              f"brightness {percent}%")

    def choose_colour(self, name, value):
        self.colour = value
        rgb = tuple(int(value[i:i+2], 16) for i in (1, 3, 5))
        brightness = int(self.brightness.get() * 255 / 100)
        self._send_led_packet(make_colour_packet(rgb, brightness), f"{name} colour")

    def close(self):
        self.stop_all(update_status=False)
        self.root.destroy()


def main():
    root = tk.Tk()
    MohuanApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
