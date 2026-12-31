#!/usr/bin/env python3
"""Mohuan Control touchscreen app for Raspberry Pi.

Bluetooth discovery is implemented. LED commands remain disabled until the
BJ_LED GATT service and command protocol are identified.
"""
import asyncio
import queue
import threading
import tkinter as tk

BG, PANEL = "#101827", "#1e293b"
TEXT, MUTED, ACCENT = "#f8fafc", "#94a3b8", "#38bdf8"
TARGET_NAME = "BJ_LED"


class MohuanApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Mohuan Control")
        self.root.configure(bg=BG)
        self.root.geometry("480x320")
        self.root.minsize(320, 240)
        self.power = False
        self.colour = "#3b82f6"
        self.effect = "Static"
        self.scan_queue = queue.Queue()
        self.scanning = False
        self.device_address = None
        self._build()
        self.root.after(150, self._process_scan_result)

    def _build(self):
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=10, pady=(5, 0))
        tk.Label(header, text="MOHUAN", bg=BG, fg=TEXT,
                 font=("Arial", 16, "bold")).pack(side="left")
        tk.Label(header, text="PI-LED", bg=BG, fg=ACCENT,
                 font=("Arial", 9, "bold")).pack(side="right")

        connection = tk.Frame(self.root, bg=PANEL)
        connection.pack(fill="x", padx=8, pady=4)
        self.connection_label = tk.Label(
            connection, text="Not connected • BJ_LED",
            bg=PANEL, fg=MUTED, font=("Arial", 9, "bold"), anchor="w"
        )
        self.connection_label.pack(side="left", padx=7, pady=5, expand=True, fill="x")
        self.scan_button = tk.Button(
            connection, text="SCAN", command=self.scan_bluetooth,
            bg=ACCENT, fg="#082f49", activebackground="#7dd3fc",
            relief="flat", font=("Arial", 9, "bold")
        )
        self.scan_button.pack(side="right", padx=6, pady=4, ipadx=8, ipady=3)

        tk.Label(self.root, text="POWER & BRIGHTNESS", bg=BG, fg=TEXT,
                 font=("Arial", 9, "bold")).pack(anchor="w", padx=11)
        panel = tk.Frame(self.root, bg=PANEL)
        panel.pack(fill="x", padx=8, pady=3)
        self.power_btn = tk.Button(
            panel, text="TURN ON", command=self.toggle_power,
            bg="#16a34a", fg="white", activebackground="#15803d",
            font=("Arial", 12, "bold"), relief="flat"
        )
        self.power_btn.pack(fill="x", padx=6, pady=(5, 2))
        row = tk.Frame(panel, bg=PANEL)
        row.pack(fill="x", padx=7)
        tk.Label(row, text="Brightness", bg=PANEL, fg=TEXT,
                 font=("Arial", 9, "bold")).pack(side="left")
        self.brightness_value = tk.Label(row, text="75%", bg=PANEL, fg=TEXT)
        self.brightness_value.pack(side="right")
        self.brightness = tk.Scale(
            panel, from_=0, to=100, orient="horizontal",
            command=self.on_brightness, showvalue=False, bg=PANEL, fg=TEXT,
            troughcolor="#475569", highlightthickness=0, sliderlength=22, bd=0
        )
        self.brightness.set(75)
        self.brightness.pack(fill="x", padx=5, pady=(0, 2))

        tk.Label(self.root, text="COLOUR", bg=BG, fg=TEXT,
                 font=("Arial", 9, "bold")).pack(anchor="w", padx=11)
        colour_row = tk.Frame(self.root, bg=BG)
        colour_row.pack(fill="x", padx=7, pady=2)
        colours = [("Red", "#ef4444"), ("Blue", "#3b82f6"),
                   ("Green", "#22c55e"), ("Purple", "#a855f7"),
                   ("Amber", "#f59e0b"), ("White", "#ffffff")]
        for name, value in colours:
            tk.Button(
                colour_row, text=name,
                command=lambda n=name, c=value: self.choose_colour(n, c),
                bg=value, fg="#111827" if name in ("Amber", "White") else "white",
                activebackground=value, relief="flat",
                font=("Arial", 8, "bold")
            ).pack(side="left", expand=True, fill="x", padx=2, ipady=5)

        tk.Label(self.root, text="EFFECT", bg=BG, fg=TEXT,
                 font=("Arial", 9, "bold")).pack(anchor="w", padx=11)
        effect_row = tk.Frame(self.root, bg=BG)
        effect_row.pack(fill="x", padx=7, pady=2)
        for name in ("Static", "Rainbow", "Pulse", "Fade"):
            tk.Button(
                effect_row, text=name,
                command=lambda n=name: self.choose_effect(n),
                bg="#334155", fg=TEXT, activebackground="#475569",
                relief="flat", font=("Arial", 8, "bold")
            ).pack(side="left", expand=True, fill="x", padx=2, ipady=5)

        self.status = tk.Label(
            self.root, text="Ready • controls await BJ_LED protocol",
            bg=BG, fg=MUTED, font=("Arial", 8), anchor="w",
            wraplength=455
        )
        self.status.pack(side="bottom", fill="x", padx=9, pady=4)

    def scan_bluetooth(self):
        if self.scanning:
            return
        self.scanning = True
        self.scan_button.config(state="disabled", text="SCANNING")
        self.connection_label.config(text="Looking for BJ_LED…", fg=ACCENT)
        self.status.config(text="Bluetooth scan running…")
        threading.Thread(target=self._scan_worker, daemon=True).start()

    def _scan_worker(self):
        try:
            from bleak import BleakScanner
            devices = asyncio.run(BleakScanner.discover(timeout=8.0))
            matches = []
            for device in devices:
                name = device.name or ""
                if name.casefold() == TARGET_NAME.casefold():
                    matches.append((name, device.address))
            self.scan_queue.put(("ok", matches))
        except Exception as exc:
            self.scan_queue.put(("error", str(exc)))

    def _process_scan_result(self):
        try:
            result_type, result = self.scan_queue.get_nowait()
        except queue.Empty:
            self.root.after(150, self._process_scan_result)
            return
        self.scanning = False
        self.scan_button.config(state="normal", text="SCAN")
        if result_type == "error":
            self.connection_label.config(text="Bluetooth scan unavailable", fg="#fca5a5")
            self.status.config(text=f"Scan error: {result}")
        elif result:
            name, address = result[0]
            self.device_address = address
            self.connection_label.config(text=f"{name} found", fg="#86efac")
            self.status.config(text=f"Found {name} • {address}")
        else:
            self.connection_label.config(text="BJ_LED not found", fg="#fbbf24")
            self.status.config(text="Switch on the strip and try SCAN again")
        self.root.after(150, self._process_scan_result)

    def report(self, message):
        self.status.config(text=message + " • awaiting BJ_LED protocol")

    def toggle_power(self):
        self.power = not self.power
        self.power_btn.config(
            text="TURN OFF" if self.power else "TURN ON",
            bg="#dc4444" if self.power else "#16a34a"
        )
        self.report("Power on selected" if self.power else "Power off selected")

    def on_brightness(self, value):
        number = int(float(value))
        self.brightness_value.config(text=f"{number}%")
        self.report(f"Brightness {number}% selected")

    def choose_colour(self, name, value):
        self.colour = value
        self.report(f"{name} selected")

    def choose_effect(self, name):
        self.effect = name
        self.report(f"{name} effect selected")


def main():
    root = tk.Tk()
    MohuanApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
