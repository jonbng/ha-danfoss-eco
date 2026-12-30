"""Protocol tests."""

from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from custom_components.danfoss_eco import protocol as p
from custom_components.danfoss_eco.protocol import Changes, ConfigBit, Settings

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
    assert not state.settings.scheduled
    assert not state.settings.on_vacation
    assert state.settings.temperature(p.TemperatureSetting.MAXIMUM) == 28
    assert state.settings.flag(ConfigBit.MOUNTED)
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
    written = Changes(scheduled=True, flags={ConfigBit.CHILD_LOCK: True}).payloads(
        current
    )
    expected = bytearray(settings)
    expected[0] |= 0x80
    expected[4] = 1
    assert written == {p.UUID_SETTINGS: bytes(expected)}
    # Writing what is already there is skipped for settings.
    assert Changes(scheduled=False).payloads(current) == {}


def test_newer_changes_win() -> None:
    first = Changes(set_point=20, flags={ConfigBit.CHILD_LOCK: True})
    merged = first.merge(
        Changes(set_point=22, flags={ConfigBit.VERTICAL_DISPLAY: True})
    )
    assert merged.set_point == 22
    assert merged.flags == {
        ConfigBit.CHILD_LOCK: True,
        ConfigBit.VERTICAL_DISPLAY: True,
    }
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


def hours(*values: float) -> tuple[p.Period, ...]:
    times = [timedelta(hours=value) for value in values]
    return tuple(zip(times[::2], times[1::2], strict=True))


def test_danfoss_examples() -> None:
    """The examples printed in Danfoss' specification."""
    assert p.encode_day(hours(0.5, 4.5, 8, 12, 19, 23)) == bytes.fromhex("01091018262e")
    assert p.encode_day(hours(0, 4, 8, 15, 15, 23.5)) == bytes.fromhex("0008101e1e2f")
    assert p.encode_temperature(26.5) == 53
    settings = Settings(bytes.fromhex("5c22321401 30 576b9700 576e7240 0000"))
    assert settings.flag(ConfigBit.MOUNTED)
    assert settings.flag(ConfigBit.MODERATE_HEATING)
    assert settings.vacation_start == datetime(2016, 6, 23, 8, tzinfo=UTC)
    assert settings.vacation_end == datetime(2016, 6, 25, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    "periods",
    [
        hours(6, 8, 9, 10, 11, 12, 13, 14),  # four periods
        hours(8, 6),
        hours(6, 9, 8, 10),
        hours(6.25, 8),
        hours(20, 25),
    ],
)
def test_impossible_days(periods: tuple[p.Period, ...]) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        p.encode_day(periods)


def decrypted(raw: dict[str, bytes]) -> dict[str, bytes]:
    return {uuid: p.decrypt(raw[uuid], KEY) for uuid in p.ENCRYPTED_LENGTHS}


def test_schedule_change_keeps_other_days(raw: dict[str, bytes]) -> None:
    current = decrypted(raw)
    # Sunday lives in the third part, so only that one is written.
    written = Changes(days={6: hours(9, 24)}).payloads(current)
    assert written == {p.UUID_SCHEDULE_3: bytes.fromhex("0c2d00000000123000000000")}
    written = Changes(days={2: ()}, away_temperature=16.5).payloads(current)
    assert list(written) == [p.UUID_SCHEDULE_1]
    assert written[p.UUID_SCHEDULE_1] == bytes.fromhex(
        "2a210c10202d00000c10202d0000000000000000"
    )


def test_expected_state_matches_what_is_written(raw: dict[str, bytes]) -> None:
    """What Home Assistant shows while waiting equals the later result."""
    changes = Changes(
        set_point=19,
        scheduled=True,
        flags={ConfigBit.CHILD_LOCK: True},
        home_temperature=22,
        days={0: hours(7, 9), 5: ()},
        name="kitchen",
    )
    written = decrypted(raw) | changes.payloads(decrypted(raw))
    after = raw | {uuid: p.encrypt(value, KEY) for uuid, value in written.items()}
    assert changes.apply(p.parse_state(raw, KEY)) == p.parse_state(after, KEY)


@pytest.mark.parametrize("scheduled", [False, True])
def test_vacation_returns_to_previous_mode(
    raw: dict[str, bytes], scheduled: bool
) -> None:
    before = p.parse_state(raw, KEY).settings.with_scheduled(scheduled)
    away = Changes(vacation=True).apply_to_settings(before)
    assert away.on_vacation
    assert away.scheduled is scheduled
    assert Changes(vacation=False).apply_to_settings(away) == before


def test_ending_a_vacation_drops_its_dates(raw: dict[str, bytes]) -> None:
    dates = datetime(2026, 12, 24, tzinfo=UTC), datetime(2027, 1, 2, tzinfo=UTC)
    settings = p.parse_state(raw, KEY).settings.with_vacation_dates(dates)
    assert (settings.vacation_start, settings.vacation_end) == dates
    # Not away yet: choosing "none" must not cancel the planned vacation.
    assert Changes(vacation=False).apply_to_settings(settings) == settings
    away = settings.with_vacation(True)
    for changes in (Changes(vacation=False), Changes(scheduled=True)):
        ended = changes.apply_to_settings(away)
        assert not ended.on_vacation
        assert ended.vacation_start is None
    cancelled = Changes(vacation=False, vacation_dates=()).apply_to_settings(settings)
    assert cancelled.vacation_start is None


