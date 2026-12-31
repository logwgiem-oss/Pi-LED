#!/usr/bin/env python3
"""Pi-LED: Raspberry Pi touchscreen controller and custom action buttons."""
import asyncio
import colorsys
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
SOUND_FILE = Path(tempfile.gettempdir()) / "pi-led-alarm.wav"
import json
import secrets
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CONFIG_DIR = Path.home() / ".config" / "pi-led"
TOKEN_FILE = CONFIG_DIR / "remote-token"
PORT = 8765


def load_or_create_token():
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        token = TOKEN_FILE.read_text(encoding="utf-8").strip()
        if len(token) >= 32:
            return token
    except OSError:
        pass
    token = secrets.token_urlsafe(32)
    TOKEN_FILE.write_text(token + "\n", encoding="utf-8")
    TOKEN_FILE.chmod(0o600)
    return token


def lan_ip():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("192.0.2.1", 80))
        return sock.getsockname()[0]
    except OSError:
        return "RASPBERRY_PI_IP"
    finally:
        sock.close()


class PiLEDHTTPServer:
    def __init__(self, callback):
        self.callback = callback
        self.token = load_or_create_token()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                return

            def send_json(self, status, payload):
                body = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path != "/":
                    self.send_json(404, {"error": "not found"})
                    return
                self.send_json(200, {"service": "Pi-LED", "ready": True})

            def do_POST(self):
                if self.path != "/api/command":
                    self.send_json(404, {"error": "not found"})
                    return
                supplied = self.headers.get("Authorization", "")
                if not secrets.compare_digest(supplied, "Bearer " + owner.token):
                    self.send_json(401, {"error": "unauthorized"})
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if length < 2 or length > 2048:
                        raise ValueError("invalid request size")
                    data = json.loads(self.rfile.read(length).decode("utf-8"))
                    if not isinstance(data, dict):
                        raise ValueError("JSON object required")
                    owner.callback(data)
                    self.send_json(202, {"accepted": True})
                except (ValueError, UnicodeError, json.JSONDecodeError) as exc:
                    self.send_json(400, {"error": str(exc)})

        self.server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.address = lan_ip()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


ACTION_LABELS = {
    "flash_red": "Fade red",
    "sound": "Play alarm sound",
    "wait": "Wait 1 second",
    "stop": "Stop sequence",
}


