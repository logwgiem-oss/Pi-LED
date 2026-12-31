#!/usr/bin/env python3
"""Pi-LED: Raspberry Pi touchscreen controller and custom action buttons."""
import asyncio
import colorsys
import json
import socket
import math
import queue
import shutil
import subprocess
import struct
import threading
import tkinter as tk
import wave
from urllib.parse import unquote
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tkinter import messagebox, scrolledtext, simpledialog
from mohuan import send_packet, make_power_packet, make_colour_packet, PersistentBLEConnection

BG, PANEL = "#101827", "#1e293b"
TEXT, MUTED, ACCENT = "#f8fafc", "#94a3b8", "#38bdf8"
TARGET_NAME = "BJ_LED"
ALARM_FILE = Path(__file__).resolve().parent / "Alarm.m4a"
ACTION_LABELS = {
    "flash_red": "Fade red",
    "sound": "Play alarm sound",
    "wait": "Wait 1 second",
    "stop": "Stop sequence",
}


# Local-network HTTP bridge for Siri Shortcuts.
REMOTE_PORT = 8765

def _lan_ip():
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
        owner = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                return
            def reply(self, status, data):
                body = json.dumps(data).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            def do_GET(self):
                path = unquote(self.path.split("?", 1)[0])
                if path == "/":
                    self.reply(200, {"service": "Pi-LED", "ready": True})
                elif path.startswith("/api/colour/"):
                    colour = path[len("/api/colour/"):].strip().lower()
                    if not colour or "/" in colour:
                        self.reply(400, {"error": "colour name required"})
                        return
                    owner.callback({"command": "colour", "name": colour})
                    self.reply(202, {"accepted": True, "colour": colour})
                else:
                    self.reply(404, {"error": "not found"})
            def do_POST(self):
                if self.path != "/api/command":
                    self.reply(404, {"error": "not found"})
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if length < 2 or length > 2048:
                        raise ValueError("invalid request size")
                    data = json.loads(self.rfile.read(length).decode("utf-8"))
                    if not isinstance(data, dict):
                        raise ValueError("JSON object required")
                    owner.callback(data)
                    self.reply(202, {"accepted": True})
                except (ValueError, UnicodeError, json.JSONDecodeError) as error:
                    self.reply(400, {"error": str(error)})
        self.server = ThreadingHTTPServer(("0.0.0.0", REMOTE_PORT), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.address = _lan_ip()
    def close(self):
        self.server.shutdown()
        self.server.server_close()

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
        self.audio_analysis_process = None
        self.audio_reactive_stop = threading.Event()
        self.device_config = Path.home() / ".config" / "pi-led" / "device.json"
        self._load_saved_device()
        self.ble_connection = PersistentBLEConnection(
            lambda state: self.results.put(("ble_status", state))
        )
        self._build()
        if self.device_address:
            self.connection_label.config(text=f"Remembered: {self.device_name} • connecting…", fg=ACCENT)
            self.inspect_button.config(state="normal")
            self.ble_connection.select(self.device_address)
        root.after(150, self._poll_results)
        root.protocol("WM_DELETE_WINDOW", self.close)
        try:
            self.remote_server = PiLEDHTTPServer(lambda data: self.results.put(("remote_command", data)))
        except OSError as exc:
            self.remote_server = None
            error_text = str(exc)
            self.root.after(500, lambda error=error_text: messagebox.showwarning("Siri control unavailable", f"Could not start local Siri control: {error}"))

    def _load_saved_device(self):
        """Restore the last selected LED controller from the user's config folder."""
        try:
            saved = json.loads(self.device_config.read_text(encoding="utf-8"))
            address = saved.get("address")
            name = saved.get("name")
            if isinstance(address, str) and address and isinstance(name, str) and name:
                self.device_address = address
                self.device_name = name
        except (OSError, ValueError, AttributeError):
            pass

    def _save_selected_device(self):
        """Remember the selected controller across app restarts."""
        try:
            self.device_config.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.device_config.with_suffix(".tmp")
            temporary.write_text(json.dumps({
                "name": self.device_name,
                "address": self.device_address
            }), encoding="utf-8")
            temporary.replace(self.device_config)
        except OSError as exc:
            self.status.config(text=f"Could not save LED selection: {exc}")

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
            ("Red", "#ff0002"), ("Blue", "#3b82f6"), ("Green", "#22c55e"),
            ("Purple", "#8000ff"), ("Amber", "#ffbf00"), ("White", "#ffffff"),
            ("Cyan", "#06b6d4"), ("Pink", "#ff0080"), ("Orange", "#ff8000"),
            ("Yellow", "#ffff00"), ("Teal", "#00bfa5"), ("Warm", "#ffbf80")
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
        tk.Button(action_bar, text="RED FADE", command=self.run_red_fade,
                  bg="#7f1d1d", fg="white", relief="flat",
                  font=("Arial", 8, "bold")).pack(side="left", expand=True, fill="x", padx=2)
        tk.Button(action_bar, text="RAINBOW", command=lambda:self.run_effect(0x0b, "Rainbow fade"),
                  bg="#7c3aed", fg="white", relief="flat",
                  font=("Arial", 8, "bold")).pack(side="left", expand=True, fill="x", padx=2)
        tk.Button(action_bar, text="COLOUR JUMP", command=lambda:self.run_effect(0x14, "Colour jump"),
                  bg="#0f766e", fg="white", relief="flat",
                  font=("Arial", 8, "bold")).pack(side="left", expand=True, fill="x", padx=2)
        xbox_bar = tk.Frame(self.root, bg=BG)
        xbox_bar.pack(fill="x", padx=8, pady=(4, 0))
        self.xbox_scan_button = tk.Button(
            xbox_bar, text="FIND XBOX", command=self.start_xbox_discovery,
            bg="#2563eb", fg="white", activebackground="#1d4ed8",
            activeforeground="white", relief="flat",
            font=("Arial", 10, "bold"), height=2
        )
        self.xbox_scan_button.pack(fill="x", expand=True)

        footer = tk.Frame(self.root, bg=BG)
        footer.pack(side="bottom", fill="x", padx=8, pady=3)
        self.status = tk.Label(footer, text="Ready • scan for BJ_LED",
                               bg=BG, fg=MUTED, font=("Arial", 7), anchor="w")
        self.status.pack(side="left", expand=True, fill="x")
        tk.Button(footer, text="STOP", command=self.stop_all,
                  bg="#b91c1c", fg="white", relief="flat",
                  font=("Arial", 9, "bold")).pack(side="right", ipadx=9)
        tk.Button(footer, text="SIRI", command=self.show_siri_help,
                  bg="#334155", fg=TEXT, relief="flat",
                  font=("Arial", 9, "bold")).pack(side="right", padx=4, ipadx=7)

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
        """Play the alarm while pulsing red LED brightness from its audio level."""
        self.stop_all(update_status=False)
        if not self.device_address:
            self.status.config(text="Alarm needs a selected BJ_LED")
            return
        self.play_alarm()

    def run_red_fade(self):
        """Run the controller's original built-in red-fade effect."""
        if not self.device_address:
            self.status.config(text="Red fade needs a selected BJ_LED")
            return
        self.stop_all(update_status=False)
        from mohuan import make_effect_packet
        self._send_led_packet(make_effect_packet(0x01, speed=0x03), "red fade effect")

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
        if not ALARM_FILE.is_file():
            self.status.config(text="Alarm.m4a not found • add it beside app.py in the Pi-LED repository")
            return
        player = shutil.which("ffplay")
        decoder = shutil.which("ffmpeg")
        if not player or not decoder:
            self.status.config(text="Alarm sync needs ffmpeg and ffplay • install ffmpeg")
            return
        try:
            self.audio_reactive_stop.clear()
            # Set the strip to red immediately so it does not remain on the
            # previous colour while the audio decoder starts.
            self._send_led_packet(make_colour_packet((255, 0, 0), 35), "alarm red start")
            self.audio_process = subprocess.Popen(
                [player, "-nodisp", "-autoexit", "-loglevel", "quiet", "-loop", "-1", str(ALARM_FILE)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            self._start_audio_reactive_led(decoder)
            self.status.config(text="Alarm playing • red brightness follows all three 2.5-second sounds • press STOP")
        except OSError as exc:
            self.status.config(text=f"Could not play alarm sound: {exc}")

    def _start_audio_reactive_led(self, decoder):
        """Decode the alarm to small audio samples and map loudness to red brightness."""
        def follow_audio():
            command = [
                decoder, "-hide_banner", "-loglevel", "error",
                "-stream_loop", "-1", "-i", str(ALARM_FILE),
                "-f", "s16le", "-ac", "1", "-ar", "8000", "pipe:1"
            ]
            process = None
            pending = threading.Event()
            try:
                process = subprocess.Popen(command, stdout=subprocess.PIPE,
                                           stderr=subprocess.DEVNULL, bufsize=0)
                self.audio_analysis_process = process
                previous = 0.0
                while not self.audio_reactive_stop.is_set():
                    # Pipe reads can return fewer bytes than requested; collect a full
                    # analysis window instead of accidentally exiting on a short read.
                    chunks = []
                    remaining = 800
                    while remaining and not self.audio_reactive_stop.is_set():
                        part = process.stdout.read(remaining)
                        if not part:
                            break
                        chunks.append(part)
                        remaining -= len(part)
                    if remaining or self.audio_reactive_stop.is_set():
                        break
                    chunk = b"".join(chunks)
                    samples = struct.unpack("<400h", chunk)
                    rms = math.sqrt(sum(sample * sample for sample in samples) / len(samples))
                    level = min(1.0, rms / 3500.0)
                    previous = previous * 0.55 + level * 0.45
                    brightness = int(35 + previous * 220)
                    if not pending.is_set() and self.device_address:
                        pending.set()
                        packet = make_colour_packet((255, 0, 0), brightness)
                        def completed(error):
                            pending.clear()
                            if error is not None:
                                self.results.put(("command_error", f"Alarm LED update failed: {error}"))
                        self.ble_connection.send(packet, completed)
            except (OSError, ValueError, struct.error):
                pass
            finally:
                if process and process.poll() is None:
                    process.terminate()
                if process and process.stdout:
                    process.stdout.close()
                self.audio_analysis_process = None
        threading.Thread(target=follow_audio, daemon=True).start()

    def stop_all(self, update_status=True):
        self.sequence_running = False
        self.sequence = []
        self.sequence_index = 0
        self.audio_reactive_stop.set()
        if self.audio_analysis_process and self.audio_analysis_process.poll() is None:
            self.audio_analysis_process.terminate()
        self.audio_analysis_process = None
        if self.audio_process and self.audio_process.poll() is None:
            self.audio_process.terminate()
        self.audio_process = None
        if update_status:
            self.status.config(text="Stopped effects and audio")

    def start_xbox_discovery(self):
        """Start SmartGlass discovery from the touchscreen."""
        self.status.config(text="Xbox scan started — searching on your network…")
        self.xbox_scan_button.config(state="disabled", text="SEARCHING FOR XBOX…")
        try:
            worker = threading.Thread(
                target=self._xbox_worker,
                args=("xbox_discover",),
                daemon=True
            )
            worker.start()
        except Exception as exc:
            self.xbox_scan_button.config(state="normal", text="FIND XBOX")
            self.status.config(text=f"Could not start Xbox scan: {exc}")

    def show_siri_help(self):
        if not self.remote_server:
            messagebox.showwarning("Siri unavailable", "The local Siri server did not start.")
            return
        messagebox.showinfo("Siri Shortcuts setup",
            "Create an iPhone Shortcut using Get Contents of URL.\n\n"
            f"URL: http://{self.remote_server.address}:{REMOTE_PORT}/api/command\n"
            "Method: POST\nHeader: Content-Type = application/json\n\n"
            "Request Body: JSON. Example to turn on:\n"
            '{"command":"power","on":true}\n\n'
            "Xbox setup (run once while the Xbox is awake):\n"
            '{"command":"xbox_discover"}\n'
            "Gaming Time (wake Xbox and turn LEDs on):\n"
            '{"command":"gaming_time"}\n'
            "Wake Xbox only:\n"
            '{"command":"xbox_wake"}\n\n'
            "Other commands:\n"
            '{"command":"power","on":false}\n'
            '{"command":"colour","name":"blue"}\n'
            '{"command":"colour","hex":"#ff0000"}\n'
            '{"command":"brightness","value":50}\n'
            '{"command":"effect","name":"rainbow"}\n'
            '{"command":"effect","name":"colour_jump"}\n'
            '{"command":"effect","name":"red_fade"}\n'
            '{"command":"stop"}\n\n'
            "No token is needed. Use only on your trusted home Wi-Fi; anyone on that Wi-Fi who knows this address can control the LEDs. Never expose this port to the internet.")

    def handle_remote_command(self, data):
        command = data.get("command")
        if command == "power":
            # Honour explicit on/off requests; retain toggle for older shortcuts.
            requested = data.get("on")
            if isinstance(requested, bool):
                if self.power != requested:
                    self.toggle_power()
            else:
                self.toggle_power()
        elif command == "colour":
            # Siri can send a preset name or a hex colour.
            presets = {
                "red": "#ff0002", "blue": "#3b82f6", "green": "#22c55e",
                "purple": "#8000ff", "amber": "#ffbf00", "white": "#ffffff",
                "cyan": "#06b6d4", "pink": "#ff0080", "orange": "#ff8000",
                "yellow": "#ffff00", "teal": "#00bfa5", "warm": "#ffbf80"
            }
            value = data.get("hex")
            if value is None and isinstance(data.get("name"), str):
                value = presets.get(data["name"].strip().lower())
            if not isinstance(value, str) or len(value) != 7 or not value.startswith("#"):
                return
            try:
                int(value[1:], 16)
            except ValueError:
                return
            self.choose_colour("Siri", value)
        elif command == "brightness":
            try:
                value = max(0, min(100, int(data.get("value"))))
            except (TypeError, ValueError):
                return
            self.brightness.set(value)
            self.on_brightness(value)
        elif command == "effect":
            effects = {
                "rainbow": lambda: self.run_effect(0x0b, "Rainbow fade"),
                "colour_jump": lambda: self.run_effect(0x14, "Colour jump"),
                "color_jump": lambda: self.run_effect(0x14, "Colour jump"),
                "red_fade": self.fade_red_action,
                "alarm": self.fade_red_action
            }
            action = effects.get(str(data.get("name", "")).strip().lower())
            if action:
                action()
        elif command == "stop":
            self.stop_all()
        elif command in ("xbox_discover", "xbox_wake", "gaming_time"):
            labels = {
                "xbox_discover": "Xbox: searching for console…",
                "xbox_wake": "Xbox: sending wake request…",
                "gaming_time": "Gaming Time: waking Xbox…"
            }
            self.status.config(text=labels[command])
            threading.Thread(target=self._xbox_worker, args=(command,), daemon=True).start()

    def _xbox_worker(self, command):
        try:
            from xbox_control import discover_and_save, wake_saved
            if command == "xbox_discover":
                record = discover_and_save()
                self.results.put(("xbox_result", f"Saved Xbox: {record['name']} • {record['address']}"))
                return
            record = wake_saved()
            self.results.put(("xbox_result", f"Wake signal sent to {record['name']}"))
            if command == "gaming_time":
                self.results.put(("remote_command", {"command": "power", "on": True}))
        except Exception as exc:
            self.results.put(("xbox_error", str(exc)))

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
            self._save_selected_device()
            self.connection_label.config(text=f"Connecting to: {self.device_name}…", fg=ACCENT)
            self.ble_connection.select(self.device_address)
            self.inspect_button.config(state="normal")
            self.status.config(text=f"{self.device_name} selected • connecting over Bluetooth")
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
        if kind == "remote_command":
            self.handle_remote_command(payload)
        elif kind == "scan":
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
        elif kind == "ble_status":
            if payload == "connected":
                self.connection_label.config(text=f"Connected: {self.device_name}", fg="#86efac")
            elif payload == "reconnecting":
                self.connection_label.config(text="Bluetooth dropped • reconnecting…", fg="#fbbf24")
            else:
                self.connection_label.config(text="Bluetooth disconnected • will reconnect on next command", fg="#fbbf24")
        elif kind in ("command", "command_error", "xbox_result"):
            self.status.config(text=payload)
            if kind == "xbox_result" and hasattr(self, "xbox_scan_button"):
                self.xbox_scan_button.config(state="normal", text="FIND XBOX")
        elif kind == "xbox_error":
            self.status.config(text=f"Xbox scan failed: {payload}")
            if hasattr(self, "xbox_scan_button"):
                self.xbox_scan_button.config(state="normal", text="TRY XBOX SCAN AGAIN")
            messagebox.showerror("Xbox scan failed", str(payload), parent=self.root)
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
        self.status.config(text=f"Sending {description}…")

        def completed(error):
            if error is None:
                self.results.put(("command", f"{description} sent to {self.device_name or 'LED'}"))
            else:
                self.results.put(("command_error", f"{description} failed: {error}"))

        self.ble_connection.send(packet, completed)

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
        if self.remote_server:
            self.remote_server.close()
        self.ble_connection.close()
        self.root.destroy()


def main():
    root = tk.Tk()
    MohuanApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
