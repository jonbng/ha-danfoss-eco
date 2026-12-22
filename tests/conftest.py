"""Shared fixtures. No Bluetooth hardware is needed."""

from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))

# Load this first, it patches the Bluetooth client classes the way Home Assistant does.
import homeassistant.components.bluetooth  # noqa: E402, F401

from custom_components.danfoss_eco import protocol as p  # noqa: E402

KEY = bytes(range(16))


def make_raw(key: bytes = KEY, **overrides: bytes) -> dict[str, bytes]:
    """Build raw characteristic values shaped like those of a real thermostat."""
    plain = {
        "TEMPERATURE": bytes([40, 45, 0, 0, 0, 0, 0, 0]),
        "SETTINGS": bytes.fromhex("530c380c001e00000000000000000000"),
        "NAME": b"living room".ljust(16, b"\0"),
        "TIME": bytes.fromhex("6b2abab900000e10"),
        "ERRORS": bytes(8),
        "SCHEDULE_1": bytes.fromhex("2a220c10202d00000c10202d00000c10202d0000"),
        "SCHEDULE_2": bytes.fromhex("0c10202d00000c10202d0000"),
        "SCHEDULE_3": bytes.fromhex("0c2d000000000c2d00000000"),
        **overrides,
    }
    raw = {getattr(p, f"UUID_{k}"): p.encrypt(v, key) for k, v in plain.items()}
    return raw | {
        p.UUID_BATTERY: b"\x34",
        p.UUID_MODEL: b"Eco2",
        p.UUID_FIRMWARE: b"2.08\0\0",
        p.UUID_HARDWARE: b"B4",
    }


@pytest.fixture
def raw() -> dict[str, bytes]:
    """Return a full set of raw values."""
    return make_raw()
