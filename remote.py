"""Authenticated local-network HTTP control for Pi-LED and Siri Shortcuts."""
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
