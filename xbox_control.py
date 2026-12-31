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
# Console network details supplied by the user.
XBOX_IP = "192.168.1.187"
XBOX_MAC = "50-1A-C5-CC-70-DA"


def _send_magic_packet():
    """Try standard Wake-on-LAN using the console's wireless MAC address."""
    mac = bytes.fromhex(XBOX_MAC.replace("-", "").replace(":", ""))
    if len(mac) != 6:
        raise ValueError("Xbox MAC address must contain 6 bytes")
    packet = b"\xff" * 6 + mac * 16
    errors = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for destination in ((XBOX_IP, 9), ("192.168.1.255", 9),
                            (XBOX_IP, 7), ("192.168.1.255", 7)):
            try:
                sock.sendto(packet, destination)
            except OSError as exc:
                errors.append(str(exc))
    if errors and len(errors) == 4:
        raise OSError("; ".join(errors))
    return {"name": "Xbox One", "address": XBOX_IP}
# Known console address supplied by the user; direct discovery avoids relying only on broadcast.
XBOX_IP = "192.168.1.187"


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
    # Discovery payload begins with uint32 flags and uint16 device type.
    # The console name SGString follows immediately at offset 6 (there is
    # no reserved uint16 here).
    flags, device_type = struct.unpack_from("!IH", payload)
    name, offset = _read_sg_string(payload, 6)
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


def _local_broadcast_address():
    """Return this Pi's subnet broadcast address when running on Linux."""
    try:
        import fcntl
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("192.0.2.1", 80))
            local_ip = probe.getsockname()[0]
            request = struct.pack("256s", b"wlan0")
            netmask = socket.inet_ntoa(fcntl.ioctl(probe.fileno(), 0x891b, request)[20:24])
            import ipaddress
            return str(ipaddress.IPv4Network(f"{local_ip}/{netmask}", strict=False).broadcast_address)
        finally:
            probe.close()
    except (OSError, ImportError, ValueError):
        return None


def discover_and_save():
    """Discover an awake Xbox One and save its SmartGlass identity."""
    # SmartGlass discovery: DD00 + 10-byte payload (flags, client type,
    # minimum protocol version, maximum protocol version), all big-endian.
    payload = struct.pack("!IHHH", 0, 0x06, 0, 2)
    packet = struct.pack("!HHH", 0xDD00, len(payload), 0) + payload
    found = {}
    parse_errors = []
    received = 0
    destinations = [(XBOX_IP, PORT), ("255.255.255.255", PORT), ("239.255.255.250", PORT)]
    subnet_broadcast = _local_broadcast_address()
    if subnet_broadcast and subnet_broadcast != "255.255.255.255":
        destinations.insert(0, (subnet_broadcast, PORT))

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(0.25)
        sock.bind(("", 0))
        for destination in destinations:
            try:
                sock.sendto(packet, destination)
            except OSError as exc:
                parse_errors.append(f"send to {destination[0]}: {exc}")
        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline:
            try:
                response, sender = sock.recvfrom(8192)
            except socket.timeout:
                continue
            received += 1
            try:
                record = _parse_discovery_response(response, sender[0])
            except (ValueError, OSError, subprocess.SubprocessError) as exc:
                if len(parse_errors) < 4:
                    parse_errors.append(f"reply from {sender[0]}: {exc}")
                continue
            found[record["liveid"]] = record

    if not found:
        if received:
            detail = "; ".join(parse_errors[:3]) or "response did not match SmartGlass format"
            raise RuntimeError(f"Received {received} network response(s), but could not read an Xbox identity: {detail}")
        raise RuntimeError(
            "No SmartGlass replies reached the Pi on UDP 5050. The Xbox must be awake "
            "during first-time discovery and both devices must be on the same non-guest Wi-Fi. "
            "Your router may be blocking device-to-device traffic."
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
        # Fall back to standard Wake-on-LAN using the known console MAC.
        return _send_magic_packet()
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
