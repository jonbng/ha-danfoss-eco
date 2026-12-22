"""Protocol tests."""

from datetime import UTC, datetime, timedelta
import json
from pathlib import Path

import pytest

from custom_components.danfoss_eco import protocol as p
from custom_components.danfoss_eco.protocol import Changes, ConfigBit, ScheduleMode

from .conftest import KEY, make_raw

COMPONENT = Path(__file__).parents[1] / "custom_components/danfoss_eco"


@pytest.mark.parametrize("length", [8, 12, 16, 20])
def test_encryption_round_trip(length: int) -> None:
    data = bytes(range(100, 100 + length))
    assert p.encrypt(data, KEY) != data
    assert p.decrypt(p.encrypt(data, KEY), KEY) == data


def test_known_ciphertext() -> None:
    """Fixed vectors made with the xxtea library used by libetrv."""
    vectors = json.loads((Path(__file__).parent / "xxtea_vectors.json").read_text())
    for item in vectors:
        key, plain, cipher = (
            bytes.fromhex(item[k]) for k in ("key", "plain", "cipher")
        )
        assert p.encrypt(plain, key) == cipher
        assert p.decrypt(cipher, key) == plain


def test_parse_state(raw: dict[str, bytes]) -> None:
    state = p.parse_state(raw, KEY)
    assert (state.battery, state.set_point, state.room_temperature) == (52, 20, 22.5)
    assert (state.model, state.firmware, state.hardware) == ("Eco2", "2.08", "B4")
    assert state.name == "living room"
    assert state.clock == datetime.fromtimestamp(0x6B2ABAB9, UTC)
    assert state.utc_offset == timedelta(hours=1)
    assert state.settings.mode is ScheduleMode.MANUAL
    assert state.settings.temperature(p.TemperatureSetting.MAXIMUM) == 28
    assert state.settings.flag(ConfigBit.VALVE_INSTALLED)
    assert not state.settings.flag(ConfigBit.CHILD_LOCK)
    assert state.settings.vacation_start is None
    assert (state.home_temperature, state.away_temperature) == (21, 17)


def test_schedule(raw: dict[str, bytes]) -> None:
    schedule = p.parse_state(raw, KEY).schedule
    hours = [
        (item.weekday, item.start / timedelta(hours=1), item.end / timedelta(hours=1))
        for item in schedule
    ]
    assert hours[:2] == [(0, 6, 8), (0, 16, 22.5)]
    assert hours[-1] == (6, 6, 22.5)
    assert len(hours) == 5 * 2 + 2


def test_errors() -> None:
    raw = make_raw(ERRORS=bytes([0x21, 0, 0, 0, 0, 0, 0, 0]))
    state = p.parse_state(raw, KEY)
    assert state.has_error(p.ErrorBit.VALVE_DOES_NOT_CLOSE)
    assert state.has_error(p.ErrorBit.LOW_BATTERY)
    assert not state.has_error(p.ErrorBit.INVALID_TIME)


def test_wrong_key(raw: dict[str, bytes]) -> None:
    with pytest.raises(p.EcoKeyError):
        p.parse_state(raw, bytes(16))


def test_refused_read(raw: dict[str, bytes]) -> None:
    raw[p.UUID_SETTINGS] = b"\x01"
    with pytest.raises(p.EcoProtocolError):
        p.parse_state(raw, KEY)


def test_changes_only_touch_what_changed() -> None:
    settings = bytes.fromhex("530c380c001e00000000000000000abc")
    current = {
        p.UUID_SETTINGS: settings,
        p.UUID_TEMPERATURE: bytes([40, 45, 0, 0, 0, 0, 0, 0]),
    }
    assert Changes(set_point=21.5).payloads(current) == {
        p.UUID_TEMPERATURE: bytes([43, 45, 0, 0, 0, 0, 0, 0])
    }
    written = Changes(
        mode=ScheduleMode.SCHEDULED, flags={ConfigBit.CHILD_LOCK: True}
    ).payloads(current)
    expected = bytearray(settings)
    expected[0] |= 0x80
    expected[4] = 1
    assert written == {p.UUID_SETTINGS: bytes(expected)}
    # Writing what is already there is skipped for settings.
    assert Changes(mode=ScheduleMode.MANUAL).payloads(current) == {}


def test_newer_changes_win() -> None:
    first = Changes(set_point=20, flags={ConfigBit.CHILD_LOCK: True})
    merged = first.merge(Changes(set_point=22, flags={ConfigBit.DISPLAY_FLIP: True}))
    assert merged.set_point == 22
    assert merged.flags == {ConfigBit.CHILD_LOCK: True, ConfigBit.DISPLAY_FLIP: True}
    assert not Changes()
    assert Changes(set_point=0)


def test_names_and_manifest() -> None:
    from fnmatch import fnmatch

    assert p.is_pairing_name("4;0:04:2F:00:00:01;eTRV")
    assert not p.is_pairing_name("0;0:04:2F:00:00:01;eTRV")
    assert not p.is_pairing_name("Speaker")
    assert not p.is_pairing_name(None)
    manifest = json.loads((COMPONENT / "manifest.json").read_text())
    from custom_components.danfoss_eco.const import DOMAIN

    assert manifest["domain"] == DOMAIN == COMPONENT.name
    patterns = [item["local_name"] for item in manifest["bluetooth"]]
    for flags in range(8):
        name = f"{flags};0:04:2F:00:00:01;eTRV"
        assert any(fnmatch(name, pattern) for pattern in patterns)
        # Home Assistant does not allow wildcards in the first three characters.
        assert all("*" not in pattern[:3] for pattern in patterns)
