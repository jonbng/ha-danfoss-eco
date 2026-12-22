"""Danfoss Eco payloads: encryption, parsing and editing. No I/O, no HA imports.

Protocol knowledge comes from libetrv, esphome-danfoss-eco and Eco2.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import IntEnum
import struct

UUID_MODEL = "00002a24-0000-1000-8000-00805f9b34fb"
UUID_FIRMWARE = "00002a26-0000-1000-8000-00805f9b34fb"
UUID_HARDWARE = "00002a27-0000-1000-8000-00805f9b34fb"
UUID_BATTERY = "00002a19-0000-1000-8000-00805f9b34fb"

UUID_PIN = "10020001-2749-0001-0000-00805f9b042f"
UUID_SETTINGS = "10020003-2749-0001-0000-00805f9b042f"
UUID_TEMPERATURE = "10020005-2749-0001-0000-00805f9b042f"
UUID_NAME = "10020006-2749-0001-0000-00805f9b042f"
UUID_TIME = "10020008-2749-0001-0000-00805f9b042f"
UUID_ERRORS = "10020009-2749-0001-0000-00805f9b042f"
# Only present in the GATT table while the thermostat is in pairing mode.
UUID_SECRET_KEY = "1002000b-2749-0001-0000-00805f9b042f"
UUID_SCHEDULE_1 = "1002000d-2749-0001-0000-00805f9b042f"
UUID_SCHEDULE_2 = "1002000e-2749-0001-0000-00805f9b042f"
UUID_SCHEDULE_3 = "1002000f-2749-0001-0000-00805f9b042f"

PLAIN_UUIDS = (UUID_BATTERY, UUID_MODEL, UUID_FIRMWARE, UUID_HARDWARE)
ENCRYPTED_LENGTHS = {
    UUID_TEMPERATURE: 8,
    UUID_SETTINGS: 16,
    UUID_NAME: 16,
    UUID_TIME: 8,
    UUID_ERRORS: 8,
    UUID_SCHEDULE_1: 20,
    UUID_SCHEDULE_2: 12,
    UUID_SCHEDULE_3: 12,
}
STATE_UUIDS = (*PLAIN_UUIDS, *ENCRYPTED_LENGTHS)

KEY_LENGTH = 16
NAME_SUFFIX = ";eTRV"
_PAIRING_FLAG = 0x4
_DELTA = 0x9E3779B9
_MASK = 0xFFFFFFFF


class EcoProtocolError(Exception):
    """A payload could not be understood."""


class EcoKeyError(EcoProtocolError):
    """Decrypted data is implausible, so the secret key is most likely wrong."""


def is_eco_name(name: str | None) -> bool:
    """Whether an advertised name belongs to a Danfoss Eco."""
    return bool(name) and name.endswith(NAME_SUFFIX)


def is_pairing_name(name: str | None) -> bool:
    """Whether the advertised name says the timer button was just pressed."""
    if not is_eco_name(name):
        return False
    flags = name.partition(";")[0]
    return flags.isdecimal() and bool(int(flags) & _PAIRING_FLAG)


def encode_pin(pin: int) -> bytes:
    """Encode the PIN that unlocks a connection."""
    return pin.to_bytes(4, "big")


# --- XXTEA -------------------------------------------------------------------
# The device byte-swaps each 32-bit word, which is the same as treating the data
# as big-endian words and the key as little-endian words.


def _mx(z: int, y: int, total: int, key: tuple[int, ...], p: int, e: int) -> int:
    return (
        (((z >> 5) ^ (y << 2)) + ((y >> 3) ^ (z << 4)))
        ^ ((total ^ y) + (key[(p & 3) ^ e] ^ z))
    ) & _MASK


def _unpack(data: bytes, key: bytes) -> tuple[list[int], tuple[int, ...]]:
    if len(key) != KEY_LENGTH:
        raise EcoProtocolError(f"Key must be {KEY_LENGTH} bytes, got {len(key)}")
    if len(data) < 8 or len(data) % 4:
        raise EcoProtocolError(f"Unexpected payload length {len(data)}")
    return list(struct.unpack(f">{len(data) // 4}I", data)), struct.unpack("<4I", key)


def decrypt(data: bytes, key: bytes) -> bytes:
    """Decrypt a characteristic value."""
    v, k = _unpack(data, key)
    n = len(v)
    y = v[0]
    for step in range(6 + 52 // n, 0, -1):
        total = (step * _DELTA) & _MASK
        e = (total >> 2) & 3
        for p in range(n - 1, -1, -1):
            y = v[p] = (v[p] - _mx(v[p - 1], y, total, k, p, e)) & _MASK
    return struct.pack(f">{n}I", *v)


def encrypt(data: bytes, key: bytes) -> bytes:
    """Encrypt a characteristic value."""
    v, k = _unpack(data, key)
    n = len(v)
    z = v[-1]
    for step in range(1, 7 + 52 // n):
        total = (step * _DELTA) & _MASK
        e = (total >> 2) & 3
        for p in range(n):
            z = v[p] = (v[p] + _mx(z, v[(p + 1) % n], total, k, p, e)) & _MASK
    return struct.pack(f">{n}I", *v)


# --- Payloads ----------------------------------------------------------------


class ScheduleMode(IntEnum):
    """Operating mode stored in the settings."""

    MANUAL = 0
    SCHEDULED = 1
    VACATION = 3
    HOLD = 5


class ConfigBit(IntEnum):
    """Bit positions in the first settings byte."""

    ADAPTIVE_LEARNING = 0
    VERTICAL_INSTALLATION = 2
    DISPLAY_FLIP = 3
    SLOW_REGULATION = 4
    VALVE_INSTALLED = 6
    CHILD_LOCK = 7


class ErrorBit(IntEnum):
    """Bit positions in the error word (error En is bit n-1)."""

    VALVE_DOES_NOT_CLOSE = 8
    INVALID_TIME = 9
    LOW_BATTERY = 13
    VERY_LOW_BATTERY = 14


class TemperatureSetting(IntEnum):
    """Byte offsets of the temperatures in the settings."""

    MINIMUM = 1
    MAXIMUM = 2
    FROST_PROTECTION = 3
    VACATION = 5


_MODE_OFFSET = 4
_VACATION_START = 6
_VACATION_END = 10


def encode_temperature(value: float) -> int:
    """Convert degrees to the half-degree steps used by the device."""
    raw = round(value * 2)
    if not 0 <= raw <= 0xFF:
        raise ValueError(f"Temperature out of range: {value}")
    return raw


def _timestamp(raw: bytes) -> datetime | None:
    seconds = int.from_bytes(raw, "big")
    return datetime.fromtimestamp(seconds, UTC) if seconds else None


@dataclass(frozen=True, slots=True)
class Settings:
    """The settings payload; edits keep every byte we do not understand."""

    raw: bytes

    def flag(self, bit: ConfigBit) -> bool:
        """Return a configuration bit."""
        return bool(self.raw[0] >> bit & 1)

    def temperature(self, which: TemperatureSetting) -> float:
        """Return one of the configured temperatures."""
        return self.raw[which] / 2

    @property
    def mode(self) -> ScheduleMode | None:
        """Return the operating mode, or None if it is not a known one."""
        try:
            return ScheduleMode(self.raw[_MODE_OFFSET])
        except ValueError:
            return None

    @property
    def vacation_start(self) -> datetime | None:
        """Return when a planned vacation starts."""
        return _timestamp(self.raw[_VACATION_START : _VACATION_START + 4])

    @property
    def vacation_end(self) -> datetime | None:
        """Return when a planned vacation ends."""
        return _timestamp(self.raw[_VACATION_END : _VACATION_END + 4])

    def _replace(self, offset: int, value: bytes) -> Settings:
        return Settings(self.raw[:offset] + value + self.raw[offset + len(value) :])

    def with_flag(self, bit: ConfigBit, on: bool) -> Settings:
        """Return a copy with a configuration bit changed."""
        flags = self.raw[0] | 1 << bit if on else self.raw[0] & ~(1 << bit)
        return self._replace(0, bytes([flags]))

    def with_temperature(self, which: TemperatureSetting, value: float) -> Settings:
        """Return a copy with a temperature changed."""
        return self._replace(which, bytes([encode_temperature(value)]))

    def with_mode(self, mode: ScheduleMode) -> Settings:
        """Return a copy with the operating mode changed."""
        return self._replace(_MODE_OFFSET, bytes([mode]))


@dataclass(frozen=True, slots=True)
class HomePeriod:
    """A period of one weekday during which the home temperature applies."""

    weekday: int  # Monday is 0
    start: timedelta
    end: timedelta


def _parse_day(weekday: int, raw: bytes) -> list[HomePeriod]:
    """Parse the half-hour marks of a day, which alternate home and away."""
    return [
        HomePeriod(weekday, timedelta(minutes=30 * a), timedelta(minutes=30 * b))
        for a, b in zip(raw[::2], raw[1::2], strict=True)
        if a < b <= 48
    ]


@dataclass(frozen=True, slots=True)
class EcoState:
    """Everything read from the thermostat in one connection."""

    battery: int
    model: str
    firmware: str
    hardware: str
    set_point: float
    room_temperature: float
    settings: Settings
    name: str
    clock: datetime | None
    utc_offset: timedelta
    errors: int
    home_temperature: float
    away_temperature: float
    schedule: tuple[HomePeriod, ...]

    def has_error(self, bit: ErrorBit) -> bool:
        """Return whether the thermostat reports an error."""
        return bool(self.errors >> bit & 1)


def _text(raw: bytes) -> str:
    return raw.rstrip(b"\0").decode("utf-8", "replace")


def decrypt_checked(uuid: str, value: bytes, key: bytes) -> bytes:
    """Decrypt a value after checking that it has the documented length."""
    if len(value) != ENCRYPTED_LENGTHS[uuid]:
        # The device answers with a single error byte when it refuses a read.
        raise EcoProtocolError(f"Unexpected answer for {uuid}: {value.hex()}")
    return decrypt(value, key)


def parse_state(raw: Mapping[str, bytes], key: bytes) -> EcoState:
    """Turn raw characteristic values into a state."""
    if missing := [uuid for uuid in STATE_UUIDS if uuid not in raw]:
        raise EcoProtocolError(f"Missing values: {', '.join(missing)}")
    if not raw[UUID_BATTERY]:
        raise EcoProtocolError("Empty battery value")
    data = {uuid: decrypt_checked(uuid, raw[uuid], key) for uuid in ENCRYPTED_LENGTHS}

    temperature = data[UUID_TEMPERATURE]
    settings = Settings(data[UUID_SETTINGS])
    # A wrong key gives random bytes. These always hold on a real device.
    if any(temperature[2:]) or not (
        settings.temperature(TemperatureSetting.MINIMUM)
        < settings.temperature(TemperatureSetting.MAXIMUM)
        <= 50
    ):
        raise EcoKeyError("Decrypted data is not plausible")

    clock, offset = struct.unpack(">Ii", data[UUID_TIME])
    first = data[UUID_SCHEDULE_1]
    days = first[2:] + data[UUID_SCHEDULE_2] + data[UUID_SCHEDULE_3]
    return EcoState(
        battery=raw[UUID_BATTERY][0],
        model=_text(raw[UUID_MODEL]),
        firmware=_text(raw[UUID_FIRMWARE]),
        hardware=_text(raw[UUID_HARDWARE]),
        set_point=temperature[0] / 2,
        room_temperature=temperature[1] / 2,
        settings=settings,
        name=_text(data[UUID_NAME]),
        clock=datetime.fromtimestamp(clock, UTC) if clock else None,
        utc_offset=timedelta(seconds=offset),
        errors=int.from_bytes(data[UUID_ERRORS][:2], "big"),
        home_temperature=first[0] / 2,
        away_temperature=first[1] / 2,
        schedule=tuple(
            period
            for day in range(7)
            for period in _parse_day(day, days[day * 6 : day * 6 + 6])
        ),
    )


# --- Changes -----------------------------------------------------------------


@dataclass(slots=True)
class Changes:
    """Changes to write; unset fields are left alone on the device."""

    set_point: float | None = None
    mode: ScheduleMode | None = None
    flags: dict[ConfigBit, bool] | None = None
    temperatures: dict[TemperatureSetting, float] | None = None
    clock: tuple[datetime, timedelta] | None = None

    def __bool__(self) -> bool:
        """Whether there is anything to write."""
        return (
            self.set_point is not None
            or self.mode is not None
            or bool(self.flags)
            or bool(self.temperatures)
            or self.clock is not None
        )

    def merge(self, newer: Changes) -> Changes:
        """Combine with newer changes, which win."""
        return Changes(
            newer.set_point if newer.set_point is not None else self.set_point,
            newer.mode if newer.mode is not None else self.mode,
            {**(self.flags or {}), **(newer.flags or {})},
            {**(self.temperatures or {}), **(newer.temperatures or {})},
            newer.clock or self.clock,
        )

    def apply_to_settings(self, settings: Settings) -> Settings:
        """Return the settings with these changes applied."""
        for bit, on in (self.flags or {}).items():
            settings = settings.with_flag(bit, on)
        for which, value in (self.temperatures or {}).items():
            settings = settings.with_temperature(which, value)
        if self.mode is not None:
            settings = settings.with_mode(self.mode)
        return settings

    def payloads(self, current: Mapping[str, bytes]) -> dict[str, bytes]:
        """Return the decrypted values to write, given the decrypted current ones."""
        result: dict[str, bytes] = {}
        settings = self.apply_to_settings(Settings(current[UUID_SETTINGS])).raw
        if settings != current[UUID_SETTINGS]:
            result[UUID_SETTINGS] = settings
        if self.set_point is not None:
            result[UUID_TEMPERATURE] = (
                bytes([encode_temperature(self.set_point)])
                + current[UUID_TEMPERATURE][1:]
            )
        if self.clock is not None:
            now, offset = self.clock
            result[UUID_TIME] = struct.pack(
                ">Ii", int(now.timestamp()), int(offset.total_seconds())
            )
        return result
