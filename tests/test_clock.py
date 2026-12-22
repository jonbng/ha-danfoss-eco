"""The thermostat adds the UTC offset and summer time to its clock itself."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

from homeassistant.util import dt as dt_util
import pytest

from custom_components.danfoss_eco.coordinator import EcoCoordinator
from custom_components.danfoss_eco.protocol import ConfigBit

HOUR = timedelta(hours=1)
WINTER = datetime(2026, 12, 22, 12, tzinfo=UTC)
SUMMER = datetime(2026, 7, 1, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    ("now", "automatic", "clock_error", "offset", "expected"),
    [
        (WINTER, True, timedelta(seconds=30), HOUR, None),
        (WINTER, True, timedelta(minutes=5), HOUR, HOUR),
        (WINTER, True, None, timedelta(), HOUR),  # after a battery change
        (SUMMER, True, timedelta(), HOUR, None),
        (SUMMER, True, timedelta(), 2 * HOUR, HOUR),
        (SUMMER, False, timedelta(), HOUR, 2 * HOUR),
    ],
)
def test_clock(now, automatic, clock_error, offset, expected) -> None:
    dt_util.set_default_time_zone(ZoneInfo("Europe/Copenhagen"))
    coordinator = Mock(_clock_set=None)
    state = SimpleNamespace(
        clock=None if clock_error is None else now - clock_error,
        utc_offset=offset,
        settings=SimpleNamespace(
            flag=lambda bit: bit is ConfigBit.DAYLIGHT_SAVING and automatic
        ),
    )
    local = now.astimezone(ZoneInfo("Europe/Copenhagen"))
    with patch.object(dt_util, "now", return_value=local):
        EcoCoordinator._check_clock(coordinator, state)
        # A thermostat that does not take the time is left alone for a day.
        EcoCoordinator._check_clock(coordinator, state)
    if expected is None:
        coordinator.async_change.assert_not_called()
    else:
        coordinator.async_change.assert_called_once()
        assert coordinator.async_change.call_args.args[0].clock == (local, expected)
