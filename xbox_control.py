"""Local Xbox One SmartGlass discovery and wake helpers.

The first discovery must happen while the console is awake. Its Live ID and
last-known LAN address are then stored in the user's Pi-LED config directory.
"""
import asyncio
import json
from pathlib import Path

from xbox.sg.console import Console

CONFIG = Path.home() / ".config" / "pi-led" / "xbox.json"


async def _discover():
    consoles = await Console.discover(timeout=3)
    if not consoles:
        raise RuntimeError("No Xbox found. Make sure the Xbox is awake and on the same Wi-Fi.")
    console = next(
        (item for item in consoles if "xbox" in str(item.name).lower()),
        consoles[0],
    )
    record = {
        "name": str(console.name),
        "liveid": str(console.liveid),
        "address": str(console.address),
    }
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    temporary = CONFIG.with_suffix(".tmp")
    temporary.write_text(json.dumps(record, indent=2), encoding="utf-8")
    temporary.replace(CONFIG)
    return record


def discover_and_save():
    """Find an awake Xbox and persist its SmartGlass identity."""
    return asyncio.run(_discover())


def load_saved():
    try:
        data = json.loads(CONFIG.read_text(encoding="utf-8"))
        if all(isinstance(data.get(key), str) and data[key] for key in ("liveid", "address")):
            return data
    except (OSError, ValueError, TypeError):
        pass
    return None


async def _wake(record):
    await Console.power_on(record["liveid"], addr=record.get("address"), tries=3)


def wake_saved():
    """Wake the previously discovered Xbox without rediscovery."""
    record = load_saved()
    if not record:
        raise RuntimeError("No Xbox has been saved yet. Discover it while it is awake first.")
    asyncio.run(_wake(record))
    return record
