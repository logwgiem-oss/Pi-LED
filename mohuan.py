"""BLE transport for MohuanLED / BJ_LED strips.

Packet format and characteristic UUID are based on public Python
implementations for MohuanLED-compatible BJ_LED controllers.
"""
from bleak import asyncio
import threading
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


class PersistentBLEConnection:
    """Keep one BLE client connected and serialize writes on its own asyncio loop."""

    def __init__(self, on_status=None):
        self.on_status = on_status or (lambda _message: None)
        self.address = None
        self._loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._client = None
        self._lock = None
        self._supervisor = None
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        self._ready.wait()

    def _run_loop(self):
        asyncio.set_event_loop(self._loop)
        self._lock = asyncio.Lock()
        self._ready.set()
        self._loop.run_forever()
        pending = asyncio.all_tasks(self._loop)
        for task in pending:
            task.cancel()
        if pending:
            self._loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        self._loop.close()

    def select(self, address):
        self.address = address
        def start_supervisor():
            if self._supervisor:
                self._supervisor.cancel()
            self._supervisor = self._loop.create_task(self._supervise_connection())
        self._loop.call_soon_threadsafe(start_supervisor)

    async def _supervise_connection(self):
        while self.address:
            if not self._client or not self._client.is_connected:
                await self._connect()
            if self._client and self._client.is_connected:
                while self.address and self._client and self._client.is_connected:
                    await asyncio.sleep(4)
            else:
                await asyncio.sleep(2)

    async def _connect(self):
        async with self._lock:
            await self._disconnect_locked()
            if not self.address:
                return
            try:
                self._client = BleakClient(
                    self.address, timeout=15.0,
                    disconnected_callback=self._on_disconnected
                )
                await self._client.connect()
                if not self._client.is_connected:
                    raise RuntimeError("Bluetooth connection did not stay open")
                self.on_status("connected")
            except Exception:
                self._client = None
                self.on_status("disconnected")

    def _on_disconnected(self, _client):
        self._client = None
        self.on_status("disconnected")

    async def _disconnect_locked(self):
        client, self._client = self._client, None
        if client and client.is_connected:
            try:
                await client.disconnect()
            except Exception:
                pass

    async def _write(self, packet):
        async with self._lock:
            last_error = None
            for attempt in range(3):
                try:
                    if not self._client or not self._client.is_connected:
                        self._client = BleakClient(
                            self.address, timeout=15.0,
                            disconnected_callback=self._on_disconnected
                        )
                        await self._client.connect()
                    services = self._client.services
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
                    await self._client.write_gatt_char(characteristic, packet, response=False)
                    self.on_status("connected")
                    return
                except Exception as exc:
                    last_error = exc
                    await self._disconnect_locked()
                    self.on_status("reconnecting")
                    if attempt < 2:
                        await asyncio.sleep(0.7 * (attempt + 1))
            raise RuntimeError(f"Bluetooth write failed after 3 attempts: {last_error}")

    def send(self, packet, callback):
        if not self.address:
            callback(RuntimeError("No LED selected"))
            return
        future = asyncio.run_coroutine_threadsafe(self._write(bytearray(packet)), self._loop)
        def completed(result):
            try:
                result.result()
                callback(None)
            except Exception as exc:
                callback(exc)
        future.add_done_callback(completed)

    def close(self):
        if self._loop.is_running():
            future = asyncio.run_coroutine_threadsafe(self._close_client(), self._loop)
            try:
                future.result(timeout=3)
            except Exception:
                pass
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=3)

    async def _close_client(self):
        async with self._lock:
            await self._disconnect_locked()


def make_effect_packet(effect: int, speed: int = 3) -> bytearray:
    """Build a BJ_LED effect command; effect 0x01 is the red-fade mode."""
    effect = max(0, min(0x15, int(effect)))
    speed = max(0, min(10, int(speed)))
    return bytearray([0x69, 0x96, 0x03, 0x03, effect, speed])
