"""Danfoss Eco payloads: encryption, parsing and editing. No I/O, no HA imports.

Follows Danfoss' "Common Bluetooth API Specification, Danfoss eTRV"
(AM537459627139en). Error bits are not in there and come from esphome-danfoss-eco.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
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
_FLAG_PIN_SET = 0x1
_FLAG_LOW_BATTERY = 0x2
_FLAG_SETUP = 0x4
_DELTA = 0x9E3779B9
_MASK = 0xFFFFFFFF


class EcoProtocolError(Exception):
    """A payload could not be understood."""


class EcoKeyError(EcoProtocolError):
    """Decrypted data is implausible, so the secret key is most likely wrong."""


def is_eco_name(name: str | None) -> bool:
    """Whether an advertised name belongs to a Danfoss Eco."""
    return bool(name) and name.endswith(NAME_SUFFIX)


def _advertised(name: str | None, flag: int) -> bool:
    """Read a flag from the digit an advertised name starts with."""
    if not is_eco_name(name):
        return False
    flags = name.partition(";")[0]
    return flags.isdecimal() and bool(int(flags) & flag)


def is_pairing_name(name: str | None) -> bool:
    """Whether the button was just pressed."""
    return _advertised(name, _FLAG_SETUP)


def is_pin_required(name: str | None) -> bool:
    """Whether a PIN was set in the Danfoss app."""
    return _advertised(name, _FLAG_PIN_SET)


def is_battery_low(name: str | None) -> bool:
    """Whether the battery voltage is low."""
    return _advertised(name, _FLAG_LOW_BATTERY)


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


class ConfigBit(IntEnum):
    """Bit positions in the first settings byte."""

    ADAPTIVE_LEARNING = 0  # "Forecast" in the specification
    DAYLIGHT_SAVING = 1
    VERTICAL_THERMOSTAT = 2
    VERTICAL_DISPLAY = 3
    MODERATE_HEATING = 4
    CALIBRATED = 5
    MOUNTED = 6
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
_MODE_SCHEDULE = 0x1
_MODE_VACATION = 0x2
_MODE_PAUSE = 0x4  # "Reserved" in the specification
_VACATION_START = 6
_VACATION_END = 10

LOWEST_TEMPERATURE = 5.0
HIGHEST_TEMPERATURE = 28.0
MAX_PERIODS = 3
_HALF_HOUR = timedelta(minutes=30)
_DAY_LENGTH = MAX_PERIODS * 2

type Vacation = tuple[datetime, datetime]
type Period = tuple[timedelta, timedelta]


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
    def scheduled(self) -> bool:
        """Return whether the weekly schedule is on."""
        return bool(self.raw[_MODE_OFFSET] & _MODE_SCHEDULE)

    @property
    def on_vacation(self) -> bool:
        """Return whether vacation mode is on."""
        return bool(self.raw[_MODE_OFFSET] & _MODE_VACATION)

    @property
    def paused(self) -> bool:
        """Return whether pause mode is on."""
        return bool(self.raw[_MODE_OFFSET] & _MODE_PAUSE)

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

    def with_scheduled(self, on: bool) -> Settings:
        """Select the schedule or manual mode. Ends vacation and pause."""
        return self._replace(_MODE_OFFSET, bytes([_MODE_SCHEDULE if on else 0]))

    def with_vacation(self, on: bool) -> Settings:
        """Start or end vacation mode, returning to the mode from before."""
        mode = self.raw[_MODE_OFFSET]
        if on:
            mode = mode & _MODE_SCHEDULE | _MODE_VACATION
            return self._replace(_MODE_OFFSET, bytes([mode]))
        # Also drop the dates, or the thermostat would go straight back.
        ended = self._replace(_MODE_OFFSET, bytes([mode & ~_MODE_VACATION]))
        return ended.with_vacation_dates(None) if self.on_vacation else ended

    def with_pause(self, on: bool) -> Settings:
        """Start or end pause mode, returning to the mode from before."""
        mode = self.raw[_MODE_OFFSET]
        mode = mode & _MODE_SCHEDULE | _MODE_PAUSE if on else mode & ~_MODE_PAUSE
        return self._replace(_MODE_OFFSET, bytes([mode]))

    def with_vacation_dates(self, dates: Vacation | None) -> Settings:
        """Plan a vacation, or cancel the planned one."""
        start, end = (int(d.timestamp()) for d in dates) if dates else (0, 0)
        return self._replace(_VACATION_START, struct.pack(">II", start, end))


@dataclass(frozen=True, slots=True)
class HomePeriod:
    """A period of one weekday during which the home temperature applies."""

    weekday: int  # Monday is 0
    start: timedelta
    end: timedelta


def _parse_day(weekday: int, raw: bytes) -> list[HomePeriod]:
    """Parse up to three start and stop times, in half hours."""
    return [
        HomePeriod(weekday, a * _HALF_HOUR, b * _HALF_HOUR)
        for a, b in zip(raw[::2], raw[1::2], strict=True)
        if a < b <= 48
    ]


def encode_day(periods: Sequence[Period]) -> bytes:
    """Encode the home periods of a day. Raises ValueError if they do not fit."""
    if len(periods) > MAX_PERIODS:
        raise ValueError(f"At most {MAX_PERIODS} periods per day")
    marks: list[int] = []
    for start, end in periods:
        if start % _HALF_HOUR or end % _HALF_HOUR:
            raise ValueError("Times must be on the hour or half hour")
        marks += [start // _HALF_HOUR, end // _HALF_HOUR]
        if marks[-2] >= marks[-1]:
            raise ValueError("A period must end after it starts")
    if marks != sorted(marks) or (marks and marks[-1] > 48):
        raise ValueError("Periods must be in order and must not overlap")
    return bytes(marks).ljust(_DAY_LENGTH, b"\0")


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

    @property
    def follows_schedule(self) -> bool:
        """Return whether the schedule decides the temperature right now."""
        settings = self.settings
        return settings.scheduled and not settings.on_vacation and not settings.paused

    def scheduled_temperature(self, moment: datetime) -> float:
        """Return what the schedule asks for at a local time."""
        since_midnight = timedelta(
            hours=moment.hour, minutes=moment.minute, seconds=moment.second
        )
        at_home = any(
            period.weekday == moment.weekday()
            and period.start <= since_midnight < period.end
            for period in self.schedule
        )
        return self.home_temperature if at_home else self.away_temperature

    def next_schedule_change(self, moment: datetime) -> datetime | None:
        """Return when a period starts or ends next, in the same time zone."""
        midnight = moment.replace(hour=0, minute=0, second=0, microsecond=0)
        changes = (
            midnight + timedelta(days=days) + offset
            for days in range(8)
            for period in self.schedule
            if period.weekday == (moment.weekday() + days) % 7
            for offset in (period.start, period.end)
        )
        return min((change for change in changes if change > moment), default=None)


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

SCHEDULE_UUIDS = (UUID_SCHEDULE_1, UUID_SCHEDULE_2, UUID_SCHEDULE_3)


@dataclass(slots=True)
class Changes:
    """Changes to write; unset fields are left alone on the device."""

    set_point: float | None = None
    scheduled: bool | None = None
    vacation: bool | None = None
    pause: bool | None = None
    # An empty tuple cancels the planned vacation.
    vacation_dates: Vacation | tuple[()] | None = None
    flags: dict[ConfigBit, bool] = field(default_factory=dict)
    temperatures: dict[TemperatureSetting, float] = field(default_factory=dict)
    home_temperature: float | None = None
    away_temperature: float | None = None
    days: dict[int, tuple[Period, ...]] = field(default_factory=dict)
    name: str | None = None
    clock: tuple[datetime, timedelta] | None = None
    clear_clock_error: bool = False

    def __bool__(self) -> bool:
        """Whether there is anything to write."""
        return self != Changes()

    def merge(self, newer: Changes) -> Changes:
        """Combine with newer changes, which win."""

        def pick(attribute: str):  # noqa: ANN202
            value = getattr(newer, attribute)
            return getattr(self, attribute) if value is None else value

        return Changes(
            set_point=pick("set_point"),
            scheduled=pick("scheduled"),
            # Choosing a mode ends the vacation, so it replaces an older request.
            # Vacation and pause also replace each other.
            vacation=newer.vacation
            if newer.scheduled is not None or newer.pause
            else pick("vacation"),
            pause=newer.pause
            if newer.scheduled is not None or newer.vacation
            else pick("pause"),
            vacation_dates=pick("vacation_dates"),
            flags=self.flags | newer.flags,
            temperatures=self.temperatures | newer.temperatures,
            home_temperature=pick("home_temperature"),
            away_temperature=pick("away_temperature"),
            days=self.days | newer.days,
            name=pick("name"),
            clock=pick("clock"),
            clear_clock_error=self.clear_clock_error or newer.clear_clock_error,
        )

    @property
    def touches_schedule(self) -> bool:
        """Whether the schedule has to be read before writing."""
        return (
            self.home_temperature is not None
            or self.away_temperature is not None
            or bool(self.days)
        )

    def apply_to_settings(self, settings: Settings) -> Settings:
        """Return the settings with these changes applied."""
        for bit, on in self.flags.items():
            settings = settings.with_flag(bit, on)
        for which, value in self.temperatures.items():
            settings = settings.with_temperature(which, value)
        if self.scheduled is not None:
            if settings.on_vacation:
                settings = settings.with_vacation(False)
            settings = settings.with_scheduled(self.scheduled)
        if self.vacation is not None:
            settings = settings.with_vacation(self.vacation)
        if self.pause is not None:
            settings = settings.with_pause(self.pause)
        if self.vacation_dates is not None:
            settings = settings.with_vacation_dates(self.vacation_dates or None)
        return settings

    def apply(self, state: EcoState) -> EcoState:
        """Return the state as it will be once these changes are written."""

        def new(value, old):  # noqa: ANN001, ANN202
            return old if value is None else value

        schedule = [p for p in state.schedule if p.weekday not in self.days]
        schedule += [HomePeriod(d, a, b) for d, ps in self.days.items() for a, b in ps]
        return replace(
            state,
            settings=self.apply_to_settings(state.settings),
            set_point=new(self.set_point, state.set_point),
            home_temperature=new(self.home_temperature, state.home_temperature),
            away_temperature=new(self.away_temperature, state.away_temperature),
            name=new(self.name, state.name),
            errors=state.errors & ~(self.clear_clock_error << ErrorBit.INVALID_TIME),
            schedule=tuple(sorted(schedule, key=lambda p: (p.weekday, p.start))),
        )

    def payloads(self, current: Mapping[str, bytes]) -> dict[str, bytes]:
        """Return the decrypted values to write, given the decrypted current ones."""
        result: dict[str, bytes] = {}
        # The order matters. The thermostat refuses schedule mode while it reports
        # an unset clock, and keeps reporting that until the error is cleared.
        if self.clock is not None:
            now, offset = self.clock
            result[UUID_TIME] = struct.pack(
                ">Ii", int(now.timestamp()), int(offset.total_seconds())
            )
        if self.clear_clock_error:
            errors = int.from_bytes(current[UUID_ERRORS][:2], "big")
            errors &= ~(1 << ErrorBit.INVALID_TIME)
            result[UUID_ERRORS] = errors.to_bytes(2, "big") + current[UUID_ERRORS][2:]
        settings = self.apply_to_settings(Settings(current[UUID_SETTINGS])).raw
        if settings != current[UUID_SETTINGS]:
            result[UUID_SETTINGS] = settings
        if self.touches_schedule:
            result |= self._schedule_payloads(current)
        if self.set_point is not None:
            result[UUID_TEMPERATURE] = (
                bytes([encode_temperature(self.set_point)])
                + current[UUID_TEMPERATURE][1:]
            )
        if self.name is not None:
            result[UUID_NAME] = encode_name(self.name)
        return result

    def _schedule_payloads(self, current: Mapping[str, bytes]) -> dict[str, bytes]:
        week = bytearray(b"".join(current[uuid] for uuid in SCHEDULE_UUIDS))
        if self.home_temperature is not None:
            week[0] = encode_temperature(self.home_temperature)
        if self.away_temperature is not None:
            week[1] = encode_temperature(self.away_temperature)
        for day, periods in self.days.items():
            start = 2 + day * _DAY_LENGTH
            week[start : start + _DAY_LENGTH] = encode_day(periods)
        result, position = {}, 0
        for uuid in SCHEDULE_UUIDS:
            length = ENCRYPTED_LENGTHS[uuid]
            part = bytes(week[position : position + length])
            position += length
            if part != current[uuid]:
                result[uuid] = part
        return result


MAX_NAME_BYTES = 15


def encode_name(name: str) -> bytes:
    """Encode a device name. Raises ValueError if it is too long."""
    raw = name.encode()
    if not raw or len(raw) > MAX_NAME_BYTES:
        raise ValueError(f"The name must be 1 to {MAX_NAME_BYTES} bytes")
    return raw.ljust(MAX_NAME_BYTES + 1, b"\0")
