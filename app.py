#!/usr/bin/env python3
"""Mohuan Control — Raspberry Pi touchscreen interface.

The interface is usable now. LED commands are deliberately not sent until
the BJ_LED controller's BLE protocol has been identified and tested.
"""
import tkinter as tk
from tkinter import ttk

BG = "#101827"
PANEL = "#1e293b"
TEXT = "#f8fafc"
MUTED = "#94a3b8"
ACCENT = "#38bdf8"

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
        self._build()

    def _build(self):
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=10, pady=(7, 2))
        tk.Label(header, text="MOHUAN", bg=BG, fg=TEXT,
                 font=("Arial", 17, "bold")).pack(side="left")
        tk.Label(header, text="PI-LED", bg=BG, fg=ACCENT,
                 font=("Arial", 9, "bold")).pack(side="right")

        tk.Label(self.root, text="LIGHT CONTROL", bg=BG, fg=MUTED,
                 font=("Arial", 9, "bold")).pack(anchor="w", padx=12)

        panel = tk.Frame(self.root, bg=PANEL)
        panel.pack(fill="x", padx=9, pady=5)

        self.power_btn = tk.Button(
            panel, text="TURN ON", command=self.toggle_power,
            bg="#16a34a", fg="white", activebackground="#15803d",
            font=("Arial", 13, "bold"), relief="flat", height=1
        )
        self.power_btn.pack(fill="x", padx=7, pady=(7, 4))

        row = tk.Frame(panel, bg=PANEL)
        row.pack(fill="x", padx=7, pady=(2, 5))
        tk.Label(row, text="Brightness", bg=PANEL, fg=TEXT,
                 font=("Arial", 9, "bold")).pack(side="left")
        self.brightness_value = tk.Label(
            row, text="75%", bg=PANEL, fg=TEXT, width=5
        )
        self.brightness_value.pack(side="right")
        self.brightness = tk.Scale(
            panel, from_=0, to=100, orient="horizontal",
            command=self.on_brightness, showvalue=False,
            bg=PANEL, fg=TEXT, troughcolor="#475569",
            highlightthickness=0, sliderlength=22, bd=0
        )
        self.brightness.set(75)
        self.brightness.pack(fill="x", padx=5, pady=(0, 5))

        tk.Label(self.root, text="COLOUR", bg=BG, fg=TEXT,
                 font=("Arial", 9, "bold")).pack(anchor="w", padx=12)
        colours = [
            ("Red", "#ef4444"), ("Blue", "#3b82f6"),
            ("Green", "#22c55e"), ("Purple", "#a855f7"),
            ("Amber", "#f59e0b"), ("White", "#ffffff")
        ]
        colour_row = tk.Frame(self.root, bg=BG)
        colour_row.pack(fill="x", padx=8, pady=3)
        for name, value in colours:
            tk.Button(
                colour_row, text=name,
                command=lambda n=name, c=value: self.choose_colour(n, c),
                bg=value, fg="#111827" if name in ("Amber", "White") else "white",
                activebackground=value, relief="flat",
                font=("Arial", 8, "bold")
            ).pack(side="left", expand=True, fill="x", padx=2, ipady=7)

        tk.Label(self.root, text="EFFECT", bg=BG, fg=TEXT,
                 font=("Arial", 9, "bold")).pack(anchor="w", padx=12, pady=(2, 0))
        effect_row = tk.Frame(self.root, bg=BG)
        effect_row.pack(fill="x", padx=8, pady=3)
        for name in ("Static", "Rainbow", "Pulse", "Fade"):
            tk.Button(
                effect_row, text=name,
                command=lambda n=name: self.choose_effect(n),
                bg="#334155", fg=TEXT, activebackground="#475569",
                relief="flat", font=("Arial", 8, "bold")
            ).pack(side="left", expand=True, fill="x", padx=2, ipady=6)

        self.status = tk.Label(
            self.root, text="Interface ready • LED protocol not connected",
            bg=BG, fg=MUTED, font=("Arial", 8),
            anchor="w", wraplength=455
        )
        self.status.pack(side="bottom", fill="x", padx=10, pady=5)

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
