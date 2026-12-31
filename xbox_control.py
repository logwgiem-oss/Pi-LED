"""Xbox One SmartGlass discovery and wake using only Python's standard library.

Run discovery while the Xbox is awake once. Its SmartGlass Live ID and LAN
address are saved locally so later wake requests work from standby.
"""
import json
import re
import socket
import struct
import subprocess
import time
from pathlib import Path

CONFIG = Path.home() / ".config" / "pi-led" / "xbox.json"
PORT = 5050


def _sg_string(value):
    raw = value.encode("utf-8")
    return struct.pack("!H", len(raw)) + raw + b"\x00"


def _read_sg_string(data, offset):
    if offset + 2 > len(data):
        raise ValueError("Incomplete SmartGlass string")
    length = struct.unpack_from("!H", data, offset)[0]
    start = offset + 2
    end = start + length
    if end >= len(data) or data[end] != 0:
        raise ValueError("SmartGlass string terminator is missing")
    return data[start:end].decode("utf-8", errors="replace"), end + 1


def _live_id_from_certificate(certificate):
    result = subprocess.run(
        ["openssl", "x509", "-inform", "DER", "-noout", "-subject", "-nameopt", "RFC2253"],
        input=certificate, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
    )
    subject = result.stdout.decode("utf-8", errors="replace").strip()
    match = re.search(r"(?:^|[,=])CN=([^,]+)", subject)
    if not match:
        raise ValueError("Xbox certificate did not contain a Live ID")
    return match.group(1)


def _parse_discovery_response(packet, address):
    if len(packet) < 6:
        raise ValueError("SmartGlass response was too short")
    packet_type, payload_length, _version = struct.unpack_from("!HHH", packet)
    if packet_type != 0xDD01:
        raise ValueError("Not an Xbox discovery response")
    payload = packet[6:6 + payload_length]
    if len(payload) < 10:
        raise ValueError("Xbox discovery response was incomplete")
    flags, device_type, _reserved = struct.unpack_from("!IHH", payload)
    name, offset = _read_sg_string(payload, 8)
    _uuid, offset = _read_sg_string(payload, offset)
    if offset + 6 > len(payload):
        raise ValueError("Xbox certificate details were incomplete")
    _last_error = struct.unpack_from("!I", payload, offset)[0]
    cert_length = struct.unpack_from("!H", payload, offset + 4)[0]
    certificate = payload[offset + 6:offset + 6 + cert_length]
    if len(certificate) != cert_length or not certificate:
        raise ValueError("Xbox discovery response did not include its certificate")
    liveid = _live_id_from_certificate(certificate)
    return {"name": name or "Xbox One", "liveid": liveid, "address": address,
            "device_type": device_type, "flags": flags}


def discover_and_save():
    """Discover an awake Xbox One and save its SmartGlass identity."""
    payload = struct.pack("!IHHH", 0, 0x06, 0, 2)
    packet = struct.pack("!HHH", 0xDD00, len(payload), 0) + payload
    found = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(0.4)
        sock.bind(("", 0))
        for destination in (("255.255.255.255", PORT), ("239.255.255.250", PORT)):
            try:
                sock.sendto(packet, destination)
            except OSError:
                pass
        deadline = time.monotonic() + 4.0
        while __import__("time").monotonic() < deadline:
            try:
                response, sender = sock.recvfrom(4096)
            except socket.timeout:
                continue
            try:
                record = _parse_discovery_response(response, sender[0])
            except (ValueError, OSError, subprocess.SubprocessError):
                continue
            found[record["liveid"]] = record

    if not found:
        raise RuntimeError(
            "No Xbox SmartGlass response found. Make sure the Xbox is awake, "
            "on the same Wi-Fi, and that SmartGlass/network discovery is enabled."
        )
    record = next(iter(found.values()))
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    temporary = CONFIG.with_suffix(".tmp")
    temporary.write_text(json.dumps(record, indent=2), encoding="utf-8")
    temporary.replace(CONFIG)
    return record


def load_saved():
    try:
        data = json.loads(CONFIG.read_text(encoding="utf-8"))
        if all(isinstance(data.get(key), str) and data[key]
               for key in ("liveid", "address")):
            return data
    except (OSError, ValueError, TypeError):
        pass
    return None


def wake_saved():
    """Send the SmartGlass power-on packet to the saved Xbox."""
    record = load_saved()
    if not record:
        raise RuntimeError("No Xbox saved yet. Run Xbox discovery once while it is awake.")
    payload = _sg_string(record["liveid"])
    packet = struct.pack("!HHH", 0xDD02, len(payload), 2) + payload
    destinations = [
        (record["address"], PORT),
        ("255.255.255.255", PORT),
        ("239.255.255.250", PORT),
    ]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for attempt in range(3):
            for destination in destinations:
                try:
                    sock.sendto(packet, destination)
                except OSError:
                    if destination[0] == record["address"]:
                        raise
    return record