def make_alarm_wav():
    """Create a short, moderate-volume two-tone alert using the Python standard library."""
    rate, duration, volume = 22050, 3.2, 0.24
    with wave.open(str(SOUND_FILE), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        frames = bytearray()
        for i in range(int(rate * duration)):
            t = i / rate
            pulse = int(t / 0.16) % 6
            freq = (740, 880, 740, 988, 740, 988)[pulse]
            fade = min(1.0, t / 0.015, (duration - t) / 0.04)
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
        self.sequence = []
        self.sequence_index = 0
        self.sequence_running = False
        self.audio_process = None
        self._build()
        root.after(150, self._poll_results)
        root.protocol("WM_DELETE_WINDOW", self.close)
        try:
            self.remote_server = PiLEDHTTPServer(
                lambda data: self.root.after(0, lambda: self.handle_remote_command(data))
            )
        except OSError as exc:
            self.remote_server = None
            self.root.after(500, lambda: messagebox.showwarning(
                "Siri control unavailable",
                f"Could not start the local Siri server: {exc}"
            ))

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
        # Scrollable preset strip keeps all colours reachable on the small screen.
        colour_shell = tk.Frame(self.root, bg=BG)
        colour_shell.pack(fill="x", padx=6, pady=1)
        colour_canvas = tk.Canvas(colour_shell, bg=BG, height=36, highlightthickness=0)
        colour_scroll = tk.Scrollbar(colour_shell, orient="horizontal", command=colour_canvas.xview)
        colour_canvas.configure(xscrollcommand=colour_scroll.set)
        colour_canvas.pack(fill="x")
        colour_scroll.pack(fill="x")
        colour_row = tk.Frame(colour_canvas, bg=BG)
        colour_canvas.create_window((0, 0), window=colour_row, anchor="nw")
        colour_row.bind("<Configure>", lambda _e: colour_canvas.configure(scrollregion=colour_canvas.bbox("all")))
        for name, value in [
            ("Red", "#ef4444"), ("Blue", "#3b82f6"), ("Green", "#22c55e"),
            ("Purple", "#a855f7"), ("Amber", "#f59e0b"), ("White", "#ffffff"),
            ("Cyan", "#06b6d4"), ("Pink", "#ec4899"), ("Orange", "#f97316"),
            ("Yellow", "#eab308"), ("Teal", "#14b8a6"), ("Warm", "#ffcc80")
        ]:
            tk.Button(colour_row, text=name, width=8,
                      command=lambda n=name,c=value:self.choose_colour(n,c),
                      bg=value, fg="#111827" if name in ("Amber","White","Yellow","Warm") else "white",
                      relief="flat", font=("Arial", 8, "bold")).pack(side="left", padx=2, ipady=4)

        action_bar = tk.Frame(self.root, bg=BG)
        action_bar.pack(fill="x", padx=8, pady=(3, 0))
        tk.Button(action_bar, text="COLOUR WHEEL", command=self.open_colour_wheel,
                  bg="#334155", fg=TEXT, relief="flat",
                  font=("Arial", 8, "bold")).pack(side="left", expand=True, fill="x", padx=2)
        tk.Button(action_bar, text="ALARM", command=self.fade_red_action,
                  bg="#991b1b", fg="white", relief="flat",
                  font=("Arial", 8, "bold")).pack(side="left", expand=True, fill="x", padx=2)
        tk.Button(action_bar, text="RAINBOW", command=lambda:self.run_effect(0x0b, "Rainbow fade"),
                  bg="#7c3aed", fg="white", relief="flat",
                  font=("Arial", 8, "bold")).pack(side="left", expand=True, fill="x", padx=2)
        tk.Button(action_bar, text="COLOUR JUMP", command=lambda:self.run_effect(0x14, "Colour jump"),
                  bg="#0f766e", fg="white", relief="flat",
                  font=("Arial", 8, "bold")).pack(side="left", expand=True, fill="x", padx=2)

        footer = tk.Frame(self.root, bg=BG)
        footer.pack(side="bottom", fill="x", padx=8, pady=3)
        self.status = tk.Label(footer, text="Ready • scan for BJ_LED",
                               bg=BG, fg=MUTED, font=("Arial", 7), anchor="w")
        self.status.pack(side="left", expand=True, fill="x")
        tk.Button(footer, text="SIRI", command=self.show_siri_help,
                  bg="#334155", fg=TEXT, relief="flat",
                  font=("Arial", 9, "bold")).pack(side="right", padx=4, ipadx=5)
        tk.Button(footer, text="STOP", command=self.stop_all,\n                  bg="#b91c1c", fg="white", relief="flat",
                  font=("Arial", 9, "bold")).pack(side="right", ipadx=9)

    def open_colour_wheel(self):
        win = tk.Toplevel(self.root)
        win.title("Choose a colour")
        win.configure(bg=BG)
        win.geometry("260x285")
        tk.Label(win, text="TAP THE WHEEL TO PICK A COLOUR",
                 bg=BG, fg=TEXT, font=("Arial", 9, "bold")).pack(pady=(8, 3))
        size, radius = 210, 96
        wheel = tk.Canvas(win, width=size, height=size, bg=BG, highlightthickness=0)
        wheel.pack()
        cx = cy = size // 2
        for degree in range(360):
            rgb = colorsys.hsv_to_rgb(degree / 360, 1, 1)
            colour = "#%02x%02x%02x" % tuple(int(channel * 255) for channel in rgb)
            wheel.create_arc(cx-radius, cy-radius, cx+radius, cy+radius,
                             start=degree, extent=1.5, style="arc",
                             outline=colour, width=18)
        wheel.create_oval(cx-65, cy-65, cx+65, cy+65, fill="#ffffff", outline="#ffffff")
        preview = tk.Label(win, text="Tap a colour", bg=self.colour, fg="#111827",
                           font=("Arial", 9, "bold"))
        preview.pack(fill="x", padx=12, pady=(0, 8))

        def pick(event):
            dx, dy = event.x - cx, event.y - cy
            distance = math.hypot(dx, dy)
            if distance > radius or distance < 65:
                return
            hue = (math.atan2(-dy, dx) % (2 * math.pi)) / (2 * math.pi)
            rgb = colorsys.hsv_to_rgb(hue, 1, 1)
            value = "#%02x%02x%02x" % tuple(int(channel * 255) for channel in rgb)
            preview.config(bg=value, text=value.upper(),
                           fg="#111827" if sum(rgb) > 1.5 else "white")
            self.choose_colour("Custom", value)
        wheel.bind("<Button-1>", pick)

    def fade_red_action(self):
        """Run the built-in red-fade action without creating a custom button."""
        self.stop_all(update_status=False)
        self.sequence = [{"type": "flash_red"}]
        self.sequence_index = 0
        self.sequence_running = True
        self.status.config(text="Alarm: red fade and sound")
        self.play_alarm()
        self._run_next_action()

    def run_effect(self, effect_id, label):
        if not self.device_address:
            self.status.config(text=f"{label} needs a selected BJ_LED")
            return
        self.stop_all(update_status=False)
        from mohuan import make_effect_packet
        self._send_led_packet(make_effect_packet(effect_id, speed=3), label)

    def _run_next_action(self):
        if not self.sequence_running:
            return
        if self.sequence_index >= len(self.sequence):
            self.sequence_running = False
            self.status.config(text="Fade red finished")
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
            self.status.config(text="Stopped effects and audio")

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


    def show_siri_help(self):
        if self.remote_server is None:
            messagebox.showwarning("Siri unavailable", "The local Siri server did not start. Close any other Pi-LED window and reopen the app.")
            return
        messagebox.showinfo(
            "Siri Shortcuts — Pi-LED",
            "Pi-LED local control is running.\n\n"
            f"Server: http://{self.remote_server.address}:{PORT}\n"
            f"Port: {PORT}\n\n"
            "Bearer token (keep private):\n"
            f"{self.remote_server.token}\n\n"
            "In the iPhone Shortcuts app, create a shortcut with "
            "a 'Get Contents of URL' action. Set URL to "
            f"http://{self.remote_server.address}:{PORT}/api/command, "
            "method POST, request body JSON, and add header "
            "'Authorization' with value 'Bearer ' followed by the token above. "
            "Add a JSON body such as {\"command\":\"power\",\"on\":true}. "
            "Then name it 'Turn LEDs On' and say 'Siri, Turn LEDs On'.\n\n"
            "Your iPhone and Pi must be on the same trusted Wi-Fi network. "
            "This is local HTTP, not encrypted; do not use it on public Wi-Fi "
            "or share the token."
        )

    def handle_remote_command(self, data):
        command = data.get("command")
        if command == "power" and isinstance(data.get("on"), bool):
            if self.power != data["on"]:
                self.toggle_power()
            self.status.config(text="Siri: power command received")
        elif command == "colour":
            value = data.get("hex", "")
            if isinstance(value, str) and len(value) == 7 and value[0] == "#":
                try:
                    int(value[1:], 16)
                    self.choose_colour("Siri", value.lower())
                    self.status.config(text="Siri: colour command received")
                except ValueError:
                    self.status.config(text="Siri: invalid colour")
            else:
                self.status.config(text="Siri: use a colour like #ff0000")
        elif command == "brightness":
            value = data.get("value")
            if isinstance(value, (int, float)) and 0 <= value <= 100:
                self.brightness.set(value)
                self.status.config(text="Siri: brightness command received")
            else:
                self.status.config(text="Siri: brightness must be 0–100")
        elif command == "effect":
            effects = {"rainbow": (0x0b, "Rainbow fade"),
                       "colour_jump": (0x14, "Colour jump"),
                       "color_jump": (0x14, "Color jump"),
                       "red_fade": (0x01, "Red fade")}
            selected = effects.get(data.get("name"))
            if selected:
                self.run_effect(*selected)
            else:
                self.status.config(text="Siri: unknown effect")
        elif command == "stop":
            self.stop_all()
        else:
            self.status.config(text="Siri: unsupported command")

    def close(self):
        self.stop_all(update_status=False)
        if self.remote_server is not None:
            self.remote_server.close()
        self.root.destroy()


def main():
    root = tk.Tk()
    MohuanApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
