#!/usr/bin/env python3
"""Pi-LED touchscreen app: discovers BJ_LED and inspects its BLE services.

No Bluetooth writes are sent. Power/colour/effect controls remain disabled
as hardware commands until the controller protocol is understood.
"""
import asyncio
import queue
import threading
import tkinter as tk
from tkinter import scrolledtext

BG, PANEL = "#101827", "#1e293b"
TEXT, MUTED, ACCENT = "#f8fafc", "#94a3b8", "#38bdf8"
TARGET_NAME = "BJ_LED"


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
        self._build()
        root.after(150, self._poll_results)

    def _build(self):
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=10, pady=(5, 0))
        tk.Label(header, text="Pi-LED", bg=BG, fg=TEXT,
                 font=("Arial", 16, "bold")).pack(side="left")
        tk.Label(header, text="MOHUAN CONTROL", bg=BG, fg=ACCENT,
                 font=("Arial", 8, "bold")).pack(side="right")

        connection = tk.Frame(self.root, bg=PANEL)
        connection.pack(fill="x", padx=8, pady=4)
        self.connection_label = tk.Label(
            connection, text="Not connected • BJ_LED", bg=PANEL, fg=MUTED,
            font=("Arial", 9, "bold"), anchor="w"
        )
        self.connection_label.pack(side="left", padx=7, pady=5, expand=True, fill="x")
        self.scan_button = tk.Button(
            connection, text="SCAN", command=self.scan_bluetooth,
            bg=ACCENT, fg="#082f49", relief="flat", font=("Arial", 8, "bold")
        )
        self.scan_button.pack(side="right", padx=(2, 5), pady=4, ipadx=5, ipady=3)
        self.inspect_button = tk.Button(
            connection, text="INSPECT", command=self.inspect_bluetooth,
            state="disabled", bg="#a78bfa", fg="#1e1b4b",
            relief="flat", font=("Arial", 8, "bold")
        )
        self.inspect_button.pack(side="right", padx=2, pady=4, ipadx=5, ipady=3)

        tk.Label(self.root, text="POWER & BRIGHTNESS", bg=BG, fg=TEXT,
                 font=("Arial", 9, "bold")).pack(anchor="w", padx=11)
        panel = tk.Frame(self.root, bg=PANEL)
        panel.pack(fill="x", padx=8, pady=3)
        self.power_btn = tk.Button(
            panel, text="TURN ON", command=self.toggle_power, bg="#16a34a",
            fg="white", relief="flat", font=("Arial", 11, "bold")
        )
        self.power_btn.pack(fill="x", padx=6, pady=(4, 1))
        row = tk.Frame(panel, bg=PANEL)
        row.pack(fill="x", padx=7)
        tk.Label(row, text="Brightness", bg=PANEL, fg=TEXT).pack(side="left")
        self.brightness_value = tk.Label(row, text="75%", bg=PANEL, fg=TEXT)
        self.brightness_value.pack(side="right")
        self.brightness = tk.Scale(
            panel, from_=0, to=100, orient="horizontal",
            command=self.on_brightness, showvalue=False, bg=PANEL, fg=TEXT,
            troughcolor="#475569", highlightthickness=0, sliderlength=22, bd=0
        )
        self.brightness.set(75)
        self.brightness.pack(fill="x", padx=5, pady=(0, 1))

        tk.Label(self.root, text="COLOUR", bg=BG, fg=TEXT,
                 font=("Arial", 9, "bold")).pack(anchor="w", padx=11)
        colour_row = tk.Frame(self.root, bg=BG)
        colour_row.pack(fill="x", padx=7, pady=2)
        for name, value in [("Red","#ef4444"),("Blue","#3b82f6"),
                            ("Green","#22c55e"),("Purple","#a855f7"),
                            ("Amber","#f59e0b"),("White","#ffffff")]:
            tk.Button(
                colour_row, text=name,
                command=lambda n=name,c=value:self.choose_colour(n,c),
                bg=value, fg="#111827" if name in ("Amber","White") else "white",
                relief="flat", font=("Arial", 8, "bold")
            ).pack(side="left", expand=True, fill="x", padx=2, ipady=4)

        tk.Label(self.root, text="EFFECT", bg=BG, fg=TEXT,
                 font=("Arial", 9, "bold")).pack(anchor="w", padx=11)
        effect_row = tk.Frame(self.root, bg=BG)
        effect_row.pack(fill="x", padx=7, pady=2)
        for name in ("Static", "Rainbow", "Pulse", "Fade"):
            tk.Button(
                effect_row, text=name, command=lambda n=name:self.choose_effect(n),
                bg="#334155", fg=TEXT, relief="flat",
                font=("Arial", 8, "bold")
            ).pack(side="left", expand=True, fill="x", padx=2, ipady=4)

        self.status = tk.Label(
            self.root, text="Ready • scan for BJ_LED to begin",
            bg=BG, fg=MUTED, font=("Arial", 8), anchor="w", wraplength=455
        )
        self.status.pack(side="bottom", fill="x", padx=9, pady=4)

    def _start_job(self, label, worker):
        if self.busy:
            return
        self.busy = True
        self.scan_button.config(state="disabled")
        self.inspect_button.config(state="disabled")
        self.connection_label.config(text=label, fg=ACCENT)
        threading.Thread(target=worker, daemon=True).start()

    def scan_bluetooth(self):
        self._start_job("Scanning for BJ_LED…", self._scan_worker)
        self.status.config(text="Searching nearby Bluetooth devices…")

    def _scan_worker(self):
        try:
            from bleak import BleakScanner
            devices = asyncio.run(BleakScanner.discover(timeout=8.0))
            matches = [(d.name or TARGET_NAME, d.address) for d in devices
                       if (d.name or "").casefold() == TARGET_NAME.casefold()]
            self.results.put(("scan", matches))
        except Exception as exc:
            self.results.put(("error", f"Bluetooth scan failed: {exc}"))

    def inspect_bluetooth(self):
        if not self.device_address:
            return
        self._start_job("Connecting to BJ_LED…", self._inspect_worker)
        self.status.config(text="Connecting and reading the GATT service list…")

    def _inspect_worker(self):
        async def inspect():
            from bleak import BleakClient
            lines = [f"Device: {TARGET_NAME}", f"Address: {self.device_address}", ""]
            async with BleakClient(self.device_address, timeout=15.0) as client:
                lines.append(f"Connected: {client.is_connected}")
                lines.append("GATT services and characteristics:")
                for service in client.services:
                    lines.append("")
                    lines.append(f"Service: {service.uuid}")
                    if service.description:
                        lines.append(f"  Description: {service.description}")
                    for char in service.characteristics:
                        props = ", ".join(char.properties) or "no properties listed"
                        lines.append(f"  Characteristic: {char.uuid}")
                        lines.append(f"    Properties: {props}")
                        if char.description:
                            lines.append(f"    Description: {char.description}")
                        for descriptor in char.descriptors:
                            lines.append(f"    Descriptor: {descriptor.uuid}")
            lines.extend(["", "No write commands were sent.",
                          "Share this report so we can identify the correct controls."])
            return "\n".join(lines)
        try:
            report = asyncio.run(inspect())
            self.results.put(("inspect", report))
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
            if payload:
                self.device_address = payload[0][1]
                self.connection_label.config(text="BJ_LED found", fg="#86efac")
                self.inspect_button.config(state="normal")
                self.status.config(text="BJ_LED found • press INSPECT to examine its controls")
            else:
                self.connection_label.config(text="BJ_LED not found", fg="#fbbf24")
                self.status.config(text="Switch on the strip and press SCAN again")
        elif kind == "inspect":
            self.connection_label.config(text="GATT inspection complete", fg="#86efac")
            self.status.config(text="Service report ready • no LED commands were sent")
            self._show_report(payload)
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
        text = scrolledtext.ScrolledText(
            win, wrap="word", bg=PANEL, fg=TEXT, insertbackground=TEXT,
            font=("Courier", 9), padx=8, pady=8
        )
        text.pack(fill="both", expand=True, padx=6, pady=6)
        text.insert("1.0", report)
        text.config(state="disabled")
        tk.Button(win, text="CLOSE", command=win.destroy, bg=ACCENT,
                  fg="#082f49", relief="flat").pack(pady=(0, 6))

    def report(self, message):
        self.status.config(text=message + " • hardware commands not enabled yet")

    def toggle_power(self):
        self.power = not self.power
        self.power_btn.config(text="TURN OFF" if self.power else "TURN ON",
                              bg="#dc4444" if self.power else "#16a34a")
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
