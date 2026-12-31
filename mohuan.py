"""BLE transport for MohuanLED / BJ_LED strips.

Packet format and characteristic UUID are based on public Python
implementations for MohuanLED-compatible BJ_LED controllers.
"""
from bleak import BleakClient

WRITE_CHARACTERISTIC_UUID = "0000ee01-0000-1000-8000-00805f9b34fb"


def make_power_packet(on: bool) -> bytearray:
    return bytearray.fromhex("69 96 02 01 01" if on else "69 96 02 01 00")


def make_colour_packet(rgb, brightness: int = 255) -> bytearray:
    brightness = max(0, min(255, int(brightness)))
    channels = [max(0, min(255, int(int(channel) * brightness / 255)))
                for channel in rgb]
    return bytearray([0x69, 0x96, 0x05, 0x02, *channels])


async def send_packet(address: str, packet: bytearray) -> None:
    """Connect to the selected controller, write one packet, then disconnect."""
    async with BleakClient(address, timeout=15.0) as client:
        services = client.services
        characteristic = services.get_characteristic(WRITE_CHARACTERISTIC_UUID)
        if characteristic is None:
            writable = [
                char for service in services for char in service.characteristics
                if "write" in char.properties or "write-without-response" in char.properties
            ]
            if len(writable) == 1:
                characteristic = writable[0]
            else:
                raise RuntimeError(
                    "BJ_LED write characteristic was not identified. "
                    "Expected UUID 0000ee01-0000-1000-8000-00805f9b34fb."
                )
        await client.write_gatt_char(characteristic, packet, response=False)


def make_effect_packet(effect: int, speed: int = 3) -> bytearray:
    """Build a BJ_LED effect command; effect 0x01 is the red-fade mode."""
    effect = max(0, min(0x15, int(effect)))
    speed = max(0, min(10, int(speed)))
    return bytearray([0x69, 0x96, 0x03, 0x03, effect, speed])
