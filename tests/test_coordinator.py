"""Keeping up with the schedule between reads."""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

from homeassistant.util import dt as dt_util

from custom_components.danfoss_eco import coordinator as c
from custom_components.danfoss_eco.protocol import Changes, parse_state

from .conftest import KEY, make_raw

ZONE = ZoneInfo("Europe/Copenhagen")


def make_coordinator(changes: Changes) -> c.EcoCoordinator:
    coordinator = c.EcoCoordinator.__new__(c.EcoCoordinator)
    coordinator.hass = SimpleNamespace()
    coordinator._confirmed = changes.apply(parse_state(make_raw(), KEY))
    coordinator._writing, coordinator._queued = Changes(), Changes()
    coordinator._cancel_schedule = None
    coordinator.async_update_listeners = Mock()
    return coordinator


def test_temperature_changes_with_the_schedule() -> None:
    dt_util.set_default_time_zone(ZONE)
    coordinator = make_coordinator(Changes(scheduled=True, set_point=23))
    evening = datetime(2026, 12, 21, 22, 30, tzinfo=ZONE)
    with (
        patch.object(c, "async_track_point_in_time") as track,
        patch.object(dt_util, "now", return_value=evening.replace(hour=20)),
    ):
        coordinator._follow_schedule()
        assert track.call_args.args[2] == evening
        # A temperature set by hand counts until then.
        assert coordinator._confirmed.set_point == 23
        with patch.object(dt_util, "now", return_value=evening):
            coordinator._schedule_changed(dt_util.as_utc(evening))
    assert coordinator.data.set_point == 17
    coordinator.async_update_listeners.assert_called_once()
    assert track.call_args.args[2] == datetime(2026, 12, 22, 6, tzinfo=ZONE)


def test_no_waiting_in_other_modes() -> None:
    for changes in (Changes(), Changes(scheduled=True, pause=True)):
        with patch.object(c, "async_track_point_in_time") as track:
            make_coordinator(changes)._follow_schedule()
        track.assert_not_called()