def test_mode_overrides_earlier_vacation_request() -> None:
    assert Changes(vacation=True).merge(Changes(scheduled=True)).vacation is None
    assert Changes(scheduled=True).merge(Changes(vacation=True)).vacation is True


def test_advertised_flags() -> None:
    assert p.is_pin_required("1;0:04:2F:00:00:01;eTRV")
    assert p.is_battery_low("2;0:04:2F:00:00:01;eTRV")
    assert not p.is_battery_low("5;0:04:2F:00:00:01;eTRV")


@pytest.mark.parametrize("name", ["", "sixteen letters!", "øøøøøøøø"])
def test_bad_names(name: str) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        p.encode_name(name)


def test_translations_match() -> None:
    def keys(data: dict, path: str = "") -> set[str]:
        return {
            key
            for name, value in data.items()
            for key in (
                keys(value, f"{path}{name}.")
                if isinstance(value, dict)
                else {path + name}
            )
        }

    english, danish = (
        json.loads((COMPONENT / f"translations/{language}.json").read_text())
        for language in ("en", "da")
    )
    assert keys(english) == keys(danish)


def test_clock_error_is_cleared_before_the_schedule_starts() -> None:
    raw = make_raw(ERRORS=bytes([0x22, 0, 0, 0, 0, 0, 0, 0]))  # clock and battery
    now = datetime(2026, 12, 22, 12, tzinfo=UTC)
    changes = Changes(
        clock=(now, timedelta(hours=1)), clear_clock_error=True, scheduled=True
    )
    written = changes.payloads(decrypted(raw))
    assert list(written) == [p.UUID_TIME, p.UUID_ERRORS, p.UUID_SETTINGS]
    # Real problems stay visible.
    assert written[p.UUID_ERRORS] == bytes([0x20, 0, 0, 0, 0, 0, 0, 0])
    state = changes.apply(p.parse_state(raw, KEY))
    assert not state.has_error(p.ErrorBit.INVALID_TIME)
    assert state.has_error(p.ErrorBit.LOW_BATTERY)


@pytest.mark.parametrize("scheduled", [False, True])
def test_pause_and_vacation_replace_each_other(
    raw: dict[str, bytes], scheduled: bool
) -> None:
    before = p.parse_state(raw, KEY).settings.with_scheduled(scheduled)
    paused = Changes(pause=True).apply_to_settings(before)
    assert paused.raw[4] == 4 + scheduled
    away = Changes(vacation=True).apply_to_settings(paused)
    assert away.raw[4] == 2 + scheduled
    assert Changes(pause=True).apply_to_settings(away) == paused
    for settings in (paused, away):
        ended = Changes(vacation=False, pause=False).apply_to_settings(settings)
        assert ended == before
    # The same when both were chosen before anything was written.
    merged = Changes(vacation=True).merge(Changes(pause=True))
    assert merged.apply_to_settings(before) == paused
    merged = Changes(pause=True).merge(Changes(vacation=True))
    assert merged.apply_to_settings(before) == away


def test_following_the_schedule(raw: dict[str, bytes]) -> None:
    zone = ZoneInfo("Europe/Copenhagen")
    state = Changes(scheduled=True).apply(p.parse_state(raw, KEY))
    assert state.follows_schedule
    for changes in (Changes(pause=True), Changes(vacation=True)):
        assert not changes.apply(state).follows_schedule

    def at(day: int, hour: int, minute: int = 0) -> datetime:
        return datetime(2026, 12, day, hour, minute, tzinfo=zone)

    # December 21 is a Monday. Home is 6-8 and 16-22:30, weekends 6-22:30.
    assert state.scheduled_temperature(at(21, 7, 59)) == 21
    assert state.scheduled_temperature(at(21, 8)) == 17
    assert state.scheduled_temperature(at(26, 12)) == 21
    assert state.next_schedule_change(at(21, 7)) == at(21, 8)
    assert state.next_schedule_change(at(21, 8)) == at(21, 16)
    assert state.next_schedule_change(at(25, 23)) == at(26, 6)
    empty = Changes(days={day: () for day in range(7)}).apply(state)
    assert empty.next_schedule_change(at(21, 7)) is None


def test_schedule_change_across_summer_time() -> None:
    zone = ZoneInfo("Europe/Copenhagen")
    state = p.parse_state(make_raw(), KEY)
    change = state.next_schedule_change(datetime(2027, 3, 27, 23, tzinfo=zone))
    assert change == datetime(2027, 3, 28, 6, tzinfo=zone)
    assert change.utcoffset() == timedelta(hours=2)
